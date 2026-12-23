"""Background daemon worker for executing due local_queue scheduled posts."""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import os
import signal
import stat
from datetime import datetime
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, MediaGuard, PublishApprovalStore
from src.config import AppConfig, load_config
from src.platforms.base import SocialPlatformAdapter
from src.platforms.instagram import InstagramWebAdapter
from src.scheduler.models import JobStatus, ScheduleJob
from src.scheduler.store import ScheduleStore
from src.social.publish_history import PublishHistoryStore, compute_batch_fingerprint

logger = logging.getLogger(__name__)

_AUTH_REQUIRED_STATUSES = frozenset(
    {"login_required", "human_verification_required", "unknown_state"}
)


class ScheduleWorker:
    """Polls ScheduleStore for due SCHEDULED jobs and publishes them safely via an adapter."""

    def __init__(
        self,
        cfg: AppConfig,
        store: ScheduleStore,
        adapter: SocialPlatformAdapter,
        *,
        history_store: PublishHistoryStore | None = None,
        now_fn: Callable[[], datetime] | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self.cfg = cfg
        self.store = store
        self.adapter = adapter
        if history_store is not None:
            self.history_store = history_store
        else:
            default_queue = cfg.scheduler.resolved_queue_file()
            if store.queue_path.resolve() != default_queue.resolve():
                history_path = store.queue_path.parent / "publish_history.json"
            else:
                _resolve_history_path = getattr(cfg.social, "resolved_publish_history_file", None)
                history_path = (
                    _resolve_history_path()
                    if callable(_resolve_history_path)
                    else (cfg.social.resolved_screenshots_dir().parent / "publish_history.json")
                )
            self.history_store = PublishHistoryStore(history_path)
        self._now_fn = now_fn
        self._sleep_fn = sleep_fn
        self._custom_sleep = sleep_fn is not None

    def _now(self) -> datetime:
        if self._now_fn is not None:
            return self._now_fn()
        return datetime.now(ZoneInfo(self.cfg.scheduler.default_timezone))

    async def _sleep(self, seconds: float) -> None:
        if self._sleep_fn is not None:
            await self._sleep_fn(seconds)
        else:
            await asyncio.sleep(seconds)

    def _build_stage_kwargs(self, job: ScheduleJob) -> dict[str, Any]:
        """Build kwargs for adapter.stage_post matching the adapter's accepted parameters."""
        kwargs: dict[str, Any] = {
            "media_paths": job.media_paths,
            "caption": job.caption,
            "aspect_ratio": job.aspect_ratio,
            "alt_text": job.alt_text,
            "location": job.location,
        }
        optional_kwargs: dict[str, Any] = {
            "hashtags": None,
            "mentions": None,
            "mention_mode": job.mention_mode,
            "collaborator": job.collaborator,
            "photo_tag_handles": job.photo_tag_handles or None,
            "photo_tag_scope": job.photo_tag_scope,
            "schedule_at": None,
            "schedule_mode": "local_queue",
        }
        try:
            sig = inspect.signature(self.adapter.stage_post)
        except (TypeError, ValueError):
            kwargs.update(optional_kwargs)
            return kwargs

        accepts_var_kw = any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in sig.parameters.values()
        )
        for key, value in optional_kwargs.items():
            if accepts_var_kw or key in sig.parameters:
                kwargs[key] = value
        return kwargs

    async def _pause_for_auth(
        self,
        job: ScheduleJob,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        err_msg = str(
            payload.get("message")
            or payload.get("status")
            or "Authentication required"
        )
        updated = self.store.update_job_status(
            job.job_id,
            JobStatus.PAUSED_AUTH_REQUIRED,
            last_error=err_msg,
        )
        return {
            "job_id": job.job_id,
            "status": updated.status.value,
            "error": err_msg,
        }

    async def _process_single_job(self, job: ScheduleJob) -> dict[str, Any]:
        # 1. Re-validate media paths right before execution; never retry missing/invalid media.
        try:
            MediaGuard(self.cfg).validate_media_paths(job.media_paths)
        except GuardError as exc:
            updated = self.store.update_job_status(
                job.job_id,
                JobStatus.FAILED_MEDIA_MISSING,
                last_error=str(exc),
            )
            return {
                "job_id": job.job_id,
                "status": updated.status.value,
                "error": str(exc),
            }

        try:
            # 2. Verify active authentication before touching composer; never bypass auth/2FA.
            session = await self.adapter.check_session()
            if session.get("status") != "authenticated":
                return await self._pause_for_auth(job, session)

            # 3. Stage the post (caption already contains built hashtags/mentions).
            stage_res = await self.adapter.stage_post(**self._build_stage_kwargs(job))

            # 4. Pause if staging hit a login or verification challenge.
            if stage_res.get("status") in _AUTH_REQUIRED_STATUSES:
                return await self._pause_for_auth(job, stage_res)

            # 5. Consume single-use confirm_token to publish.
            confirm_token = stage_res.get("confirm_token")
            if not confirm_token:
                raise RuntimeError(
                    f"stage_post did not return a confirm_token: {stage_res!r}"
                )

            pub_res = await self.adapter.publish_staged(confirm_token)
            if isinstance(pub_res, dict) and pub_res.get("status") in _AUTH_REQUIRED_STATUSES:
                return await self._pause_for_auth(job, pub_res)

            # 6. Mark job PUBLISHED with mention resolution metadata.
            published_at = self._now().isoformat()
            resolved_mentions = list(stage_res.get("resolved_mentions") or [])
            unresolved_mentions = list(stage_res.get("unresolved_mentions") or [])
            updated = self.store.update_job_status(
                job.job_id,
                JobStatus.PUBLISHED,
                published_at=published_at,
                resolved_mentions=resolved_mentions,
                unresolved_mentions=unresolved_mentions,
            )
            try:
                fp, file_hashes = compute_batch_fingerprint(job.media_paths)
            except OSError as exc:
                logger.warning(
                    "Failed to compute media fingerprint for job %s: %s", job.job_id, exc
                )
                fp, file_hashes = "", []
            if fp:
                try:
                    self.history_store.record_publish(
                        fingerprint=fp,
                        file_hashes=file_hashes,
                        batch_id=job.job_id,
                        account=job.collaborator or getattr(job, "account", None),
                        platform=job.platform,
                        status="PUBLISHED",
                        schedule_mode="local_queue",
                        job_id=job.job_id,
                        timestamp=published_at,
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to record publish_history for job %s: %s", job.job_id, exc
                    )
            return {
                "job_id": job.job_id,
                "status": updated.status.value,
                "published_at": published_at,
                "resolved_mentions": resolved_mentions,
                "unresolved_mentions": unresolved_mentions,
                "collaborator": job.collaborator,
                "publish_result": pub_res,
            }
        except Exception as exc:
            # 7. Transient CDP/network failure: exponential backoff retry up to max_retries.
            if job.retry_count < job.max_retries:
                next_retry = job.retry_count + 1
                backoff = max(0.0, float(self.cfg.scheduler.retry_backoff_sec)) * (
                    2**job.retry_count
                )
                if self._custom_sleep:
                    await self._sleep(backoff)
                elif backoff <= 1.0:
                    await self._sleep(backoff)
                updated = self.store.update_job_status(
                    job.job_id,
                    JobStatus.SCHEDULED,
                    retry_count=next_retry,
                    last_error=str(exc),
                )
                return {
                    "job_id": job.job_id,
                    "status": updated.status.value,
                    "retry_count": next_retry,
                    "error": str(exc),
                }

            updated = self.store.update_job_status(
                job.job_id,
                JobStatus.FAILED,
                retry_count=job.retry_count,
                last_error=str(exc),
            )
            return {
                "job_id": job.job_id,
                "status": updated.status.value,
                "retry_count": job.retry_count,
                "error": str(exc),
            }

    async def process_due_jobs_once(self) -> list[dict[str, Any]]:
        """Atomically claim all due SCHEDULED jobs and process them once."""
        due_jobs = self.store.claim_due_jobs(now=self._now())
        results: list[dict[str, Any]] = []
        for job in due_jobs:
            results.append(await self._process_single_job(job))
        return results

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        """Run the polling loop until stop_event is set or KeyboardInterrupt is received."""
        pid_path = self.cfg.scheduler.resolved_pid_file()
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        pid_str = str(os.getpid())
        pid_path.write_text(f"{pid_str}\n", encoding="utf-8")

        poll_interval = max(1, min(int(self.cfg.scheduler.poll_interval_sec), 15))
        try:
            while stop_event is None or not stop_event.is_set():
                try:
                    await self.process_due_jobs_once()
                except Exception:
                    logger.exception("Unhandled error in scheduler poll cycle.")

                if stop_event is not None:
                    if stop_event.is_set():
                        break
                    if self._custom_sleep:
                        await self._sleep(poll_interval)
                        await asyncio.sleep(0)
                    else:
                        try:
                            await asyncio.wait_for(
                                stop_event.wait(), timeout=poll_interval
                            )
                            break
                        except asyncio.TimeoutError:
                            pass
                else:
                    await self._sleep(poll_interval)
                    if self._custom_sleep:
                        await asyncio.sleep(0)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            try:
                if pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == pid_str:
                    pid_path.unlink(missing_ok=True)
            except OSError:
                pass


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def get_worker_status(cfg: AppConfig) -> dict[str, Any]:
    """Return scheduler worker process liveness, queue permissions, and job counts."""
    pid_path = cfg.scheduler.resolved_pid_file()
    pid: int | None = None
    running = False

    if pid_path.exists():
        try:
            raw_pid = pid_path.read_text(encoding="utf-8").strip()
            if raw_pid:
                pid = int(raw_pid)
                running = _is_pid_running(pid)
        except (OSError, ValueError):
            pid = None
            running = False

    queue_path = cfg.scheduler.resolved_queue_file()
    queue_exists = queue_path.exists()
    queue_permissions: str | None = None
    if queue_exists:
        try:
            queue_permissions = oct(stat.S_IMODE(queue_path.stat().st_mode))
        except OSError:
            queue_permissions = None

    store = ScheduleStore(queue_path)
    jobs = store.list_jobs() if queue_exists else []
    counts: dict[str, int] = {status.value: 0 for status in JobStatus}
    for job in jobs:
        counts[job.status.value] = counts.get(job.status.value, 0) + 1

    return {
        "enabled": cfg.scheduler.enabled,
        "running": running,
        "pid": pid,
        "pid_file": str(pid_path),
        "queue_file": str(queue_path),
        "queue_exists": queue_exists,
        "queue_permissions": queue_permissions,
        "poll_interval_sec": max(1, min(int(cfg.scheduler.poll_interval_sec), 15)),
        "total_jobs": len(jobs),
        "counts": counts,
    }


async def _run_cli_async(cfg: AppConfig, *, once: bool) -> int:
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    store.ensure_initialized()
    controller = ChromeCDPController(cfg)
    approvals = PublishApprovalStore()
    adapter = InstagramWebAdapter(controller, approvals)
    worker = ScheduleWorker(cfg, store, adapter)

    try:
        if once:
            results = await worker.process_due_jobs_once()
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except (NotImplementedError, RuntimeError):
                    pass
            await worker.run_forever(stop_event=stop_event)
    finally:
        await controller.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the local scheduler worker (--once, --status, or daemon)."""
    parser = argparse.ArgumentParser(description="Local Agent Up post scheduler worker.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--once",
        action="store_true",
        help="Process currently due jobs once and exit.",
    )
    mode_group.add_argument(
        "--status",
        action="store_true",
        help="Print worker liveness and queue status as JSON and exit.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Optional path to YAML config file.",
    )
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.status:
        print(json.dumps(get_worker_status(cfg), ensure_ascii=False, indent=2))
        return 0

    try:
        return asyncio.run(_run_cli_async(cfg, once=args.once))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
