"""Persistent Chrome CDP browser controller optimized for lightweight local LLMs."""

from __future__ import annotations

import base64
from datetime import datetime
import ipaddress
from pathlib import Path
import socket
from typing import Any

import httpx
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from src.browser.guards import DomainGuard, GuardError, MediaGuard, human_jitter
from src.config import AppConfig

# In-page script to extract a token-frugal interactive accessibility snapshot (< 2,500 tokens).
COMPACT_SNAPSHOT_JS = """
(maxNodes) => {
  const selectors = [
    'a[href]',
    'button',
    'input',
    'textarea',
    'select',
    '[role="button"]',
    '[role="link"]',
    '[role="textbox"]',
    '[role="menuitem"]',
    '[role="tab"]',
    '[role="dialog"] h1, [role="dialog"] h2',
    '[contenteditable="true"]'
  ].join(',');

  // Clear stale uid attributes first
  document.querySelectorAll('[data-local-agent-uid]').forEach((el) => {
    el.removeAttribute('data-local-agent-uid');
  });

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      return false;
    }
    const rect = el.getBoundingClientRect();
    // Allow hidden file inputs to still be addressable for upload_file
    if (el.tagName === 'INPUT' && el.type === 'file') {
      return true;
    }
    return rect.width > 1 && rect.height > 1;
  };

  const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, 90);

  const items = [];
  let counter = 1;
  const nodes = document.querySelectorAll(selectors);

  for (const el of nodes) {
    if (items.length >= maxNodes) break;
    if (!isVisible(el)) continue;

    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || (tag === 'a' ? 'link' : tag);
    const label = clean(
      el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') ||
      el.getAttribute('title') ||
      el.innerText ||
      el.getAttribute('alt') ||
      ''
    );

    // Skip empty non-input clickable wrappers to save tokens
    if (!label && tag !== 'input' && tag !== 'textarea' && el.getAttribute('contenteditable') !== 'true') {
      continue;
    }

    const uid = 'u' + counter++;
    el.setAttribute('data-local-agent-uid', uid);

    const extra = [];
    if (tag === 'input' && el.type) extra.push('type=' + el.type);
    if (el.getAttribute('aria-disabled') === 'true' || el.disabled) extra.push('disabled');
    if (tag === 'a' && el.getAttribute('href')) {
      extra.push('href=' + el.getAttribute('href').slice(0, 60));
    }

    const meta = extra.length ? ' (' + extra.join(', ') + ')' : '';
    items.push(`[${uid}] ${role} "${label}"${meta}`);
  }

  return {
    url: window.location.href,
    title: document.title,
    element_count: items.length,
    elements: items
  };
}
"""


class ChromeCDPController:
    """Manages a Playwright CDP connection to an existing persistent Google Chrome instance."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.domain_guard = DomainGuard(cfg.browser.allowed_domains)
        self.media_guard = MediaGuard(cfg)
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    def _resolve_cdp_url(self) -> str:
        """Resolve non-IP hostnames to IPv4 so Chromium CDP accepts the Host header."""
        host = self.cfg.browser.cdp_host.strip()
        if host.lower() in {"127.0.0.1", "localhost"}:
            return self.cfg.browser.cdp_url
        try:
            ipaddress.ip_address(host.strip("[]"))
            return self.cfg.browser.cdp_url
        except ValueError:
            pass
        try:
            resolved_ip = socket.gethostbyname(host)
            return f"http://{resolved_ip}:{self.cfg.browser.cdp_port}"
        except OSError:
            return self.cfg.browser.cdp_url

    async def is_cdp_reachable(self) -> bool:
        cdp_url = self._resolve_cdp_url()
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{cdp_url}/json/version")
                return resp.status_code == 200
        except Exception:
            return False

    async def connect(self) -> Page:
        if self._page and not self._page.is_closed():
            return self._page

        cdp_url = self._resolve_cdp_url()
        if not await self.is_cdp_reachable():
            raise RuntimeError(
                f"Cannot reach Chrome CDP at {cdp_url} (configured: {self.cfg.browser.cdp_url}). "
                "請執行 `agy-daemon up social` (run `agy-daemon up social`) 啟動本機專用 Chrome 視窗，"
                "並於該可見的本機 Chrome 視窗手動完成登入或 2FA "
                "(complete login or 2FA in the visible local Chrome window)."
            )

        if self._pw is None:
            self._pw = await async_playwright().start()

        self._browser = await self._pw.chromium.connect_over_cdp(cdp_url)
        if self._browser.contexts:
            self._context = self._browser.contexts[0]
        else:
            self._context = await self._browser.new_context(
                viewport={
                    "width": self.cfg.browser.viewport.width,
                    "height": self.cfg.browser.viewport.height,
                }
            )

        # Reuse an existing Instagram/non-blank tab if present, otherwise open a clean tab
        existing_pages = [p for p in self._context.pages if not p.is_closed()]
        ig_pages = [p for p in existing_pages if "instagram.com" in (p.url or "")]
        if ig_pages:
            self._page = ig_pages[0]
        elif existing_pages:
            self._page = existing_pages[0]
        else:
            self._page = await self._context.new_page()

        return self._page

    async def close(self) -> None:
        """Detaches CDP connection cleanly without killing the user's persistent Chrome window."""
        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None
        self._context = None
        self._page = None

    async def navigate(self, url: str, wait_until: str = "domcontentloaded") -> dict[str, Any]:
        safe_url = self.domain_guard.validate_url(url)
        page = await self.connect()
        await page.goto(safe_url, wait_until=wait_until, timeout=30_000)
        await human_jitter(self.cfg.social.action_delay_min_sec, self.cfg.social.action_delay_max_sec)
        return {
            "url": page.url,
            "title": await page.title(),
        }

    async def snapshot(self, max_nodes: int = 120) -> dict[str, Any]:
        page = await self.connect()
        clamped = max(10, min(max_nodes, 200))
        data = await page.evaluate(COMPACT_SNAPSHOT_JS, clamped)
        return data

    async def act(
        self,
        action: str,
        uid: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        action = action.lower().strip()
        if action not in {"scroll_down", "scroll_up", "press", "click", "type"}:
            raise GuardError(f"Unsupported browser action: {action!r}")
        if action in {"click", "type"} and not uid:
            raise GuardError(f"Action {action!r} requires a target element uid from browser_snapshot.")
        if action == "type" and text is None:
            raise GuardError("Action 'type' requires non-empty text.")

        page = await self.connect()

        if action in {"scroll_down", "scroll_up"}:
            delta = 700 if action == "scroll_down" else -700
            await page.mouse.wheel(0, delta)
            await human_jitter(0.4, 0.9)
            return {"status": "ok", "action": action, "url": page.url}

        if action == "press":
            key = text or "Enter"
            await page.keyboard.press(key)
            await human_jitter(0.3, 0.7)
            return {"status": "ok", "action": action, "key": key}

        locator = page.locator(f'[data-local-agent-uid="{uid}"]').first
        if await locator.count() == 0:
            raise GuardError(
                f"Element uid={uid!r} not found. Run browser_snapshot again to refresh element uids."
            )

        if action == "click":
            await locator.scroll_into_view_if_needed(timeout=5_000)
            await locator.click(timeout=10_000)
            await human_jitter(self.cfg.social.action_delay_min_sec, self.cfg.social.action_delay_max_sec)
            return {"status": "ok", "action": "click", "uid": uid, "url": page.url}

        await locator.scroll_into_view_if_needed(timeout=5_000)
        await locator.click(timeout=10_000)
        await human_jitter(0.2, 0.5)
        # Uses CDP Input.insertText so React & Meta Lexical editors update state reliably.
        await page.keyboard.insert_text(text)
        await human_jitter(0.3, 0.7)
        return {"status": "ok", "action": "type", "uid": uid, "chars": len(text)}

    async def upload_files(
        self,
        file_paths: list[str],
        uid: str | None = None,
    ) -> dict[str, Any]:
        validated = self.media_guard.validate_media_paths(file_paths)
        page = await self.connect()

        if uid:
            locator = page.locator(f'[data-local-agent-uid="{uid}"]').first
        else:
            locator = page.locator('input[type="file"]').first

        if await locator.count() == 0:
            raise GuardError(
                "No file input element found on the current page. "
                "Open the upload dialog first or specify a valid uid."
            )

        await locator.set_input_files([str(p) for p in validated])
        await human_jitter(self.cfg.social.action_delay_min_sec, self.cfg.social.action_delay_max_sec)
        return {
            "status": "uploaded_to_input",
            "files": [str(p) for p in validated],
        }

    async def screenshot(self, prefix: str = "page", include_base64: bool = False) -> dict[str, Any]:
        page = await self.connect()
        out_dir = self.cfg.social.resolved_screenshots_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = out_dir / f"{prefix}_{stamp}.png"
        png_bytes = await page.screenshot(path=str(out_path), full_page=False)
        result: dict[str, Any] = {
            "screenshot_path": str(out_path),
            "url": page.url,
            "title": await page.title(),
        }
        if include_base64:
            result["image_base64"] = base64.b64encode(png_bytes).decode("ascii")
        return result

    async def analyze_image_with_llama(self, image_path: str | Path, prompt: str) -> str:
        """Uses local llama-server (Gemma 4 E4B + mmproj) to inspect a local image or screenshot."""
        img = Path(image_path).expanduser().resolve()
        if not img.exists():
            raise GuardError(f"Image not found for visual inspection: {img}")

        mime = "image/png" if img.suffix.lower() == ".png" else "image/jpeg"
        b64 = base64.b64encode(img.read_bytes()).decode("ascii")
        payload = {
            "model": self.cfg.llama.model_alias,
            "temperature": self.cfg.llama.temperature,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
        }
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(f"{self.cfg.llama.base_url}/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
