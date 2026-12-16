# Local Agent Up — Workspace Guidelines

- This workspace runs a lightweight local agent powered by `llama.cpp` (`Gemma 4 E4B` + `mmproj`) connected to `agy cli`, installed globally under `~/.local-agent-up/` and `~/.local/bin/agy-local`.
- Default social media target: **Instagram** (`https://www.instagram.com/`), controlled through the `social_browser` MCP server attached to the persistent Chrome profile (`CDP 127.0.0.1:9222`).
- Always verify Instagram authentication with `social_read(target="session")` first. If login or 2FA is needed, pause and ask the user to complete it in the visible Chrome window.
- Never publish to Instagram directly without first running `social_stage_post(...)`, showing the user the caption and preview screenshot, and receiving explicit confirmation before calling `social_publish_staged(confirm_token)`.
- Uploadable media files must be placed inside the configured media inbox (`~/.local-agent-up/media_inbox/` globally, or `media_inbox/` when overridden locally).
- **Roadmap & Planning Discipline**: All future version roadmaps, feature plans, and hotfix plans MUST be written and maintained inside `docs/08_roadmap_and_plans.md` (with the newest version section placed at the top). Do NOT create new `docs/00_*_plan.md` files (`docs/00_task_dag.json` remains reserved exclusively for `tools/router.py`).
