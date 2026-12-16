"""Social caption and formatting helpers."""

from src.social.caption_builder import (
    MAX_CAPTION_LENGTH,
    MAX_HASHTAGS,
    MAX_MENTIONS,
    MENTION_HANDLE_RE,
    CaptionBuildResult,
    build_caption,
    extract_caption_hashtags,
    extract_caption_mentions,
    normalize_hashtag,
    normalize_hashtags,
    normalize_mentions,
    segment_caption_for_mentions,
    validate_and_normalize_mention,
)

__all__ = [
    "MAX_CAPTION_LENGTH",
    "MAX_HASHTAGS",
    "MAX_MENTIONS",
    "MENTION_HANDLE_RE",
    "CaptionBuildResult",
    "build_caption",
    "extract_caption_hashtags",
    "extract_caption_mentions",
    "normalize_hashtag",
    "normalize_hashtags",
    "normalize_mentions",
    "segment_caption_for_mentions",
    "validate_and_normalize_mention",
]
