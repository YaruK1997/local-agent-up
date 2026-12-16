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
from src.social.template_engine import (
    DEFAULT_TEMPLATES_DIR,
    TemplateRenderResult,
    list_templates,
    load_template,
    parse_english_month_abbr,
    render_template,
    validate_template_date,
)

__all__ = [
    "DEFAULT_TEMPLATES_DIR",
    "MAX_CAPTION_LENGTH",
    "MAX_HASHTAGS",
    "MAX_MENTIONS",
    "MENTION_HANDLE_RE",
    "CaptionBuildResult",
    "TemplateRenderResult",
    "build_caption",
    "extract_caption_hashtags",
    "extract_caption_mentions",
    "list_templates",
    "load_template",
    "normalize_hashtag",
    "normalize_hashtags",
    "normalize_mentions",
    "parse_english_month_abbr",
    "render_template",
    "segment_caption_for_mentions",
    "validate_and_normalize_mention",
    "validate_template_date",
]
