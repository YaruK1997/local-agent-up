"""YAML-driven Instagram caption template engine with SSOT and date validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from typing import Any

import yaml

from src.browser.guards import GuardError
from src.social.caption_builder import build_caption, validate_and_normalize_mention

DEFAULT_TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates"

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_MENTION_FIELD_NAMES = frozenset({"coser_handle", "collaborator", "photo_tag_handle"})
_MONTH_ABBR_MAP: dict[str, int] = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


@dataclass(frozen=True, slots=True)
class TemplateRenderResult:
    """Rendered Instagram caption template output with validated metadata."""

    template_id: str
    version: str
    body: str
    caption: str
    hashtags: list[str]
    mentions: list[str]
    total_hashtags: int
    total_mentions: int
    char_count: int
    event_code: str
    event_date: date
    day_num: int
    coser_handle: str
    collaborator: str | None
    photo_tag_handle: str | None
    aspect_ratio: str
    mention_mode: str
    hashtag_placement: str


RenderedCaption = TemplateRenderResult


def _resolve_templates_dir(templates_dir: Path | str) -> Path:
    if not isinstance(templates_dir, (Path, str)):
        raise GuardError("templates_dir must be a Path or string.")
    base = Path(templates_dir).expanduser().resolve()
    if not base.exists() or not base.is_dir():
        raise GuardError(f"Templates directory not found: {base}")
    return base


def _load_template_file(path: Path) -> dict[str, Any]:
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise GuardError(f"Failed to parse template YAML {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise GuardError(f"Template {path} root must be a YAML mapping.")

    template_id = data.get("template_id")
    if not isinstance(template_id, str) or not template_id.strip():
        raise GuardError(f"Template {path} missing valid 'template_id'.")

    body_template = data.get("body_template")
    if not isinstance(body_template, str) or not body_template.strip():
        raise GuardError(f"Template {path} missing valid 'body_template'.")

    fields = data.get("fields")
    if fields is not None and not isinstance(fields, dict):
        raise GuardError(f"Template {path} 'fields' must be a mapping.")

    hashtags_template = data.get("hashtags_template")
    if hashtags_template is not None and (
        not isinstance(hashtags_template, list)
        or not all(isinstance(tag, str) for tag in hashtags_template)
    ):
        raise GuardError(f"Template {path} 'hashtags_template' must be a list of strings.")

    render_settings = data.get("render_settings")
    if render_settings is not None and not isinstance(render_settings, dict):
        raise GuardError(f"Template {path} 'render_settings' must be a mapping.")

    return data


def list_templates(templates_dir: Path | str = DEFAULT_TEMPLATES_DIR) -> list[dict[str, Any]]:
    """Scan and validate all *.yaml / *.yml templates in templates_dir."""
    base = _resolve_templates_dir(templates_dir)
    files = sorted(
        (p for p in base.iterdir() if p.is_file() and p.suffix.lower() in {".yaml", ".yml"}),
        key=lambda p: p.name,
    )
    templates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for path in files:
        tpl = _load_template_file(path)
        tid = tpl["template_id"]
        if tid in seen_ids:
            raise GuardError(f"Duplicate template_id {tid!r} found in {base}.")
        seen_ids.add(tid)
        templates.append(tpl)
    return templates


def load_template(
    template_id: str,
    templates_dir: Path | str = DEFAULT_TEMPLATES_DIR,
) -> dict[str, Any]:
    """Load a single validated template by template_id from templates_dir."""
    if not isinstance(template_id, str) or not template_id.strip():
        raise GuardError("template_id must be a non-empty string.")
    for tpl in list_templates(templates_dir):
        if tpl["template_id"] == template_id:
            return tpl
    raise GuardError(f"Unknown template_id: {template_id!r}")


def parse_english_month_abbr(month_abbr: str) -> int:
    """Parse an English month abbreviation (e.g. 'Aug.', 'Sept', 'May') to month 1..12."""
    if not isinstance(month_abbr, str):
        raise GuardError("Month abbreviation must be a string.")
    cleaned = month_abbr.strip().lower()
    if cleaned.endswith("."):
        cleaned = cleaned[:-1]
    month = _MONTH_ABBR_MAP.get(cleaned)
    if month is None:
        raise GuardError(f"Unknown English month abbreviation: {month_abbr!r}")
    return month


def validate_template_date(year: int, month_abbr: str, day: int) -> date:
    """Validate year (1900..2100), English month abbreviation, and calendar day."""
    if isinstance(year, bool) or not isinstance(year, int) or not (1900 <= year <= 2100):
        raise GuardError(f"Invalid year {year!r}; expected integer in 1900..2100.")
    month = parse_english_month_abbr(month_abbr)
    if isinstance(day, bool) or not isinstance(day, int) or not (1 <= day <= 31):
        raise GuardError(f"Invalid day {day!r}; expected integer in 1..31.")
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise GuardError(
            f"Invalid calendar date: {year} {month_abbr!r} {day} ({exc})."
        ) from exc


def _validate_field_value(field_name: str, value: Any, spec: dict[str, Any]) -> Any:
    expected_type = spec.get("type")
    if expected_type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise GuardError(f"Field {field_name!r} must be an integer, got {type(value).__name__}.")
    elif expected_type == "string":
        if not isinstance(value, str):
            raise GuardError(f"Field {field_name!r} must be a string, got {type(value).__name__}.")
    elif expected_type == "list[string]":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise GuardError(f"Field {field_name!r} must be a list of strings.")

    if field_name in _MENTION_FIELD_NAMES:
        value = validate_and_normalize_mention(value)[1:]

    pattern = spec.get("pattern")
    if pattern is not None:
        if not isinstance(pattern, str):
            raise GuardError(f"Invalid pattern definition on field {field_name!r}.")
        if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
            raise GuardError(
                f"Field {field_name!r} value {value!r} does not match pattern {pattern!r}."
            )

    if field_name == "day_num":
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise GuardError(f"Field 'day_num' must be an integer >= 1, got {value!r}.")

    return value


def _assert_no_braces(text: str, label: str) -> None:
    if "{" in text or "}" in text:
        raise GuardError(f"Unresolved placeholder brace characters in {label}: {text!r}")


def _substitute_placeholders(text: str, context: dict[str, Any]) -> str:
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in context or context[key] is None:
            raise GuardError(f"Unknown or unset template placeholder: {{{key}}}")
        val = context[key]
        if isinstance(val, (list, dict)):
            raise GuardError(f"Template placeholder {{{key}}} cannot expand a collection.")
        return str(val)

    rendered = _PLACEHOLDER_RE.sub(_replace, text)
    _assert_no_braces(rendered, "rendered template")
    return rendered


def render_template(
    template_id: str,
    template_vars: dict[str, Any] | None,
    templates_dir: Path | str = DEFAULT_TEMPLATES_DIR,
    extra_hashtags: list[str] | None = None,
) -> TemplateRenderResult:
    """Validate inputs, enforce SSOT rules, and render a caption template via build_caption."""
    template = load_template(template_id, templates_dir)
    if not isinstance(template_vars, dict):
        raise GuardError("template_vars must be a dictionary.")

    fields_spec: dict[str, Any] = template.get("fields") or {}
    unknown_keys = sorted(k for k in template_vars if k not in fields_spec)
    if unknown_keys:
        raise GuardError(f"Unknown template_vars keys for {template_id!r}: {unknown_keys}")

    resolved: dict[str, Any] = {}
    for field_name, raw_spec in fields_spec.items():
        if not isinstance(raw_spec, dict):
            raise GuardError(f"Field specification for {field_name!r} must be a mapping.")
        if field_name in template_vars:
            val = template_vars[field_name]
        else:
            default_val = raw_spec.get("default")
            val = list(default_val) if isinstance(default_val, list) else default_val

        is_required = bool(raw_spec.get("required", False))
        is_empty_str = isinstance(val, str) and not val.strip()
        is_empty_list = isinstance(val, list) and len(val) == 0
        if is_required and (val is None or is_empty_str or is_empty_list):
            raise GuardError(f"Missing required field {field_name!r} for {template_id!r}.")

        if field_name == "photo_tag_handle" and field_name in template_vars:
            if val is None or (isinstance(val, str) and val.strip().lower() in ("", "none")):
                resolved[field_name] = None
                continue

        if val is None:
            resolved[field_name] = [] if raw_spec.get("type") == "list[string]" else None
            continue

        resolved[field_name] = _validate_field_value(field_name, val, raw_spec)

    if (
        "photo_tag_handle" in fields_spec
        and "photo_tag_handle" not in template_vars
        and resolved.get("photo_tag_handle") is None
        and resolved.get("coser_handle")
    ):
        resolved["photo_tag_handle"] = resolved["coser_handle"]

    if any(k in resolved for k in ("year", "month_abbr", "day")):
        event_date = validate_template_date(
            resolved.get("year"),
            resolved.get("month_abbr"),
            resolved.get("day"),
        )
        if isinstance(resolved.get("month_abbr"), str):
            resolved["month_abbr"] = resolved["month_abbr"].strip()
    else:
        event_date = date(1970, 1, 1)

    event_code = resolved.get("event_code") or ""
    day_num = resolved.get("day_num") if resolved.get("day_num") is not None else 0
    coser_handle = resolved.get("coser_handle") or ""
    collaborator = resolved.get("collaborator")
    photo_tag_handle = resolved.get("photo_tag_handle")

    context = dict(resolved)
    context["event_code_lower"] = event_code.lower()

    rendered_body = _substitute_placeholders(template["body_template"], context)

    merged_hashtags: list[str] = []
    for raw_tag in template.get("hashtags_template") or []:
        merged_hashtags.append(_substitute_placeholders(raw_tag, context))

    for var_tag in resolved.get("extra_hashtags") or []:
        _assert_no_braces(var_tag, "extra_hashtags")
        merged_hashtags.append(var_tag)

    if extra_hashtags is not None:
        if not isinstance(extra_hashtags, list) or not all(
            isinstance(tag, str) for tag in extra_hashtags
        ):
            raise GuardError("extra_hashtags must be a list of strings.")
        for param_tag in extra_hashtags:
            _assert_no_braces(param_tag, "extra_hashtags")
            merged_hashtags.append(param_tag)

    render_settings = template.get("render_settings") or {}
    hashtag_placement = str(render_settings.get("hashtag_placement", "block"))
    mention_mode = str(render_settings.get("mention_mode", "typeahead"))
    aspect_ratio = str(render_settings.get("aspect_ratio", "original"))

    built = build_caption(
        caption=rendered_body,
        hashtags=merged_hashtags,
        hashtag_placement=hashtag_placement,
        mentions=None,
    )
    _assert_no_braces(built.caption, "final caption")

    return TemplateRenderResult(
        template_id=template["template_id"],
        version=str(template.get("version", "1.0")),
        body=built.body,
        caption=built.caption,
        hashtags=built.hashtags,
        mentions=built.mentions,
        total_hashtags=built.total_hashtags,
        total_mentions=built.total_mentions,
        char_count=built.char_count,
        event_code=event_code,
        event_date=event_date,
        day_num=day_num,
        coser_handle=coser_handle,
        collaborator=collaborator,
        photo_tag_handle=photo_tag_handle,
        aspect_ratio=aspect_ratio,
        mention_mode=mention_mode,
        hashtag_placement=hashtag_placement,
    )
