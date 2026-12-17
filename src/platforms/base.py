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
        """Upload media, configure crop/caption, pause before publishing, and return preview + confirm_token."""

    async def search_accounts(self, query: str, limit: int = 5) -> dict[str, Any]:
        """Search platform accounts by query and return top candidate profiles."""
        raise NotImplementedError

    @abstractmethod
    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        """Click the final Share/Publish action after human approval."""
