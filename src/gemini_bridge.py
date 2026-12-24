"""Gemini-to-OpenAI protocol bridge with 4B-model prompt & tool slimming.

Allows `agy cli` (configured with modelProvider="gemini" and GOOGLE_GEMINI_BASE_URL)
to talk directly to a local `llama-server` running Gemma 4 E4B via /v1/chat/completions.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, AsyncIterator

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from src.config import AppConfig, load_config

logger = logging.getLogger("gemini_bridge")
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(name)s: %(message)s")

GEMINI_TYPE_MAP = {
    "OBJECT": "object",
    "STRING": "string",
    "NUMBER": "number",
    "INTEGER": "integer",
    "BOOLEAN": "boolean",
    "ARRAY": "array",
}

FINISH_REASON_MAP = {
    "stop": "STOP",
    "tool_calls": "STOP",
    "function_call": "STOP",
    "length": "MAX_TOKENS",
    "content_filter": "SAFETY",
    None: "STOP",
}

SOCIAL_MCP_SERVER_NAME = "social_browser"

KNOWN_SOCIAL_MCP_TOOLS: frozenset[str] = frozenset(
    {
        "browser_open",
        "browser_snapshot",
        "browser_act",
        "browser_upload",
        "browser_screenshot",
        "social_inspect_media",
        "social_read",
        "social_stage_post",
        "social_publish_staged",
        "social_schedule_manage",
    }
)


def _extract_raw_system_text(body: dict[str, Any]) -> str:
    sys_inst = body.get("systemInstruction") or body.get("system_instruction")
    if not sys_inst:
        return ""
    parts = sys_inst.get("parts", []) if isinstance(sys_inst, dict) else []
    texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "\n".join(texts).strip()


def detect_social_mcp_server_name(body: dict[str, Any]) -> str:
    """Detect the active MCP ServerName for social_browser from <mcp_servers>."""
    combined = _extract_raw_system_text(body)
    if not combined:
        return SOCIAL_MCP_SERVER_NAME
    mcp_match = re.search(r"<mcp_servers>(.*?)</mcp_servers>", combined, flags=re.DOTALL)
    if not mcp_match:
        return SOCIAL_MCP_SERVER_NAME
    mcp_text = mcp_match.group(1)
    headings = list(re.finditer(r"^#\s+([^\s#]+)\s*$", mcp_text, flags=re.MULTILINE))
    if not headings:
        return SOCIAL_MCP_SERVER_NAME
    names = [m.group(1) for m in headings]
    if SOCIAL_MCP_SERVER_NAME in names:
        return SOCIAL_MCP_SERVER_NAME
    for idx, match in enumerate(headings):
        name = match.group(1)
        start = match.end()
        end = headings[idx + 1].start() if idx + 1 < len(headings) else len(mcp_text)
        block = mcp_text[start:end]
        if name.endswith(f"_{SOCIAL_MCP_SERVER_NAME}") or "social_inspect_media" in block:
            return name
    return SOCIAL_MCP_SERVER_NAME


def normalize_mcp_tool_args(
    fn_name: str,
    args: Any,
    server_name: str = SOCIAL_MCP_SERVER_NAME,
) -> Any:
    """Force canonical ServerName and normalize 4B social_stage_post arguments in call_mcp_tool."""
    if fn_name != "call_mcp_tool" or not isinstance(args, dict):
        return args
    tool_name = args.get("ToolName")
    if not isinstance(tool_name, str) or tool_name not in KNOWN_SOCIAL_MCP_TOOLS:
        return args

    out_args = dict(args)
    if out_args.get("ServerName") != server_name:
        out_args["ServerName"] = server_name

    if tool_name == "social_stage_post" and isinstance(out_args.get("Arguments"), dict):
        tool_args = dict(out_args["Arguments"])
        changed = False

        raw_tv = tool_args.get("template_vars")
        if isinstance(raw_tv, str):
            try:
                parsed_tv = json.loads(raw_tv)
                if isinstance(parsed_tv, dict):
                    tool_args["template_vars"] = parsed_tv
                    changed = True
            except json.JSONDecodeError:
                pass

        raw_coser = tool_args.get("coser_handle")
        norm_coser: str | None = None
        if isinstance(raw_coser, str) and raw_coser.strip():
            norm_coser = raw_coser.strip().lstrip("@").strip()
            if norm_coser != raw_coser:
                tool_args["coser_handle"] = norm_coser
                changed = True

        tv = tool_args.get("template_vars")
        if isinstance(tv, dict):
            tv_copy = dict(tv)
            tv_changed = False
            if isinstance(tv_copy.get("coser_handle"), str):
                cleaned_tv = tv_copy["coser_handle"].strip().lstrip("@").strip()
                if cleaned_tv != tv_copy["coser_handle"]:
                    tv_copy["coser_handle"] = cleaned_tv
                    tv_changed = True
            if norm_coser and not tv_copy.get("coser_handle"):
                tv_copy["coser_handle"] = norm_coser
                tv_changed = True
            if tv_changed:
                tool_args["template_vars"] = tv_copy
                changed = True
        elif norm_coser and tv is None:
            tool_args["template_vars"] = {"coser_handle": norm_coser}
            changed = True

        if changed:
            out_args["Arguments"] = tool_args

    return out_args


def normalize_schema(schema: Any) -> Any:
    """Recursively converts Gemini UPPERCASE OpenAPI types to standard JSON Schema lowercase."""
    if isinstance(schema, list):
        return [normalize_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema

    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "type" and isinstance(v, str):
            out[k] = GEMINI_TYPE_MAP.get(v.upper(), v.lower())
        elif k in {"nullable", "format"} and v is None:
            continue
        elif k == "properties" and isinstance(v, dict):
            out[k] = {pk: normalize_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out[k] = normalize_schema(v)
        elif k in {"anyOf", "oneOf", "allOf"} and isinstance(v, list):
            out[k] = [normalize_schema(x) for x in v]
        else:
            out[k] = v
    return out


def extract_system_text(body: dict[str, Any], cfg: AppConfig) -> str | None:
    combined = _extract_raw_system_text(body)
    if not combined:
        return None

    if cfg.bridge.slim_system_prompt and len(combined) > cfg.bridge.max_system_chars:
        # Keep the concise local-agent operational guidelines plus the leading instruction block
        prefix = combined[: cfg.bridge.max_system_chars]
        mcp_match = re.search(r"<mcp_servers>.*?</mcp_servers>", combined, flags=re.DOTALL)
        if mcp_match:
            mcp_block = mcp_match.group(0)
            if mcp_block not in prefix:
                if mcp_match.start() < len(prefix):
                    prefix = prefix[: mcp_match.start()].rstrip()
                prefix = f"{prefix}\n\n{mcp_block}" if prefix else mcp_block
        detected_server = detect_social_mcp_server_name(body)
        slim_footer = (
            "\n\n[Local Gemma 4 E4B Runtime Guidance]\n"
            "- Keep responses concise and call tools directly when needed.\n"
            "- For Instagram/social media tasks, prefer social_read, social_inspect_media, "
            "social_stage_post, and social_publish_staged (always confirm with the user before publishing).\n"
            f'- When calling call_mcp_tool, ALWAYS set ServerName="{detected_server}".\n'
            "- Never attempt to bypass login pages, 2FA, or security challenges; ask the user to act in Chrome."
        )
        return prefix + slim_footer
    return combined


BLOCKED_4B_NOISE_TOOLS: frozenset[str] = frozenset(
    {
        "manage_task",
        "invoke_subagent",
        "define_subagent",
        "manage_subagents",
        "swarm",
        "run_workflow",
        "send_message",
        "schedule",
        "search_marketplace",
        "list_plugin_accounts",
    }
)


def convert_tools(body: dict[str, Any], cfg: AppConfig) -> list[dict[str, Any]]:
    raw_tools = body.get("tools") or []
    declarations: list[dict[str, Any]] = []
    for entry in raw_tools:
        if not isinstance(entry, dict):
            continue
        decls = entry.get("functionDeclarations") or entry.get("function_declarations") or []
        for d in decls:
            if isinstance(d, dict) and d.get("name"):
                declarations.append(d)

    if not declarations:
        return []

    incoming_count = len(declarations)
    declarations = [
        d for d in declarations if d.get("name") not in BLOCKED_4B_NOISE_TOOLS
    ]

    # Prioritize browser, social, and core file tools when trimming for 4B model reliability
    prefixes = tuple(cfg.bridge.priority_tool_prefixes)

    def _priority_key(decl: dict[str, Any]) -> tuple[int, str]:
        name = decl.get("name", "")
        for idx, pref in enumerate(prefixes):
            if name == pref or name.startswith(pref):
                return (idx, name)
        return (len(prefixes) + 1, name)

    if len(declarations) > cfg.bridge.max_tools:
        declarations = sorted(declarations, key=_priority_key)[: cfg.bridge.max_tools]

    openai_tools: list[dict[str, Any]] = []
    for decl in declarations:
        params = decl.get("parameters") or decl.get("parametersJsonSchema") or {
            "type": "object",
            "properties": {},
        }
        openai_tools.append(
            {
                "type": "function",
                "function": {
                    "name": decl["name"],
                    "description": (decl.get("description") or "")[:320],
                    "parameters": normalize_schema(params),
                },
            }
        )

    forwarded_names = [t["function"]["name"] for t in openai_tools]
    logger.info("bridge tools: incoming=%d forwarded=%s", incoming_count, forwarded_names)
    if (
        incoming_count > 0
        and "call_mcp_tool" not in forwarded_names
        and not any(n.startswith(("social_", "browser_")) for n in forwarded_names)
    ):
        logger.warning(
            "bridge tools: call_mcp_tool missing from agy declarations (forwarded=%s); "
            "verify .agents/mcp_config.json and CWD",
            forwarded_names,
        )
    return openai_tools


def convert_contents_to_messages(body: dict[str, Any], cfg: AppConfig) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    sys_text = extract_system_text(body, cfg)
    if sys_text:
        messages.append({"role": "system", "content": sys_text})

    # Track synthetic tool_call IDs per function name in FIFO order for functionResponse pairing
    pending_call_ids: dict[str, list[str]] = {}

    for turn in body.get("contents") or []:
        if not isinstance(turn, dict):
            continue
        role_raw = (turn.get("role") or "user").lower()
        role = "assistant" if role_raw == "model" else "user"
        parts = turn.get("parts") or []

        text_chunks: list[str] = []
        multimodal_parts: list[dict[str, Any]] = []
        tool_calls: list[dict[str, Any]] = []
        tool_responses: list[dict[str, Any]] = []

        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought") is True:
                continue
            if "text" in part and part["text"] is not None:
                text_chunks.append(str(part["text"]))
                multimodal_parts.append({"type": "text", "text": str(part["text"])})
            elif "inlineData" in part or "inline_data" in part:
                inline = part.get("inlineData") or part.get("inline_data") or {}
                mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                data = inline.get("data") or ""
                if data:
                    multimodal_parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{data}"},
                        }
                    )
            elif "functionCall" in part or "function_call" in part:
                fc = part.get("functionCall") or part.get("function_call") or {}
                fname = fc.get("name", "unknown_tool")
                fargs = fc.get("args") or {}
                call_id = fc.get("id") or f"call_{uuid.uuid4().hex[:10]}"
                pending_call_ids.setdefault(fname, []).append(call_id)
                tool_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": fname,
                            "arguments": json.dumps(fargs, ensure_ascii=False),
                        },
                    }
                )
            elif "functionResponse" in part or "function_response" in part:
                fr = part.get("functionResponse") or part.get("function_response") or {}
                fname = fr.get("name", "unknown_tool")
                resp_obj = fr.get("response") if "response" in fr else fr
                queue = pending_call_ids.get(fname) or []
                call_id = fr.get("id") or (queue.pop(0) if queue else f"call_{uuid.uuid4().hex[:10]}")
                tool_responses.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": fname,
                        "content": json.dumps(resp_obj, ensure_ascii=False),
                    }
                )

        if tool_responses:
            messages.extend(tool_responses)
            if text_chunks:
                messages.append({"role": "user", "content": "\n".join(text_chunks)})
            continue

        if tool_calls:
            msg: dict[str, Any] = {
                "role": "assistant",
                "content": "\n".join(text_chunks) if text_chunks else None,
                "tool_calls": tool_calls,
            }
            messages.append(msg)
            continue

        has_images = any(p.get("type") == "image_url" for p in multimodal_parts)
        if has_images:
            messages.append({"role": role, "content": multimodal_parts})
        elif text_chunks:
            messages.append({"role": role, "content": "\n".join(text_chunks)})

    return messages


def build_openai_payload(body: dict[str, Any], cfg: AppConfig, stream: bool) -> dict[str, Any]:
    gen_cfg = body.get("generationConfig") or body.get("generation_config") or {}
    payload: dict[str, Any] = {
        "model": cfg.llama.model_alias,
        "messages": convert_contents_to_messages(body, cfg),
        "stream": stream,
        "temperature": gen_cfg.get("temperature", cfg.llama.temperature),
    }
    if stream:
        payload["stream_options"] = {"include_usage": True}

    max_tokens = gen_cfg.get("maxOutputTokens") or gen_cfg.get("max_output_tokens")
    if max_tokens:
        payload["max_tokens"] = min(int(max_tokens), 4096)
    if "topP" in gen_cfg or "top_p" in gen_cfg:
        payload["top_p"] = gen_cfg.get("topP", gen_cfg.get("top_p"))
    stops = gen_cfg.get("stopSequences") or gen_cfg.get("stop_sequences")
    if stops:
        payload["stop"] = stops

    tools = convert_tools(body, cfg)
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    return payload


def _safe_parse_args(raw_args: str) -> dict[str, Any]:
    if not raw_args:
        return {}
    try:
        parsed = json.loads(raw_args)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {"raw_arguments": raw_args}


def openai_response_to_gemini(
    data: dict[str, Any],
    server_name: str = SOCIAL_MCP_SERVER_NAME,
) -> dict[str, Any]:
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    parts: list[dict[str, Any]] = []

    reasoning = message.get("reasoning_content")
    if reasoning:
        parts.append({"text": reasoning, "thought": True})

    content = message.get("content")
    if content:
        parts.append({"text": content})

    for tc in message.get("tool_calls") or []:
        fn = tc.get("function") or {}
        fn_name = fn.get("name", "")
        parts.append(
            {
                "functionCall": {
                    "name": fn_name,
                    "args": normalize_mcp_tool_args(
                        fn_name,
                        _safe_parse_args(fn.get("arguments", "{}")),
                        server_name=server_name,
                    ),
                }
            }
        )

    if not parts:
        parts.append({"text": ""})

    usage = data.get("usage") or {}
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": parts},
                "finishReason": FINISH_REASON_MAP.get(choice.get("finish_reason"), "STOP"),
                "index": 0,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": usage.get("prompt_tokens", 0),
            "candidatesTokenCount": usage.get("completion_tokens", 0),
            "totalTokenCount": usage.get("total_tokens", 0),
        },
        "modelVersion": data.get("model", "gemma-4-e4b-it"),
    }


def create_app(cfg: AppConfig | None = None) -> FastAPI:
    app_cfg = cfg or load_config()
    app = FastAPI(title="Local Agent Up — Gemini-to-OpenAI Bridge", version="0.1.0")

    def _model_descriptor(model_id: str | None = None) -> dict[str, Any]:
        mid = model_id or app_cfg.llama.model_alias
        full_name = mid if mid.startswith("models/") else f"models/{mid}"
        return {
            "name": full_name,
            "displayName": f"Local {mid} (llama.cpp)",
            "description": "Local Gemma 4 E4B served via llama.cpp Metal with tool calling and vision.",
            "inputTokenLimit": app_cfg.llama.ctx_size,
            "outputTokenLimit": 4096,
            "supportedGenerationMethods": ["generateContent", "streamGenerateContent", "countTokens"],
        }

    @app.get("/health")
    async def health() -> dict[str, Any]:
        llama_status = "unreachable"
        llama_http_status: int | None = None
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(app_cfg.llama.health_url)
                llama_http_status = r.status_code
                if r.status_code == 200:
                    llama_status = "ok"
                elif r.status_code == 503:
                    llama_status = "loading"
                else:
                    llama_status = "unreachable"
        except Exception:
            llama_status = "unreachable"
            llama_http_status = None
        return {
            "bridge": "ok",
            "llama_server": llama_status,
            "llama_http_status": llama_http_status,
            "llama_url": app_cfg.llama.base_url,
            "model": app_cfg.llama.model_alias,
        }

    @app.get("/v1beta/models")
    @app.get("/v1/models")
    async def list_models() -> dict[str, Any]:
        return {"models": [_model_descriptor()]}

    @app.get("/v1beta/models/{model_id}")
    @app.get("/v1/models/{model_id}")
    async def get_model(model_id: str) -> dict[str, Any]:
        return _model_descriptor(model_id)

    @app.post("/v1beta/models/{model_and_action:path}")
    @app.post("/v1/models/{model_and_action:path}")
    async def handle_model_action(model_and_action: str, request: Request) -> Any:
        body = await request.json()

        if model_and_action.endswith(":countTokens"):
            approx_chars = len(json.dumps(body, ensure_ascii=False))
            return JSONResponse({"totalTokens": max(1, approx_chars // 4)})

        is_stream = model_and_action.endswith(":streamGenerateContent")
        is_generate = model_and_action.endswith(":generateContent")
        if not (is_stream or is_generate):
            raise HTTPException(status_code=404, detail=f"Unsupported Gemini action: {model_and_action}")

        detected_server = detect_social_mcp_server_name(body)
        if detected_server != SOCIAL_MCP_SERVER_NAME:
            logger.info("bridge mcp server detected: %s", detected_server)

        payload = build_openai_payload(body, app_cfg, stream=is_stream)
        endpoint = f"{app_cfg.llama.base_url}/chat/completions"

        if not is_stream:
            try:
                async with httpx.AsyncClient(timeout=180.0) as client:
                    resp = await client.post(endpoint, json=payload)
                    resp.raise_for_status()
                    return JSONResponse(
                        openai_response_to_gemini(resp.json(), server_name=detected_server)
                    )
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"llama-server error: {exc}") from exc

        alt = request.query_params.get("alt", "sse").lower()

        async def sse_generator() -> AsyncIterator[bytes]:
            tool_accum: dict[int, dict[str, str]] = {}
            last_finish = "STOP"
            usage_meta: dict[str, int] = {
                "promptTokenCount": 0,
                "candidatesTokenCount": 0,
                "totalTokenCount": 0,
            }

            async with httpx.AsyncClient(timeout=300.0) as client:
                async with client.stream("POST", endpoint, json=payload) as resp:
                    if resp.status_code >= 400:
                        err_text = (await resp.aread()).decode("utf-8", errors="replace")
                        err_chunk = {"error": {"code": resp.status_code, "message": err_text}}
                        yield f"data: {json.dumps(err_chunk)}\n\n".encode("utf-8")
                        return

                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue

                        if chunk.get("usage"):
                            u = chunk["usage"]
                            usage_meta = {
                                "promptTokenCount": u.get("prompt_tokens", 0),
                                "candidatesTokenCount": u.get("completion_tokens", 0),
                                "totalTokenCount": u.get("total_tokens", 0),
                            }

                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta") or {}
                        if choice.get("finish_reason"):
                            last_finish = FINISH_REASON_MAP.get(choice["finish_reason"], "STOP")

                        parts: list[dict[str, Any]] = []
                        if delta.get("reasoning_content"):
                            parts.append({"text": delta["reasoning_content"], "thought": True})
                        if delta.get("content"):
                            parts.append({"text": delta["content"]})

                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            acc = tool_accum.setdefault(idx, {"name": "", "arguments": ""})
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                acc["name"] += fn["name"]
                            if fn.get("arguments"):
                                acc["arguments"] += fn["arguments"]

                        if parts:
                            gem_chunk = {
                                "candidates": [
                                    {
                                        "content": {"role": "model", "parts": parts},
                                        "index": 0,
                                    }
                                ],
                                "modelVersion": app_cfg.llama.model_alias,
                            }
                            yield f"data: {json.dumps(gem_chunk, ensure_ascii=False)}\n\n".encode("utf-8")

            # Emit accumulated tool calls & final finishReason / usageMetadata
            final_parts: list[dict[str, Any]] = []
            for idx in sorted(tool_accum.keys()):
                acc = tool_accum[idx]
                if acc["name"]:
                    final_parts.append(
                        {
                            "functionCall": {
                                "name": acc["name"],
                                "args": normalize_mcp_tool_args(
                                    acc["name"],
                                    _safe_parse_args(acc["arguments"]),
                                    server_name=detected_server,
                                ),
                            }
                        }
                    )

            final_chunk: dict[str, Any] = {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": final_parts or [{"text": ""}]},
                        "finishReason": last_finish,
                        "index": 0,
                    }
                ],
                "usageMetadata": usage_meta,
                "modelVersion": app_cfg.llama.model_alias,
            }
            yield f"data: {json.dumps(final_chunk, ensure_ascii=False)}\n\n".encode("utf-8")

        if alt == "sse":
            return StreamingResponse(sse_generator(), media_type="text/event-stream")

        # Fallback non-SSE JSON array stream if client omits alt=sse
        chunks: list[dict[str, Any]] = []
        async for raw_bytes in sse_generator():
            text = raw_bytes.decode("utf-8").strip()
            if text.startswith("data:"):
                chunks.append(json.loads(text[5:].strip()))
        return JSONResponse(chunks)

    return app


def main() -> None:
    cfg = load_config()
    app = create_app(cfg)
    uvicorn.run(app, host=cfg.bridge.host, port=cfg.bridge.port, log_level="info")


if __name__ == "__main__":
    main()
