"""Instagram Web deterministic adapter built over Chrome CDP."""

from __future__ import annotations

import asyncio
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
    validate_and_normalize_mention,
)

IG_HOME_URL = "https://www.instagram.com/"

# Multilingual (English + Traditional Chinese + Japanese) ARIA & button labels for Instagram Web.
CREATE_LABELS = ["New post", "Create", "新貼文", "建立", "作成", "新規投稿", "新しい投稿"]
# Exact Japanese sidebar selectors to avoid loose has-text("投稿") matching "再投稿" / "投稿をシェア".
JA_CREATE_SELECTORS = [
    'a[aria-label="投稿"]',
    '[role="link"][aria-label="投稿"]',
    '[role="link"]:has(svg[aria-label="投稿"])',
    'svg[aria-label="投稿"]',
]
POST_SUBMENU_LABELS = ["Post", "貼文", "投稿"]
NEXT_LABELS = ["Next", "下一步", "次へ"]
SHARE_LABELS = ["Share", "分享", "シェア"]
SCHEDULE_LABELS = ["Schedule", "排程", "スケジュール", "予約投稿"]
ADVANCED_SETTINGS_LABELS = ["Advanced settings", "進階設定", "詳細設定"]
CROP_BUTTON_LABELS = ["Select crop", "選擇裁切比例", "裁切", "切り抜きを選択", "サイズを選択"]
CROP_OPTION_MAP: dict[str, list[str]] = {
    "original": ["Original", "原圖", "原始尺寸", "元のサイズ", "オリジナル"],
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
COLLABORATOR_BUTTON_LABELS = [
    "Add collaborators",
    "Invite collaborator",
    "Invite collaborators",
    "共同投稿者",
    "コラボレーターを招待",
    "コラボレーター",
    "新增協作者",
    "邀請協作者",
]
TAG_PEOPLE_BUTTON_LABELS = [
    "Tag people",
    "タグ付け",
    "標註用戶",
    "標註人物",
]
COLLABORATOR_INPUT_SELECTORS = [
    'input[placeholder*="collaborator" i]',
    'input[aria-label*="collaborator" i]',
    'input[placeholder*="Search" i]',
    'input[aria-label*="Search" i]',
    'input[placeholder*="コラボレーター"]',
    'input[aria-label*="コラボレーター"]',
    'input[placeholder*="共同投稿者"]',
    'input[aria-label*="共同投稿者"]',
    'input[placeholder*="協作者"]',
    'input[aria-label*="協作者"]',
    'input[placeholder*="検索"]',
    'input[placeholder*="搜尋"]',
]
COLLABORATOR_DONE_LABELS = ["Done", "完了", "完成"]
TAG_SEARCH_PLACEHOLDERS = [
    "Search",
    "搜尋",
    "検索",
    "Tag people",
    "標註人名",
    "人をタグ付け",
]
CAROUSEL_NEXT_LABELS = ["Next", "下一張", "次へ"]
SEARCH_NAV_LABELS = ["Search", "搜尋", "検索"]
JA_SEARCH_NAV_SELECTORS = [
    'a[aria-label="検索"]',
    '[role="link"][aria-label="検索"]',
    '[role="link"]:has(svg[aria-label="検索"])',
    'svg[aria-label="検索"]',
]
TAG_SEARCH_INPUT_SELECTORS = [
    *[f'input[placeholder*="{p}" i]' for p in TAG_SEARCH_PLACEHOLDERS],
    *[f'input[aria-label*="{p}" i]' for p in TAG_SEARCH_PLACEHOLDERS],
    'input[type="search"]',
]
GLOBAL_SEARCH_INPUT_SELECTORS = [
    'input[aria-label*="Search input" i]',
    'input[aria-label*="搜尋輸入"]',
    'input[aria-label*="検索入力"]',
    'input[aria-label*="検索語句"]',
    *[f'input[placeholder*="{p}" i]' for p in SEARCH_NAV_LABELS],
    *[f'input[aria-label*="{p}" i]' for p in SEARCH_NAV_LABELS],
    'input[type="search"]',
]
PHOTO_TAG_OPTION_SELECTORS = [
    *MENTION_OPTION_SELECTORS,
    'div[role="dialog"] ul li button',
    'div[role="dialog"] ul li',
    '[role="menu"] [role="menuitem"]',
]
_TAG_DISALLOWED_MARKERS = (
    "can't be tagged",
    "cannot be tagged",
    "doesn't allow tags",
    "無法標註",
    "無法被標註",
    "タグ付けできません",
)
_IG_RESERVED_PATHS = {
    "",
    "explore",
    "reels",
    "direct",
    "accounts",
    "stories",
    "p",
    "reel",
    "tv",
    "about",
    "legal",
    "developer",
    "api",
    "directory",
    "notifications",
    "activity",
    "create",
    "emails",
    "session",
}
_IG_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
SCHEDULE_TOGGLE_SELECTORS = [
    'input[type="checkbox"][aria-label*="Schedule this post" i]',
    'input[type="checkbox"][aria-label*="排程這則貼文"]',
    'input[type="checkbox"][aria-label*="この投稿を予約する"]',
    '[role="switch"][aria-label*="Schedule this post" i]',
    '[role="switch"][aria-label*="排程這則貼文"]',
    '[role="switch"][aria-label*="この投稿を予約する"]',
    'button[role="switch"]:has-text("Schedule this post")',
    'button[role="switch"]:has-text("排程這則貼文")',
    'button[role="switch"]:has-text("この投稿を予約する")',
    'button[role="switch"]:has-text("日時指定")',
    'label:has-text("Schedule this post")',
    'label:has-text("排程這則貼文")',
    'label:has-text("この投稿を予約する")',
    'label:has-text("日時指定")',
    '[role="checkbox"]:has-text("Schedule this post")',
    '[role="checkbox"]:has-text("排程這則貼文")',
    '[role="checkbox"]:has-text("この投稿を予約する")',
    'span:has-text("Schedule this post")',
    'span:has-text("排程這則貼文")',
    'span:has-text("この投稿を予約する")',
    'span:has-text("日時指定")',
    'span:has-text("投稿を予約")',
]
_PROFILE_NOT_FOUND_MARKERS = (
    "sorry, this page isn't available",
    "page isn't available",
    "profile isn't available",
    "このページはご利用いただけません",
    "リンクに問題があるか、ページが削除された可能性があります",
    "很抱歉，此頁面無法使用",
    "此頁面無法使用",
)
_AT_TOKEN_RE = re.compile(r"@([A-Za-z0-9._]+)")


async def _dismiss_benign_notification_dialog(page: Page) -> bool:
    """Dismiss only IG's benign browser notification prompt (EN/ZH-TW/JA); never touches auth/2FA."""
    try:
        dialog = page.locator('div[role="dialog"]').first
        if await dialog.count() == 0 or not await dialog.is_visible():
            return False
        text = (await dialog.inner_text() or "").strip()
    except Exception:
        return False
    markers = ("Turn on Notifications", "開啟通知", "お知らせをオンにする")
    if not any(m in text for m in markers):
        return False
    for label in ("Not Now", "稍後再說", "後で"):
        try:
            btn = dialog.locator(f'button:text-is("{label}")').first
            if await btn.count() > 0 and await btn.is_visible():
                await btn.click(timeout=3000)
                await human_jitter(0.2, 0.4)
                return True
        except Exception:
            continue
    return False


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


def _submenu_post_selectors(labels: list[str]) -> list[str]:
    """Return scoped exact submenu selectors excluding sidebar nav icons and loose feed matches."""
    sels: list[str] = []
    for label in labels:
        sels.extend(
            [
                f'[role="menu"] [role="menuitem"]:text-is("{label}")',
                f'[role="menu"] [role="menuitem"][aria-label="{label}"]',
                f'[role="menu"] [role="menuitem"]:has(span:text-is("{label}"))',
                f'[role="menu"] a[aria-label="{label}"]',
                f'[role="menu"] [role="link"]:text-is("{label}")',
                f'[role="menu"] button:text-is("{label}")',
                f'[role="menu"] span:text-is("{label}")',
                f'[role="menuitem"]:text-is("{label}")',
                f'[role="menuitem"][aria-label="{label}"]',
                f'[role="menuitem"]:has(span:text-is("{label}"))',
                f'[role="dialog"] [role="menuitem"]:text-is("{label}")',
                f'[role="dialog"] button:text-is("{label}")',
                f'[role="dialog"] [role="button"]:text-is("{label}")',
                f'[role="dialog"] a:text-is("{label}")',
                f'button:not(nav button):text-is("{label}")',
                f'[role="button"]:not(nav [role="button"]):text-is("{label}")',
            ]
        )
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


def _normalize_photo_tag_handles(
    photo_tag_handles: list[str] | None,
    max_tags: int = 20,
) -> list[str]:
    """Validate, strip leading '@', case-insensitively dedupe preserving order, and enforce max_tags."""
    if not photo_tag_handles:
        return []
    seen: set[str] = set()
    deduped: list[str] = []
    for raw in photo_tag_handles:
        normalized = validate_and_normalize_mention(raw).lstrip("@")
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(normalized)
    if len(deduped) > max_tags:
        raise GuardError(
            f"Too many photo_tag_handles ({len(deduped)}); maximum allowed is {max_tags}."
        )
    return deduped


def _score_search_candidate(
    query: str,
    handle: str,
    display_name: str,
    subtitle: str,
    rank: int,
) -> float:
    """Compute a deterministic relevance score in [0.1, 1.0] for an IG search candidate."""
    q = query.strip().lstrip("@").lower()
    h = handle.strip().lstrip("@").lower()
    d = display_name.strip().lower()
    s = subtitle.strip().lower()
    if not q:
        return 0.5
    if h == q:
        return 1.0
    if h.startswith(q) or (d and d == q):
        return 0.9
    if q in h or (d and q in d):
        return 0.75
    if s and q in s:
        return 0.6
    return round(max(0.1, 0.5 - rank * 0.05), 3)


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
        create_btn = await _find_first_visible(
            page, _button_selectors(CREATE_LABELS) + JA_CREATE_SELECTORS, timeout_ms=3000
        )
        if create_btn is not None:
            return {
                "platform": self.platform_name,
                "status": "authenticated",
                "url": page.url,
                "message": "Authenticated Instagram session is active.",
            }

        # Fallback: check if login CTA appears (EN, JA, ZH-TW)
        if (
            ("log in" in body_text and "sign up" in body_text)
            or ("ログイン" in body_text and "登録する" in body_text)
            or ("登入" in body_text and "註冊" in body_text)
        ):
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
                  const bodyText = (document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').trim().slice(0, 800);
                  const rawHeaderLines = header
                    ? (header.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean)
                    : [];
                  let displayName = '';
                  const titleStr = document.title || '';
                  const titleMatch = titleStr.match(/^(.+?)\\s*\\(@[^)]+\\)/);
                  if (titleMatch && titleMatch[1]) {
                    displayName = titleMatch[1].trim();
                  }
                  if (!displayName && header) {
                    const h1 = header.querySelector('h1');
                    if (h1 && h1.innerText) {
                      displayName = h1.innerText.trim();
                    }
                  }
                  if (!displayName && rawHeaderLines.length > 0) {
                    displayName = rawHeaderLines[0].slice(0, 120);
                  }
                  const bioSummary = rawHeaderLines
                    .filter(line => line !== displayName)
                    .join(' ')
                    .replace(/\\s+/g, ' ')
                    .trim()
                    .slice(0, 300);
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
                  const notFoundMarkers = [
                    "sorry, this page isn't available",
                    "page isn't available",
                    "profile isn't available",
                    "このページはご利用いただけません",
                    "リンクに問題があるか、ページが削除された可能性があります",
                    "很抱歉，此頁面無法使用",
                    "此頁面無法使用",
                  ];
                  const combinedLower = `${headerText} ${bodyText} ${titleStr}`.toLowerCase();
                  const isNotFound = notFoundMarkers.some(m => combinedLower.includes(m));
                  const profileExists = !isNotFound && (Boolean(headerText) || postLinks.length > 0);
                  return {
                    profile_exists: profileExists,
                    not_found: isNotFound,
                    display_name: isNotFound ? '' : displayName,
                    bio_summary: isNotFound ? '' : bioSummary,
                    body_excerpt: bodyText,
                    header_summary: headerText,
                    posts: postLinks,
                  };
                }""",
                clamped_limit,
            )
            raw_data = profile_data if isinstance(profile_data, dict) else {}
            header_summary = str(raw_data.get("header_summary") or "").strip()
            body_excerpt = str(raw_data.get("body_excerpt") or "").strip()
            display_name = str(raw_data.get("display_name") or "").strip()
            bio_summary = str(raw_data.get("bio_summary") or "").strip()
            posts = raw_data.get("posts")
            if not isinstance(posts, list):
                posts = []

            combined_lower = f"{header_summary} {body_excerpt}".lower()
            detected_not_found = (
                raw_data.get("not_found") is True
                or raw_data.get("profile_exists") is False
                or any(marker in combined_lower for marker in _PROFILE_NOT_FOUND_MARKERS)
            )
            if detected_not_found:
                profile_exists = False
                not_found = True
                display_name = ""
                bio_summary = ""
            else:
                not_found = False
                if "profile_exists" in raw_data:
                    profile_exists = bool(raw_data["profile_exists"])
                else:
                    profile_exists = bool(header_summary or display_name or posts)
                if not display_name and header_summary:
                    display_name = header_summary.splitlines()[0].strip()[:120]
                if not bio_summary and header_summary:
                    bio_summary = header_summary[:300]

            return {
                "platform": self.platform_name,
                "target": f"@{handle}",
                "url": page.url,
                "profile_exists": profile_exists,
                "not_found": not_found,
                "display_name": display_name,
                "bio_summary": bio_summary,
                "body_excerpt": body_excerpt,
                "header_summary": header_summary,
                "posts": posts,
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
                'input[aria-label*="時刻"]',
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

    async def _configure_collaborator(
        self,
        page: Page,
        dialog: Locator,
        collaborator: str,
    ) -> str:
        """Invite a collaborator by exact handle match (<=1.5s), or return 'manual_required'."""
        handle = validate_and_normalize_mention(collaborator).lstrip("@")

        collab_btn = await _find_first_visible(
            dialog, _button_selectors(COLLABORATOR_BUTTON_LABELS), timeout_ms=1500
        )
        opened_tag_people = False
        if collab_btn is None:
            tag_btn = await _find_first_visible(
                dialog, _button_selectors(TAG_PEOPLE_BUTTON_LABELS), timeout_ms=1200
            )
            if tag_btn is not None:
                opened_tag_people = True
                await tag_btn.click()
                await human_jitter(0.3, 0.6)
                collab_btn = await _find_first_visible(
                    dialog, _button_selectors(COLLABORATOR_BUTTON_LABELS), timeout_ms=1500
                )
                if collab_btn is None:
                    collab_btn = await _find_first_visible(
                        page, _button_selectors(COLLABORATOR_BUTTON_LABELS), timeout_ms=1000
                    )

        if collab_btn is None:
            if opened_tag_people:
                await page.keyboard.press("Escape")
            return "manual_required"

        await collab_btn.click()
        await human_jitter(0.3, 0.6)

        search_input = await _find_first_visible(
            dialog, COLLABORATOR_INPUT_SELECTORS, timeout_ms=1500
        )
        if search_input is None:
            search_input = await _find_first_visible(
                page, COLLABORATOR_INPUT_SELECTORS, timeout_ms=1000
            )
        if search_input is None:
            await page.keyboard.press("Escape")
            return "manual_required"

        await search_input.click()
        await page.keyboard.insert_text(handle)

        matched_opt = await self._find_matching_mention_option(
            page=page,
            dialog=dialog,
            handle=handle,
            typeahead_timeout_ms=1500,
        )
        if matched_opt is None:
            await page.keyboard.press("Escape")
            return "manual_required"

        await matched_opt.click()
        await human_jitter(0.3, 0.6)
        done_selectors = _exact_button_selectors(COLLABORATOR_DONE_LABELS) + _button_selectors(
            COLLABORATOR_DONE_LABELS
        )
        done_btn = await _find_first_visible(dialog, done_selectors, timeout_ms=1000)
        if done_btn is None:
            done_btn = await _find_first_visible(page, done_selectors, timeout_ms=500)
        if done_btn is not None:
            await done_btn.click()
            await human_jitter(0.3, 0.6)
        return "invited"

    async def _safe_escape(self, page: Page) -> None:
        """Press Escape defensively to close any inline popup without risking navigation or Share click."""
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass

    async def _find_matching_photo_tag_option(
        self,
        page: Page,
        dialog: Locator,
        handle: str,
        timeout_ms: int = 2000,
    ) -> tuple[Locator | None, bool]:
        """Wait for inline photo-tag popup options and return (exact_match_locator, disallowed)."""
        combined = ", ".join(PHOTO_TAG_OPTION_SELECTORS)
        popup_visible = False
        try:
            await page.locator(combined).first.wait_for(state="visible", timeout=timeout_ms)
            popup_visible = True
        except Exception:
            popup_visible = False

        if not popup_visible:
            try:
                if await dialog.locator(combined).count() == 0:
                    return (None, False)
            except Exception:
                return (None, False)

        forbidden_texts = {lbl.strip().lower() for lbl in (SHARE_LABELS + SCHEDULE_LABELS)}
        for root in (dialog, page):
            for sel in PHOTO_TAG_OPTION_SELECTORS:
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
                    cleaned_lower = raw_text.strip().lower()
                    if not cleaned_lower or cleaned_lower in forbidden_texts:
                        continue
                    if _option_matches_handle(raw_text, handle):
                        if any(marker in cleaned_lower for marker in _TAG_DISALLOWED_MARKERS):
                            return (None, True)
                        return (opt, False)
        return (None, False)

    async def _click_preview_center(self, page: Page, dialog: Locator) -> bool:
        """Click the center (50%, 50%) of the preview image inside the Caption & Details dialog."""
        preview_candidates = [
            dialog.locator("img").first,
            dialog.locator('[role="presentation"] img, canvas, video').first,
        ]
        preview: Locator | None = None
        for cand in preview_candidates:
            try:
                if await cand.count() > 0 and await cand.is_visible():
                    preview = cand
                    break
            except Exception:
                continue
        if preview is None:
            return False

        try:
            bbox = await preview.bounding_box()
        except Exception:
            bbox = None

        try:
            if (
                isinstance(bbox, dict)
                and bbox.get("width", 0) > 0
                and bbox.get("height", 0) > 0
                and hasattr(page, "mouse")
                and hasattr(page.mouse, "click")
            ):
                cx = float(bbox["x"]) + float(bbox["width"]) / 2.0
                cy = float(bbox["y"]) + float(bbox["height"]) / 2.0
                await page.mouse.click(cx, cy)
            else:
                await preview.click()
            return True
        except Exception:
            return False

    async def _apply_photo_tags(
        self,
        page: Page,
        dialog: Locator,
        handles: list[str],
        scope: str = "first",
        slide_count: int = 1,
        timeout_ms: int = 2000,
    ) -> dict[str, Any]:
        """Tag people on the preview image(s) by exact handle match; never raises or clicks Share."""
        if not handles:
            return {
                "photo_tag_status": "skipped",
                "tagged_handles": [],
                "manual_required_handles": [],
            }

        slides_to_tag = max(1, int(slide_count)) if scope == "all" else 1
        tagged_handles: list[str] = []
        manual_required_handles: list[str] = []

        def _record_tagged(h: str) -> None:
            if h.lower() not in {x.lower() for x in tagged_handles}:
                tagged_handles.append(h)

        def _record_manual(h: str) -> None:
            if h.lower() not in {x.lower() for x in manual_required_handles}:
                manual_required_handles.append(h)

        carousel_next_selectors = [
            *[f'button[aria-label="{lbl}"]' for lbl in CAROUSEL_NEXT_LABELS],
            *[f'[role="button"][aria-label="{lbl}"]' for lbl in CAROUSEL_NEXT_LABELS],
            *[f'svg[aria-label="{lbl}"]' for lbl in CAROUSEL_NEXT_LABELS],
            *_exact_button_selectors(CAROUSEL_NEXT_LABELS),
        ]

        try:
            for slide_idx in range(slides_to_tag):
                for handle in handles:
                    clicked_preview = await self._click_preview_center(page, dialog)
                    if not clicked_preview:
                        await self._safe_escape(page)
                        _record_manual(handle)
                        continue

                    await human_jitter(0.2, 0.4)
                    search_input = await _find_first_visible(
                        dialog, TAG_SEARCH_INPUT_SELECTORS, timeout_ms=timeout_ms
                    )
                    if search_input is None:
                        search_input = await _find_first_visible(
                            page, TAG_SEARCH_INPUT_SELECTORS, timeout_ms=min(500, timeout_ms)
                        )
                    if search_input is None:
                        await self._safe_escape(page)
                        _record_manual(handle)
                        continue

                    try:
                        await search_input.click()
                        try:
                            await search_input.fill("")
                        except Exception:
                            pass
                        await page.keyboard.insert_text(handle)
                    except Exception:
                        await self._safe_escape(page)
                        _record_manual(handle)
                        continue

                    matched_opt, disallowed = await self._find_matching_photo_tag_option(
                        page=page,
                        dialog=dialog,
                        handle=handle,
                        timeout_ms=timeout_ms,
                    )
                    if disallowed or matched_opt is None:
                        await self._safe_escape(page)
                        _record_manual(handle)
                        continue

                    try:
                        await matched_opt.click()
                        await human_jitter(0.2, 0.4)
                        _record_tagged(handle)
                    except Exception:
                        await self._safe_escape(page)
                        _record_manual(handle)

                if slide_idx < slides_to_tag - 1:
                    next_arrow = await _find_first_visible(
                        dialog, carousel_next_selectors, timeout_ms=1000
                    )
                    if next_arrow is None:
                        break
                    try:
                        await next_arrow.click()
                        await human_jitter(0.3, 0.6)
                    except Exception:
                        break
        except Exception:
            await self._safe_escape(page)
            for handle in handles:
                if handle.lower() not in {x.lower() for x in tagged_handles}:
                    _record_manual(handle)

        if tagged_handles and not manual_required_handles:
            status = "tagged"
        elif tagged_handles and manual_required_handles:
            status = "partial"
        elif manual_required_handles:
            status = "manual_required"
        else:
            status = "skipped"

        return {
            "photo_tag_status": status,
            "tagged_handles": tagged_handles,
            "manual_required_handles": manual_required_handles,
        }

    async def search_accounts(
        self,
        query: str,
        limit: int = 5,
        timeout_ms: int = 4000,
    ) -> dict[str, Any]:
        """Search Instagram Web accounts using EN/ZH-TW/JA search drawer and return Top-N candidates."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return {
                "platform": self.platform_name,
                "query": "",
                "search_status": "empty_query",
                "candidates": [],
                "count": 0,
            }

        clamped_limit = max(1, min(int(limit), 10))

        session = await self.check_session()
        if session.get("status") != "authenticated":
            status = str(session.get("status") or "login_required")
            res: dict[str, Any] = {
                "platform": self.platform_name,
                "query": cleaned_query,
                "search_status": status,
                "candidates": [],
                "count": 0,
                "message": session.get(
                    "message",
                    "Instagram authentication or manual verification is required before searching.",
                ),
            }
            if "screenshot_path" in session:
                res["screenshot_path"] = session["screenshot_path"]
            return res

        page = await self.controller.connect()
        if "instagram.com" not in (page.url or ""):
            await page.goto(IG_HOME_URL, wait_until="domcontentloaded", timeout=30_000)
            await human_jitter(0.6, 1.0)

        # Open global Search drawer if input is not already visible
        search_input = await _find_first_visible(
            page, GLOBAL_SEARCH_INPUT_SELECTORS, timeout_ms=500
        )
        if search_input is None:
            search_nav = await _find_first_visible(
                page,
                JA_SEARCH_NAV_SELECTORS + _button_selectors(SEARCH_NAV_LABELS),
                timeout_ms=min(timeout_ms, 2500),
            )
            if search_nav is None:
                return {
                    "platform": self.platform_name,
                    "query": cleaned_query,
                    "search_status": "timeout",
                    "candidates": [],
                    "count": 0,
                }
            await _dismiss_benign_notification_dialog(page)
            try:
                await search_nav.click(timeout=5000)
            except TypeError:
                await search_nav.click()
            await human_jitter(0.3, 0.6)
            search_input = await _find_first_visible(
                page, GLOBAL_SEARCH_INPUT_SELECTORS, timeout_ms=min(timeout_ms, 2500)
            )
            if search_input is None:
                return {
                    "platform": self.platform_name,
                    "query": cleaned_query,
                    "search_status": "timeout",
                    "candidates": [],
                    "count": 0,
                }

        try:
            await search_input.click(timeout=1500)
        except TypeError:
            await search_input.click()
        except Exception:
            try:
                await search_input.focus()
            except Exception:
                await search_input.click(force=True)
        try:
            await search_input.fill(cleaned_query)
        except Exception:
            await page.keyboard.insert_text(cleaned_query)
        await human_jitter(0.4, 0.8)

        # Wait briefly for candidate links or no-results indicator up to timeout_ms
        result_probe_selectors = [
            'a[role="link"][href^="/"]',
            '[role="listbox"] [role="option"]',
            'text=/No results found/i',
            'text=/找不到結果/',
            'text=/検索結果はありません/',
        ]
        probe_timed_out = False
        try:
            await page.locator(", ".join(result_probe_selectors)).first.wait_for(
                state="visible", timeout=timeout_ms
            )
        except Exception:
            probe_timed_out = True

        raw_eval: Any = None
        try:
            raw_eval = await asyncio.wait_for(
                page.evaluate(
                    """(limit) => {
                      const reserved = new Set([
                        '', 'explore', 'reels', 'direct', 'accounts', 'stories',
                        'p', 'reel', 'tv', 'about', 'legal', 'developer', 'api',
                        'directory', 'notifications', 'activity', 'create', 'emails', 'session'
                      ]);
                      const input = document.querySelector(
                        'input[aria-label*="Search" i], input[aria-label*="搜尋"], input[aria-label*="検索"], ' +
                        'input[placeholder*="Search" i], input[placeholder*="搜尋"], input[placeholder*="検索"], input[type="search"]'
                      );
                      let root = input;
                      for (let i = 0; i < 6 && root && root.parentElement && root.parentElement !== document.body; i++) {
                        root = root.parentElement;
                        if (root.querySelectorAll('a[href^="/"]').length > 0) break;
                      }
                      const container = root || document;
                      const links = Array.from(container.querySelectorAll('a[href^="/"]'));
                      const seen = new Set();
                      const out = [];
                      for (const a of links) {
                        const href = (a.getAttribute('href') || '').trim();
                        const parts = href.split('/').filter(Boolean);
                        if (parts.length !== 1) continue;
                        const handle = parts[0];
                        const key = handle.toLowerCase();
                        if (reserved.has(key) || seen.has(key)) continue;
                        if (!/^[A-Za-z0-9._]{1,30}$/.test(handle)) continue;
                        seen.add(key);
                        const lines = (a.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean);
                        const displayName = lines.find(l => l.replace(/^@/, '').toLowerCase() !== key) || handle;
                        const subtitle = lines.filter(l => l !== displayName && l.replace(/^@/, '').toLowerCase() !== key).join(' · ');
                        out.push({ handle, display_name: displayName, subtitle });
                        if (out.length >= limit * 2) break;
                      }
                      return out;
                    }""",
                    clamped_limit,
                ),
                timeout=max(0.5, timeout_ms / 1000.0),
            )
        except (TimeoutError, asyncio.TimeoutError):
            return {
                "platform": self.platform_name,
                "query": cleaned_query,
                "search_status": "timeout",
                "candidates": [],
                "count": 0,
            }
        except Exception as exc:
            if "timeout" in str(exc).lower() or type(exc).__name__ == "TimeoutError":
                return {
                    "platform": self.platform_name,
                    "query": cleaned_query,
                    "search_status": "timeout",
                    "candidates": [],
                    "count": 0,
                }
            raw_eval = None

        raw_items: list[dict[str, Any]] | None = None
        if isinstance(raw_eval, list):
            raw_items = [item for item in raw_eval if isinstance(item, dict)]
        elif isinstance(raw_eval, dict) and isinstance(raw_eval.get("candidates"), list):
            raw_items = [item for item in raw_eval["candidates"] if isinstance(item, dict)]

        candidates: list[dict[str, Any]] = []
        seen_handles: set[str] = set()
        if raw_items is not None:
            for idx, item in enumerate(raw_items):
                raw_handle = str(item.get("handle") or "").strip().lstrip("@").strip("/")
                key = raw_handle.lower()
                if (
                    not raw_handle
                    or key in _IG_RESERVED_PATHS
                    or key in seen_handles
                    or not _IG_HANDLE_RE.match(raw_handle)
                ):
                    continue
                seen_handles.add(key)
                display_name = str(item.get("display_name") or "").strip()
                subtitle = str(item.get("subtitle") or "").strip()
                score = item.get("match_score")
                if not isinstance(score, (int, float)):
                    score = _score_search_candidate(
                        cleaned_query, raw_handle, display_name, subtitle, idx
                    )
                candidates.append(
                    {
                        "handle": raw_handle,
                        "display_name": display_name,
                        "subtitle": subtitle,
                        "source": "ig_search",
                        "match_score": float(score),
                    }
                )
                if len(candidates) >= clamped_limit:
                    break

        if not candidates:
            status = "timeout" if (probe_timed_out and raw_items is None) else "no_results"
            return {
                "platform": self.platform_name,
                "query": cleaned_query,
                "search_status": status,
                "candidates": [],
                "count": 0,
            }

        return {
            "platform": self.platform_name,
            "query": cleaned_query,
            "search_status": "ok",
            "candidates": candidates,
            "count": len(candidates),
        }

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
        collaborator: str | None = None,
        photo_tag_handles: list[str] | None = None,
        photo_tag_scope: str = "first",
    ) -> dict[str, Any]:
        # 1. Validate/build caption, modes, collaborator, photo tags, schedule time, and media files BEFORE touching browser
        built = build_caption(
            caption=caption,
            hashtags=hashtags,
            hashtag_placement=hashtag_placement,
            mentions=mentions,
        )
        final_caption = built.caption

        normalized_collab: str | None = None
        if collaborator is not None:
            normalized_collab = validate_and_normalize_mention(collaborator)

        if mention_mode not in {"typeahead", "plain"}:
            raise GuardError(
                f"Invalid mention_mode {mention_mode!r}; expected 'typeahead' or 'plain'."
            )
        if schedule_mode not in {"local_queue", "ig_native"}:
            raise GuardError(
                f"Invalid schedule_mode {schedule_mode!r}; expected 'local_queue' or 'ig_native'."
            )
        if photo_tag_scope not in {"first", "all"}:
            raise GuardError(
                f"Invalid photo_tag_scope {photo_tag_scope!r}; expected 'first' or 'all'."
            )

        social_cfg = getattr(getattr(self.controller, "cfg", None), "social", None)
        max_photo_tags = int(getattr(social_cfg, "max_photo_tags", 20))
        normalized_photo_tags = _normalize_photo_tag_handles(
            photo_tag_handles, max_tags=max_photo_tags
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

        # 3. Click Create / 建立 / JA exact sidebar 投稿 icon
        create_btn = await _find_first_visible(
            page, _button_selectors(CREATE_LABELS) + JA_CREATE_SELECTORS, timeout_ms=6000
        )
        if create_btn is None:
            shot = await self.controller.screenshot("ig_no_create_btn")
            raise GuardError(
                f"Could not find Instagram 'Create / 建立' button. See screenshot: {shot['screenshot_path']}"
            )
        await create_btn.click()
        await human_jitter(0.8, 1.4)

        # 3b. Dual-branch handling: direct dialog vs scoped submenu ("Post / 貼文 / 投稿")
        dialog = page.locator('div[role="dialog"]').first
        dialog_open = False
        try:
            if await dialog.count() > 0 and await dialog.is_visible():
                dialog_open = True
            else:
                await dialog.wait_for(state="visible", timeout=800)
                dialog_open = True
        except Exception:
            dialog_open = False

        if not dialog_open:
            post_item = await _find_first_visible(
                page, _submenu_post_selectors(POST_SUBMENU_LABELS), timeout_ms=3000
            )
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
            'div[role="textbox"][aria-label*="キャプションを入力"]',
            'div[role="textbox"][aria-label*="キャプション"]',
            'div[contenteditable="true"][role="textbox"]',
            'textarea[aria-label*="caption" i]',
            'textarea[aria-label*="說明文字"]',
            'textarea[aria-label*="キャプション"]',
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
                [
                    'input[name="creation-location-input"]',
                    'input[placeholder*="location" i]',
                    'input[placeholder*="地點"]',
                    'input[placeholder*="場所"]',
                    'input[aria-label*="場所"]',
                ],
                timeout_ms=2000,
            )
            if loc_input is not None:
                await loc_input.click()
                await page.keyboard.insert_text(location)
                await human_jitter(0.6, 1.0)

        # 10. Optional Alt Text (Accessibility)
        if alt_text:
            acc_btn = await _find_first_visible(
                dialog, _button_selectors(["Accessibility", "無障礙功能", "アクセシビリティ"]), timeout_ms=2000
            )
            if acc_btn is not None:
                await acc_btn.click()
                await human_jitter(0.4, 0.8)
                alt_input = await _find_first_visible(
                    dialog,
                    [
                        'input[placeholder*="alt text" i]',
                        'input[placeholder*="替代文字"]',
                        'input[placeholder*="代替テキスト"]',
                        'input[aria-label*="代替テキスト"]',
                    ],
                    timeout_ms=2000,
                )
                if alt_input is not None:
                    await alt_input.click()
                    await page.keyboard.insert_text(alt_text)
                    await human_jitter(0.3, 0.6)

        # 10b. Optional Collaborator invite
        collab_status: str | None = None
        if normalized_collab is not None:
            collab_status = await self._configure_collaborator(
                page=page,
                dialog=dialog,
                collaborator=normalized_collab,
            )

        # 10c. Optional Photo Auto-Tagging (BEFORE preview screenshot)
        photo_tag_result = await self._apply_photo_tags(
            page=page,
            dialog=dialog,
            handles=normalized_photo_tags,
            scope=photo_tag_scope,
            slide_count=len(validated_files),
        )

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
            res: dict[str, Any] = {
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
                "photo_tag_status": photo_tag_result["photo_tag_status"],
                "tagged_handles": photo_tag_result["tagged_handles"],
                "manual_required_handles": photo_tag_result["manual_required_handles"],
                "photo_tag_scope": photo_tag_scope,
                "screenshot_path": staged.screenshot_path,
                "message": (
                    "Post is staged for Instagram native scheduling and ready for review (NOT scheduled yet). "
                    "Inspect the screenshot and call social_publish_staged(confirm_token) only after user confirmation."
                ),
            }
            if normalized_collab is not None:
                res["collaborator"] = normalized_collab
                res["collaborator_status"] = collab_status
            return res

        # 12. STOP BEFORE SHARE — capture preview screenshot and issue confirmation token
        shot = await self.controller.screenshot("ig_staged_preview")
        staged = self.approvals.register(
            platform=self.platform_name,
            media_paths=[str(p) for p in validated_files],
            caption=final_caption,
            screenshot_path=shot["screenshot_path"],
        )

        res = {
            "platform": self.platform_name,
            "status": "staged_pending_confirmation",
            "confirm_token": staged.token,
            "media_files": staged.media_paths,
            "resolved_mentions": resolved_mentions,
            "unresolved_mentions": unresolved_mentions,
            "hashtags": built.hashtags,
            "caption_preview": final_caption,
            "photo_tag_status": photo_tag_result["photo_tag_status"],
            "tagged_handles": photo_tag_result["tagged_handles"],
            "manual_required_handles": photo_tag_result["manual_required_handles"],
            "photo_tag_scope": photo_tag_scope,
            "screenshot_path": staged.screenshot_path,
            "message": (
                "Post is staged on Instagram and ready for review (NOT published yet). "
                "Inspect the screenshot and call social_publish_staged(confirm_token) only after user confirmation."
            ),
        }
        if normalized_collab is not None:
            res["collaborator"] = normalized_collab
            res["collaborator_status"] = collab_status
        return res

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
                'text=/投稿が予約されました/',
                'text=/リール動画が予約されました/',
                'text=/予約されました/',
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
            'text=/投稿がシェアされました/',
            'text=/リール動画がシェアされました/',
            'text=/シェアされました/',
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
