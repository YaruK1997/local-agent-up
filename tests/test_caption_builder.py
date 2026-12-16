"""Unit tests for hashtag normalization, @mention validation, and caption building."""

from __future__ import annotations

import pytest

from src.browser.guards import GuardError
from src.social.caption_builder import (
    MAX_CAPTION_LENGTH,
    MAX_HASHTAGS,
    MAX_MENTIONS,
    build_caption,
    extract_caption_hashtags,
    extract_caption_mentions,
    normalize_hashtag,
    normalize_hashtags,
    normalize_mentions,
    segment_caption_for_mentions,
    validate_and_normalize_mention,
)


def test_t_r1_ac_01_block_hashtag_normalization_and_dedup() -> None:
    """T-R1-AC-01: Normalize Unicode hashtags, strip extra #, deduplicate case-insensitively, block placement."""
    res = build_caption(
        caption="早安",
        hashtags=["##咖啡", "Coffee", "coffee", "手沖_1", "日本語"],
        hashtag_placement="block",
    )
    assert res.caption == "早安\n\n#咖啡 #Coffee #手沖_1 #日本語"
    assert res.hashtags == ["#咖啡", "#Coffee", "#手沖_1", "#日本語"]
    assert res.total_hashtags == 4
    assert res.char_count == len(res.caption) <= MAX_CAPTION_LENGTH


def test_t_r1_ac_02_inline_hashtag_placement_and_body_dedup() -> None:
    """T-R1-AC-02: Inline placement appends space-separated tags and deduplicates against body tags."""
    res = build_caption(
        caption="今日 #Coffee",
        hashtags=["coffee", "COFFEE", "tea"],
        hashtag_placement="inline",
    )
    assert res.caption == "今日 #Coffee #tea"
    assert res.total_hashtags == 2

    empty_body = build_caption(caption="", hashtags=["solo", "SOLO"], hashtag_placement="block")
    assert empty_body.caption == "#solo"


def test_t_r1_ac_03_mention_normalization_and_segmentation() -> None:
    """T-R1-AC-03: Normalize mentions and segment caption into text/mention tuples without matching emails."""
    res = build_caption(
        caption="Hello @alice.dev mail me@example.com",
        mentions=["alice.dev", "@Bob_99", "@ALICE.DEV"],
    )
    assert res.mentions == ["@alice.dev", "@Bob_99"]
    assert res.total_mentions == 2
    assert "@Bob_99" in res.caption
    assert "me@example.com" in res.caption

    segments = segment_caption_for_mentions(res.caption)
    assert ("mention", "@alice.dev") in segments
    assert ("mention", "@Bob_99") in segments
    assert all(seg != ("mention", "@example.com") for seg in segments)
    assert extract_caption_mentions("Contact test@domain.com or @valid_user1") == ["@valid_user1"]


def test_t_r2_ec_01_empty_and_whitespace_hashtags_ignored() -> None:
    """T-R2-EC-01: Empty, whitespace, punctuation-only, or non-string hashtags are silently ignored."""
    assert normalize_hashtag("") is None
    assert normalize_hashtag("   ") is None
    assert normalize_hashtag("###") is None
    assert normalize_hashtag("!!!") is None
    assert normalize_hashtag(123) is None  # type: ignore[arg-type]

    tags = normalize_hashtags(["", "   ", "###", "valid_tag", "VALID_TAG"])
    assert tags == ["#valid_tag"]

    res = build_caption(caption="純文字", hashtags=["", "  ", "###"])
    assert res.caption == "純文字"
    assert res.total_hashtags == 0


def test_t_r2_ec_03_hashtag_limit_exceeded_raises_guard_error() -> None:
    """T-R2-EC-03: Combined body + param hashtags > 30 raises GuardError."""
    body_tags = " ".join(f"#tag{i}" for i in range(25))
    param_tags = [f"extra{i}" for i in range(6)]
    with pytest.raises(GuardError, match=str(MAX_HASHTAGS)):
        build_caption(caption=body_tags, hashtags=param_tags)

    # Exactly 30 is allowed
    ok = build_caption(caption=body_tags, hashtags=param_tags[:5])
    assert ok.total_hashtags == MAX_HASHTAGS


def test_t_r2_ec_04_caption_length_and_mention_count_limits() -> None:
    """T-R2-EC-04: Caption > 2200 chars or > 20 mentions raises GuardError."""
    with pytest.raises(GuardError, match=str(MAX_CAPTION_LENGTH)):
        build_caption(caption="a" * (MAX_CAPTION_LENGTH + 1))

    too_many_mentions = [f"user_{i}" for i in range(MAX_MENTIONS + 1)]
    with pytest.raises(GuardError, match=str(MAX_MENTIONS)):
        build_caption(caption="hi", mentions=too_many_mentions)

    ok_mentions = build_caption(caption="hi", mentions=too_many_mentions[:MAX_MENTIONS])
    assert ok_mentions.total_mentions == MAX_MENTIONS


@pytest.mark.parametrize(
    "bad_handle",
    [
        "",
        "   ",
        "@",
        "@@alice",
        "a@b",
        "alice..bob",
        "alice.",
        "bad-handle",
        "bad handle",
        "x" * 31,
        123,
    ],
)
def test_t_r2_ec_05_invalid_mention_handles_rejected(bad_handle: object) -> None:
    """T-R2-EC-05: Reject invalid @handles (regex mismatch, @@, .., trailing dot, >30 chars)."""
    with pytest.raises(GuardError):
        validate_and_normalize_mention(bad_handle)  # type: ignore[arg-type]


def test_caption_builder_extra_branches() -> None:
    """Verify invalid placement, body extraction edge cases, and normalize_mentions."""
    with pytest.raises(GuardError, match="hashtag_placement"):
        build_caption(caption="hi", hashtags=["a"], hashtag_placement="footer")

    assert extract_caption_hashtags("") == []
    assert extract_caption_mentions("") == []
    assert extract_caption_mentions("@bad..user @good_user") == ["@good_user"]
    assert segment_caption_for_mentions("") == []
    assert segment_caption_for_mentions("plain text") == [("text", "plain text")]
    assert segment_caption_for_mentions("hi @a..b!") == [("text", "hi @a..b!")]
    assert normalize_mentions(None) == []
    assert normalize_mentions(["alice", "@Alice", "bob_1"]) == ["@alice", "@bob_1"]
