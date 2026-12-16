"""Instagram Web deterministic adapter built over Chrome CDP."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any
from zoneinfo import ZoneInfo

from playwright.async_api import Locator, Page

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, PublishApprovalStore, human_jitter
from src.platforms.base import SocialPlatformAdapter
from src.scheduler.models import parse_schedule_time
from src.social.caption_builder import (
    build_caption,
    extract_caption_mentions,
    segment_caption_for_mentions,
)

IG_HOME_URL = "https://www.instagram.com/"

# Bilingual (English + Traditional Chinese) ARIA & button labels for Instagram Web.
CREATE_LABELS = ["New post", "Create", "新貼文", "建立"]
POST_SUBMENU_LABELS = ["Post", "貼文"]
NEXT_LABELS = ["Next", "下一步"]
SHARE_LABELS = ["Share", "分享"]
SCHEDULE_LABELS = ["Schedule", "排程"]
ADVANCED_SETTINGS_LABELS = ["Advanced settings", "進階設定"]
CROP_BUTTON_LABELS = ["Select crop", "選擇裁切比例", "裁切"]
CROP_OPTION_MAP: dict[str, list[str]] = {
    "original": ["Original", "原圖", "原始尺寸"],
    "1:1": ["1:1"],
    "4:5": ["4:5"],
    "16:9": ["16:9"],
}
MENTION_OPTION_SELECTORS = [
    'div[role="listbox"] [role="option"]',
    '[role="dialog"] [role="option"]',
    'ul[role="listbox"] li',
    '[role="listbox"] [role="option"]',
]
SCHEDULE_TOGGLE_SELECTORS = [
    'input[type="checkbox"][aria-label*="Schedule this post" i]',
    'input[type="checkbox"][aria-label*="排程這則貼文"]',
    '[role="switch"][aria-label*="Schedule this post" i]',
    '[role="switch"][aria-label*="排程這則貼文"]',
    'button[role="switch"]:has-text("Schedule this post")',
    'button[role="switch"]:has-text("排程這則貼文")',
    'label:has-text("Schedule this post")',
    'label:has-text("排程這則貼文")',
    '[role="checkbox"]:has-text("Schedule this post")',
    '[role="checkbox"]:has-text("排程這則貼文")',
    'span:has-text("Schedule this post")',
    'span:has-text("排程這則貼文")',
]
_AT_TOKEN_RE = re.compile(r"@([A-Za-z0-9._]+)")


async def _find_first_visible(root: Page | Locator, selectors: list[str], timeout_ms: int = 4000) -> Locator | None:
    """Returns the first visible locator matching any selector in order."""
    for sel in selectors:
        loc = root.locator(sel).first
        try:
            if await loc.count() > 0 and await loc.is_visible():
                return loc
        except Exception:
            continue
    # Wait briefly on the primary combined selector if initial instant probe missed
    combined = ", ".join(selectors)
    try:
        loc = root.locator(combined).first
        await loc.wait_for(state="visible", timeout=timeout_ms)
        return loc
    except Exception:
        return None


def _button_selectors(labels: list[str]) -> list[str]:
    sels: list[str] = []
    for label in labels:
        sels.append(f'button:has-text("{label}")')
        sels.append(f'[role="button"]:has-text("{label}")')
        sels.append(f'a[aria-label="{label}"]')
        sels.append(f'[aria-label="{label}"]')
        sels.append(f'svg[aria-label="{label}"]')
    return sels


def _exact_button_selectors(labels: list[str]) -> list[str]:
    sels: list[str] = []
    for label in labels:
        sels.append(f'button:text-is("{label}")')
        sels.append(f'[role="button"]:text-is("{label}")')
        sels.append(f'a[aria-label="{label}"]')
        sels.append(f'[aria-label="{label}"]')
    return sels


def _option_matches_handle(raw_text: str, target_handle: str) -> bool:
    """Return True iff option text contains an exact case-insensitive match for @handle."""
    target = target_handle.lstrip("@").strip().lower()
    if not target or not raw_text:
        return False
    text = raw_text.strip()
    at_tokens = [match.group(1).lower() for match in _AT_TOKEN_RE.finditer(text)]
    if at_tokens:
        return target in at_tokens
    lines = [line.strip().lstrip("@").lower() for line in text.splitlines() if line.strip()]
    return target in lines


class InstagramWebAdapter(SocialPlatformAdapter):
    """Drives Instagram Web reliably using CDP + bilingual selectors + human-in-the-loop publishing."""

    platform_name = "instagram"

    def __init__(
        self,
        controller: ChromeCDPController,
        approvals: PublishApprovalStore,
    ) -> None:
        self.controller = controller
        self.approvals = approvals
        self._native_scheduled_tokens: set[str] = set()

    async def check_session(self) -> dict[str, Any]:
        page = await self.controller.connect()
        if "instagram.com" not in (page.url or ""):
            await page.goto(IG_HOME_URL, wait_until="domcontentloaded", timeout=30_000)
            await human_jitter(1.0, 1.8)

        url = page.url.lower()
        body_text = (await page.locator("body").inner_text(timeout=5_000))[:1500].lower()

        # Detect security challenge / 2FA / CAPTCHA — never bypass, always hand off to human!
        if any(marker in url for marker in ["/challenge/", "/two_factor/", "/accounts/suspended"]):
            shot = await self.controller.screenshot("ig_verification")
            return {
                "platform": self.platform_name,
                "status": "human_verification_required",
                "url": page.url,
                "screenshot_path": shot["screenshot_path"],
                "message": (
                    "Instagram requires manual verification or 2FA. "
                    "Please complete verification directly in the visible Chrome window, then retry."
                ),
            }

        # Detect login page
        login_inputs = await page.locator('input[name="username"], input[name="password"]').count()
        if "/accounts/login" in url or login_inputs >= 2:
            shot = await self.controller.screenshot("ig_login")
            return {
                "platform": self.platform_name,
                "status": "login_required",
                "url": page.url,
                "screenshot_path": shot["screenshot_path"],
                "message": (
                    "Instagram is not signed in inside the dedicated Chrome profile. "
                    "Please sign in manually in the visible Chrome window once; your session will persist."
                ),
            }

        # Check authenticated navigation cues
        create_btn = await _find_first_visible(page, _button_selectors(CREATE_LABELS), timeout_ms=3000)
        if create_btn is not None:
            return {
                "platform": self.platform_name,
                "status": "authenticated",
                "url": page.url,
                "message": "Authenticated Instagram session is active.",
            }

        # Fallback: check if login CTA appears
        if "log in" in body_text and "sign up" in body_text:
            return {
                "platform": self.platform_name,
                "status": "login_required",
                "url": page.url,
                "message": "Please sign in to Instagram in the Chrome window.",
            }

        return {
            "platform": self.platform_name,
            "status": "unknown_state",
            "url": page.url,
            "message": "Instagram loaded, but Create navigation was not immediately visible. Try browser_screenshot.",
        }

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        session = await self.check_session()
        if session["status"] != "authenticated":
            return session

        page = await self.controller.connect()
        clamped_limit = max(1, min(limit, 15))
        target_clean = target.strip()

        if target_clean.lower() == "feed":
            if page.url.rstrip("/") != IG_HOME_URL.rstrip("/"):
                await page.goto(IG_HOME_URL, wait_until="domcontentloaded", timeout=30_000)
                await human_jitter(1.2, 2.0)

            posts = await page.evaluate(
                """(limit) => {
                  const articles = Array.from(document.querySelectorAll('article')).slice(0, limit);
                  return articles.map((art, idx) => {
                    const links = Array.from(art.querySelectorAll('a[href*="/p/"], a[href*="/reel/"]'));
                    const postHref = links.length ? links[0].getAttribute('href') : '';
                    const authorEl = art.querySelector('header a');
                    const author = authorEl ? (authorEl.innerText || authorEl.getAttribute('href') || '').trim() : '';
                    const imgs = Array.from(art.querySelectorAll('img')).map(i => i.getAttribute('alt') || '').filter(Boolean);
                    const timeEl = art.querySelector('time');
                    const text = (art.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 320);
                    return {
                      index: idx + 1,
                      author,
                      post_url: postHref ? ('https://www.instagram.com' + postHref) : '',
                      timestamp: timeEl ? (timeEl.getAttribute('datetime') || timeEl.innerText) : '',
                      media_alt: imgs.slice(0, 3),
                      excerpt: text
                    };
                  });
                }""",
                clamped_limit,
            )
            return {
                "platform": self.platform_name,
                "target": "feed",
                "count": len(posts),
                "posts": posts,
            }

        if target_clean.startswith("@") or target_clean.lower().startswith("profile:"):
            handle = target_clean.removeprefix("profile:").lstrip("@").strip("/")
            profile_url = f"https://www.instagram.com/{handle}/"
            await self.controller.navigate(profile_url)
            await human_jitter(1.0, 1.8)
            profile_data = await page.evaluate(
                """(limit) => {
                  const header = document.querySelector('header');
                  const headerText = header ? header.innerText.replace(/\\s+/g, ' ').trim().slice(0, 500) : '';
                  const postLinks = Array.from(document.querySelectorAll('a[href*="/p/"], a[href*="/reel/"]'))
                    .slice(0, limit)
                    .map((a, idx) => {
                      const img = a.querySelector('img');
                      return {
                        index: idx + 1,
                        post_url: 'https://www.instagram.com' + a.getAttribute('href'),
                        alt: img ? (img.getAttribute('alt') || '').slice(0, 200) : ''
                      };
                    });
                  return { header_summary: headerText, posts: postLinks };
                }""",
                clamped_limit,
            )
            return {
                "platform": self.platform_name,
                "target": f"@{handle}",
                "url": page.url,
                **profile_data,
            }

        if "instagram.com/p/" in target_clean or "instagram.com/reel/" in target_clean:
            await self.controller.navigate(target_clean)
            await human_jitter(1.0, 1.8)
            post_detail = await page.evaluate(
                """(limit) => {
                  const main = document.querySelector('main') || document.body;
                  const text = (main.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 1800);
                  const imgs = Array.from(main.querySelectorAll('img')).map(i => i.getAttribute('alt') || '').filter(Boolean);
                  return {
                    content_summary: text,
                    media_alt: imgs.slice(0, 5),
                    requested_comment_limit: limit
                  };
                }""",
                clamped_limit,
            )
            return {
                "platform": self.platform_name,
                "target": target_clean,
                **post_detail,
            }

        raise GuardError(
            "Unsupported target for Instagram social_read. "
            "Use 'feed', '@username', or a full post URL (https://www.instagram.com/p/...)."
        )

    async def _find_matching_mention_option(
        self,
        page: Page,
        dialog: Locator,
        handle: str,
        typeahead_timeout_ms: int,
    ) -> Locator | None:
        """Wait for a mention typeahead popup and return an exact-handle option if found."""
        combined = ", ".join(MENTION_OPTION_SELECTORS)
        popup_visible = False
        try:
            await page.locator(combined).first.wait_for(state="visible", timeout=typeahead_timeout_ms)
            popup_visible = True
        except Exception:
            popup_visible = False

        roots: list[Page | Locator] = [page, dialog]
        if not popup_visible:
            # Quick zero-wait probe on dialog in case a mocked Locator isolates dialog options.
            try:
                if await dialog.locator(combined).count() == 0:
                    return None
            except Exception:
                return None

        for root in roots:
            for sel in MENTION_OPTION_SELECTORS:
                loc = root.locator(sel)
                try:
                    count = await loc.count()
                except Exception:
                    continue
                for idx in range(count):
                    opt = loc.nth(idx)
                    try:
                        if not await opt.is_visible():
                            continue
                        raw_text = (await opt.inner_text()) or ""
                    except Exception:
                        continue
                    if _option_matches_handle(raw_text, handle):
                        return opt
        return None

    async def _type_caption_with_mentions(
        self,
        page: Page,
        dialog: Locator,
        caption: str,
        mention_mode: str = "typeahead",
        typeahead_timeout_ms: int = 1500,
    ) -> tuple[list[str], list[str]]:
        """Type caption text into Lexical editor, optionally binding @mentions via typeahead."""
        if not caption:
            return ([], [])

        segments = segment_caption_for_mentions(caption)
        has_mentions = any(kind == "mention" for kind, _ in segments)
        if mention_mode == "plain" or not has_mentions:
            await page.keyboard.insert_text(caption)
            return ([], extract_caption_mentions(caption))

        resolved_mentions: list[str] = []
        unresolved_mentions: list[str] = []
        for kind, seg in segments:
            if kind == "text":
                await page.keyboard.insert_text(seg)
                continue

            handle = seg
            await page.keyboard.insert_text(handle)
            matched_opt = await self._find_matching_mention_option(
                page=page,
                dialog=dialog,
                handle=handle,
                typeahead_timeout_ms=typeahead_timeout_ms,
            )
            if matched_opt is not None:
                await matched_opt.click()
                resolved_mentions.append(handle)
            else:
                await page.keyboard.press("Escape")
                unresolved_mentions.append(handle)

        return (resolved_mentions, unresolved_mentions)

    async def _configure_ig_native_schedule(
        self,
        page: Page,
        dialog: Locator,
        target_dt: datetime,
    ) -> dict[str, Any]:
        """Expand Advanced settings, enable Schedule this post, and fill target date/time without submitting."""
        adv_btn = await _find_first_visible(
            dialog, _button_selectors(ADVANCED_SETTINGS_LABELS), timeout_ms=2500
        )
        if adv_btn is not None:
            await adv_btn.click()
            await human_jitter(0.4, 0.8)

        schedule_toggle = await _find_first_visible(
            dialog, SCHEDULE_TOGGLE_SELECTORS, timeout_ms=2500
        )
        if schedule_toggle is None:
            shot = await self.controller.screenshot("ig_native_unavailable")
            return {"available": False, "screenshot_path": shot["screenshot_path"]}

        is_checked = False
        try:
            aria_checked = await schedule_toggle.get_attribute("aria-checked")
            if aria_checked is not None:
                is_checked = aria_checked.lower() == "true"
            else:
                is_checked = await schedule_toggle.is_checked()
        except Exception:
            is_checked = False

        if not is_checked:
            await schedule_toggle.click()
            await human_jitter(0.4, 0.8)

        scheduler_cfg = getattr(getattr(self.controller, "cfg", None), "scheduler", None)
        default_tz = getattr(scheduler_cfg, "default_timezone", "Asia/Taipei")
        if target_dt.tzinfo is not None:
            try:
                local_dt = target_dt.astimezone(ZoneInfo(default_tz))
            except Exception:
                local_dt = target_dt
        else:
            local_dt = target_dt

        date_str = local_dt.strftime("%Y-%m-%d")
        time_str = local_dt.strftime("%H:%M")

        date_input = await _find_first_visible(
            dialog,
            [
                'input[type="date"]',
                'input[aria-label*="date" i]',
                'input[aria-label*="日期"]',
            ],
            timeout_ms=2000,
        )
        if date_input is not None:
            await date_input.fill(date_str)

        time_input = await _find_first_visible(
            dialog,
            [
                'input[type="time"]',
                'input[aria-label*="time" i]',
                'input[aria-label*="時間"]',
            ],
            timeout_ms=2000,
        )
        if time_input is not None:
            await time_input.fill(time_str)
        else:
            # Fallback for custom <select> hour/minute pickers if native time input is absent.
            try:
                hour_sel = await _find_first_visible(
                    dialog,
                    ['select[aria-label*="hour" i]', 'select[aria-label*="時"]'],
                    timeout_ms=1000,
                )
                if hour_sel is not None:
                    await hour_sel.select_option(str(local_dt.hour))
                min_sel = await _find_first_visible(
                    dialog,
                    ['select[aria-label*="minute" i]', 'select[aria-label*="分"]'],
                    timeout_ms=1000,
                )
                if min_sel is not None:
                    await min_sel.select_option(f"{local_dt.minute:02d}")
            except Exception:
                pass

        return {"available": True, "scheduled_for": target_dt.isoformat()}

    async def stage_post(
        self,
        media_paths: list[str],
        caption: str,
        aspect_ratio: str = "original",
        alt_text: str | None = None,
        location: str | None = None,
        hashtags: list[str] | None = None,
        hashtag_placement: str = "block",
        mentions: list[str] | None = None,
        mention_mode: str = "typeahead",
        schedule_at: str | None = None,
        schedule_mode: str = "local_queue",
    ) -> dict[str, Any]:
        # 1. Validate/build caption, modes, schedule time, and media files BEFORE touching browser
        built = build_caption(
            caption=caption,
            hashtags=hashtags,
            hashtag_placement=hashtag_placement,
            mentions=mentions,
        )
        final_caption = built.caption

        if mention_mode not in {"typeahead", "plain"}:
            raise GuardError(
                f"Invalid mention_mode {mention_mode!r}; expected 'typeahead' or 'plain'."
            )
        if schedule_mode not in {"local_queue", "ig_native"}:
            raise GuardError(
                f"Invalid schedule_mode {schedule_mode!r}; expected 'local_queue' or 'ig_native'."
            )

        target_dt: datetime | None = None
        if schedule_at is not None and schedule_mode == "ig_native":
            scheduler_cfg = getattr(getattr(self.controller, "cfg", None), "scheduler", None)
            default_tz = getattr(scheduler_cfg, "default_timezone", "Asia/Taipei")
            target_dt = parse_schedule_time(
                schedule_at,
                default_timezone=default_tz,
                mode="ig_native",
            )

        validated_files = self.controller.media_guard.validate_media_paths(media_paths)

        # 2. Ensure authenticated Instagram session
        session = await self.check_session()
        if session["status"] != "authenticated":
            return session

        page = await self.controller.connect()
        if "instagram.com" not in (page.url or ""):
            await page.goto(IG_HOME_URL, wait_until="domcontentloaded", timeout=30_000)
            await human_jitter(1.0, 1.5)

        # 3. Click Create / 建立
        create_btn = await _find_first_visible(page, _button_selectors(CREATE_LABELS), timeout_ms=6000)
        if create_btn is None:
            shot = await self.controller.screenshot("ig_no_create_btn")
            raise GuardError(
                f"Could not find Instagram 'Create / 建立' button. See screenshot: {shot['screenshot_path']}"
            )
        await create_btn.click()
        await human_jitter(0.8, 1.4)

        # 3b. Handle optional submenu ("Post / 貼文" vs "Live video")
        dialog = page.locator('div[role="dialog"]').first
        if await dialog.count() == 0:
            post_item = await _find_first_visible(page, _button_selectors(POST_SUBMENU_LABELS), timeout_ms=3000)
            if post_item is not None:
                await post_item.click()
                await human_jitter(0.8, 1.4)

        await dialog.wait_for(state="visible", timeout=10_000)

        # 4. Inject local media into hidden <input type="file">
        file_input = dialog.locator('input[type="file"]').first
        if await file_input.count() == 0:
            file_input = page.locator('input[type="file"]').first
        if await file_input.count() == 0:
            shot = await self.controller.screenshot("ig_no_file_input")
            raise GuardError(f"Could not locate Instagram file input. Screenshot: {shot['screenshot_path']}")

        await file_input.set_input_files([str(p) for p in validated_files])
        await human_jitter(1.2, 2.0)

        # 5. Optional aspect ratio selection (original | 1:1 | 4:5 | 16:9)
        ratio_key = aspect_ratio.lower().strip()
        if ratio_key in CROP_OPTION_MAP and ratio_key != "1:1":
            crop_btn = await _find_first_visible(dialog, _button_selectors(CROP_BUTTON_LABELS), timeout_ms=3000)
            if crop_btn is not None:
                await crop_btn.click()
                await human_jitter(0.4, 0.8)
                opt_btn = await _find_first_visible(
                    dialog, _button_selectors(CROP_OPTION_MAP[ratio_key]), timeout_ms=2500
                )
                if opt_btn is not None:
                    await opt_btn.click()
                    await human_jitter(0.4, 0.8)

        # 6. Click Next (Crop -> Filter/Edit)
        next_btn_1 = await _find_first_visible(dialog, _button_selectors(NEXT_LABELS), timeout_ms=6000)
        if next_btn_1 is None:
            shot = await self.controller.screenshot("ig_crop_next_missing")
            raise GuardError(f"Could not find first 'Next / 下一步' button. Screenshot: {shot['screenshot_path']}")
        await next_btn_1.click()
        await human_jitter(0.8, 1.4)

        # 7. Click Next (Filter/Edit -> Caption & Details)
        next_btn_2 = await _find_first_visible(dialog, _button_selectors(NEXT_LABELS), timeout_ms=6000)
        if next_btn_2 is not None:
            await next_btn_2.click()
            await human_jitter(0.8, 1.4)

        # 8. Enter caption into Meta Lexical editor using real CDP keyboard.insert_text
        caption_selectors = [
            'div[role="textbox"][aria-label*="caption" i]',
            'div[role="textbox"][aria-label*="說明文字"]',
            'div[contenteditable="true"][role="textbox"]',
            'textarea[aria-label*="caption" i]',
            'textarea[aria-label*="說明文字"]',
        ]
        caption_box = await _find_first_visible(dialog, caption_selectors, timeout_ms=6000)
        if caption_box is None:
            shot = await self.controller.screenshot("ig_caption_missing")
            raise GuardError(f"Could not find caption textbox. Screenshot: {shot['screenshot_path']}")

        await caption_box.click()
        await human_jitter(0.3, 0.6)
        resolved_mentions: list[str] = []
        unresolved_mentions: list[str] = []
        if final_caption:
            resolved_mentions, unresolved_mentions = await self._type_caption_with_mentions(
                page=page,
                dialog=dialog,
                caption=final_caption,
                mention_mode=mention_mode,
            )
            await human_jitter(0.5, 1.0)

        # 9. Optional location input
        if location:
            loc_input = await _find_first_visible(
                dialog,
                ['input[name="creation-location-input"]', 'input[placeholder*="location" i]', 'input[placeholder*="地點"]'],
                timeout_ms=2000,
            )
            if loc_input is not None:
                await loc_input.click()
                await page.keyboard.insert_text(location)
                await human_jitter(0.6, 1.0)

        # 10. Optional Alt Text (Accessibility)
        if alt_text:
            acc_btn = await _find_first_visible(
                dialog, _button_selectors(["Accessibility", "無障礙功能"]), timeout_ms=2000
            )
            if acc_btn is not None:
                await acc_btn.click()
                await human_jitter(0.4, 0.8)
                alt_input = await _find_first_visible(
                    dialog,
                    ['input[placeholder*="alt text" i]', 'input[placeholder*="替代文字"]'],
                    timeout_ms=2000,
                )
                if alt_input is not None:
                    await alt_input.click()
                    await page.keyboard.insert_text(alt_text)
                    await human_jitter(0.3, 0.6)

        # 11. Optional IG native schedule flow (STOP BEFORE SCHEDULE)
        if target_dt is not None:
            native_res = await self._configure_ig_native_schedule(page, dialog, target_dt)
            if not native_res.get("available"):
                return {
                    "platform": self.platform_name,
                    "status": "native_schedule_unavailable",
                    "recommended_schedule_mode": "local_queue",
                    "screenshot_path": native_res["screenshot_path"],
                    "message": (
                        "Instagram native scheduling ('Schedule this post / 排程這則貼文') is unavailable "
                        "for this account (professional/creator account required). "
                        "Retry with schedule_mode='local_queue'."
                    ),
                }

            shot = await self.controller.screenshot("ig_native_schedule_preview")
            staged = self.approvals.register(
                platform=self.platform_name,
                media_paths=[str(p) for p in validated_files],
                caption=final_caption,
                screenshot_path=shot["screenshot_path"],
            )
            self._native_scheduled_tokens.add(staged.token)
            return {
                "platform": self.platform_name,
                "status": "staged_pending_confirmation",
                "confirm_token": staged.token,
                "media_files": staged.media_paths,
                "schedule_mode": "ig_native",
                "schedule_at": native_res.get("scheduled_for", target_dt.isoformat()),
                "resolved_mentions": resolved_mentions,
                "unresolved_mentions": unresolved_mentions,
                "hashtags": built.hashtags,
                "caption_preview": final_caption,
                "screenshot_path": staged.screenshot_path,
                "message": (
                    "Post is staged for Instagram native scheduling and ready for review (NOT scheduled yet). "
                    "Inspect the screenshot and call social_publish_staged(confirm_token) only after user confirmation."
                ),
            }

        # 12. STOP BEFORE SHARE — capture preview screenshot and issue confirmation token
        shot = await self.controller.screenshot("ig_staged_preview")
        staged = self.approvals.register(
            platform=self.platform_name,
            media_paths=[str(p) for p in validated_files],
            caption=final_caption,
            screenshot_path=shot["screenshot_path"],
        )

        return {
            "platform": self.platform_name,
            "status": "staged_pending_confirmation",
            "confirm_token": staged.token,
            "media_files": staged.media_paths,
            "resolved_mentions": resolved_mentions,
            "unresolved_mentions": unresolved_mentions,
            "hashtags": built.hashtags,
            "caption_preview": final_caption,
            "screenshot_path": staged.screenshot_path,
            "message": (
                "Post is staged on Instagram and ready for review (NOT published yet). "
                "Inspect the screenshot and call social_publish_staged(confirm_token) only after user confirmation."
            ),
        }

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        staged = self.approvals.consume(confirm_token)
        is_native_schedule = confirm_token in self._native_scheduled_tokens
        self._native_scheduled_tokens.discard(confirm_token)

        page = await self.controller.connect()
        dialog = page.locator('div[role="dialog"]').first

        if is_native_schedule:
            schedule_selectors = _exact_button_selectors(SCHEDULE_LABELS) + _button_selectors(SCHEDULE_LABELS)
            schedule_btn = await _find_first_visible(dialog, schedule_selectors, timeout_ms=5000)
            if schedule_btn is None:
                shot = await self.controller.screenshot("ig_schedule_missing")
                raise GuardError(
                    f"Staged Instagram dialog or 'Schedule / 排程' button is no longer open. "
                    f"Screenshot: {shot['screenshot_path']}"
                )

            await schedule_btn.click()
            await human_jitter(2.0, 3.5)

            scheduled_selectors = [
                'text=/Your post has been scheduled/i',
                'text=/Your reel has been scheduled/i',
                'text=/Post scheduled/i',
                'text=/已排程你的貼文/',
                'text=/已排程你的連續短片/',
                'text=/已排程貼文/',
            ]
            confirmed = await _find_first_visible(page, scheduled_selectors, timeout_ms=45_000)
            shot = await self.controller.screenshot("ig_scheduled")
            return {
                "platform": staged.platform,
                "status": "scheduled" if confirmed is not None else "schedule_submitted_unverified",
                "schedule_mode": "ig_native",
                "media_files": staged.media_paths,
                "screenshot_path": shot["screenshot_path"],
                "message": (
                    "Instagram post scheduled natively and confirmed!"
                    if confirmed is not None
                    else "Clicked Schedule; please verify completion in the screenshot or Chrome window."
                ),
            }

        share_btn = await _find_first_visible(dialog, _button_selectors(SHARE_LABELS), timeout_ms=5000)
        if share_btn is None:
            shot = await self.controller.screenshot("ig_share_missing")
            raise GuardError(
                f"Staged Instagram dialog or 'Share / 分享' button is no longer open. "
                f"Screenshot: {shot['screenshot_path']}"
            )

        await share_btn.click()
        await human_jitter(2.0, 3.5)

        # Wait for confirmation message (up to 45s for images/videos)
        success_selectors = [
            'text=/Your post has been shared/i',
            'text=/Your reel has been shared/i',
            'text=/已分享你的貼文/',
            'text=/已分享你的連續短片/',
        ]
        confirmed = await _find_first_visible(page, success_selectors, timeout_ms=45_000)
        shot = await self.controller.screenshot("ig_published")
        return {
            "platform": staged.platform,
            "status": "published" if confirmed is not None else "publish_submitted_unverified",
            "media_files": staged.media_paths,
            "screenshot_path": shot["screenshot_path"],
            "message": (
                "Instagram post published and confirmed!"
                if confirmed is not None
                else "Clicked Share; please verify completion in the screenshot or Chrome window."
            ),
        }
