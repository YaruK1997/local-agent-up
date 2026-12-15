"""Abstract base interface for social media platform web adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class SocialPlatformAdapter(ABC):
    """Unified interface so new platforms (Threads, X, etc.) plug in cleanly."""

    platform_name: str = "generic"

    @abstractmethod
    async def check_session(self) -> dict[str, Any]:
        """Verify authentication status; pause cleanly if manual login or 2FA is needed."""

    @abstractmethod
    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        """Read structured posts, profile info, comments, or notifications."""

    @abstractmethod
    async def stage_post(
        self,
        media_paths: list[str],
        caption: str,
        aspect_ratio: str = "original",
        alt_text: str | None = None,
        location: str | None = None,
    ) -> dict[str, Any]:
        """Upload media, configure crop/caption, pause before publishing, and return preview + confirm_token."""

    @abstractmethod
    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        """Click the final Share/Publish action after human approval."""
