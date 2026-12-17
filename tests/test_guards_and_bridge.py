"""Unit and integration tests for guards, MCP server schema, and Gemini-to-OpenAI bridge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.browser.guards import DomainGuard, GuardError, MediaGuard, PublishApprovalStore
from src.config import AppConfig
from src.gemini_bridge import (
    build_openai_payload,
    create_app,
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
    store = PublishApprovalStore(ttl_seconds=60)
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
