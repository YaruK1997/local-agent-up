"""Media inbox discovery for single- and multi-batch (subdir/grandchild) IG posts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import Any

import yaml

from src.browser.guards import GuardError
from src.social.exif_reader import inspect_image_exif
from src.social.publish_history import PublishHistoryStore, compute_batch_fingerprint

DEFAULT_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov"}
)
_BATCH_META_FILENAME = "batch_meta.yaml"
_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}
)

_ISO_DATE_RE = re.compile(r"(?<!\d)\d{4}[-_.]\d{1,2}[-_.]\d{1,2}(?!\d)")
_COMPACT_DATE_RE = re.compile(r"(?<!\d)(?:19|20)\d{6}(?!\d)")
_EVENT_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(FF|CWT[TK]?|PF|CCF|ACGHK|COMIKET)\s*([0-9]{1,4})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_DAY_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:day|d)\s*([1-9])(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_SEPARATORS_RE = re.compile(r"[_\-\s\[\]\(\)\{\}.,]+")


@dataclass
class PostBatch:
    """Single post batch discovered from media_inbox/."""

    batch_id: str
    subdir_name: str
    grandchild_name: str | None
    media_paths: list[str]
    coser_search_query: str
    search_status: str
    known_handle_candidates: list[dict[str, Any]] = field(default_factory=list)
    event_hint: str | None = None
    day_hint: int | None = None
    matched_event: dict[str, Any] | None = None
    exif_summary: list[dict[str, Any]] = field(default_factory=list)
    carousel_aspect_warning: str | None = None
    exceeds_carousel_limit: bool = False
    has_batch_meta: bool = False
    already_posted: bool = False
    fingerprint: str | None = None
    publish_history_entry: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict representation."""
        return asdict(self)


def _assert_inside_inbox(candidate: Path, inbox_root: Path) -> Path:
    """Resolve candidate and raise GuardError if it escapes inbox_root (incl. symlinks)."""
    resolved = candidate.resolve()
    try:
        resolved.relative_to(inbox_root)
    except ValueError as exc:
        raise GuardError(
            f"Path {candidate} resolves outside media_inbox ({inbox_root})."
        ) from exc
    return resolved


def extract_coser_query(dir_name: str) -> dict[str, Any]:
    """Strip dates, event codes, day tokens, and separators to extract coser search query."""
    text = (dir_name or "").strip()

    event_hint: str | None = None
    event_match = _EVENT_CODE_RE.search(text)
    if event_match:
        event_hint = f"{event_match.group(1).upper()}{event_match.group(2)}"

    day_hint: int | None = None
    day_match = _DAY_TOKEN_RE.search(text)
    if day_match:
        day_hint = int(day_match.group(1))

    cleaned = _ISO_DATE_RE.sub(" ", text)
    cleaned = _COMPACT_DATE_RE.sub(" ", cleaned)
    cleaned = _EVENT_CODE_RE.sub(" ", cleaned)
    cleaned = _DAY_TOKEN_RE.sub(" ", cleaned)
    cleaned = _SEPARATORS_RE.sub(" ", cleaned).strip()

    search_status = "ok" if cleaned else "empty_query"
    return {
        "raw_name": dir_name,
        "coser_search_query": cleaned,
        "event_hint": event_hint,
        "day_hint": day_hint,
        "search_status": search_status,
    }


def _extract_entry_terms(entry: Any) -> tuple[str | None, list[str]]:
    if isinstance(entry, str):
        val = entry.strip()
        return (val or None), ([val] if val else [])
    if not isinstance(entry, dict):
        return None, []
    display_name: str | None = None
    terms: list[str] = []
    for key in ("display_name", "name", "coser_name", "character"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            if display_name is None and key in ("display_name", "name", "coser_name"):
                display_name = val.strip()
            terms.append(val.strip())
    aliases = entry.get("aliases")
    if isinstance(aliases, list):
        for item in aliases:
            if isinstance(item, str) and item.strip():
                terms.append(item.strip())
    return display_name, terms


def match_known_handles(
    query: str,
    known_handles_path: Path | str | None,
) -> list[dict[str, Any]]:
    """Match a coser query against config/known_handles.yaml (case-insensitive)."""
    cleaned_query = (query or "").strip()
    if not cleaned_query or known_handles_path is None:
        return []

    path = Path(known_handles_path).expanduser()
    if not path.exists() or not path.is_file():
        return []

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise GuardError(f"Failed to load known handles {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise GuardError(f"Known handles file {path} must be a YAML mapping.")

    raw_map = data.get("handles")
    source = raw_map if isinstance(raw_map, dict) else data
    q_lower = cleaned_query.lower()

    candidates: list[dict[str, Any]] = []
    for raw_handle, entry in source.items():
        handle = str(raw_handle).strip().lstrip("@")
        if not handle:
            continue
        display_name, terms = _extract_entry_terms(entry)
        searchable = [handle, *terms]

        best_score = 0.0
        best_match_type = ""
        best_matched_on = ""
        for term in searchable:
            t_lower = term.lower()
            if q_lower == t_lower:
                best_score = 1.0
                best_match_type = "exact"
                best_matched_on = term
                break
            if q_lower in t_lower or t_lower in q_lower:
                if best_score < 0.7:
                    best_score = 0.7
                    best_match_type = "partial"
                    best_matched_on = term

        if best_score > 0.0:
            candidates.append(
                {
                    "handle": handle,
                    "display_name": display_name,
                    "matched_on": best_matched_on,
                    "match_type": best_match_type,
                    "score": best_score,
                    "source": "known_handles",
                }
            )

    candidates.sort(key=lambda item: (-item["score"], item["handle"].lower()))
    return candidates


def _build_batch(
    *,
    inbox_root: Path,
    batch_id: str,
    subdir_name: str,
    grandchild_name: str | None,
    media_files: list[Path],
    query_info: dict[str, Any],
    candidates: list[dict[str, Any]],
    calendar_path: Path | str | None,
    include_camera_exif: bool,
    max_carousel_items: int,
    has_batch_meta: bool = False,
    history_store: PublishHistoryStore | None = None,
) -> PostBatch:
    rel_paths = [p.relative_to(inbox_root).as_posix() for p in media_files]
    exif_items: list[dict[str, Any]] = []
    orientations: set[str] = set()
    matched_event: dict[str, Any] | None = None

    for media_file in media_files:
        if media_file.suffix.lower() in _IMAGE_EXTENSIONS:
            info = inspect_image_exif(
                media_file,
                calendar_path=calendar_path,
                include_camera_exif=include_camera_exif,
            )
            exif_items.append(info)
            orient = info.get("orientation")
            if orient in ("portrait", "landscape"):
                orientations.add(orient)
            if matched_event is None and info.get("matched_event") is not None:
                matched_event = info["matched_event"]

    carousel_aspect_warning: str | None = None
    if len(media_files) > 1 and "portrait" in orientations and "landscape" in orientations:
        carousel_aspect_warning = (
            "Mixed portrait and landscape photos detected in carousel batch; "
            "Instagram will crop subsequent slides to match the first slide's aspect ratio."
        )

    fingerprint: str | None = None
    publish_history_entry: dict[str, Any] | None = None
    already_posted = False
    if history_store is not None and media_files:
        try:
            fp, _ = compute_batch_fingerprint(media_files)
        except OSError:
            fp = ""
        if fp:
            fingerprint = fp
            publish_history_entry = history_store.lookup_fingerprint(fp)
            already_posted = bool(publish_history_entry)

    return PostBatch(
        batch_id=batch_id,
        subdir_name=subdir_name,
        grandchild_name=grandchild_name,
        media_paths=rel_paths,
        coser_search_query=query_info["coser_search_query"],
        search_status=query_info["search_status"],
        known_handle_candidates=list(candidates),
        event_hint=query_info["event_hint"],
        day_hint=query_info["day_hint"],
        matched_event=matched_event,
        exif_summary=exif_items,
        carousel_aspect_warning=carousel_aspect_warning,
        exceeds_carousel_limit=len(media_files) > max_carousel_items,
        has_batch_meta=has_batch_meta,
        already_posted=already_posted,
        fingerprint=fingerprint,
        publish_history_entry=publish_history_entry,
    )


def _scan_grandchild_dir(
    *,
    subdir_name: str,
    gc_dir: Path,
    inbox_root: Path,
    exts: set[str],
    calendar_path: Path | str | None,
    include_camera_exif: bool,
    max_depth: int,
    max_carousel_items: int,
    query_info: dict[str, Any],
    candidates: list[dict[str, Any]],
    parent_has_meta: bool,
    batches: list[PostBatch],
    empty_batch_skipped: list[str],
    max_depth_exceeded_warnings: list[str],
    history_store: PublishHistoryStore | None = None,
) -> None:
    if max_depth < 2:
        max_depth_exceeded_warnings.append(f"{subdir_name}/{gc_dir.name}")
        return

    gc_children = sorted(
        (c for c in gc_dir.iterdir() if not c.name.startswith(".")),
        key=lambda p: p.name,
    )
    gc_media: list[Path] = []
    gc_has_meta = parent_has_meta
    for gc_child in gc_children:
        resolved_gc_child = _assert_inside_inbox(gc_child, inbox_root)
        if gc_child.name == _BATCH_META_FILENAME:
            gc_has_meta = gc_has_meta or resolved_gc_child.is_file()
            continue
        if resolved_gc_child.is_dir():
            max_depth_exceeded_warnings.append(
                f"{subdir_name}/{gc_dir.name}/{gc_child.name}"
            )
        elif resolved_gc_child.is_file() and gc_child.suffix.lower() in exts:
            gc_media.append(resolved_gc_child)

    if gc_media:
        batches.append(
            _build_batch(
                inbox_root=inbox_root,
                batch_id=f"{subdir_name}/{gc_dir.name}",
                subdir_name=subdir_name,
                grandchild_name=gc_dir.name,
                media_files=gc_media,
                query_info=query_info,
                candidates=candidates,
                calendar_path=calendar_path,
                include_camera_exif=include_camera_exif,
                max_carousel_items=max_carousel_items,
                has_batch_meta=gc_has_meta,
                history_store=history_store,
            )
        )
    else:
        empty_batch_skipped.append(f"{subdir_name}/{gc_dir.name}")


def _scan_subdir(
    *,
    subdir: Path,
    inbox_root: Path,
    exts: set[str],
    calendar_path: Path | str | None,
    known_handles_path: Path | str | None,
    include_camera_exif: bool,
    max_depth: int,
    max_carousel_items: int,
    batches: list[PostBatch],
    empty_batch_skipped: list[str],
    max_depth_exceeded_warnings: list[str],
    history_store: PublishHistoryStore | None = None,
) -> None:
    query_info = extract_coser_query(subdir.name)
    candidates = match_known_handles(query_info["coser_search_query"], known_handles_path)

    children = sorted(
        (c for c in subdir.iterdir() if not c.name.startswith(".")),
        key=lambda p: p.name,
    )

    child_dirs: list[Path] = []
    loose_media: list[Path] = []
    parent_has_meta = False
    for child in children:
        resolved_child = _assert_inside_inbox(child, inbox_root)
        if child.name == _BATCH_META_FILENAME:
            parent_has_meta = resolved_child.is_file()
            continue
        if resolved_child.is_dir():
            child_dirs.append(child)
        elif resolved_child.is_file() and child.suffix.lower() in exts:
            loose_media.append(resolved_child)

    if not child_dirs:
        if loose_media:
            batches.append(
                _build_batch(
                    inbox_root=inbox_root,
                    batch_id=subdir.name,
                    subdir_name=subdir.name,
                    grandchild_name=None,
                    media_files=loose_media,
                    query_info=query_info,
                    candidates=candidates,
                    calendar_path=calendar_path,
                    include_camera_exif=include_camera_exif,
                    max_carousel_items=max_carousel_items,
                    has_batch_meta=parent_has_meta,
                    history_store=history_store,
                )
            )
        else:
            empty_batch_skipped.append(subdir.name)
        return

    if loose_media:
        batches.append(
            _build_batch(
                inbox_root=inbox_root,
                batch_id=f"{subdir.name}/_root",
                subdir_name=subdir.name,
                grandchild_name=None,
                media_files=loose_media,
                query_info=query_info,
                candidates=candidates,
                calendar_path=calendar_path,
                include_camera_exif=include_camera_exif,
                max_carousel_items=max_carousel_items,
                has_batch_meta=parent_has_meta,
                history_store=history_store,
            )
        )

    for gc_dir in child_dirs:
        _scan_grandchild_dir(
            subdir_name=subdir.name,
            gc_dir=gc_dir,
            inbox_root=inbox_root,
            exts=exts,
            calendar_path=calendar_path,
            include_camera_exif=include_camera_exif,
            max_depth=max_depth,
            max_carousel_items=max_carousel_items,
            query_info=query_info,
            candidates=candidates,
            parent_has_meta=parent_has_meta,
            batches=batches,
            empty_batch_skipped=empty_batch_skipped,
            max_depth_exceeded_warnings=max_depth_exceeded_warnings,
            history_store=history_store,
        )


def discover_inbox_batches(
    inbox_dir: Path | str,
    target_path: str | None = None,
    allowed_extensions: set[str] | None = None,
    calendar_path: Path | str | None = None,
    known_handles_path: Path | str | None = None,
    include_camera_exif: bool = True,
    max_depth: int = 2,
    max_carousel_items: int = 10,
    history_store: PublishHistoryStore | None = None,
    include_already_posted: bool = True,
) -> dict[str, Any]:
    """Scan media_inbox/ (up to max_depth=2) into ordered PostBatch dicts."""
    inbox_root = Path(inbox_dir).expanduser().resolve()
    if not inbox_root.exists() or not inbox_root.is_dir():
        raise GuardError(f"Media inbox directory not found: {inbox_root}")

    exts = (
        {e.lower() for e in allowed_extensions}
        if allowed_extensions is not None
        else set(DEFAULT_ALLOWED_EXTENSIONS)
    )

    batches: list[PostBatch] = []
    empty_batch_skipped: list[str] = []
    max_depth_exceeded_warnings: list[str] = []

    if target_path is not None:
        raw_target = Path(target_path).expanduser()
        candidate = raw_target if raw_target.is_absolute() else (inbox_root / raw_target)
        resolved_target = _assert_inside_inbox(candidate, inbox_root)
        if not resolved_target.exists():
            raise GuardError(f"Target path not found inside media_inbox: {target_path}")

        if resolved_target.is_file():
            if resolved_target.suffix.lower() not in exts:
                raise GuardError(
                    f"Unsupported media extension {resolved_target.suffix!r} for {target_path}."
                )
            parent_name = (
                resolved_target.parent.name
                if resolved_target.parent != inbox_root
                else resolved_target.stem
            )
            query_info = extract_coser_query(parent_name)
            candidates = match_known_handles(
                query_info["coser_search_query"], known_handles_path
            )
            batches.append(
                _build_batch(
                    inbox_root=inbox_root,
                    batch_id=resolved_target.relative_to(inbox_root).as_posix(),
                    subdir_name=parent_name,
                    grandchild_name=None,
                    media_files=[resolved_target],
                    query_info=query_info,
                    candidates=candidates,
                    calendar_path=calendar_path,
                    include_camera_exif=include_camera_exif,
                    max_carousel_items=max_carousel_items,
                    history_store=history_store,
                )
            )
        elif resolved_target == inbox_root:
            subdirs = sorted(
                (p for p in inbox_root.iterdir() if not p.name.startswith(".")),
                key=lambda p: p.name,
            )
            for entry in subdirs:
                resolved_entry = _assert_inside_inbox(entry, inbox_root)
                if resolved_entry.is_dir():
                    _scan_subdir(
                        subdir=entry,
                        inbox_root=inbox_root,
                        exts=exts,
                        calendar_path=calendar_path,
                        known_handles_path=known_handles_path,
                        include_camera_exif=include_camera_exif,
                        max_depth=max_depth,
                        max_carousel_items=max_carousel_items,
                        batches=batches,
                        empty_batch_skipped=empty_batch_skipped,
                        max_depth_exceeded_warnings=max_depth_exceeded_warnings,
                        history_store=history_store,
                    )
        else:
            rel = resolved_target.relative_to(inbox_root)
            if len(rel.parts) >= 2:
                subdir_name = rel.parts[0]
                grandchild_name = rel.parts[1]
                subdir_path = inbox_root / subdir_name
                gc_dir = subdir_path / grandchild_name
                parent_meta = _assert_inside_inbox(
                    subdir_path / _BATCH_META_FILENAME, inbox_root
                )
                parent_has_meta = parent_meta.is_file()
                query_info = extract_coser_query(subdir_name)
                candidates = match_known_handles(
                    query_info["coser_search_query"], known_handles_path
                )
                _scan_grandchild_dir(
                    subdir_name=subdir_name,
                    gc_dir=gc_dir,
                    inbox_root=inbox_root,
                    exts=exts,
                    calendar_path=calendar_path,
                    include_camera_exif=include_camera_exif,
                    max_depth=max_depth,
                    max_carousel_items=max_carousel_items,
                    query_info=query_info,
                    candidates=candidates,
                    parent_has_meta=parent_has_meta,
                    batches=batches,
                    empty_batch_skipped=empty_batch_skipped,
                    max_depth_exceeded_warnings=max_depth_exceeded_warnings,
                    history_store=history_store,
                )
            else:
                _scan_subdir(
                    subdir=resolved_target,
                    inbox_root=inbox_root,
                    exts=exts,
                    calendar_path=calendar_path,
                    known_handles_path=known_handles_path,
                    include_camera_exif=include_camera_exif,
                    max_depth=max_depth,
                    max_carousel_items=max_carousel_items,
                    batches=batches,
                    empty_batch_skipped=empty_batch_skipped,
                    max_depth_exceeded_warnings=max_depth_exceeded_warnings,
                    history_store=history_store,
                )
    else:
        entries = sorted(
            (p for p in inbox_root.iterdir() if not p.name.startswith(".")),
            key=lambda p: p.name,
        )
        for entry in entries:
            resolved_entry = _assert_inside_inbox(entry, inbox_root)
            if resolved_entry.is_dir():
                _scan_subdir(
                    subdir=entry,
                    inbox_root=inbox_root,
                    exts=exts,
                    calendar_path=calendar_path,
                    known_handles_path=known_handles_path,
                    include_camera_exif=include_camera_exif,
                    max_depth=max_depth,
                    max_carousel_items=max_carousel_items,
                    batches=batches,
                    empty_batch_skipped=empty_batch_skipped,
                    max_depth_exceeded_warnings=max_depth_exceeded_warnings,
                    history_store=history_store,
                )

    skipped_already_posted: list[str] = []
    if history_store is not None and not include_already_posted:
        filtered_batches: list[PostBatch] = []
        for batch in batches:
            if batch.already_posted:
                skipped_already_posted.append(batch.batch_id)
            else:
                filtered_batches.append(batch)
        batches = filtered_batches

    result: dict[str, Any] = {
        "inbox_dir": str(inbox_root),
        "batch_count": len(batches),
        "batches": [b.to_dict() for b in batches],
        "empty_batch_skipped": empty_batch_skipped,
        "max_depth_exceeded_warnings": max_depth_exceeded_warnings,
    }
    if history_store is not None:
        result["skipped_already_posted"] = skipped_already_posted
    return result
