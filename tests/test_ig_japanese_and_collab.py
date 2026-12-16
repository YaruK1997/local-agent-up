"""Offline deterministic tests for Japanese IG Web UI selectors and collaborator invite (v0.3.0)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, PublishApprovalStore
from src.config import AppConfig
from src.platforms.instagram import (
    ADVANCED_SETTINGS_LABELS,
    CREATE_LABELS,
    CROP_BUTTON_LABELS,
    CROP_OPTION_MAP,
    NEXT_LABELS,
    POST_SUBMENU_LABELS,
    SCHEDULE_LABELS,
    SHARE_LABELS,
    InstagramWebAdapter,
)


class _DummyKeyboard:
    def __init__(self, page: _DummyPage) -> None:
        self.page = page
        self.typed: list[str] = []
        self.presses: list[str] = []

    async def insert_text(self, text: str) -> None:
        self.typed.append(text)
        if text == "yaru_tsukumo" and self.page.collab_search_active:
            self.page.collab_popup_visible = True

    async def press(self, key: str) -> None:
        self.presses.append(key)
        if key == "Escape":
            self.page.collab_popup_visible = False


class _DummyLocator:
    def __init__(self, page: _DummyPage, selector: str) -> None:
        self.page = page
        self.selector = selector

    @property
    def first(self) -> _DummyLocator:
        return self

    def nth(self, idx: int) -> _DummyLocator:
        return _DummyNthLocator(self.page, self.selector, idx)

    def locator(self, selector: str) -> _DummyLocator:
        return _DummyLocator(self.page, selector)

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
        if "[role=\"option\"]" in s or "ul[role=\"listbox\"] li" in s:
            return list(p.collab_options) if p.collab_popup_visible else []
        for label, flag in p.visible_buttons.items():
            if flag and label in s:
                return [label]
        for key, flag in p.visible_inputs.items():
            if flag and key in s:
                return [key]
        return []

    async def count(self) -> int:
        return len(self._matches())

    async def is_visible(self) -> bool:
        return len(self._matches()) > 0

    async def wait_for(self, state: str = "visible", timeout: int = 1000) -> None:
        if not self._matches():
            raise TimeoutError(f"Timeout waiting for {self.selector}")

    async def inner_text(self, timeout: int = 5000) -> str:
        matches = self._matches()
        return matches[0] if matches else ""

    async def get_attribute(self, name: str) -> str | None:
        if name == "aria-checked" and "この投稿を予約する" in self.selector:
            return "true" if self.page.schedule_toggled else "false"
        return None

    async def is_checked(self) -> bool:
        return self.page.schedule_toggled

    async def click(self) -> None:
        for label in list(self.page.visible_buttons):
            if label in self.selector and self.page.visible_buttons[label]:
                self.page.clicked.append(label)
                if label in ("作成", "Create"):
                    self.page.dialog_open = True
                if label in ("詳細設定",):
                    self.page.visible_buttons["この投稿を予約する"] = True
                    self.page.visible_inputs['input[type="date"]'] = True
                    self.page.visible_inputs['input[type="time"]'] = True
                if label in ("この投稿を予約する",):
                    self.page.schedule_toggled = True
                if label in ("共同投稿者", "コラボレーターを招待", "Add collaborators"):
                    self.page.visible_inputs['input[placeholder*="コラボレーター"]'] = True
                return
        for key in list(self.page.visible_inputs):
            if key in self.selector and self.page.visible_inputs[key]:
                if "コラボレーター" in key:
                    self.page.collab_search_active = True
                return

    async def set_input_files(self, files: list[str]) -> None:
        self.page.uploaded_files = list(files)

    async def fill(self, value: str) -> None:
        self.page.filled[self.selector] = value


class _DummyNthLocator(_DummyLocator):
    def __init__(self, page: _DummyPage, selector: str, idx: int) -> None:
        super().__init__(page, selector)
        self.idx = idx

    async def inner_text(self, timeout: int = 5000) -> str:
        matches = self._matches()
        return matches[self.idx] if 0 <= self.idx < len(matches) else ""

    async def is_visible(self) -> bool:
        return 0 <= self.idx < len(self._matches())

    async def click(self) -> None:
        matches = self._matches()
        if 0 <= self.idx < len(matches):
            self.page.clicked_options.append(matches[self.idx])


class _DummyPage:
    def __init__(self, *, locale: str = "ja", collab_available: bool = True, exact_collab_match: bool = True) -> None:
        self.url = "https://www.instagram.com/"
        self.body_text = ""
        self.show_login_inputs = False
        self.dialog_open = False
        self.schedule_toggled = False
        self.collab_search_active = False
        self.collab_popup_visible = False
        self.collab_options = (
            ["Yaru Tsukumo\n@yaru_tsukumo"] if exact_collab_match else ["@yaru_tsukumo_fan"]
        )
        self.clicked: list[str] = []
        self.clicked_options: list[str] = []
        self.uploaded_files: list[str] = []
        self.filled: dict[str, str] = {}
        self.keyboard = _DummyKeyboard(self)
        self.eval_payload: dict[str, Any] = {
            "header_summary": "Nozomi Cosplay",
            "display_name": "Nozomi Cosplay",
            "bio_summary": "Cosplayer",
            "body_excerpt": "Nozomi Cosplay",
            "profile_exists": True,
            "not_found": False,
            "posts": [],
        }

        if locale == "ja":
            self.visible_buttons: dict[str, bool] = {
                "作成": True,
                "切り抜きを選択": True,
                "元のサイズ": True,
                "次へ": True,
                "詳細設定": True,
                "この投稿を予約する": False,
                "スケジュール": True,
                "シェア": True,
                "共同投稿者": collab_available,
                "完了": True,
            }
            self.visible_inputs: dict[str, bool] = {
                'div[role="textbox"][aria-label*="キャプションを入力"]': True,
                'input[type="date"]': False,
                'input[type="time"]': False,
                'input[placeholder*="コラボレーター"]': False,
            }
        else:
            self.visible_buttons = {"Create": True}
            self.visible_inputs = {}

    async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 30000) -> None:
        self.url = url

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        return self.eval_payload

    def locator(self, selector: str) -> _DummyLocator:
        return _DummyLocator(self, selector)


class _DummyController(ChromeCDPController):
    def __init__(self, cfg: AppConfig, page: _DummyPage, shot_path: Path) -> None:
        super().__init__(cfg)
        self._dummy_page = page
        self._shot_path = shot_path

    async def connect(self) -> Any:
        return self._dummy_page

    async def navigate(self, url: str) -> dict[str, Any]:
        self._dummy_page.url = url
        return {"url": url, "title": "Instagram"}

    async def screenshot(self, prefix: str = "shot") -> dict[str, Any]:
        return {"screenshot_path": str(self._shot_path), "url": self._dummy_page.url, "title": "Instagram"}


def _setup_adapter(tmp_path: Path, page: _DummyPage, monkeypatch: pytest.MonkeyPatch) -> tuple[InstagramWebAdapter, Path]:
    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    img = inbox / "cos.jpg"
    Image.new("RGB", (100, 100), color=(240, 200, 220)).save(img)
    shot = tmp_path / "shot.png"
    Image.new("RGB", (100, 100), color=(100, 100, 100)).save(shot)

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(tmp_path / "shots")
    cfg.social.action_delay_min_sec = 0.0
    cfg.social.action_delay_max_sec = 0.0

    async def _no_jitter(_a: float = 0.0, _b: float = 0.0) -> None:
        return None

    monkeypatch.setattr("src.platforms.instagram.human_jitter", _no_jitter)
    ctrl = _DummyController(cfg, page, shot)
    return InstagramWebAdapter(ctrl, PublishApprovalStore()), img


@pytest.mark.asyncio
async def test_t_r1_ac_06_japanese_ui_selectors_session_stage_and_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-06: Japanese IG UI labels work for check_session, stage_post, ig_native schedule, and publish."""
    for label, target_list in [
        ("作成", CREATE_LABELS),
        ("投稿", POST_SUBMENU_LABELS),
        ("次へ", NEXT_LABELS),
        ("シェア", SHARE_LABELS),
        ("スケジュール", SCHEDULE_LABELS),
        ("詳細設定", ADVANCED_SETTINGS_LABELS),
        ("切り抜きを選択", CROP_BUTTON_LABELS),
        ("元のサイズ", CROP_OPTION_MAP["original"]),
    ]:
        assert label in target_list

    # Japanese login CTA fallback detection
    ja_login_page = _DummyPage(locale="en")
    ja_login_page.visible_buttons = {}
    ja_login_page.body_text = "instagram ログイン 登録する"
    login_adapter, _ = _setup_adapter(tmp_path, ja_login_page, monkeypatch)
    login_res = await login_adapter.check_session()
    assert login_res["status"] == "login_required"

    # Full Japanese stage -> ig_native -> publish_staged
    ja_page = _DummyPage(locale="ja", collab_available=True, exact_collab_match=True)
    adapter, img = _setup_adapter(tmp_path, ja_page, monkeypatch)

    session = await adapter.check_session()
    assert session["status"] == "authenticated"

    future_dt = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=2)).isoformat()
    staged = await adapter.stage_post(
        media_paths=[img.name],
        caption="2026 Aug. 23 FF47 Day3",
        aspect_ratio="original",
        hashtags=["cosplay", "ff47"],
        mention_mode="plain",
        schedule_at=future_dt,
        schedule_mode="ig_native",
        collaborator="yaru_tsukumo",
    )
    assert staged["status"] == "staged_pending_confirmation"
    assert staged["schedule_mode"] == "ig_native"
    assert staged["collaborator"] == "@yaru_tsukumo"
    assert staged["collaborator_status"] == "invited"
    assert "作成" in ja_page.clicked
    assert "次へ" in ja_page.clicked
    assert "詳細設定" in ja_page.clicked
    assert "この投稿を予約する" in ja_page.clicked

    ja_page.visible_buttons["投稿が予約されました"] = True
    pub = await adapter.publish_staged(staged["confirm_token"])
    assert pub["schedule_mode"] == "ig_native"
    assert "スケジュール" in ja_page.clicked

    # Also test read_content("@handle") returning profile_exists / not_found
    profile = await adapter.read_content("@nozomi_cosp", limit=1)
    assert profile["profile_exists"] is True
    assert profile["not_found"] is False


@pytest.mark.asyncio
async def test_t_r1_ac_07_and_ec_08_collaborator_invited_and_manual_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-07 & T-R2-EC-08: Collaborator exact match invites; missing button or mismatch sends Escape -> manual_required."""
    # Missing collaborator button -> manual_required
    page_no_btn = _DummyPage(locale="ja", collab_available=False)
    adapter_no_btn, img = _setup_adapter(tmp_path, page_no_btn, monkeypatch)
    res_missing = await adapter_no_btn.stage_post(
        media_paths=[img.name],
        caption="FF47 Day3",
        mention_mode="plain",
        collaborator="@yaru_tsukumo",
    )
    assert res_missing["collaborator"] == "@yaru_tsukumo"
    assert res_missing["collaborator_status"] == "manual_required"

    # T-R2-EC-08: No exact match -> Escape pressed and manual_required returned
    page_mismatch = _DummyPage(locale="ja", collab_available=True, exact_collab_match=False)
    adapter_mismatch, _ = _setup_adapter(tmp_path, page_mismatch, monkeypatch)
    res_mismatch = await adapter_mismatch.stage_post(
        media_paths=[img.name],
        caption="FF47 Day3",
        mention_mode="plain",
        collaborator="yaru_tsukumo",
    )
    assert res_mismatch["collaborator_status"] == "manual_required"
    assert "Escape" in page_mismatch.keyboard.presses

    # Invalid collaborator format rejected before browser
    with pytest.raises(GuardError, match="Invalid mention"):
        await adapter_mismatch.stage_post(
            media_paths=[img.name],
            caption="FF47 Day3",
            collaborator="bad..collab",
        )
