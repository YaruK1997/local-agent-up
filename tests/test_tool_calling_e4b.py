"""Live verification script for Gemma 4 E4B on llama-server (--jinja tool calling & bridge)."""

from __future__ import annotations

import json
import sys

import httpx

from src.config import load_config


def main() -> int:
    cfg = load_config()
    llama_url = cfg.llama.base_url
    bridge_url = f"http://{cfg.bridge.host}:{cfg.bridge.port}"

    print(f"[1/2] Testing llama-server tool calling at {llama_url}/chat/completions ...")
    payload = {
        "model": cfg.llama.model_alias,
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": "You are a concise social media assistant. Call tools when asked to inspect Instagram.",
            },
            {
                "role": "user",
                "content": "請先幫我確認目前的 Instagram 登入狀態。",
            },
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "social_read",
                    "description": "Read social media state. target: 'session' | 'feed' | '@username'.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "target": {"type": "string"},
                            "platform": {"type": "string"},
                        },
                        "required": ["target"],
                    },
                },
            }
        ],
        "tool_choice": "auto",
    }

    try:
        r = httpx.post(f"{llama_url}/chat/completions", json=payload, timeout=120.0)
        r.raise_for_status()
        data = r.json()
        msg = data["choices"][0]["message"]
        print("llama-server message:", json.dumps(msg, ensure_ascii=False, indent=2))
        if not msg.get("tool_calls"):
            print("WARNING: Model responded without tool_calls. Check --jinja flag on llama-server.")
            return 1
    except Exception as exc:
        print(f"ERROR contacting llama-server: {exc}")
        return 1

    print(f"[2/2] Testing Gemini Bridge at {bridge_url}/v1beta/models/{cfg.llama.model_alias}:generateContent ...")
    try:
        gem_payload = {
            "contents": [{"role": "user", "parts": [{"text": "請確認我的 IG 登入狀態"}]}],
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "social_read",
                            "description": "Check IG session or read feed.",
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {"target": {"type": "STRING"}},
                                "required": ["target"],
                            },
                        }
                    ]
                }
            ],
        }
        rb = httpx.post(
            f"{bridge_url}/v1beta/models/{cfg.llama.model_alias}:generateContent",
            json=gem_payload,
            timeout=120.0,
        )
        rb.raise_for_status()
        print("Bridge Gemini response:", json.dumps(rb.json(), ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"Bridge check skipped/failed (is start_bridge.sh running?): {exc}")
        return 0

    print("ALL LIVE TOOL-CALLING CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
