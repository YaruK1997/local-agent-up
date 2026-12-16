"""Unit tests for InstagramWebAdapter @mention typeahead, ig_native scheduling, and CDP controller."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, PublishApprovalStore
from src.config import AppConfig
from src.platforms.instagram import InstagramWebAdapter


class FakeLocator:
    def __init__(
        self,
        *,
        visible: bool = True,
        text: str = "",
        count_val: int = 1,
        attrs: dict[str, str] | None = None,
        children: dict[str, "FakeLocator"] | None = None,
        items: list["FakeLocator"] | None = None,
        wait_error: Exception | None = None,
    ) -> None:
        self._visible = visible
        self._text = text
        self._count = count_val
        self._attrs = attrs or {}
        self._children = children or {}
        self._items = items or [self]
        self._wait_error = wait_error
        self.clicked = 0
        self.filled: list[str] = []
        self.uploaded: list[str] = []
        self.selected: list[str] = []

    @property
    def first(self) -> "FakeLocator":
        return self._items[0] if self._items else self

    def nth(self, idx: int) -> "FakeLocator":
        return self._items[idx]

    def locator(self, selector: str) -> "FakeLocator":
        if selector in self._children:
            return self._children[selector]
        for key, child in self._children.items():
            if key in selector or selector in key:
                return child
        return FakeLocator(visible=False, count_val=0, items=[])

    async def count(self) -> int:
        return len(self._items) if len(self._items) > 1 else self._count

    async def is_visible(self) -> bool:
        return self._visible

    async def wait_for(self, state: str = "visible", timeout: int = 4000) -> None:
        if self._wait_error is not None:
            raise self._wait_error
        if not self._visible:
            raise TimeoutError(f"Locator not {state}")

    async def click(self, timeout: int = 10000) -> None:
        self.clicked += 1

    async def fill(self, value: str) -> None:
        self.filled.append(value)

    async def select_option(self, value: str) -> None:
        self.selected.append(value)

    async def set_input_files(self, files: list[str]) -> None:
        self.uploaded.extend(files)

    async def inner_text(self, timeout: int = 5000) -> str:
        return self._text

    async def get_attribute(self, name: str) -> str | None:
        return self._attrs.get(name)

    async def is_checked(self) -> bool:
        return False

    async def scroll_into_view_if_needed(self, timeout: int = 5000) -> None:
        return None


class FakeKeyboard:
    def __init__(self) -> None:
        self.typed: list[str] = []
        self.pressed: list[str] = []

    async def insert_text(self, text: str) -> None:
        self.typed.append(text)

    async def press(self, key: str) -> None:
        self.pressed.append(key)


class FakeMouse:
    def __init__(self) -> None:
        self.wheels: list[tuple[float, float]] = []

    async def wheel(self, x: float, y: float) -> None:
        self.wheels.append((x, y))


class FakePage:
    def __init__(self, url: str = "https://www.instagram.com/") -> None:
        self.url = url
        self.keyboard = FakeKeyboard()
        self.mouse = FakeMouse()
        self.locators: dict[str, FakeLocator] = {}
        self.eval_result: Any = {"url": url, "title": "Instagram", "element_count": 0, "elements": []}
        self.gotos: list[str] = []

    def is_closed(self) -> bool:
        return False

    async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 30000) -> None:
        self.url = url
        self.gotos.append(url)

    async def title(self) -> str:
        return "Instagram"

    async def screenshot(self, path: str, full_page: bool = False) -> bytes:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"pngbytes")
        return b"pngbytes"

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        return self.eval_result

    def locator(self, selector: str) -> FakeLocator:
        if selector in self.locators:
            return self.locators[selector]
        for key, loc in self.locators.items():
            if key in selector or selector in key:
                return loc
        return FakeLocator(visible=False, count_val=0, items=[])


class FakeController:
    def __init__(self, cfg: AppConfig, page: FakePage, tmp_path: Path) -> None:
        from src.browser.guards import MediaGuard

        self.cfg = cfg
        self.media_guard = MediaGuard(cfg)
        self.page = page
        self.shots_dir = tmp_path / "shots"
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self.shot_count = 0

    async def connect(self) -> FakePage:
        return self.page

    async def navigate(self, url: str) -> dict[str, Any]:
        await self.page.goto(url)
        return {"url": url, "title": "Instagram"}

    async def screenshot(self, prefix: str = "page") -> dict[str, Any]:
        self.shot_count += 1
        p = self.shots_dir / f"{prefix}_{self.shot_count}.png"
        p.write_bytes(b"png")
        return {"screenshot_path": str(p), "url": self.page.url, "title": "Instagram"}


def _setup_ig_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[AppConfig, Path, FakePage, FakeController, InstagramWebAdapter]:
    async def fast_jitter(_a: float = 0.0, _b: float = 0.0) -> None:
        return None

    monkeypatch.setattr("src.platforms.instagram.human_jitter", fast_jitter)
    monkeypatch.setattr("src.browser.cdp_controller.human_jitter", fast_jitter)

    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    media = inbox / "pic.jpg"
    media.write_bytes(b"\xff\xd8\xff\xe0dummy")

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(tmp_path / "shots")
    page = FakePage()
    ctrl = FakeController(cfg, page, tmp_path)
    approvals = PublishApprovalStore()
    adapter = InstagramWebAdapter(controller=ctrl, approvals=approvals)  # type: ignore[arg-type]
    return cfg, media, page, ctrl, adapter


def _wire_composer_dialog(page: FakePage, *, include_native_schedule: bool = True) -> dict[str, FakeLocator]:
    create_btn = FakeLocator(visible=True, text="Create")
    file_input = FakeLocator(visible=True, count_val=1)
    next_btn = FakeLocator(visible=True, text="Next")
    caption_box = FakeLocator(visible=True)
    share_btn = FakeLocator(visible=True, text="Share")
    schedule_btn = FakeLocator(visible=True, text="Schedule")
    adv_btn = FakeLocator(visible=True, text="Advanced settings")
    toggle = FakeLocator(visible=True, attrs={"aria-checked": "false"})
    date_input = FakeLocator(visible=True)
    time_input = FakeLocator(visible=True)
    loc_input = FakeLocator(visible=True)
    acc_btn = FakeLocator(visible=True, text="Accessibility")
    alt_input = FakeLocator(visible=True)

    dialog_children: dict[str, FakeLocator] = {
        'input[type="file"]': file_input,
        "Next": next_btn,
        "下一步": next_btn,
        "caption": caption_box,
        "說明文字": caption_box,
        "Share": share_btn,
        "分享": share_btn,
        "creation-location-input": loc_input,
        "Accessibility": acc_btn,
        "alt text": alt_input,
    }
    if include_native_schedule:
        dialog_children.update(
            {
                "Advanced settings": adv_btn,
                "進階設定": adv_btn,
                "Schedule this post": toggle,
                "排程這則貼文": toggle,
                'input[type="date"]': date_input,
                'input[type="time"]': time_input,
                "Schedule": schedule_btn,
                "排程": schedule_btn,
            }
        )
    dialog = FakeLocator(visible=True, count_val=1, children=dialog_children)
    page.locators = {
        "body": FakeLocator(visible=True, text="Instagram home"),
        "Create": create_btn,
        "建立": create_btn,
        'div[role="dialog"]': dialog,
        "Your post has been shared": FakeLocator(visible=True, text="Your post has been shared"),
        "Your post has been scheduled": FakeLocator(visible=True, text="Your post has been scheduled"),
    }
    return {
        "dialog": dialog,
        "schedule_btn": schedule_btn,
        "share_btn": share_btn,
        "toggle": toggle,
        "date_input": date_input,
        "time_input": time_input,
        "file_input": file_input,
    }


@pytest.mark.asyncio
async def test_t_r1_ac_04_and_ec_07_typeahead_partial_match_or_timeout_uses_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-04 & T-R2-EC-07: Non-exact popup option or >1.5s timeout presses Escape and marks unresolved."""
    _, _, page, _, adapter = _setup_ig_env(tmp_path, monkeypatch)
    partial_opt = FakeLocator(visible=True, text="@alice.dev_official\nAlice Official")
    listbox_loc = FakeLocator(visible=True, count_val=1, items=[partial_opt])
    page.locators['div[role="listbox"]'] = listbox_loc
    dialog = FakeLocator(visible=True)

    resolved, unresolved = await adapter._type_caption_with_mentions(
        page=page,  # type: ignore[arg-type]
        dialog=dialog,  # type: ignore[arg-type]
        caption="Hi @alice.dev!",
        mention_mode="typeahead",
        typeahead_timeout_ms=10,
    )
    assert resolved == []
    assert unresolved == ["@alice.dev"]
    assert "@alice.dev" in page.keyboard.typed
    assert partial_opt.clicked == 0
    assert "Escape" in page.keyboard.pressed

    # Timeout case (no listbox)
    page.locators.clear()
    page.keyboard.typed.clear()
    page.keyboard.pressed.clear()
    resolved2, unresolved2 = await adapter._type_caption_with_mentions(
        page=page,  # type: ignore[arg-type]
        dialog=dialog,  # type: ignore[arg-type]
        caption="Hi @bob",
        mention_mode="typeahead",
        typeahead_timeout_ms=10,
    )
    assert resolved2 == []
    assert unresolved2 == ["@bob"]
    assert "@bob" in page.keyboard.typed
    assert "Escape" in page.keyboard.pressed


@pytest.mark.asyncio
async def test_t_r1_ac_05_typeahead_exact_case_insensitive_match_clicks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-05: Exact case-insensitive handle match within 1.5s clicks option and marks resolved."""
    _, _, page, _, adapter = _setup_ig_env(tmp_path, monkeypatch)
    wrong_opt = FakeLocator(visible=True, text="@alice.dev_fan")
    exact_opt = FakeLocator(visible=True, text="@Alice.Dev\nAlice Display")
    listbox_loc = FakeLocator(visible=True, count_val=2, items=[wrong_opt, exact_opt])
    page.locators['div[role="listbox"]'] = listbox_loc
    dialog = FakeLocator(visible=True)

    resolved, unresolved = await adapter._type_caption_with_mentions(
        page=page,  # type: ignore[arg-type]
        dialog=dialog,  # type: ignore[arg-type]
        caption="With @alice.dev",
        mention_mode="typeahead",
        typeahead_timeout_ms=1500,
    )
    assert resolved == ["@alice.dev"]
    assert unresolved == []
    assert wrong_opt.clicked == 0
    assert exact_opt.clicked == 1


@pytest.mark.asyncio
async def test_t_r1_ac_09_ig_native_schedule_stages_and_confirms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-09: ig_native fills date/time, stops before Schedule button, and clicks Schedule on confirm."""
    _, media, page, _, adapter = _setup_ig_env(tmp_path, monkeypatch)
    widgets = _wire_composer_dialog(page, include_native_schedule=True)
    target = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=3)).isoformat()

    staged = await adapter.stage_post(
        media_paths=[str(media)],
        caption="Pro post",
        hashtags=["design"],
        mentions=["@alice.dev"],
        mention_mode="plain",
        schedule_at=target,
        schedule_mode="ig_native",
    )
    assert staged["status"] == "staged_pending_confirmation"
    assert staged["schedule_mode"] == "ig_native"
    assert widgets["toggle"].clicked == 1
    assert len(widgets["date_input"].filled) == 1
    assert len(widgets["time_input"].filled) == 1
    assert widgets["schedule_btn"].clicked == 0
    assert widgets["share_btn"].clicked == 0

    pub = await adapter.publish_staged(staged["confirm_token"])
    assert pub["status"] == "scheduled"
    assert widgets["schedule_btn"].clicked == 1
    assert widgets["share_btn"].clicked == 0


@pytest.mark.asyncio
async def test_t_r2_ec_06_and_ec_14_ig_native_bounds_and_personal_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R2-EC-06 & T-R2-EC-14: ig_native out-of-range raises GuardError; missing toggle returns unavailable."""
    _, media, page, _, adapter = _setup_ig_env(tmp_path, monkeypatch)
    widgets = _wire_composer_dialog(page, include_native_schedule=False)

    too_soon = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(minutes=5)).isoformat()
    with pytest.raises(GuardError, match="20 minutes"):
        await adapter.stage_post(
            media_paths=[str(media)],
            caption="Too soon",
            schedule_at=too_soon,
            schedule_mode="ig_native",
        )

    valid_dt = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=2)).isoformat()
    res = await adapter.stage_post(
        media_paths=[str(media)],
        caption="Personal account",
        schedule_at=valid_dt,
        schedule_mode="ig_native",
    )
    assert res["status"] == "native_schedule_unavailable"
    assert res["recommended_schedule_mode"] == "local_queue"
    assert widgets["share_btn"].clicked == 0


@pytest.mark.asyncio
async def test_adapter_immediate_post_session_read_and_cdp_controller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise immediate stage/publish, check_session branches, read_content, and ChromeCDPController."""
    cfg, media, page, _, adapter = _setup_ig_env(tmp_path, monkeypatch)
    widgets = _wire_composer_dialog(page, include_native_schedule=True)

    # Immediate backward-compatible stage + publish
    staged = await adapter.stage_post(
        media_paths=[str(media)],
        caption="Hello world",
        aspect_ratio="4:5",
        alt_text="Cafe",
        location="Taipei",
    )
    assert staged["status"] == "staged_pending_confirmation"
    published = await adapter.publish_staged(staged["confirm_token"])
    assert published["status"] == "published"
    assert widgets["share_btn"].clicked == 1

    # Session branches: 2FA, login, unknown
    page.url = "https://www.instagram.com/two_factor/"
    assert (await adapter.check_session())["status"] == "human_verification_required"
    page.url = "https://www.instagram.com/accounts/login/"
    assert (await adapter.check_session())["status"] == "login_required"
    page.url = "https://www.instagram.com/"
    page.locators = {"body": FakeLocator(visible=True, text="Log in Sign up")}
    assert (await adapter.check_session())["status"] == "login_required"

    # Authenticated read_content branches
    _wire_composer_dialog(page)
    page.eval_result = [{"index": 1, "author": "alice", "post_url": "https://www.instagram.com/p/1/"}]
    assert (await adapter.read_content("feed", limit=3))["target"] == "feed"
    page.eval_result = {"header_summary": "Alice", "posts": []}
    assert (await adapter.read_content("@alice"))["target"] == "@alice"
    page.eval_result = {"content_summary": "Post", "media_alt": []}
    assert (await adapter.read_content("https://www.instagram.com/p/xyz/"))["count" if False else "target"] == "https://www.instagram.com/p/xyz/"
    with pytest.raises(GuardError):
        await adapter.read_content("unsupported_target")

    # ChromeCDPController mocked methods
    cdp = ChromeCDPController(cfg)
    cdp._page = page  # type: ignore[assignment]
    page.locators['[data-local-agent-uid="u1"]'] = FakeLocator(visible=True)
    page.locators['input[type="file"]'] = FakeLocator(visible=True, count_val=1)
    assert (await cdp.navigate("https://www.instagram.com/"))["url"] == "https://www.instagram.com/"
    assert (await cdp.act("scroll_down"))["action"] == "scroll_down"
    assert (await cdp.act("press", text="Escape"))["key"] == "Escape"
    assert (await cdp.act("click", uid="u1"))["action"] == "click"
    assert (await cdp.act("type", uid="u1", text="hi"))["chars"] == 2
    assert (await cdp.upload_files([str(media)]))["status"] == "uploaded_to_input"
    assert (await cdp.screenshot("cdp_test"))["screenshot_path"].endswith(".png")
    page.eval_result = {"url": page.url, "title": "Instagram", "element_count": 0, "elements": []}
    assert (await cdp.snapshot(max_nodes=50))["title"] == "Instagram"
    await cdp.close()
    with pytest.raises(GuardError):
        await cdp.act("click")
    with pytest.raises(GuardError):
        await cdp.act("unknown", uid="u1")
    with pytest.raises(GuardError):
        await cdp.analyze_image_with_llama(tmp_path / "missing.png", "describe")

    # Exercise is_cdp_reachable & analyze_image_with_llama deterministically with mocked httpx.AsyncClient
    class FakeResp:
        def __init__(self, status_code: int = 200) -> None:
            self.status_code = status_code

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "A cozy cafe latte"}}]}

    class FakeAsyncClient:
        next_status = 200
        raise_on_get = False

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, *args: Any, **kwargs: Any) -> FakeResp:
            if self.raise_on_get:
                raise ConnectionError("CDP offline")
            return FakeResp(self.next_status)

        async def post(self, *args: Any, **kwargs: Any) -> FakeResp:
            return FakeResp(200)

    monkeypatch.setattr("src.browser.cdp_controller.httpx.AsyncClient", FakeAsyncClient)
    FakeAsyncClient.next_status = 200
    assert await cdp.is_cdp_reachable() is True
    FakeAsyncClient.next_status = 500
    assert await cdp.is_cdp_reachable() is False
    FakeAsyncClient.raise_on_get = True
    assert await cdp.is_cdp_reachable() is False
    desc = await cdp.analyze_image_with_llama(media, "Describe photo")
    assert "latte" in desc
