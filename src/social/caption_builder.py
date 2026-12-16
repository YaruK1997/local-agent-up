"""Caption builder for Instagram hashtags and @mentions."""

from __future__ import annotations

from dataclasses import dataclass
import re

from src.browser.guards import GuardError

MAX_HASHTAGS = 30
MAX_CAPTION_LENGTH = 2200
MAX_MENTIONS = 20
MENTION_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")

_HASHTAG_IN_TEXT_RE = re.compile(r"(?:(?<=^)|(?<=[\s(\[{\"'「『（]))#(\w+)")
_MENTION_IN_TEXT_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s(\[{\"'「『（]))@([A-Za-z0-9._]{1,30})(?<![.])"
)


@dataclass(frozen=True, slots=True)
class CaptionBuildResult:
    """Result of building and validating an Instagram caption."""

    caption: str
    body: str
    hashtags: list[str]
    mentions: list[str]
    total_hashtags: int
    total_mentions: int
    char_count: int


def normalize_hashtag(raw: str) -> str | None:
    """Normalize a raw hashtag string, or return None if empty after stripping."""
    if not isinstance(raw, str):
        return None
    cleaned = "".join(re.findall(r"\w+", raw))
    if not cleaned:
        return None
    return f"#{cleaned}"


def normalize_hashtags(raw_tags: list[str] | None) -> list[str]:
    """Normalize and case-insensitively deduplicate hashtags in first-seen order."""
    if not raw_tags:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in raw_tags:
        tag = normalize_hashtag(item)
        if tag is None:
            continue
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            result.append(tag)
    return result


def validate_and_normalize_mention(raw: str) -> str:
    """Validate an Instagram @mention handle and return '@handle' or raise GuardError."""
    if not isinstance(raw, str):
        raise GuardError("Mention handle must be a string.")
    cleaned = raw.strip()
    if not cleaned:
        raise GuardError("Mention handle cannot be empty.")
    if "@@" in cleaned or cleaned.count("@") > 1:
        raise GuardError(f"Invalid mention {raw!r}: multiple '@' characters are not allowed.")
    handle = cleaned[1:] if cleaned.startswith("@") else cleaned
    if not handle:
        raise GuardError("Mention handle cannot be empty.")
    if ".." in handle:
        raise GuardError(f"Invalid mention {raw!r}: consecutive '.' characters are not allowed.")
    if handle.endswith("."):
        raise GuardError(f"Invalid mention {raw!r}: trailing '.' is not allowed.")
    if not MENTION_HANDLE_RE.match(handle):
        raise GuardError(
            f"Invalid mention {raw!r}: handle must match {MENTION_HANDLE_RE.pattern}."
        )
    return f"@{handle}"


def normalize_mentions(raw_mentions: list[str] | None) -> list[str]:
    """Validate, normalize, and case-insensitively deduplicate mentions in order."""
    if not raw_mentions:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in raw_mentions:
        mention = validate_and_normalize_mention(item)
        key = mention.casefold()
        if key not in seen:
            seen.add(key)
            result.append(mention)
    return result


def extract_caption_hashtags(text: str) -> list[str]:
    """Extract normalized, deduplicated hashtags already present in text."""
    if not text:
        return []
    raw_matches = [match.group(1) for match in _HASHTAG_IN_TEXT_RE.finditer(text)]
    return normalize_hashtags(raw_matches)


def extract_caption_mentions(text: str) -> list[str]:
    """Extract valid, deduplicated @mentions from text without matching emails."""
    if not text:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for match in _MENTION_IN_TEXT_RE.finditer(text):
        handle = match.group(1)
        if ".." in handle:
            continue
        mention = f"@{handle}"
        key = mention.casefold()
        if key not in seen:
            seen.add(key)
            result.append(mention)
    return result


def build_caption(
    caption: str = "",
    hashtags: list[str] | None = None,
    hashtag_placement: str = "block",
    mentions: list[str] | None = None,
) -> CaptionBuildResult:
    """Build and validate a caption with normalized hashtags and @mentions."""
    if hashtag_placement not in {"block", "inline"}:
        raise GuardError(
            f"Invalid hashtag_placement {hashtag_placement!r}; expected 'block' or 'inline'."
        )

    body = (caption or "").strip()

    body_mentions = extract_caption_mentions(body)
    param_mentions = normalize_mentions(mentions)
    seen_mentions = {m.casefold() for m in body_mentions}
    all_mentions = list(body_mentions)
    added_mentions: list[str] = []
    for mention in param_mentions:
        key = mention.casefold()
        if key not in seen_mentions:
            seen_mentions.add(key)
            all_mentions.append(mention)
            added_mentions.append(mention)

    if len(all_mentions) > MAX_MENTIONS:
        raise GuardError(
            f"Too many mentions ({len(all_mentions)}); maximum allowed is {MAX_MENTIONS}."
        )

    if added_mentions:
        mention_text = " ".join(added_mentions)
        body_with_mentions = f"{body} {mention_text}" if body else mention_text
    else:
        body_with_mentions = body

    body_hashtags = extract_caption_hashtags(body)
    param_hashtags = normalize_hashtags(hashtags)
    seen_tags = {t.casefold() for t in body_hashtags}
    all_hashtags = list(body_hashtags)
    added_hashtags: list[str] = []
    for tag in param_hashtags:
        key = tag.casefold()
        if key not in seen_tags:
            seen_tags.add(key)
            all_hashtags.append(tag)
            added_hashtags.append(tag)

    if len(all_hashtags) > MAX_HASHTAGS:
        raise GuardError(
            f"Too many hashtags ({len(all_hashtags)}); maximum allowed is {MAX_HASHTAGS}."
        )

    if added_hashtags:
        tag_text = " ".join(added_hashtags)
        if body_with_mentions:
            sep = "\n\n" if hashtag_placement == "block" else " "
            final_caption = f"{body_with_mentions}{sep}{tag_text}"
        else:
            final_caption = tag_text
    else:
        final_caption = body_with_mentions

    if len(final_caption) > MAX_CAPTION_LENGTH:
        raise GuardError(
            f"Caption length ({len(final_caption)}) exceeds maximum of {MAX_CAPTION_LENGTH} characters."
        )

    return CaptionBuildResult(
        caption=final_caption,
        body=body,
        hashtags=all_hashtags,
        mentions=all_mentions,
        total_hashtags=len(all_hashtags),
        total_mentions=len(all_mentions),
        char_count=len(final_caption),
    )


def segment_caption_for_mentions(caption: str) -> list[tuple[str, str]]:
    """Split a caption into ('text', str) and ('mention', '@handle') segments."""
    if not caption:
        return []
    segments: list[tuple[str, str]] = []
    cursor = 0
    for match in _MENTION_IN_TEXT_RE.finditer(caption):
        handle = match.group(1)
        if ".." in handle:
            continue
        start, end = match.span()
        if start > cursor:
            segments.append(("text", caption[cursor:start]))
        segments.append(("mention", f"@{handle}"))
        cursor = end
    if cursor < len(caption):
        segments.append(("text", caption[cursor:]))
    return segments
