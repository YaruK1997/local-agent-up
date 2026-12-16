"""Offline deterministic tests for the IG caption template engine (v0.3.0)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from src.browser.guards import GuardError
from src.social import (
    list_templates,
    load_template,
    parse_english_month_abbr,
    render_template,
    validate_template_date,
)

REPO_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def test_t_r1_ac_01_render_ig_cosplay_event_v1_verbatim_style() -> None:
    """T-R1-AC-01: Render ig_cosplay_event_v1 with FF47 Day3 and auto-derived #ff47."""
    templates = list_templates(REPO_TEMPLATES_DIR)
    assert any(t["template_id"] == "ig_cosplay_event_v1" for t in templates)

    tpl = load_template("ig_cosplay_event_v1", REPO_TEMPLATES_DIR)
    assert tpl["version"] == "1.0"

    res = render_template(
        template_id="ig_cosplay_event_v1",
        template_vars={
            "year": 2026,
            "month_abbr": "Aug.",
            "day": 23,
            "event_code": "FF47",
            "day_num": 3,
            "coser_handle": "@nozomi_cosp",
        },
        templates_dir=REPO_TEMPLATES_DIR,
    )
    assert res.body == "2026 Aug. 23 FF47 Day3\n\nIn Frame: @nozomi_cosp"
    assert res.caption == (
        "2026 Aug. 23 FF47 Day3\n\nIn Frame: @nozomi_cosp\n\n#cosplay #ff47 #コスプレ"
    )
    assert res.hashtags == ["#cosplay", "#ff47", "#コスプレ"]
    assert res.mentions == ["@nozomi_cosp"]
    assert res.event_code == "FF47"
    assert res.event_date == date(2026, 8, 23)
    assert res.day_num == 3
    assert res.coser_handle == "nozomi_cosp"
    assert res.collaborator == "yaru_tsukumo"
    assert res.aspect_ratio == "original"
    assert res.mention_mode == "typeahead"
    assert res.hashtag_placement == "block"


def test_t_r1_ac_02_ssot_event_code_derivation_and_extra_hashtags() -> None:
    """T-R1-AC-02: Derive #cwt68 from event_code='CWT68' and merge extra hashtags cleanly."""
    res = render_template(
        template_id="ig_cosplay_event_v1",
        template_vars={
            "year": 2024,
            "month_abbr": "Dec.",
            "day": 14,
            "event_code": "CWT68",
            "day_num": 1,
            "coser_handle": "alice.cos",
            "extra_hashtags": ["攝影", "cosplay"],
            "collaborator": None,
            "photo_tag_handle": "@alice.cos",
        },
        templates_dir=REPO_TEMPLATES_DIR,
        extra_hashtags=["人像", "#CWT68"],
    )
    assert "2024 Dec. 14 CWT68 Day1" in res.body
    assert "#cwt68" in res.hashtags
    assert "#攝影" in res.hashtags
    assert "#人像" in res.hashtags
    assert res.total_hashtags == 5
    assert res.collaborator is None
    assert res.photo_tag_handle == "alice.cos"
    assert "{" not in res.caption and "}" not in res.caption


def test_t_r2_ec_01_missing_fields_unknown_template_and_unknown_keys(tmp_path: Path) -> None:
    """T-R2-EC-01: Unknown template_id, missing required fields, or unknown keys raise GuardError."""
    with pytest.raises(GuardError, match="Unknown template_id"):
        render_template("missing_tpl", {}, REPO_TEMPLATES_DIR)

    with pytest.raises(GuardError):
        load_template("", REPO_TEMPLATES_DIR)

    with pytest.raises(GuardError, match="not found"):
        list_templates(tmp_path / "does_not_exist")

    with pytest.raises(GuardError, match="dictionary"):
        render_template("ig_cosplay_event_v1", None, REPO_TEMPLATES_DIR)

    with pytest.raises(GuardError, match="Unknown template_vars keys"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
                "unexpected_key": 123,
            },
            REPO_TEMPLATES_DIR,
        )

    with pytest.raises(GuardError, match="Missing required field"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
            },
            REPO_TEMPLATES_DIR,
        )

    with pytest.raises(GuardError, match="must be an integer"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": "2026",
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
            REPO_TEMPLATES_DIR,
        )

    with pytest.raises(GuardError, match="day_num"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 0,
                "coser_handle": "nozomi_cosp",
            },
            REPO_TEMPLATES_DIR,
        )


def test_t_r2_ec_03_ec_04_hashtag_caption_and_mention_limits(tmp_path: Path) -> None:
    """T-R2-EC-03 & T-R2-EC-04: Enforce <=30 hashtags, <=2200 chars, and <=20 mentions."""
    too_many_tags = [f"tag{i}" for i in range(28)]  # 3 template + 28 = 31 > 30
    with pytest.raises(GuardError, match="Too many hashtags"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
                "extra_hashtags": too_many_tags,
            },
            REPO_TEMPLATES_DIR,
        )

    long_tag = "x" * 2180
    with pytest.raises(GuardError, match="exceeds maximum"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
                "extra_hashtags": [long_tag],
            },
            REPO_TEMPLATES_DIR,
        )

    # T-R2-EC-04: >20 mentions inside template body raises GuardError
    tpl_file = tmp_path / "many_mentions.yaml"
    mentions_line = " ".join(f"@user_{i}" for i in range(20))
    tpl_file.write_text(
        f"""
template_id: many_mentions_v1
version: "1.0"
body_template: |
  {mentions_line} @{{coser_handle}}
hashtags_template: []
fields:
  coser_handle:
    type: string
    required: true
""",
        encoding="utf-8",
    )
    with pytest.raises(GuardError, match="Too many mentions"):
        render_template(
            "many_mentions_v1",
            {"coser_handle": "extra_coser"},
            tmp_path,
        )


def test_t_r2_ec_05_residual_braces_and_invalid_patterns(tmp_path: Path) -> None:
    """T-R2-EC-05: Residual braces, invalid event_code, or invalid handles raise GuardError."""
    with pytest.raises(GuardError, match="does not match pattern"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "INVALID_EVENT_CODE!",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
            REPO_TEMPLATES_DIR,
        )

    with pytest.raises(GuardError, match="Invalid mention"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "bad..handle",
            },
            REPO_TEMPLATES_DIR,
        )

    with pytest.raises(GuardError, match="Unresolved placeholder"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
                "extra_hashtags": ["bad{tag}"],
            },
            REPO_TEMPLATES_DIR,
        )

    # Template with dangling brace / unknown placeholder
    bad_tpl = tmp_path / "dangling.yaml"
    bad_tpl.write_text(
        """
template_id: dangling_v1
body_template: "Hello {unknown_var} and {"
fields:
  coser_handle:
    type: string
    required: true
""",
        encoding="utf-8",
    )
    with pytest.raises(GuardError):
        render_template("dangling_v1", {"coser_handle": "nozomi_cosp"}, tmp_path)


def test_t_r2_ec_06_invalid_month_abbr_and_calendar_dates() -> None:
    """T-R2-EC-06: Invalid month abbreviations or non-existent calendar dates raise GuardError."""
    assert parse_english_month_abbr("Aug.") == 8
    assert parse_english_month_abbr("Sept.") == 9
    assert parse_english_month_abbr("may") == 5

    with pytest.raises(GuardError, match="Unknown English month"):
        parse_english_month_abbr("Octember")

    with pytest.raises(GuardError, match="Invalid calendar date"):
        validate_template_date(2026, "Feb.", 30)

    with pytest.raises(GuardError, match="Invalid year"):
        validate_template_date(1800, "Aug.", 23)

    with pytest.raises(GuardError, match="Invalid calendar date"):
        render_template(
            "ig_cosplay_event_v1",
            {
                "year": 2026,
                "month_abbr": "Feb.",
                "day": 30,
                "event_code": "FF47",
                "day_num": 1,
                "coser_handle": "nozomi_cosp",
            },
            REPO_TEMPLATES_DIR,
        )


def test_t_r2_ec_09_corrupt_or_malformed_template_yaml(tmp_path: Path) -> None:
    """T-R2-EC-09: Corrupt or invalid template YAML raises GuardError."""
    corrupt = tmp_path / "broken.yaml"
    corrupt.write_text("template_id: [unclosed", encoding="utf-8")
    with pytest.raises(GuardError, match="Failed to parse template YAML"):
        list_templates(tmp_path)

    corrupt.write_text("- just a list\n", encoding="utf-8")
    with pytest.raises(GuardError, match="YAML mapping"):
        list_templates(tmp_path)

    corrupt.write_text("template_id: missing_body_v1\n", encoding="utf-8")
    with pytest.raises(GuardError, match="body_template"):
        list_templates(tmp_path)

    # Duplicate template_id across two files
    (tmp_path / "a.yaml").write_text(
        "template_id: dup_v1\nbody_template: hi\n", encoding="utf-8"
    )
    (tmp_path / "b.yaml").write_text(
        "template_id: dup_v1\nbody_template: hi\n", encoding="utf-8"
    )
    corrupt.unlink()
    with pytest.raises(GuardError, match="Duplicate template_id"):
        list_templates(tmp_path)
