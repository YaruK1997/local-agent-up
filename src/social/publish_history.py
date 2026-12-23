"""Read-only SHA-256 media fingerprinting and atomic publish_history ledger."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Iterator

DEFAULT_CHUNK_SIZE = 65536
SCHEMA_VERSION = "1.0"
ALLOWED_STATUSES = {"PUBLISHED", "SCHEDULED"}
_FILE_MODE = 0o600


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_file_sha256(path: str | Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """Compute read-only SHA-256 hex digest of a file using chunked streaming."""
    if chunk_size <= 0:
        raise ValueError(f"chunk_size must be positive, got {chunk_size!r}.")
    file_path = Path(path)
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def compute_batch_fingerprint(
    media_paths: Iterable[str | Path],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> tuple[str, list[str]]:
    """Compute an order-independent SHA-256 fingerprint for a batch of media files.

    Returns ``("", [])`` when ``media_paths`` is empty. Never modifies input files.
    """
    paths = list(media_paths)
    if not paths:
        return ("", [])
    hashes = [compute_file_sha256(p, chunk_size=chunk_size) for p in paths]
    sorted_hashes = sorted(hashes)
    fingerprint = hashlib.sha256(":".join(sorted_hashes).encode("utf-8")).hexdigest()
    return (fingerprint, sorted_hashes)


def _empty_ledger() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "entries": []}


def _normalize_ledger(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        entries = raw.get("entries")
        if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
            raise ValueError("publish_history 'entries' must be a list of objects.")
        return {
            "schema_version": str(raw.get("schema_version") or SCHEMA_VERSION),
            "entries": [dict(item) for item in entries],
        }
    if isinstance(raw, list):
        if not all(isinstance(item, dict) for item in raw):
            raise ValueError("publish_history list must contain objects.")
        return {
            "schema_version": SCHEMA_VERSION,
            "entries": [dict(item) for item in raw],
        }
    raise ValueError("publish_history root must be a JSON object or list.")


class PublishHistoryStore:
    """Flock-synchronized, atomic JSON ledger tracking published/scheduled media batches."""

    def __init__(self, history_file: str | Path) -> None:
        self.history_file = Path(history_file)
        self.lock_path = Path(f"{self.history_file}.lock")

    def get_history_file(self) -> Path:
        """Return the ledger JSON file path."""
        return self.history_file

    @contextmanager
    def _locked(self, *, exclusive: bool = True) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        old_umask = os.umask(0o077)
        try:
            lock_fd = open(self.lock_path, "a+", encoding="utf-8")
        finally:
            os.umask(old_umask)
        try:
            os.chmod(self.lock_path, _FILE_MODE)
        except OSError:
            pass
        lock_mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(lock_fd.fileno(), lock_mode)
            try:
                yield
            finally:
                fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        finally:
            lock_fd.close()

    def _atomic_save_unlocked(self, ledger: dict[str, Any]) -> None:
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        old_umask = os.umask(0o077)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.history_file.parent,
                prefix=f".{self.history_file.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.chmod(tmp_path, _FILE_MODE)
            os.replace(tmp_path, self.history_file)
            os.chmod(self.history_file, _FILE_MODE)
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
        finally:
            os.umask(old_umask)

    def _backup_corrupt_unlocked(self) -> Path | None:
        if not self.history_file.exists():
            return None
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        corrupt_path = Path(f"{self.history_file}.corrupt.{ts}")
        counter = 1
        while corrupt_path.exists():
            corrupt_path = Path(f"{self.history_file}.corrupt.{ts}_{counter}")
            counter += 1
        os.replace(self.history_file, corrupt_path)
        os.chmod(corrupt_path, _FILE_MODE)
        self._atomic_save_unlocked(_empty_ledger())
        return corrupt_path

    def _read_and_parse_unlocked(self) -> tuple[dict[str, Any], bool]:
        """Return ``(ledger, is_corrupt)`` without mutating disk state."""
        if not self.history_file.exists():
            return (_empty_ledger(), False)
        try:
            raw_text = self.history_file.read_text(encoding="utf-8")
            raw_data = json.loads(raw_text)
            return (_normalize_ledger(raw_data), False)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
            return (_empty_ledger(), True)

    def _load_ledger_with_recovery(self) -> dict[str, Any]:
        if not self.history_file.exists():
            return _empty_ledger()
        with self._locked(exclusive=False):
            ledger, is_corrupt = self._read_and_parse_unlocked()
            if not is_corrupt:
                return ledger
        with self._locked(exclusive=True):
            ledger, is_corrupt = self._read_and_parse_unlocked()
            if is_corrupt:
                self._backup_corrupt_unlocked()
                return _empty_ledger()
            return ledger

    def record_publish(
        self,
        *,
        fingerprint: str,
        file_hashes: list[str] | None = None,
        batch_id: str | None = None,
        account: str | None = None,
        platform: str = "instagram",
        status: str = "PUBLISHED",
        schedule_mode: str | None = None,
        job_id: str | None = None,
        schedule_at: str | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Record a published or natively scheduled media batch idempotently."""
        fp = (fingerprint or "").strip()
        if not fp:
            raise ValueError("fingerprint must be a non-empty string.")
        norm_status = str(status or "").strip().upper()
        if norm_status not in ALLOWED_STATUSES:
            raise ValueError(
                f"Invalid status {status!r}; expected one of {sorted(ALLOWED_STATUSES)}."
            )
        norm_platform = (platform or "instagram").strip().lower()
        norm_hashes = sorted(str(h) for h in file_hashes) if file_hashes is not None else []
        norm_ts = (
            timestamp.strip()
            if isinstance(timestamp, str) and timestamp.strip()
            else _now_utc_iso()
        )

        with self._locked(exclusive=True):
            ledger, is_corrupt = self._read_and_parse_unlocked()
            if is_corrupt:
                self._backup_corrupt_unlocked()
                ledger = _empty_ledger()

            entries: list[dict[str, Any]] = ledger["entries"]
            for existing in entries:
                if existing.get("fingerprint") != fp:
                    continue
                if str(existing.get("status") or "").upper() != norm_status:
                    continue
                if job_id is not None:
                    is_match = existing.get("job_id") == job_id
                else:
                    is_match = (
                        str(existing.get("platform") or "instagram").lower() == norm_platform
                        and existing.get("batch_id") == batch_id
                    )
                if is_match:
                    if norm_hashes and not existing.get("file_hashes"):
                        existing["file_hashes"] = norm_hashes
                    if account is not None:
                        existing["account"] = account
                    if schedule_mode is not None:
                        existing["schedule_mode"] = schedule_mode
                    if schedule_at is not None:
                        existing["schedule_at"] = schedule_at
                    if timestamp is not None:
                        existing["timestamp"] = norm_ts
                    self._atomic_save_unlocked(ledger)
                    return dict(existing)

            entry: dict[str, Any] = {
                "fingerprint": fp,
                "file_hashes": norm_hashes,
                "batch_id": batch_id,
                "account": account,
                "platform": norm_platform,
                "status": norm_status,
                "schedule_mode": schedule_mode,
                "job_id": job_id,
                "schedule_at": schedule_at,
                "timestamp": norm_ts,
            }
            entries.append(entry)
            self._atomic_save_unlocked(ledger)
            return dict(entry)

    def lookup_fingerprint(self, fingerprint: str) -> dict[str, Any] | None:
        """Return the most recent matching entry (preferring PUBLISHED over SCHEDULED)."""
        fp = (fingerprint or "").strip()
        if not fp:
            return None
        ledger = self._load_ledger_with_recovery()
        matches: list[tuple[int, dict[str, Any]]] = [
            (idx, entry)
            for idx, entry in enumerate(ledger["entries"])
            if entry.get("fingerprint") == fp
        ]
        if not matches:
            return None

        def _sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, str, int]:
            idx, entry = item
            priority = 1 if str(entry.get("status") or "").upper() == "PUBLISHED" else 0
            return (priority, str(entry.get("timestamp") or ""), idx)

        _, best = max(matches, key=_sort_key)
        return dict(best)

    def is_already_posted(self, fingerprint: str) -> bool:
        """Return True if the fingerprint exists in the publish_history ledger."""
        return bool(self.lookup_fingerprint(fingerprint))

    def list_entries(
        self,
        *,
        status: str | None = None,
        platform: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return newest-first list of ledger entries, optionally filtered."""
        ledger = self._load_ledger_with_recovery()
        norm_status = status.strip().upper() if status is not None else None
        norm_platform = platform.strip().lower() if platform is not None else None

        filtered: list[tuple[int, dict[str, Any]]] = []
        for idx, entry in enumerate(ledger["entries"]):
            if norm_status is not None and str(entry.get("status") or "").upper() != norm_status:
                continue
            if (
                norm_platform is not None
                and str(entry.get("platform") or "instagram").lower() != norm_platform
            ):
                continue
            filtered.append((idx, entry))

        filtered.sort(
            key=lambda item: (str(item[1].get("timestamp") or ""), item[0]),
            reverse=True,
        )
        return [dict(entry) for _, entry in filtered]
