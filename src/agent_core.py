"""Antigravity SDK local agent runner backed by llama-server (Gemma 4 E4B) and Social Browser MCP.

Provides a direct Python/CLI fallback alongside `agy cli`, using the official
`LocalOpenAIAgentConfig(...).lightweight()` preset tuned for compact local models.
"""

from __future__ import annotations

import asyncio
import sys

from google.antigravity import Agent, LocalOpenAIAgentConfig, types
from google.antigravity.hooks import policy

from src.config import PROJECT_ROOT, AppConfig, load_config

LOCAL_SYSTEM_INSTRUCTIONS = """
You are a lightweight local social-media browser assistant powered by Gemma 4 E4B via llama.cpp.
Default social media platform: Instagram (https://www.instagram.com/).

Rules:
1. Always check Instagram session status via social_read(target="session") before reading or staging posts.
2. If login or 2FA/security verification is required, STOP immediately and ask the user to complete it in the Chrome window. Never try to bypass security challenges.
3. For uploading posts:
   - First inspect the local image with browser_screenshot or describe it cleanly if requested.
   - Call social_stage_post(...) to upload media, set aspect ratio, enter the caption, and stop at the preview screen.
   - Show the caption and preview screenshot path to the user and ask for explicit confirmation.
   - ONLY call social_publish_staged(confirm_token) after the user confirms.
4. Keep tool calls focused and avoid unnecessary steps.
""".strip()


def build_local_agent_config(cfg: AppConfig | None = None) -> LocalOpenAIAgentConfig:
    app_cfg = cfg or load_config()
    social_mcp = types.McpStdioServer(
        name="social_browser",
        command=sys.executable,
        args=["-m", "src.mcp_social_server"],
    )

    return LocalOpenAIAgentConfig(
        model=app_cfg.llama.model_alias,
        base_url=app_cfg.llama.base_url,
        system_instructions=LOCAL_SYSTEM_INSTRUCTIONS,
        workspaces=[str(PROJECT_ROOT)],
        mcp_servers=[social_mcp],
        policies=[
            policy.allow(social_mcp),
        ],
    ).lightweight()


async def run_prompt(prompt: str) -> str:
    config = build_local_agent_config()
    async with Agent(config=config) as agent:
        response = await agent.chat(prompt)
        chunks: list[str] = []
        async for token in response:
            print(token, end="", flush=True)
            chunks.append(token)
        print()
        return "".join(chunks)


async def interactive_repl() -> None:
    config = build_local_agent_config()
    print("Local Agent Up (SDK Fallback Mode -> llama-server Gemma 4 E4B)")
    print("Type 'exit' or Ctrl+D to quit.\n")
    async with Agent(config=config) as agent:
        while True:
            try:
                user_input = input("local-agent> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user_input:
                continue
            if user_input.lower() in {"exit", "quit", "/exit", "/quit"}:
                break
            response = await agent.chat(user_input)
            async for token in response:
                print(token, end="", flush=True)
            print("\n")


def main() -> None:
    if len(sys.argv) > 1:
        asyncio.run(run_prompt(" ".join(sys.argv[1:])))
    else:
        asyncio.run(interactive_repl())


if __name__ == "__main__":
    main()
