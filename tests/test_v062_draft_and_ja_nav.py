"""Offline deterministic test suite for v0.6.2:
JA Instagram sidebar navigation & dual-branch modal selectors, two-tier batch_meta.yaml
inheritance & validation, offline draft_builder engine, atomic 0600 draft store,
MCP social_inspect_media(include_draft_preview=True) & social_stage_post(dry_run=True),
and Gate 2 regressions (IMP-01, IMP-02, NB-01, MIN-02).

Covers EC-01..EC-16 with 100% tmp_path isolation (0 Chrome, 0 network, 0 real media_inbox).
"""

from __future__ import annotations

import json
import math
import os
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from PIL import Image

import src.agent_core as agent_core_mod
import src.mcp_social_server as srv
import src.platforms.instagram as ig_mod
import src.social.draft_builder as db_mod
from src.browser.guards import GuardError, PublishApprovalStore
from src.config import AppConfig, VerificationConfig
from src.platforms.instagram import (
    CREATE_LABELS,
    JA_CREATE_SELECTORS,
    JA_SEARCH_NAV_SELECTORS,
    POST_SUBMENU_LABELS,
    InstagramWebAdapter,
    _submenu_post_selectors,
)
from src.social.draft_builder import (
    BATCH_META_FILENAME,
    MAX_BATCH_META_BYTES,
    UNSET,
    _atomic_write_text,
    _get_tz,
    _parse_iso_datetime,
    _resolve_inbox_dir,
    _strip_confirm_tokens,
    _validate_meta_mapping,
    _values_conflict,
    build_batch_draft,
    build_draft_slug,
    compute_staggered_schedule,
    load_batch_meta,
    render_draft_markdown,
    save_draft_bundle,
)
from src.social.inbox_discovery import discover_inbox_batches

REPO_ROOT = Path(__file__).resolve().parent.parent
CALENDAR_PATH = REPO_ROOT / "config" / "events_calendar.yaml"
TEMPLATES_DIR = REPO_ROOT / "templates"
KNOWN_HANDLES_EXAMPLE = REPO_ROOT / "config" / "known_handles.yaml.example"


# ---------------------------------------------------------------------------
# Offline synthetic helpers (images, isolated MCP config, mock Playwright)
# ---------------------------------------------------------------------------


def _save_jpeg(
    path: Path,
    size: tuple[int, int] = (120, 80),
    *,
    exif_date: str | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=(120, 150, 190))
    if exif_date is not None:
        exif = Image.Exif()
        exif[0x8769] = {0x9003: exif_date}
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")
    return path


def _make_isolated_cfg(
    tmp_path: Path,
    *,
    known_handles_path: Path | None = None,
    calendar_path: Path | None = CALENDAR_PATH,
    templates_dir: Path | None = TEMPLATES_DIR,
) -> AppConfig:
    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(runtime / "screenshots")
    cfg.scheduler.queue_file = str(runtime / "schedule_queue.json")
    cfg.scheduler.pid_file = str(runtime / "scheduler.pid")
    if templates_dir is not None:
        cfg.verification.templates_dir = str(templates_dir)
    if calendar_path is not None:
        cfg.verification.events_calendar_path = str(calendar_path)
    cfg.verification.known_handles_path = str(known_handles_path) if known_handles_path else None
    return cfg


def _forbid_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Unexpected Chrome/CDP call in offline test")

    monkeypatch.setattr(srv.controller, "connect", _boom)
    monkeypatch.setattr(srv.controller, "is_cdp_reachable", _boom)
    monkeypatch.setattr(srv.controller, "navigate", _boom)
    monkeypatch.setattr(srv.controller, "screenshot", _boom)


def _patch_mcp_cfg(monkeypatch: pytest.MonkeyPatch, cfg: AppConfig) -> None:
    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "cfg", cfg)


def _snapshot_tree(root: Path) -> set[Path]:
    if not root.exists():
        return set()
    return {p.relative_to(root) for p in root.rglob("*")}


async def _no_jitter(*_args: Any, **_kwargs: Any) -> None:
    return None


class _MockKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []
        self.presses: list[str] = []

    async def insert_text(self, text: str) -> None:
        self.typed.append(text)

    async def press(self, key: str) -> None:
        self.presses.append(key)


class _MockController:
    def __init__(self, page: Any, tmp_path: Path, cfg: AppConfig | None = None) -> None:
        self._page = page
        self._tmp_path = tmp_path
        self.cfg = cfg or _make_isolated_cfg(tmp_path)
        from src.browser.guards import MediaGuard

        self.media_guard = MediaGuard(self.cfg)
        self.screenshots: list[str] = []

    async def connect(self) -> Any:
        return self._page

    async def screenshot(self, prefix: str = "shot") -> dict[str, str]:
        out = self._tmp_path / f"{prefix}_{len(self.screenshots)}.png"
        out.write_bytes(b"png")
        self.screenshots.append(str(out))
        return {"screenshot_path": str(out)}


class _MockJALocator:
    """Minimal locator matching exact JA IG selectors without loose feed collisions."""

    def __init__(self, page: _MockJAPage, selector: str, scope: str = "page") -> None:
        self.page = page
        self.selector = selector
        self.scope = scope

    @property
    def first(self) -> _MockJALocator:
        return self

    def nth(self, _idx: int) -> _MockJALocator:
        return self

    def locator(self, selector: str) -> _MockJALocator:
        next_scope = "dialog" if 'div[role="dialog"]' in self.selector else self.scope
        return _MockJALocator(self.page, selector, scope=next_scope)

    def _matches(self) -> list[str]:
        s = self.selector
        p = self.page
        if s == "body":
            return [p.body_text]
        if 'input[name="username"]' in s:
            return ["login"] if p.show_login_inputs else []
        if s == 'div[role="dialog"]':
            return ["dialog"] if p.dialog_open else []
        if s == 'input[type="file"]':
            return ["file"] if p.dialog_open else []

        # Exact JA Create selectors: only match real sidebar create icon, NEVER "再投稿" / "投稿をシェア".
        for ja_sel in JA_CREATE_SELECTORS:
            if ja_sel in s and p.ja_create_selector == ja_sel:
                return [ja_sel]

        # Loose substring/text match check for safety verification (must NOT happen for JA_CREATE_SELECTORS).
        if 'has-text("投稿")' in s or 'aria-label*="投稿"' in s:
            if p.has_feed_repost_only:
                return ["repost_collision"]

        # Exact submenu Post item inside [role="menu"] when submenu is open.
        if p.submenu_open and '[role="menu"]' in s and 'text-is("投稿")' in s:
            return ["submenu_post"]

        # Exact JA Search nav selectors.
        for search_sel in JA_SEARCH_NAV_SELECTORS:
            if search_sel in s and p.ja_search_selector == search_sel:
                return [search_sel]

        if p.search_input_open and 'input[type="search"]' in s:
            return ["search_input"]

        if p.search_results_ready and 'a[role="link"][href^="/"]' in s:
            return ["search_result"]

        if p.dialog_open and self.scope == "dialog":
            if 'button:has-text("次へ")' in s and p.dialog_step < 2:
                return ["次へ"]
            if 'div[role="textbox"][aria-label*="キャプション"]' in s and p.dialog_step >= 2:
                return ["caption_box"]

        return []

    async def count(self) -> int:
        return len(self._matches())

    async def is_visible(self) -> bool:
        return len(self._matches()) > 0

    async def wait_for(self, state: str = "visible", timeout: int = 1000) -> None:
        if not self._matches():
            raise TimeoutError(f"Timeout waiting for {self.selector}")

    async def inner_text(self, timeout: int = 5000) -> str:
        m = self._matches()
        return m[0] if m else ""

    async def click(self) -> None:
        p = self.page
        matched = self._matches()
        if not matched:
            raise AssertionError(f"Attempted click on non-matching selector: {self.selector}")
        token = matched[0]
        p.clicked.append(token)
        if token in JA_CREATE_SELECTORS:
            if p.create_behavior == "direct_dialog":
                p.dialog_open = True
            elif p.create_behavior == "submenu":
                p.submenu_open = True
        elif token == "submenu_post":
            p.submenu_open = False
            p.dialog_open = True
        elif token in JA_SEARCH_NAV_SELECTORS:
            p.search_input_open = True
        elif token == "search_input":
            pass
        elif token == "次へ":
            p.dialog_step += 1

    async def set_input_files(self, files: list[str]) -> None:
        self.page.uploaded_files = list(files)

    async def fill(self, value: str) -> None:
        self.page.filled.append(value)
        if self.page.search_input_open:
            self.page.search_results_ready = True


class _MockJAPage:
    def __init__(
        self,
        *,
        url: str = "https://www.instagram.com/",
        body_text: str = "",
        ja_create_selector: str | None = None,
        ja_search_selector: str | None = None,
        has_feed_repost_only: bool = False,
        show_login_inputs: bool = False,
        create_behavior: str = "direct_dialog",
        search_candidates: list[dict[str, Any]] | None = None,
    ) -> None:
        self.url = url
        self.body_text = body_text
        self.ja_create_selector = ja_create_selector
        self.ja_search_selector = ja_search_selector
        self.has_feed_repost_only = has_feed_repost_only
        self.show_login_inputs = show_login_inputs
        self.create_behavior = create_behavior
        self.dialog_open = False
        self.submenu_open = False
        self.dialog_step = 0
        self.search_input_open = False
        self.search_results_ready = False
        self.search_candidates = search_candidates or []
        self.clicked: list[str] = []
        self.filled: list[str] = []
        self.uploaded_files: list[str] = []
        self.keyboard = _MockKeyboard()

    def locator(self, selector: str) -> _MockJALocator:
        return _MockJALocator(self, selector)

    async def goto(self, url: str, **_kwargs: Any) -> None:
        self.url = url

    async def evaluate(self, _script: str, _limit: int) -> Any:
        return list(self.search_candidates)


# ---------------------------------------------------------------------------
# 1. Japanese Instagram Navigation & Dual-Branch Create Modal (EC-08, EC-13)
# ---------------------------------------------------------------------------


def test_ec13_ja_create_selectors_exact_order_and_preserved_labels() -> None:
    """EC-13: JA_CREATE_SELECTORS puts clickable containers before bare svg and avoids loose matches."""
    assert JA_CREATE_SELECTORS == [
        'a[aria-label="投稿"]',
        '[role="link"][aria-label="投稿"]',
        '[role="link"]:has(svg[aria-label="投稿"])',
        'svg[aria-label="投稿"]',
    ]
    for sel in JA_CREATE_SELECTORS:
        assert 'button:has-text("投稿")' not in sel
        assert 'aria-label*="投稿"' not in sel
        assert "再投稿" not in sel
        assert "投稿をシェア" not in sel

    assert JA_SEARCH_NAV_SELECTORS == [
        'a[aria-label="検索"]',
        '[role="link"][aria-label="検索"]',
        '[role="link"]:has(svg[aria-label="検索"])',
        'svg[aria-label="検索"]',
    ]
    assert "作成" in CREATE_LABELS
    assert "投稿" in POST_SUBMENU_LABELS

    submenu_sels = _submenu_post_selectors(["投稿"])
    assert any('[role="menu"] [role="menuitem"]:text-is("投稿")' == s for s in submenu_sels)
    assert any('button:not(nav button):text-is("投稿")' == s for s in submenu_sels)
    assert 'svg[aria-label="投稿"]' not in submenu_sels
    assert 'a[aria-label="投稿"]' not in submenu_sels


@pytest.mark.asyncio
async def test_ec08_ec13_check_session_ja_authenticated_repost_login_and_challenge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-08, EC-13: Exact svg[aria-label="投稿"] authenticates; repost-only + JA login CTA returns login_required; challenge pauses."""
    monkeypatch.setattr(ig_mod, "human_jitter", _no_jitter)

    # Authenticated via exact JA sidebar icon
    auth_page = _MockJAPage(ja_create_selector='svg[aria-label="投稿"]', body_text="ホーム")
    adapter = InstagramWebAdapter(_MockController(auth_page, tmp_path), PublishApprovalStore())
    res_auth = await adapter.check_session()
    assert res_auth["status"] == "authenticated"

    # EC-08 + EC-13: ONLY "再投稿" / "…の投稿をシェア" + JA login CTA -> login_required
    login_page = _MockJAPage(
        body_text="再投稿 誰かの投稿をシェア ログイン 登録する",
        has_feed_repost_only=True,
    )
    adapter_login = InstagramWebAdapter(_MockController(login_page, tmp_path), PublishApprovalStore())
    res_login = await adapter_login.check_session()
    assert res_login["status"] == "login_required"

    # Repost-only without login CTA must never falsely authenticate
    unknown_page = _MockJAPage(body_text="再投稿 誰かの投稿をシェア", has_feed_repost_only=True)
    adapter_unknown = InstagramWebAdapter(_MockController(unknown_page, tmp_path), PublishApprovalStore())
    res_unknown = await adapter_unknown.check_session()
    assert res_unknown["status"] == "unknown_state"

    # Challenge / 2FA pauses immediately with screenshot_path
    for path_seg in ("/challenge/123/", "/two_factor/"):
        chal_page = _MockJAPage(url=f"https://www.instagram.com{path_seg}", body_text="認証")
        ctrl = _MockController(chal_page, tmp_path)
        res_chal = await InstagramWebAdapter(ctrl, PublishApprovalStore()).check_session()
        assert res_chal["status"] == "human_verification_required"
        assert res_chal["screenshot_path"]


@pytest.mark.asyncio
async def test_ec13_stage_post_ja_create_modal_dual_branch_direct_and_submenu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-13: stage_post handles both direct dialog open and [role="menu"] submenu without re-clicking nav or repost."""
    monkeypatch.setattr(ig_mod, "human_jitter", _no_jitter)
    cfg = _make_isolated_cfg(tmp_path)
    img = _save_jpeg(Path(cfg.social.media_inbox_dir) / "sample.jpg")

    # Branch A: clicking svg[aria-label="投稿"] opens dialog directly
    page_a = _MockJAPage(
        ja_create_selector='svg[aria-label="投稿"]',
        has_feed_repost_only=True,
        create_behavior="direct_dialog",
    )
    adapter_a = InstagramWebAdapter(_MockController(page_a, tmp_path, cfg), PublishApprovalStore())
    res_a = await adapter_a.stage_post(media_paths=[img.name], caption="Hello JA direct")
    assert res_a["status"] == "staged_pending_confirmation"
    assert res_a["confirm_token"].startswith("pub_")
    assert page_a.clicked.count('svg[aria-label="投稿"]') == 1
    assert "submenu_post" not in page_a.clicked
    assert "repost_collision" not in page_a.clicked

    # Branch B: clicking [role="link"]:has(svg[aria-label="投稿"]) opens [role="menu"] submenu
    page_b = _MockJAPage(
        ja_create_selector='[role="link"]:has(svg[aria-label="投稿"])',
        has_feed_repost_only=True,
        create_behavior="submenu",
    )
    adapter_b = InstagramWebAdapter(_MockController(page_b, tmp_path, cfg), PublishApprovalStore())
    res_b = await adapter_b.stage_post(media_paths=[img.name], caption="Hello JA submenu")
    assert res_b["status"] == "staged_pending_confirmation"
    assert page_b.clicked.count('[role="link"]:has(svg[aria-label="投稿"])') == 1
    assert "submenu_post" in page_b.clicked
    assert "repost_collision" not in page_b.clicked


@pytest.mark.asyncio
async def test_ec08_search_accounts_ja_search_nav_and_login_required_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-08: search_accounts uses JA_SEARCH_NAV_SELECTORS and pauses cleanly on login_required."""
    monkeypatch.setattr(ig_mod, "human_jitter", _no_jitter)

    # Authenticated JA search drawer
    page_ok = _MockJAPage(
        ja_create_selector='a[aria-label="投稿"]',
        ja_search_selector='svg[aria-label="検索"]',
        search_candidates=[{"handle": "alice_cos", "display_name": "Alice", "subtitle": "coser"}],
    )
    adapter_ok = InstagramWebAdapter(_MockController(page_ok, tmp_path), PublishApprovalStore())
    res_ok = await adapter_ok.search_accounts("alice", limit=5, timeout_ms=1000)
    assert res_ok["search_status"] == "ok"
    assert res_ok["count"] == 1
    assert res_ok["candidates"][0]["handle"] == "alice_cos"
    assert 'svg[aria-label="検索"]' in page_ok.clicked

    # Unauthenticated JA page pauses cleanly without touching search nav
    page_login = _MockJAPage(body_text="ログイン 登録する", has_feed_repost_only=True)
    adapter_login = InstagramWebAdapter(_MockController(page_login, tmp_path), PublishApprovalStore())
    res_login = await adapter_login.search_accounts("alice", limit=5, timeout_ms=1000)
    assert res_login["search_status"] == "login_required"
    assert res_login["candidates"] == []
    assert not page_login.clicked


# ---------------------------------------------------------------------------
# 2. draft_builder.py & Two-Tier batch_meta.yaml (EC-01..EC-06, EC-09..EC-16)
# ---------------------------------------------------------------------------


def test_ec01_missing_coser_handle_returns_needs_input_with_placeholder(tmp_path: Path) -> None:
    """EC-01: Missing coser_handle yields status='needs_input' and @<TODO_COSER_HANDLE> without GuardError."""
    img = _save_jpeg(tmp_path / "inbox" / "coser" / "1.jpg", exif_date="2026:12:12 10:00:00")
    draft = build_batch_draft(
        media_paths=[str(img)],
        batch_id="coser/1",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert draft["status"] == "needs_input"
    assert draft["ready_to_stage"] is False
    assert draft["missing_fields"] == ["coser_handle"]
    assert "@<TODO_COSER_HANDLE>" in draft["draft_caption"]
    assert draft["fields"]["event_code"] == "CWT74"
    assert draft["fields"]["day_num"] == 1


def test_ec02_known_handles_missing_and_hit_only_suggests(tmp_path: Path) -> None:
    """EC-02: Missing/None known_handles succeeds; match populates suggested_coser_handle only."""
    img = _save_jpeg(tmp_path / "inbox" / "alice" / "1.jpg", exif_date="2026:12:12 10:00:00")

    # known_handles_path=None
    d_none = build_batch_draft(
        batch={"batch_id": "alice", "coser_search_query": "Alice"},
        media_paths=[str(img)],
        known_handles_path=None,
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_none["known_handle_candidates"] == []
    assert d_none["suggested_coser_handle"] is None
    assert d_none["status"] == "needs_input"

    # Nonexistent known_handles file
    d_missing = build_batch_draft(
        batch={"batch_id": "alice", "coser_search_query": "Alice"},
        media_paths=[str(img)],
        known_handles_path=tmp_path / "nope.yaml",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_missing["known_handle_candidates"] == []
    assert d_missing["coser_handle"] is None

    # Pre-populated known_handle_candidates when known_handles_path is None
    d_pre = build_batch_draft(
        batch={
            "batch_id": "alice",
            "known_handle_candidates": [{"handle": "@alice_pre", "score": 1.0}],
        },
        media_paths=[str(img)],
        known_handles_path=None,
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_pre["suggested_coser_handle"] == "alice_pre"
    assert d_pre["coser_handle"] is None
    assert d_pre["needs_confirm"] is True
    assert d_pre["ready_to_stage"] is False

    # Hit in YAML file: suggests only, never auto-fills coser_handle
    kh = tmp_path / "known_handles.yaml"
    kh.write_text(
        yaml.safe_dump({"handles": {"alice_ig": {"display_name": "Alice"}}}, allow_unicode=True),
        encoding="utf-8",
    )
    d_hit = build_batch_draft(
        batch={"batch_id": "alice", "coser_search_query": "Alice"},
        media_paths=[str(img)],
        known_handles_path=kh,
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_hit["suggested_coser_handle"] == "alice_ig"
    assert d_hit["coser_handle"] is None
    assert d_hit["needs_confirm"] is True
    assert d_hit["ready_to_stage"] is False
    assert d_hit["field_sources"]["suggested_coser_handle"] == "known_handles"
    assert "@<TODO_COSER_HANDLE>" in d_hit["draft_caption"]


@pytest.mark.asyncio
async def test_ec03_carousel_over_limit_marks_not_ready_and_dry_run_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-03: >10 media sets exceeds_carousel_limit=True; dry_run=True rejects with zero file and no confirm_token."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    batch_dir = Path(cfg.social.media_inbox_dir) / "coser" / "big"
    imgs = [_save_jpeg(batch_dir / f"p{i:02d}.jpg", exif_date="2026:12:12 10:00:00") for i in range(11)]
    rel_imgs = [f"coser/big/{p.name}" for p in imgs]

    draft = build_batch_draft(
        media_paths=[str(p) for p in imgs],
        batch_id="coser/big",
        explicit_overrides={"coser_handle": "alice_cos"},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert draft["exceeds_carousel_limit"] is True
    assert draft["ready_to_stage"] is False
    assert draft["status"] == "needs_confirm"

    raw = await srv.social_stage_post(
        media_paths=rel_imgs,
        template_vars={"coser_handle": "alice_cos"},
        dry_run=True,
    )
    payload = json.loads(raw)
    assert payload["status"] == "error"
    assert payload["exceeds_carousel_limit"] is True
    assert payload["ready_to_stage"] is False
    assert "confirm_token" not in payload
    assert not (Path(cfg.scheduler.resolved_queue_file()).parent / "drafts").exists()


@pytest.mark.asyncio
async def test_ec04_hashtag_and_caption_limits_invalid_and_dry_run_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-04: >30 hashtags or >2200 chars returns status='invalid' (no leaked GuardError) and dry_run errors without writing."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    img = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coser" / "a.jpg", exif_date="2026:12:12 10:00:00")
    too_many_tags = [f"tag{i}" for i in range(31)]

    # Complete required fields -> render_template raises GuardError, caught into validation_errors
    d_tags = build_batch_draft(
        media_paths=[str(img)],
        batch_id="coser/tags",
        explicit_overrides={"coser_handle": "alice_cos", "extra_hashtags": too_many_tags},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_tags["status"] == "invalid"
    assert d_tags["ready_to_stage"] is False
    assert d_tags["validation_errors"]

    # Missing coser_handle -> _render_placeholder_caption catches build_caption GuardError + unresolved brace
    d_ph = build_batch_draft(
        media_paths=[str(img)],
        batch_id="coser/ph",
        explicit_overrides={"extra_hashtags": [*too_many_tags, "{bad_brace}"]},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_ph["status"] == "invalid"
    assert any("brace" in e.lower() for e in d_ph["validation_errors"])

    # Over 2200 chars via extra_hashtags
    d_len = build_batch_draft(
        media_paths=[str(img)],
        batch_id="coser/len",
        explicit_overrides={"coser_handle": "alice_cos", "extra_hashtags": ["x" * 2250]},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d_len["status"] == "invalid"
    assert d_len["validation_errors"]

    # Custom template with unresolved brace in body_template
    tpl_dir = tmp_path / "tpls"
    tpl_dir.mkdir()
    (tpl_dir / "bad.yaml").write_text(
        yaml.safe_dump(
            {
                "template_id": "bad_brace_tpl",
                "body_template": "{year} {unknown_field} @{coser_handle}",
                "hashtags_template": ["cosplay"],
            }
        ),
        encoding="utf-8",
    )
    d_body_brace = build_batch_draft(
        media_paths=[str(img)],
        batch_id="coser/brace",
        explicit_overrides={"template_id": "bad_brace_tpl"},
        calendar_path=CALENDAR_PATH,
        templates_dir=tpl_dir,
    )
    assert d_body_brace["status"] == "invalid"
    assert any("brace" in e.lower() for e in d_body_brace["validation_errors"])

    # dry_run=True rejects with zero draft files written
    raw = await srv.social_stage_post(
        media_paths=["coser/a.jpg"],
        hashtags=too_many_tags,
        template_vars={"coser_handle": "alice_cos"},
        dry_run=True,
    )
    payload = json.loads(raw)
    assert payload["status"] == "error"
    assert payload["validation_errors"]
    assert "confirm_token" not in payload
    assert not (Path(cfg.scheduler.resolved_queue_file()).parent / "drafts").exists()


def test_ec05_slug_sanitization_batch_id_and_symlink_escape_rejection(tmp_path: Path) -> None:
    """EC-05: build_draft_slug maps 'coser/1' -> 'coser__1', rejects traversal/control chars, and refuses symlinks."""
    assert build_draft_slug("coser/1") == "coser__1"
    assert build_draft_slug("any/id", "valid_slug-1") == "valid_slug-1"

    for bad_slug in ("", "  ", ".", "..", "a/b", "a\\b", "a..b", "bad\x00slug", 123):
        with pytest.raises(GuardError):
            build_draft_slug("coser/1", bad_slug)  # type: ignore[arg-type]

    for bad_bid in ("", "  ", "/abs", "a\\b", "a/../b", "a//b", "a/./b", "bad\nbid", 456):
        with pytest.raises(GuardError):
            build_draft_slug(bad_bid)  # type: ignore[arg-type]

    drafts_dir = tmp_path / "drafts"
    drafts_dir.mkdir(mode=0o700)
    outside = tmp_path / "outside.json"
    outside.write_text("keep", encoding="utf-8")

    # Symlink target escaping drafts_dir
    (drafts_dir / "coser__1.json").symlink_to(outside)
    with pytest.raises(GuardError):
        save_draft_bundle({"batch_id": "coser/1"}, drafts_dir)
    assert outside.read_text(encoding="utf-8") == "keep"

    # Dangling symlink md target escaping drafts_dir
    (drafts_dir / "coser__1.json").unlink()
    (drafts_dir / "coser__1.md").symlink_to(tmp_path / "missing_outside.md")
    with pytest.raises(GuardError):
        save_draft_bundle({"batch_id": "coser/1"}, drafts_dir)
    (drafts_dir / "coser__1.md").unlink()

    # In-directory symlink target is also refused (never overwrites through symlink)
    sibling = drafts_dir / "sibling.json"
    sibling.write_text("keep-sibling", encoding="utf-8")
    (drafts_dir / "coser__1.json").symlink_to(sibling)
    with pytest.raises(GuardError, match="symlink"):
        save_draft_bundle({"batch_id": "coser/1"}, drafts_dir)
    assert sibling.read_text(encoding="utf-8") == "keep-sibling"


@pytest.mark.asyncio
async def test_ec06_unknown_template_id_rejected_without_creating_draft_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-06: Unknown template_id raises GuardError in draft_builder and returns error in MCP tools with zero files."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    img = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coser" / "a.jpg")

    with pytest.raises(GuardError):
        build_batch_draft(
            media_paths=[str(img)],
            batch_id="coser",
            explicit_overrides={"template_id": "does_not_exist"},
            templates_dir=TEMPLATES_DIR,
        )

    inspect_res = json.loads(
        await srv.social_inspect_media(
            path="coser", include_draft_preview=True, template_id="does_not_exist"
        )
    )
    assert inspect_res["status"] == "error"

    stage_res = json.loads(
        await srv.social_stage_post(
            media_paths=["coser/a.jpg"], template_id="does_not_exist", dry_run=True
        )
    )
    assert stage_res["status"] == "error"
    assert not (Path(cfg.scheduler.resolved_queue_file()).parent / "drafts").exists()


def test_ec09_missing_exif_and_unmatched_date_produce_todo_placeholders(tmp_path: Path) -> None:
    """EC-09: Missing EXIF or unmatched calendar date populates missing_fields with <TODO_*> and zero raw braces."""
    no_exif = _save_jpeg(tmp_path / "inbox" / "noexif.jpg")
    d1 = build_batch_draft(
        media_paths=[str(no_exif)],
        batch_id="noexif",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d1["status"] == "needs_input"
    assert d1["missing_fields"] == [
        "coser_handle",
        "year",
        "month_abbr",
        "day",
        "event_code",
        "day_num",
    ]
    assert "{" not in d1["draft_caption"] and "}" not in d1["draft_caption"]
    assert "#<TODO_EVENT_CODE>" in d1["draft_caption"]
    assert "#<TODO_EVENT_CODE>" in d1["hashtags"]
    assert "<TODO_YEAR>" in d1["draft_caption"]

    # Valid EXIF date not in events_calendar.yaml
    unmatched = _save_jpeg(tmp_path / "inbox" / "unmatched.jpg", exif_date="2020:01:02 09:00:00")
    d2 = build_batch_draft(
        media_paths=[str(unmatched)],
        batch_id="unmatched",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert d2["status"] == "needs_input"
    assert d2["missing_fields"] == ["coser_handle", "event_code", "day_num"]
    assert d2["fields"]["year"] == 2020


@pytest.mark.asyncio
async def test_ec10_corrupt_image_records_warning_without_blocking_other_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-10: Corrupt image records warning (and EXIF exceptions are caught) without blocking valid batches."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    inbox = Path(cfg.social.media_inbox_dir)

    bad = inbox / "b1_corrupt" / "bad.jpg"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not-a-valid-jpeg")
    portrait = _save_jpeg(inbox / "b1_corrupt" / "p.jpg", size=(80, 120), exif_date="2026:12:12 10:00:00")
    landscape = _save_jpeg(inbox / "b1_corrupt" / "l.jpg", size=(120, 80))
    video = inbox / "b1_corrupt" / "clip.mp4"
    video.write_bytes(b"mp4")
    _save_jpeg(inbox / "b2_ok" / "good.jpg", exif_date="2026:12:12 10:00:00")

    # Direct fallback test: corrupted image + non-image skip + mixed portrait/landscape warning
    d_fallback = build_batch_draft(
        media_paths=[str(bad), str(portrait), str(landscape), str(video)],
        batch_id="b1_corrupt",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert any("Corrupted" in w for w in d_fallback["warnings"])
    assert d_fallback["carousel_aspect_warning"] is not None

    # Exception raised inside inspect_image_exif is captured as a warning
    orig_inspect = db_mod.inspect_image_exif

    def _boom_once(path: Path, **kwargs: Any) -> dict[str, Any]:
        if path.name == "bad.jpg":
            raise RuntimeError("boom exif")
        return orig_inspect(path, **kwargs)

    monkeypatch.setattr(db_mod, "inspect_image_exif", _boom_once)
    d_exc = build_batch_draft(
        media_paths=[str(bad), str(portrait)],
        batch_id="b1_exc",
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert any("boom exif" in w for w in d_exc["warnings"])
    monkeypatch.setattr(db_mod, "inspect_image_exif", orig_inspect)

    # Full MCP social_inspect_media still returns both batches cleanly
    res = json.loads(
        await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=False)
    )
    assert res["status"] == "ok"
    assert res["batch_count"] == 2
    assert res["batches"][1]["draft_preview"]["fields"]["event_code"] == "CWT74"


def test_ec11_save_draft_bundle_atomic_overwrite_and_tmp_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-11: Repeated save_draft_bundle overwrites atomically with zero .tmp residue (including on write error)."""
    drafts_dir = tmp_path / "drafts"
    first = {"batch_id": "coser/1", "status": "needs_input", "draft_caption": "v1"}
    second = {"batch_id": "coser/1", "status": "ready", "draft_caption": "v2"}

    s1 = save_draft_bundle(first, drafts_dir)
    s2 = save_draft_bundle(second, drafts_dir)
    assert s1 == s2
    assert json.loads(Path(s2["json_path"]).read_text(encoding="utf-8"))["draft_caption"] == "v2"
    assert not list(drafts_dir.glob("*.tmp"))

    # Simulate os.replace failure -> temp file must be unlinked
    def _fail_replace(_src: Any, _dst: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _fail_replace)
    with pytest.raises(OSError, match="disk full"):
        _atomic_write_text(drafts_dir / "fail.json", "{}")
    assert not list(drafts_dir.glob("*.tmp"))


def test_ec13_strip_confirm_tokens_recursive_and_render_markdown(tmp_path: Path) -> None:
    """EC-13: _strip_confirm_tokens removes confirm_token recursively across dicts, lists, and tuples."""
    raw = {
        "batch_id": "coser/1",
        "confirm_token": "pub_top",
        "nested": {"confirm_token": "pub_nested", "keep": 1},
        "items": [{"confirm_token": "pub_list", "ok": True}],
        "pair": ({"confirm_token": "pub_tuple", "x": 2}, "y"),
        "media_paths": ["coser/1/a.jpg"],
        "missing_fields": ["coser_handle"],
        "warnings": ["w1"],
        "validation_errors": ["e1"],
        "draft_caption": "line1",
    }
    stripped = _strip_confirm_tokens(raw)
    assert "confirm_token" not in stripped
    assert "confirm_token" not in stripped["nested"]
    assert "confirm_token" not in stripped["items"][0]
    assert isinstance(stripped["pair"], tuple)
    assert "confirm_token" not in stripped["pair"][0]

    saved = save_draft_bundle(raw, tmp_path / "drafts")
    json_text = Path(saved["json_path"]).read_text(encoding="utf-8")
    md_text = Path(saved["md_path"]).read_text(encoding="utf-8")
    assert "confirm_token" not in json_text
    assert "pub_top" not in json_text
    assert "## Media" in md_text
    assert "## Missing Fields" in md_text
    assert "## Warnings" in md_text
    assert "## Validation Errors" in md_text
    assert "## Draft Caption" in md_text
    assert render_draft_markdown({"batch_id": "empty"}).startswith("# Draft: empty")


@pytest.mark.asyncio
async def test_ec14_draft_bundle_0600_and_mcp_10_tool_budget(tmp_path: Path) -> None:
    """EC-14: Saved drafts have strict 0600 mode (dir 0700); MCP server exposes exact 10 tools with descriptions <= 320 chars."""
    drafts_dir = tmp_path / "drafts"
    saved = save_draft_bundle({"batch_id": "coser/1", "draft_caption": "ok"}, drafts_dir)
    assert stat.S_IMODE(drafts_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(Path(saved["json_path"]).stat().st_mode) == 0o600
    assert stat.S_IMODE(Path(saved["md_path"]).stat().st_mode) == 0o600

    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    assert max(len(t.description or "") for t in tools) <= 320


def test_ec15_batch_meta_validation_inheritance_and_carousel_exclusion(tmp_path: Path) -> None:
    """EC-15: Strict batch_meta.yaml validation, symlinks, two-tier inheritance, MIN-02 nesting, and carousel exclusion."""
    inbox = tmp_path / "inbox"
    parent = inbox / "coser"
    child = parent / "1"
    child.mkdir(parents=True)

    # Valid two-tier inheritance (extra_hashtags replaces whole list)
    (parent / BATCH_META_FILENAME).write_text(
        yaml.safe_dump(
            {
                "coser_handle": "parent_cos",
                "extra_hashtags": ["parent_tag"],
                "collaborator": "collab_p",
                "schedule_start": "2026-12-20T18:00:00",
                "aspect_ratio": "original",
            }
        ),
        encoding="utf-8",
    )
    (child / BATCH_META_FILENAME).write_text(
        yaml.safe_dump(
            {
                "extra_hashtags": ["child_tag"],
                "schedule_interval_hours": 12.5,
                "month_abbr": " Dec. ",
                "schedule_at": " 2026-12-21T09:00:00Z ",
            }
        ),
        encoding="utf-8",
    )
    merged = load_batch_meta("coser", "1", inbox, templates_dir=TEMPLATES_DIR)
    assert merged["coser_handle"] == "parent_cos"
    assert merged["extra_hashtags"] == ["child_tag"]
    assert merged["month_abbr"] == "Dec."
    assert merged["schedule_at"] == "2026-12-21T09:00:00Z"
    assert merged["schedule_interval_hours"] == 12.5

    # Standalone child missing parent's schedule_start must raise GuardError
    with pytest.raises(GuardError):
        load_batch_meta(None, "coser/1", inbox, templates_dir=TEMPLATES_DIR)

    # subdir=None with complete nested grandchild & child_dir == parent_dir branch
    solo = inbox / "solo" / "1"
    solo.mkdir(parents=True)
    (solo / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"coser_handle": "solo_cos", "photo_tag_scope": "all"}),
        encoding="utf-8",
    )
    assert load_batch_meta(None, "solo/1", inbox, templates_dir=TEMPLATES_DIR)["coser_handle"] == "solo_cos"
    assert (
        load_batch_meta("solo/1", solo.resolve(), inbox, templates_dir=TEMPLATES_DIR)["photo_tag_scope"]
        == "all"
    )

    # MIN-02: _resolve_inbox_dir nested paths
    nested = inbox / "foo" / "coser" / "sub"
    nested.mkdir(parents=True)
    base_dir = _resolve_inbox_dir("foo/coser", inbox.resolve(), "subdir")
    assert _resolve_inbox_dir("coser/sub", inbox.resolve(), "grandchild", base=base_dir) == (inbox / "foo" / "coser" / "coser" / "sub").resolve()
    assert _resolve_inbox_dir("foo/coser/sub", inbox.resolve(), "grandchild", base=base_dir) == nested.resolve()
    assert _resolve_inbox_dir(nested.resolve(), inbox.resolve(), "abs") == nested.resolve()
    with pytest.raises(GuardError):
        _resolve_inbox_dir("../escape", inbox.resolve(), "subdir")
    with pytest.raises(GuardError):
        _resolve_inbox_dir(tmp_path / "outside", inbox.resolve(), "subdir")

    # Helper to test single bad batch_meta.yaml
    bad_dir = inbox / "bad"
    bad_dir.mkdir()
    meta_file = bad_dir / BATCH_META_FILENAME

    invalid_payloads: list[dict[str, Any]] = [
        {"unknown_key": 1},
        {123: "non_str_key"},  # type: ignore[dict-item]
        {"schedule_start": "2026-12-20T18:00:00+08:00"},
        {"schedule_interval_hours": 24},
        {"schedule_interval_hours": 0},
        {"schedule_interval_hours": -1},
        {"schedule_interval_hours": True},
        {"schedule_interval_hours": "24"},
        {"schedule_interval_hours": float("nan")},
        {"schedule_interval_hours": float("inf")},
        {"coser_handle": "@leading_at"},
        {"coser_handle": ""},
        {"coser_handle": 123},
        {"coser_handle": "bad..handle"},
        {"coser_handle": "trailing."},
        {"year": True},
        {"year": 1800},
        {"day": 32},
        {"day_num": 0},
        {"event_code": "INVALID!"},
        {"month_abbr": "Smarch"},
        {"year": 2026, "month_abbr": "Feb.", "day": 30},
        {"aspect_ratio": "2:3"},
        {"photo_tag_scope": "last"},
        {"schedule_mode": "cron"},
        {"schedule_at": "not-a-date"},
        {"schedule_at": ""},
        {"extra_hashtags": "not_a_list"},
        {"extra_hashtags": [1, 2]},
        {"template_id": ""},
        {"template_id": "nonexistent_tpl"},
    ]
    for payload in invalid_payloads:
        meta_file.write_text(yaml.safe_dump(payload), encoding="utf-8")
        with pytest.raises(GuardError):
            load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)

    # UNSET sentinel skipped in _validate_meta_mapping; nullable fields allowed
    cleaned = _validate_meta_mapping(
        {
            "year": UNSET,
            "month_abbr": None,
            "day": None,
            "event_code": None,
            "coser_handle": None,
            "schedule_at": None,
            "schedule_interval_hours": None,
            "collaborator": "",
            "photo_tag_handle": "",
        },
        source="test",
        templates_dir=TEMPLATES_DIR,
        timezone_name="Asia/Taipei",
    )
    assert "year" not in cleaned and cleaned["coser_handle"] is None and cleaned["day"] is None
    assert cleaned["schedule_interval_hours"] is None and cleaned["collaborator"] == ""

    # Oversize, bad YAML, invalid UTF-8, non-dict root, empty YAML, directory named batch_meta.yaml
    meta_file.write_text("x" * (MAX_BATCH_META_BYTES + 1), encoding="utf-8")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)

    meta_file.write_text(":\n  - [unclosed", encoding="utf-8")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)

    meta_file.write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)

    meta_file.write_text("- list_root\n", encoding="utf-8")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)

    meta_file.write_text("", encoding="utf-8")
    assert load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR) == {}

    meta_file.unlink()
    meta_file.mkdir()
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)
    meta_file.rmdir()

    # Escaping symlink & dangling symlink (inside and outside inbox_root)
    outside_meta = tmp_path / "outside.yaml"
    outside_meta.write_text("coser_handle: evil\n", encoding="utf-8")
    meta_file.symlink_to(outside_meta)
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)
    meta_file.unlink()

    meta_file.symlink_to(bad_dir / "missing_inside.yaml")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)
    meta_file.unlink()

    meta_file.symlink_to(tmp_path / "missing_outside.yaml")
    with pytest.raises(GuardError):
        load_batch_meta("bad", None, inbox, templates_dir=TEMPLATES_DIR)
    meta_file.unlink()

    # Invalid timezone & naive/Z timestamps & compute_staggered_schedule
    with pytest.raises(GuardError):
        _get_tz("Invalid/Timezone_XYZ")
    assert _parse_iso_datetime("2026-12-20T18:00:00Z").tzinfo is not None
    assert _parse_iso_datetime("2026-12-20T18:00:00").tzinfo is not None
    assert math.isclose(
        (
            datetime.fromisoformat(
                compute_staggered_schedule("2026-12-20T10:00:00+08:00", 6, ["b", "a", "a"])["b"]
            )
            - datetime.fromisoformat(
                compute_staggered_schedule("2026-12-20T10:00:00+08:00", 6, ["b", "a", "a"])["a"]
            )
        ).total_seconds(),
        6 * 3600,
    )
    assert compute_staggered_schedule("2026-12-20T10:00:00+08:00", 6, []) == {}

    # Legitimate batch_meta.yaml does NOT count toward 1..10 carousel items even if .yaml allowed
    ten_dir = inbox / "ten_ok"
    for i in range(10):
        _save_jpeg(ten_dir / f"img_{i:02d}.jpg")
    (ten_dir / BATCH_META_FILENAME).write_text("coser_handle: ok_cos\n", encoding="utf-8")
    discovered = discover_inbox_batches(
        inbox_dir=inbox,
        target_path="ten_ok",
        allowed_extensions={".jpg", ".yaml"},
        max_carousel_items=10,
    )
    assert discovered["batch_count"] == 1
    b = discovered["batches"][0]
    assert b["has_batch_meta"] is True
    assert len(b["media_paths"]) == 10
    assert b["exceeds_carousel_limit"] is False


@pytest.mark.asyncio
async def test_ec16_conflict_detection_month_aliases_and_no_chrome_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-16: Conflicts adopt explicit value + warn + ready_to_stage=False; equivalent month aliases do not warn; auto_search_ig=False uses 0 Chrome."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    # Equivalent month aliases & event_code casing produce zero conflict warning
    for auto_m, exp_m in (("Jun.", "June"), ("Jul.", "July"), ("Sep.", "Sept."), ("Dec.", "Dec")):
        d_eq = build_batch_draft(
            batch={
                "batch_id": "alias",
                "exif_summary": [{"year": 2026, "month_abbr": auto_m, "day": 12}],
                "matched_event": {"event_code": "CWT74", "day_num": 1},
            },
            batch_meta={
                "coser_handle": "alice_cos",
                "month_abbr": exp_m,
                "event_code": "cwt74",
                "photo_tag_handle": "meta_tag",
                "schedule_at": "2026-12-20T18:00:00+08:00",
            },
            templates_dir=TEMPLATES_DIR,
        )
        assert d_eq["status"] == "ready"
        assert d_eq["ready_to_stage"] is True
        assert d_eq["warnings"] == []
        assert d_eq["fields"]["photo_tag_handle"] == "meta_tag"
        assert d_eq["field_sources"]["schedule_at"] == "batch_meta"

    # Direct _values_conflict GuardError fallback
    assert _values_conflict("month_abbr", "Foo.", "foo") is False
    assert _values_conflict("month_abbr", "Foo", "Bar") is True

    # Real conflict adopts explicit value, warns, ready_to_stage=False
    d_conf = build_batch_draft(
        batch={
            "batch_id": "conf",
            "exif_summary": [{"year": 2026, "month_abbr": "Dec.", "day": 12}],
            "matched_event": {"event_code": "CWT74", "day_num": 1},
        },
        batch_meta={"coser_handle": "meta_cos", "event_code": "FF47", "day": 13},
        explicit_overrides={
            "coser_handle": "exp_cos",
            "collaborator": "",
            "photo_tag_handle": "exp_tag",
            "schedule_at": "2026-12-22T20:00:00+08:00",
        },
        stagger_schedule_at="2026-12-25T20:00:00+08:00",
        templates_dir=TEMPLATES_DIR,
    )
    assert d_conf["status"] == "needs_confirm"
    assert d_conf["ready_to_stage"] is False
    assert d_conf["coser_handle"] == "exp_cos"
    assert d_conf["fields"]["collaborator"] is None
    assert d_conf["fields"]["event_code"] == "FF47"
    assert d_conf["field_sources"]["schedule_at"] == "explicit"
    assert any("Conflict" in w for w in d_conf["warnings"])

    # Cross-source invalid combined date (EXIF Feb + explicit day=30)
    d_bad_date = build_batch_draft(
        batch={
            "batch_id": "baddate",
            "exif_summary": [{"year": 2026, "month_abbr": "Feb.", "day": 10}],
            "matched_event": {"event_code": "FF46", "day_num": 1},
        },
        explicit_overrides={"coser_handle": "alice_cos", "day": 30},
        templates_dir=TEMPLATES_DIR,
    )
    assert d_bad_date["status"] == "invalid"
    assert d_bad_date["validation_errors"]

    # Stagger schedule fallback
    d_stag = build_batch_draft(
        batch={
            "batch_id": "stag",
            "exif_summary": [{"year": 2026, "month_abbr": "Dec.", "day": 12}],
            "matched_event": {"event_code": "CWT74", "day_num": 1},
        },
        explicit_overrides={"coser_handle": "alice_cos"},
        stagger_schedule_at="2026-12-25T20:00:00+08:00",
        templates_dir=TEMPLATES_DIR,
    )
    assert d_stag["field_sources"]["schedule_at"] == "staggered"
    assert d_stag["schedule_at"] == "2026-12-25T20:00:00+08:00"

    # auto_search_ig=False invokes zero Chrome calls
    _save_jpeg(Path(cfg.social.media_inbox_dir) / "alice" / "1.jpg", exif_date="2026:12:12 10:00:00")
    res = json.loads(
        await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=False)
    )
    assert res["status"] == "ok"


# ---------------------------------------------------------------------------
# 3. MCP Integration & Gate 2 Regressions (EC-07, EC-12, IMP-01, IMP-02, NB-01)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ec07_ec12_social_inspect_media_offline_readonly_and_auto_search_ig(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-07, EC-12: Offline read-only repeated inspect writes zero files; auto_search_ig respects CDP & stops on login_required."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    inbox = Path(cfg.social.media_inbox_dir)
    _save_jpeg(inbox / "coserA" / "1" / "img1.jpg", exif_date="2026:12:12 10:00:00")
    _save_jpeg(inbox / "coserB" / "1" / "img2.jpg", exif_date="2026:12:12 10:00:00")

    before = _snapshot_tree(tmp_path)
    res1 = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=False))
    res2 = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=False))
    after = _snapshot_tree(tmp_path)
    assert res1["status"] == "ok" and res2["status"] == "ok"
    assert before == after

    # Single-file preview mode
    single = json.loads(
        await srv.social_inspect_media(
            path="coserA/1/img1.jpg", include_draft_preview=True, auto_search_ig=False
        )
    )
    assert single["mode"] == "single_file"
    assert single["draft_preview"]["batch_id"] == "coserA/1"
    assert "confirm_token" not in single["draft_preview"]

    # auto_search_ig=True with CDP unreachable -> cdp_unreachable, zero auto-launch
    async def _cdp_down() -> bool:
        return False

    monkeypatch.setattr(srv.controller, "is_cdp_reachable", _cdp_down)
    res_down = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=True))
    for b in res_down["batches"]:
        assert b["draft_preview"]["ig_search_status"] == "cdp_unreachable"
        assert b["draft_preview"]["ig_candidates"] == []

    # auto_search_ig=True with CDP reachable -> caps Top-5 candidates, never blind-picks
    async def _cdp_up() -> bool:
        return True

    class _FakeSearchAdapter:
        def __init__(self, responses: list[Any]) -> None:
            self._responses = list(responses)
            self.calls = 0

        async def search_accounts(self, query: str, limit: int = 5) -> dict[str, Any]:
            item = self._responses[self.calls]
            self.calls += 1
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(srv.controller, "is_cdp_reachable", _cdp_up)
    adapter_top5 = _FakeSearchAdapter(
        [
            {
                "search_status": "ok",
                "candidates": [{"handle": f"cand_{i}"} for i in range(7)],
            },
            {
                "search_status": "ok",
                "candidates": [{"handle": "cand_b"}],
            },
        ]
    )
    monkeypatch.setitem(srv.adapters, "instagram", adapter_top5)
    res_top5 = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=True))
    d0 = res_top5["batches"][0]["draft_preview"]
    assert len(d0["ig_candidates"]) == 5
    assert d0["coser_handle"] is None

    # auto_search_ig=True stops remaining batches on login_required with screenshot_path
    adapter_login = _FakeSearchAdapter(
        [{"search_status": "login_required", "screenshot_path": "/tmp/login.png", "candidates": []}]
    )
    monkeypatch.setitem(srv.adapters, "instagram", adapter_login)
    res_pause = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=True))
    assert adapter_login.calls == 1
    assert res_pause["batches"][0]["draft_preview"]["ig_search_status"] == "login_required"
    assert res_pause["batches"][0]["draft_preview"]["ig_search_screenshot_path"] == "/tmp/login.png"
    assert "ig_search_status" not in res_pause["batches"][1]["draft_preview"]

    # Exception in search_accounts records error and stops remaining batches
    adapter_err = _FakeSearchAdapter([RuntimeError("cdp dropped")])
    monkeypatch.setitem(srv.adapters, "instagram", adapter_err)
    res_err = json.loads(await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=True))
    assert adapter_err.calls == 1
    assert res_err["batches"][0]["draft_preview"]["ig_search_status"] == "error"
    assert "ig_search_status" not in res_err["batches"][1]["draft_preview"]


@pytest.mark.asyncio
async def test_imp01_staggered_schedule_group_inheritance_and_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """IMP-01: Per-child interval override produces strictly non-colliding staggered timestamps and splits by schedule_start."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    inbox = Path(cfg.social.media_inbox_dir)

    parent = inbox / "coser"
    for name in ("1", "2", "3", "4"):
        _save_jpeg(parent / name / "p.jpg", exif_date="2026:12:12 10:00:00")
    (parent / BATCH_META_FILENAME).write_text(
        yaml.safe_dump(
            {
                "schedule_start": "2026-12-20T10:00:00+08:00",
                "schedule_interval_hours": 24,
            }
        ),
        encoding="utf-8",
    )
    (parent / "1" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"schedule_interval_hours": 12}), encoding="utf-8"
    )
    (parent / "4" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump(
            {
                "schedule_start": "2026-12-25T09:00:00+08:00",
                "schedule_interval_hours": 6,
            }
        ),
        encoding="utf-8",
    )

    res = json.loads(
        await srv.social_inspect_media(include_draft_preview=True, auto_search_ig=False)
    )
    by_id = {b["batch_id"]: b["draft_preview"]["schedule_at"] for b in res["batches"]}
    base = datetime.fromisoformat("2026-12-20T10:00:00+08:00")
    assert datetime.fromisoformat(by_id["coser/1"]) == base
    assert datetime.fromisoformat(by_id["coser/2"]) == base + timedelta(hours=12)
    assert datetime.fromisoformat(by_id["coser/3"]) == base + timedelta(hours=36)
    assert datetime.fromisoformat(by_id["coser/4"]) == datetime.fromisoformat("2026-12-25T09:00:00+08:00")

    # Standalone schedule_start without schedule_interval_hours returns error
    bad_arg = json.loads(
        await srv.social_inspect_media(
            include_draft_preview=True, schedule_start="2026-12-20T10:00:00+08:00"
        )
    )
    assert bad_arg["status"] == "error"


@pytest.mark.asyncio
async def test_imp02_inspect_nested_batch_ignores_poisoned_toplevel_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """IMP-02: social_inspect_media(path='coser/1') preserves batch_id='coser/1' and ignores poisoned top-level 1/."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    inbox = Path(cfg.social.media_inbox_dir)

    _save_jpeg(inbox / "coser" / "1" / "img.jpg", exif_date="2026:12:12 10:00:00")
    (inbox / "coser" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"coser_handle": "real_cos", "extra_hashtags": ["parent_ok"]}),
        encoding="utf-8",
    )
    (inbox / "coser" / "1" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"collaborator": "collab_child"}), encoding="utf-8"
    )
    # Poisoned top-level "1/batch_meta.yaml" must NEVER be loaded
    (inbox / "1").mkdir(parents=True)
    (inbox / "1" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"coser_handle": "poisoned_handle"}), encoding="utf-8"
    )

    res = json.loads(
        await srv.social_inspect_media(
            path="coser/1", include_draft_preview=True, auto_search_ig=False
        )
    )
    assert res["status"] == "ok"
    assert res["batch_count"] == 1
    draft = res["batches"][0]["draft_preview"]
    assert draft["batch_id"] == "coser/1"
    assert draft["coser_handle"] == "real_cos"
    assert draft["fields"]["collaborator"] == "collab_child"
    assert draft["extra_hashtags"] == ["parent_ok"]


@pytest.mark.asyncio
async def test_ec07_ec13_ec14_nb01_social_stage_post_dry_run_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-07, EC-13, EC-14, NB-01: dry_run=True saves 0600 draft offline without token, honors batch_meta schedule_mode, validates args, and warns on live-only params."""
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)
    inbox = Path(cfg.social.media_inbox_dir)

    _save_jpeg(inbox / "coser" / "1" / "a.jpg", exif_date="2026:12:12 10:00:00")
    (inbox / "coser" / BATCH_META_FILENAME).write_text(
        yaml.safe_dump({"coser_handle": "alice_cos", "schedule_mode": "ig_native"}),
        encoding="utf-8",
    )

    # Default omitted schedule_mode respects batch_meta.yaml "ig_native" & collaborator="" disables collaborator
    raw_ok = await srv.social_stage_post(
        media_paths=["coser/1/a.jpg"],
        collaborator="",
        photo_tag_handles=["@alice_cos", "second_cos"],
        caption="ignored live caption",
        mentions=["@alice_cos"],
        alt_text="alt",
        location="Taipei",
        dry_run=True,
    )
    res_ok = json.loads(raw_ok)
    assert res_ok["status"] == "draft_saved"
    assert res_ok["dry_run"] is True
    assert "confirm_token" not in res_ok
    assert "confirm_token" not in res_ok["draft"]
    assert res_ok["draft"]["schedule_mode"] == "ig_native"
    assert res_ok["draft"]["fields"]["collaborator"] is None
    assert res_ok["draft"]["fields"]["photo_tag_handle"] == "alice_cos"
    assert any("second_cos" in w for w in res_ok["warnings"])
    assert any("live-only" in w for w in res_ok["warnings"])
    assert stat.S_IMODE(Path(res_ok["draft_files"]["json_path"]).stat().st_mode) == 0o600
    assert stat.S_IMODE(Path(res_ok["draft_files"]["md_path"]).stat().st_mode) == 0o600

    # Validation rejections in dry_run
    for kwargs in (
        {"template_vars": {"bogus_key": 1}},
        {"hashtag_placement": "footer"},
        {"mention_mode": "magic"},
        {"caption": "a" * 2201},
        {"media_paths": []},
    ):
        call_kwargs: dict[str, Any] = {"media_paths": ["coser/1/a.jpg"], "dry_run": True}
        call_kwargs.update(kwargs)
        bad = json.loads(await srv.social_stage_post(**call_kwargs))
        assert bad["status"] == "error"
        assert "confirm_token" not in bad


# ---------------------------------------------------------------------------
# 4. Config, Example YAML, Agent Instructions & Nested Discovery Regressions
# ---------------------------------------------------------------------------


def test_v062_example_config_agent_instructions_and_nested_discovery(tmp_path: Path) -> None:
    """Gate 2 regressions: known_handles.yaml.example sanitized, LOCAL_SYSTEM_INSTRUCTIONS updated, default known_handles_path is None."""
    data = yaml.safe_load(KNOWN_HANDLES_EXAMPLE.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("handles"), dict)
    assert set(data["handles"].keys()) == {"example_coser_a", "example_coser_b"}

    inst = agent_core_mod.LOCAL_SYSTEM_INSTRUCTIONS
    for token in ("social_browser", "social_inspect_media", "inbox_search:", "dry_run"):
        assert token in inst

    assert VerificationConfig().resolved_known_handles_path() is None

    # 2-level nested discovery tracks has_batch_meta accurately
    inbox = tmp_path / "inbox"
    _save_jpeg(inbox / "c1" / "sub" / "a.jpg")
    (inbox / "c1" / BATCH_META_FILENAME).write_text("coser_handle: h1\n", encoding="utf-8")
    _save_jpeg(inbox / "c2" / "sub" / "b.jpg")
    res = discover_inbox_batches(inbox_dir=inbox)
    by_id = {b["batch_id"]: b for b in res["batches"]}
    assert by_id["c1/sub"]["has_batch_meta"] is True
    assert by_id["c2/sub"]["has_batch_meta"] is False
