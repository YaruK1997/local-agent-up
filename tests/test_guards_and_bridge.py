"""Unit and integration tests for guards, MCP server schema, and Gemini-to-OpenAI bridge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
import pytest
from fastapi.testclient import TestClient

import src.gemini_bridge as bridge_mod
from src.browser.guards import DomainGuard, GuardError, MediaGuard, PublishApprovalStore
from src.config import AppConfig
from src.gemini_bridge import (
    KNOWN_SOCIAL_MCP_TOOLS,
    SOCIAL_MCP_SERVER_NAME,
    build_openai_payload,
    create_app,
    extract_system_text,
    normalize_mcp_tool_args,
    normalize_schema,
    openai_response_to_gemini,
)
from src.mcp_social_server import mcp as social_mcp


def test_domain_guard_blocks_disallowed_and_unsafe_urls() -> None:
    guard = DomainGuard(["instagram.com", "localhost"])
    assert guard.validate_url("https://www.instagram.com/p/abc123/") == "https://www.instagram.com/p/abc123/"
    assert guard.validate_url("http://localhost:8080/health") == "http://localhost:8080/health"

    with pytest.raises(GuardError):
        guard.validate_url("file:///etc/passwd")
    with pytest.raises(GuardError):
        guard.validate_url("javascript:alert(1)")
    with pytest.raises(GuardError):
        guard.validate_url("https://evil.example.com/")
    with pytest.raises(GuardError):
        guard.validate_url("https://user:pass@instagram.com/")


def test_media_guard_enforces_inbox_and_extensions(tmp_path: Path) -> None:
    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(tmp_path / "inbox")
    inbox = Path(cfg.social.media_inbox_dir)
    inbox.mkdir(parents=True)

    valid_img = inbox / "photo.jpg"
    valid_img.write_bytes(b"\xff\xd8\xff\xe0dummyjpeg")

    bad_ext = inbox / "script.sh"
    bad_ext.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")

    outside_img = tmp_path / "outside.jpg"
    outside_img.write_bytes(b"\xff\xd8\xff\xe0dummyjpeg")

    guard = MediaGuard(cfg)
    assert guard.validate_media_paths(["photo.jpg"]) == [valid_img.resolve()]

    with pytest.raises(GuardError):
        guard.validate_media_paths(["script.sh"])
    with pytest.raises(GuardError):
        guard.validate_media_paths([str(outside_img)])


def test_publish_approval_store_single_use() -> None:
    """EC-14: Two-stage PublishApprovalStore rejects invalid and reused confirm_token."""
    store = PublishApprovalStore(ttl_seconds=60)
    with pytest.raises(GuardError):
        store.consume("pub_invalid_token")

    staged = store.register("instagram", ["/tmp/a.jpg"], "Hello IG!", "/tmp/preview.png")
    assert staged.token.startswith("pub_")

    consumed = store.consume(staged.token)
    assert consumed.caption == "Hello IG!"

    # Re-using the same token must fail
    with pytest.raises(GuardError):
        store.consume(staged.token)


def test_gemini_to_openai_schema_and_tool_slimming() -> None:
    cfg = AppConfig()
    cfg.bridge.max_tools = 3

    gem_body: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": "A" * 5000}]},
        "contents": [
            {"role": "user", "parts": [{"text": "Check my IG feed"}]},
            {
                "role": "model",
                "parts": [{"functionCall": {"name": "social_read", "args": {"target": "feed"}}}],
            },
            {
                "role": "user",
                "parts": [
                    {
                        "functionResponse": {
                            "name": "social_read",
                            "response": {"status": "authenticated", "posts": []},
                        }
                    }
                ],
            },
        ],
        "tools": [
            {
                "functionDeclarations": [
                    {"name": "zzz_unrelated_1", "description": "unused"},
                    {"name": "zzz_unrelated_2", "description": "unused"},
                    {
                        "name": "social_read",
                        "description": "Read IG",
                        "parameters": {
                            "type": "OBJECT",
                            "properties": {
                                "target": {"type": "STRING"},
                                "limit": {"type": "INTEGER"},
                            },
                        },
                    },
                    {"name": "browser_open", "description": "Open URL"},
                    {"name": "social_stage_post", "description": "Stage post"},
                ]
            }
        ],
    }

    payload = build_openai_payload(gem_body, cfg, stream=False)
    assert payload["messages"][0]["role"] == "system"
    assert "[Local Gemma 4 E4B Runtime Guidance]" in payload["messages"][0]["content"]
    # Priority tools must survive trimming while unrelated tools are dropped
    tool_names = [t["function"]["name"] for t in payload["tools"]]
    assert len(tool_names) == 3
    assert "social_read" in tool_names
    assert "browser_open" in tool_names
    assert "zzz_unrelated_1" not in tool_names

    # Schema types normalized to lowercase
    social_schema = next(t["function"]["parameters"] for t in payload["tools"] if t["function"]["name"] == "social_read")
    assert social_schema["type"] == "object"
    assert social_schema["properties"]["limit"]["type"] == "integer"

    # Tool call and response IDs paired cleanly
    assistant_msg = payload["messages"][2]
    tool_msg = payload["messages"][3]
    assert assistant_msg["tool_calls"][0]["id"] == tool_msg["tool_call_id"]


def test_openai_response_to_gemini_tool_call() -> None:
    openai_resp = {
        "model": "gemma-4-e4b-it",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "Need to check IG session first.",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "social_read",
                                "arguments": json.dumps({"target": "session", "platform": "instagram"}),
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155},
    }
    gem = openai_response_to_gemini(openai_resp)
    parts = gem["candidates"][0]["content"]["parts"]
    assert parts[0] == {"text": "Need to check IG session first.", "thought": True}
    assert parts[1]["functionCall"]["name"] == "social_read"
    assert parts[1]["functionCall"]["args"]["target"] == "session"
    assert gem["usageMetadata"]["totalTokenCount"] == 155


def test_bridge_models_and_count_tokens_endpoints() -> None:
    app = create_app(AppConfig())
    client = TestClient(app)

    r_models = client.get("/v1beta/models")
    assert r_models.status_code == 200
    assert r_models.json()["models"][0]["name"] == "models/gemma-4-e4b-it"

    r_count = client.post(
        "/v1beta/models/gemma-4-e4b-it:countTokens",
        json={"contents": [{"role": "user", "parts": [{"text": "Hello local Gemma 4 E4B!"}]}]},
    )
    assert r_count.status_code == 200
    assert r_count.json()["totalTokens"] > 0


@pytest.mark.asyncio
async def test_mcp_server_exposes_exactly_10_tools() -> None:
    """EC-14: MCP server exposes exact 10 tools (<= 10), each description <= 320 chars."""
    tools = await social_mcp.list_tools()
    names = sorted(t.name for t in tools)
    assert names == [
        "browser_act",
        "browser_open",
        "browser_screenshot",
        "browser_snapshot",
        "browser_upload",
        "social_inspect_media",
        "social_publish_staged",
        "social_read",
        "social_schedule_manage",
        "social_stage_post",
    ]
    assert len(names) <= 10
    assert all(len((t.description or "").strip()) <= 320 for t in tools)


# ---------------------------------------------------------------------------
# v0.6.1 Guard & Bridge Deterministic Tests (EC-06, EC-15, EC-16)
# ---------------------------------------------------------------------------


def test_ec06_media_guard_rejects_traversal_legacy_and_escaping_symlink(tmp_path: Path) -> None:
    """EC-06: MediaGuard rejects ../outside.jpg relative to media_inbox/,
    absolute legacy ~/.local-agent-up/media_inbox/photo.jpg, and escaping symlinks.
    """
    repo_dir = tmp_path / "repo"
    inbox_dir = repo_dir / "media_inbox"
    inbox_dir.mkdir(parents=True)

    valid_img = inbox_dir / "valid.jpg"
    valid_img.write_bytes(b"\xff\xd8\xff\xe0validjpeg")

    outside_img = repo_dir / "outside.jpg"
    outside_img.write_bytes(b"\xff\xd8\xff\xe0outsidejpeg")

    legacy_inbox = tmp_path / "fake_home" / ".local-agent-up" / "media_inbox"
    legacy_inbox.mkdir(parents=True)
    legacy_img = legacy_inbox / "photo.jpg"
    legacy_img.write_bytes(b"\xff\xd8\xff\xe0legacyjpeg")

    escaping_symlink = inbox_dir / "escape.jpg"
    escaping_symlink.symlink_to(outside_img)

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox_dir)
    guard = MediaGuard(cfg)

    assert guard.validate_media_paths(["valid.jpg"]) == [valid_img.resolve()]

    # Relative path traversal escaping media_inbox/
    with pytest.raises(GuardError):
        guard.validate_media_paths(["../outside.jpg"])
    with pytest.raises(GuardError):
        guard.validate_inbox_subpath("../outside.jpg")

    # Legacy ~/.local-agent-up/media_inbox/ path outside project media_inbox/
    with pytest.raises(GuardError):
        guard.validate_media_paths([str(legacy_img)])

    # Symlink placed inside media_inbox/ but targeting a file outside
    with pytest.raises(GuardError):
        guard.validate_media_paths(["escape.jpg"])


def _assert_single_intact_mcp_block_and_footer(result: str, mcp_block: str) -> None:
    assert result.count("<mcp_servers>") == 1
    assert result.count("</mcp_servers>") == 1
    assert result.count(mcp_block) == 1
    # Verify no partial opening-tag fragments exist outside the intact block
    stripped = result.replace(mcp_block, "")
    assert "<mcp_ser" not in stripped
    assert "<mcp_servers" not in stripped
    assert "[Local Gemma 4 E4B Runtime Guidance]" in result
    assert "social_inspect_media" in result
    assert 'When calling call_mcp_tool, ALWAYS set ServerName="social_browser".' in result


@pytest.mark.parametrize(
    "cut_case",
    [
        "after_prefix",
        "inside_prefix",
        "mid_open_tag_angle",
        "mid_open_tag_partial",
        "mid_open_tag_full",
        "mid_body",
    ],
)
def test_ec15_extract_system_text_preserves_intact_mcp_servers_block(cut_case: str) -> None:
    """EC-15: extract_system_text() with slim_system_prompt=True preserves exactly one intact
    <mcp_servers>...</mcp_servers> block with zero broken fragments across all truncation boundaries,
    and retains runtime guidance naming social_inspect_media and ServerName='social_browser'.
    """
    mcp_block = "<mcp_servers>\n- social_browser: social_read, social_inspect_media\n</mcp_servers>"
    tail = "\n" + ("Z" * 160)

    if cut_case == "after_prefix":
        combined = ("A" * 140) + "\n" + mcp_block + tail
        max_chars = 100
    elif cut_case == "inside_prefix":
        combined = ("A" * 20) + "\n" + mcp_block + tail
        max_chars = 150
    elif cut_case == "mid_open_tag_angle":
        prefix_head = "A" * 99 + "\n"
        combined = prefix_head + mcp_block + tail
        max_chars = len(prefix_head) + 1  # cuts right after "<"
    elif cut_case == "mid_open_tag_partial":
        prefix_head = "A" * 92 + "\n"
        combined = prefix_head + mcp_block + tail
        max_chars = len(prefix_head) + len("<mcp_ser")
    elif cut_case == "mid_open_tag_full":
        prefix_head = "A" * 87 + "\n"
        combined = prefix_head + mcp_block + tail
        max_chars = len(prefix_head) + len("<mcp_servers")
    else:  # mid_body
        prefix_head = "A" * 80 + "\n"
        combined = prefix_head + mcp_block + tail
        max_chars = len(prefix_head) + len("<mcp_servers>\n- social_bro")

    assert len(combined) > max_chars
    cfg = AppConfig()
    cfg.bridge.slim_system_prompt = True
    cfg.bridge.max_system_chars = max_chars

    body = {"systemInstruction": {"parts": [{"text": combined}]}}
    result = extract_system_text(body, cfg)
    assert result is not None
    _assert_single_intact_mcp_block_and_footer(result, mcp_block)
    if cut_case == "mid_open_tag_angle":
        before_block = result.split(mcp_block, 1)[0]
        assert not before_block.rstrip().endswith("<")


@pytest.mark.parametrize("tool_name", sorted(KNOWN_SOCIAL_MCP_TOOLS))
@pytest.mark.parametrize(
    "bad_server_name",
    ["social_tools", "mcp_social_browser", "", "   ", None, 123, "<MISSING>"],
)
def test_ec16_normalize_mcp_tool_args_all_10_known_tools(
    tool_name: str, bad_server_name: Any
) -> None:
    """EC-16: normalize_mcp_tool_args() rewrites invalid/empty/whitespace/missing/non-string
    ServerName to 'social_browser' for all 10 known social_browser MCP tools.
    """
    assert len(KNOWN_SOCIAL_MCP_TOOLS) == 10
    raw_args: dict[str, Any] = {"ToolName": tool_name, "Arguments": {"target": "session"}}
    if bad_server_name != "<MISSING>":
        raw_args["ServerName"] = bad_server_name
    original_copy = dict(raw_args)

    normalized = normalize_mcp_tool_args("call_mcp_tool", raw_args)
    assert normalized["ServerName"] == SOCIAL_MCP_SERVER_NAME
    assert normalized["ToolName"] == tool_name
    assert normalized["Arguments"] == {"target": "session"}
    # Must not mutate caller dict
    assert raw_args == original_copy


def test_ec16_normalize_mcp_tool_args_unknown_and_malformed_inputs() -> None:
    """EC-16: Unknown MCP tools, non-call_mcp_tool functions, non-dict args,
    and unhashable ToolName values pass through unchanged without raising.
    """
    unknown_args = {"ServerName": "custom_server", "ToolName": "other_tool", "Arguments": {}}
    assert normalize_mcp_tool_args("call_mcp_tool", unknown_args) == unknown_args

    # Non-call_mcp_tool call left untouched
    direct_args = {"ServerName": "custom_server", "ToolName": "social_read"}
    assert normalize_mcp_tool_args("other_fn", direct_args) == direct_args

    # Non-dict args returned unchanged without raising
    for bad_args in (None, "raw", ["a", "b"], 42):
        assert normalize_mcp_tool_args("call_mcp_tool", bad_args) == bad_args

    # Unhashable ToolName values returned unchanged without raising
    for bad_tool in ([], {"nested": "dict"}):
        args_with_unhashable = {"ServerName": "custom_server", "ToolName": bad_tool}
        assert normalize_mcp_tool_args("call_mcp_tool", args_with_unhashable) == args_with_unhashable


def test_ec16_non_streaming_openai_response_normalizes_server_name() -> None:
    """EC-16: openai_response_to_gemini() normalizes ServerName for known tools
    while preserving unknown tool ServerName unchanged.
    """
    openai_resp = {
        "model": "gemma-4-e4b-it",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "call_mcp_tool",
                                "arguments": json.dumps(
                                    {"ServerName": "social_tools", "ToolName": "social_inspect_media"}
                                ),
                            },
                        },
                        {
                            "id": "call_2",
                            "type": "function",
                            "function": {
                                "name": "call_mcp_tool",
                                "arguments": json.dumps({"ToolName": "social_read"}),
                            },
                        },
                        {
                            "id": "call_3",
                            "type": "function",
                            "function": {
                                "name": "call_mcp_tool",
                                "arguments": json.dumps(
                                    {"ServerName": "custom_server", "ToolName": "other_tool"}
                                ),
                            },
                        },
                    ],
                },
            }
        ],
    }

    gem = openai_response_to_gemini(openai_resp)
    calls = [p["functionCall"] for p in gem["candidates"][0]["content"]["parts"]]
    assert calls[0]["args"]["ServerName"] == "social_browser"
    assert calls[0]["args"]["ToolName"] == "social_inspect_media"
    assert calls[1]["args"]["ServerName"] == "social_browser"
    assert calls[1]["args"]["ToolName"] == "social_read"
    assert calls[2]["args"]["ServerName"] == "custom_server"
    assert calls[2]["args"]["ToolName"] == "other_tool"


@pytest.mark.parametrize("alt", ["sse", "json"])
def test_ec16_streaming_and_json_fallback_normalize_server_name(
    alt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-16: create_app() sse_generator() normalizes ServerName on both
    alt=sse streaming and alt=json fallback responses.
    """
    sse_lines = [
        "data: "
        + json.dumps(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {"name": "call_mcp_tool", "arguments": '{"ServerName":"mcp_social_browser",'},
                                }
                            ]
                        }
                    }
                ]
            }
        ),
        "data: "
        + json.dumps(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {"arguments": '"ToolName":"social_inspect_media"}'},
                                },
                                {
                                    "index": 1,
                                    "function": {
                                        "name": "call_mcp_tool",
                                        "arguments": '{"ToolName":"social_read"}',
                                    },
                                },
                                {
                                    "index": 2,
                                    "function": {
                                        "name": "call_mcp_tool",
                                        "arguments": '{"ServerName":"custom_server","ToolName":"other_tool"}',
                                    },
                                },
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            }
        ),
        "data: [DONE]",
    ]

    class _MockStreamResponse:
        status_code = 200

        async def __aenter__(self) -> _MockStreamResponse:
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        async def aread(self) -> bytes:
            return b""

        async def aiter_lines(self) -> AsyncIterator[str]:
            for line in sse_lines:
                yield line

    class _MockAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _MockAsyncClient:
            return self

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            return None

        def stream(self, method: str, url: str, json: Any = None) -> _MockStreamResponse:
            return _MockStreamResponse()

    monkeypatch.setattr(bridge_mod.httpx, "AsyncClient", _MockAsyncClient)
    app = create_app(AppConfig())
    client = TestClient(app)

    resp = client.post(
        f"/v1beta/models/gemma-4-e4b-it:streamGenerateContent?alt={alt}",
        json={"contents": [{"role": "user", "parts": [{"text": "Inspect media inbox"}]}]},
    )
    assert resp.status_code == 200

    if alt == "sse":
        chunks = [
            json.loads(line[5:].strip())
            for line in resp.text.splitlines()
            if line.strip().startswith("data:")
        ]
    else:
        chunks = resp.json()

    final_parts = chunks[-1]["candidates"][0]["content"]["parts"]
    calls = [p["functionCall"] for p in final_parts]
    assert len(calls) == 3
    assert calls[0]["args"] == {"ServerName": "social_browser", "ToolName": "social_inspect_media"}
    assert calls[1]["args"] == {"ServerName": "social_browser", "ToolName": "social_read"}
    assert calls[2]["args"] == {"ServerName": "custom_server", "ToolName": "other_tool"}


def test_v073_bridge_blocks_noise_tools_and_warns_missing_call_mcp_tool(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cfg = AppConfig()
    noise_names = [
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
    ]
    keep_names = ["call_mcp_tool", "read_file", "write_file", "run_command"]
    body = {
        "contents": [{"role": "user", "parts": [{"text": "hello"}]}],
        "tools": [
            {
                "functionDeclarations": [
                    {"name": n, "description": n} for n in (*noise_names, *keep_names)
                ]
            }
        ],
    }

    with caplog.at_level("INFO", logger="gemini_bridge"):
        payload = build_openai_payload(body, cfg, stream=False)

    forwarded = [t["function"]["name"] for t in payload["tools"]]
    for noise in noise_names:
        assert noise not in forwarded
    assert forwarded == keep_names
    assert "bridge tools: incoming=14 forwarded=" in caplog.text

    caplog.clear()
    missing_body = {
        "contents": [{"role": "user", "parts": [{"text": "hello"}]}],
        "tools": [{"functionDeclarations": [{"name": "read_file", "description": "r"}]}],
    }
    with caplog.at_level("WARNING", logger="gemini_bridge"):
        build_openai_payload(missing_body, cfg, stream=False)
    assert "call_mcp_tool missing from agy declarations" in caplog.text


def test_v073_agy_local_locks_cwd_to_repo_root() -> None:
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "agy-local"
    text = script_path.read_text(encoding="utf-8")
    cd_idx = text.rfind('cd "$REPO_ROOT"')
    exec_idx = text.find('exec "$AGY_BIN"')
    assert cd_idx != -1, 'scripts/agy-local must cd "$REPO_ROOT" before exec "$AGY_BIN"'
    assert exec_idx != -1
    assert cd_idx < exec_idx
    assert 'SERVER_MODE_ARGS=("--no-server")' in text
    assert '"$arg" == "--server"' in text
    assert '"${SERVER_MODE_ARGS[@]}" --settings "$SETTINGS_FILE"' in text


def test_v074_detect_social_mcp_server_name_and_plugin_assets() -> None:
    from src.gemini_bridge import detect_social_mcp_server_name

    # Only namespaced plugin server present
    plugin_body = {
        "systemInstruction": {
            "parts": [
                {
                    "text": (
                        "<mcp_servers>\n"
                        "# social-browser_social_browser\n"
                        "Lazy:\n"
                        "social_inspect_media\n"
                        "</mcp_servers>"
                    )
                }
            ]
        }
    }
    assert detect_social_mcp_server_name(plugin_body) == "social-browser_social_browser"

    # Both present -> prefer canonical social_browser
    both_body = {
        "systemInstruction": {
            "parts": [
                {
                    "text": (
                        "<mcp_servers>\n"
                        "# social-browser_social_browser\n"
                        "Lazy:\n"
                        "social_inspect_media\n"
                        "# social_browser\n"
                        "Lazy:\n"
                        "social_inspect_media\n"
                        "</mcp_servers>"
                    )
                }
            ]
        }
    }
    assert detect_social_mcp_server_name(both_body) == "social_browser"

    # Missing <mcp_servers> -> fallback to social_browser
    assert detect_social_mcp_server_name({"systemInstruction": {"parts": [{"text": "hi"}]}}) == "social_browser"

    # normalize_mcp_tool_args respects explicit detected server_name
    rewritten = normalize_mcp_tool_args(
        "call_mcp_tool",
        {"ServerName": "social_browser", "ToolName": "social_inspect_media"},
        server_name="social-browser_social_browser",
    )
    assert rewritten["ServerName"] == "social-browser_social_browser"

    # Plugin manifest, .gitignore, and setup_mac.sh checks
    repo_root = Path(__file__).resolve().parent.parent
    manifest = json.loads((repo_root / ".agents" / "plugins" / "social-browser" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "social-browser"
    assert manifest.get("version")
    gitignore_text = (repo_root / ".gitignore").read_text(encoding="utf-8")
    assert ".agents/plugins/social-browser/mcp_config.json" in gitignore_text
    setup_text = (repo_root / "scripts" / "setup_mac.sh").read_text(encoding="utf-8")
    assert ".agents/plugins/social-browser" in setup_text or '("plugins" / "social-browser")' in setup_text or '"plugins" / "social-browser"' in setup_text
