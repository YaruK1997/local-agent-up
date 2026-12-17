"""Safety guardrails for browser navigation, media uploads, and publish confirmation."""

from __future__ import annotations

import asyncio
import random
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from src.config import AppConfig


class GuardError(ValueError):
    """Raised when a browser or social media safety guardrail blocks an action."""


class DomainGuard:
    """Enforces an allowlist of safe HTTP(S) domains for browser navigation."""

    def __init__(self, allowed_domains: list[str]) -> None:
        self._allowed = {d.lower().strip() for d in allowed_domains if d.strip()}

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"}:
            raise GuardError(f"Blocked non-HTTP(S) URL scheme: {parsed.scheme!r}")
        if parsed.username or parsed.password:
            raise GuardError("Blocked URL containing embedded credentials.")
        host = (parsed.hostname or "").lower()
        if not host:
            raise GuardError("Blocked URL without a valid hostname.")
        if self._allowed and not any(
            host == allowed or host.endswith(f".{allowed}") for allowed in self._allowed
        ):
            raise GuardError(
                f"Host {host!r} is not in allowed_domains ({sorted(self._allowed)}). "
                "Update config/settings.yaml to allow it."
            )
        return parsed.geturl()


class MediaGuard:
    """Validates media files before injecting them into a browser file input."""

    def __init__(self, cfg: AppConfig) -> None:
        self._inbox = cfg.social.resolved_media_inbox()
        self._exts = {e.lower() for e in cfg.social.allowed_media_extensions}
        self._max_bytes = cfg.social.max_media_size_mb * 1024 * 1024
        self._max_carousel_items = cfg.social.max_carousel_items
        self._max_inbox_depth = cfg.social.max_inbox_depth

    @property
    def inbox_dir(self) -> Path:
        return self._inbox.resolve()

    def validate_inbox_subpath(self, rel_or_abs: str | Path) -> Path:
        if isinstance(rel_or_abs, str) and not rel_or_abs.strip():
            raise GuardError("Media inbox path must not be empty.")
        raw_path = Path(rel_or_abs).expanduser()
        if ".." in raw_path.parts:
            raise GuardError(
                f"Path traversal ('..') is not allowed in media_inbox path: {rel_or_abs!r}"
            )

        inbox_root = self._inbox.resolve()
        if not raw_path.is_absolute():
            inbox_candidate = (inbox_root / raw_path).resolve()
            if inbox_candidate.exists():
                resolved = inbox_candidate
            else:
                cwd_candidate = raw_path.resolve()
                resolved = cwd_candidate if cwd_candidate.exists() else inbox_candidate
        else:
            resolved = raw_path.resolve()

        try:
            resolved.relative_to(inbox_root)
        except ValueError as exc:
            raise GuardError(
                f"Media path {resolved} is outside allowed media_inbox ({inbox_root}). "
                "Copy the file into media_inbox/ before uploading."
            ) from exc

        if not resolved.exists():
            raise GuardError(f"Media path not found: {resolved}")

        return resolved

    def validate_media_paths(self, paths: list[str]) -> list[Path]:
        if not paths:
            raise GuardError("At least one media file path is required.")
        if len(paths) > self._max_carousel_items:
            raise GuardError(
                f"Too many media files ({len(paths)}); maximum allowed per post is "
                f"{self._max_carousel_items}."
            )
        self._inbox.mkdir(parents=True, exist_ok=True)
        resolved_list: list[Path] = []
        for raw in paths:
            candidate = self.validate_inbox_subpath(raw)
            if not candidate.is_file():
                raise GuardError(f"Media file not found: {candidate}")

            if candidate.suffix.lower() not in self._exts:
                raise GuardError(
                    f"Unsupported media extension {candidate.suffix!r}. "
                    f"Allowed: {sorted(self._exts)}"
                )

            size = candidate.stat().st_size
            if size == 0:
                raise GuardError(f"Media file is empty: {candidate}")
            if size > self._max_bytes:
                raise GuardError(
                    f"Media file {candidate.name} ({size / (1024 * 1024):.1f} MB) "
                    f"exceeds limit ({self._max_bytes / (1024 * 1024):.0f} MB)."
                )
            resolved_list.append(candidate)
        return resolved_list


@dataclass
class StagedPost:
    token: str
    platform: str
    media_paths: list[str]
    caption: str
    screenshot_path: str
    created_at: float = field(default_factory=time.time)
    ttl_seconds: int = 900

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.created_at) > self.ttl_seconds


class PublishApprovalStore:
    """Tracks staged posts awaiting explicit human confirmation before publishing."""

    def __init__(self, ttl_seconds: int = 900) -> None:
        self._ttl = ttl_seconds
        self._staged: dict[str, StagedPost] = {}

    def register(
        self,
        platform: str,
        media_paths: list[str],
        caption: str,
        screenshot_path: str,
    ) -> StagedPost:
        self._prune_expired()
        token = f"pub_{secrets.token_urlsafe(9)}"
        entry = StagedPost(
            token=token,
            platform=platform,
            media_paths=media_paths,
            caption=caption,
            screenshot_path=screenshot_path,
            ttl_seconds=self._ttl,
        )
        self._staged[token] = entry
        return entry

    def consume(self, token: str) -> StagedPost:
        self._prune_expired()
        entry = self._staged.pop(token, None)
        if entry is None:
            raise GuardError(
                "Invalid or expired confirm_token. Please run social_stage_post again "
                "and review the preview screenshot before publishing."
            )
        return entry

    def peek(self, token: str) -> StagedPost | None:
        self._prune_expired()
        return self._staged.get(token)

    def _prune_expired(self) -> None:
        expired = [k for k, v in self._staged.items() if v.is_expired]
        for k in expired:
            self._staged.pop(k, None)


async def human_jitter(min_sec: float = 0.6, max_sec: float = 1.5) -> None:
    """Adds a small human-like delay between UI actions."""
    await asyncio.sleep(random.uniform(min_sec, max(min_sec, max_sec)))
