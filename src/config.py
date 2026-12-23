"""Shared configuration loader for local-agent-up."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "settings.yaml"
# Deprecated (v0.6.1): retained only for import compatibility; not read by load_config().
GLOBAL_HOME = Path.home() / ".local-agent-up"
GLOBAL_CONFIG_PATH = GLOBAL_HOME / "config.yaml"


def _resolve_against_root(raw: str, root: Path = PROJECT_ROOT) -> Path:
    p = Path(raw).expanduser()
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _validate_service_host(host: str, field_name: str) -> str:
    # Lazy import avoids a circular dependency with guards.py (which imports AppConfig at module level).
    from src.browser.guards import GuardError

    val = host.strip()
    if not val:
        raise GuardError(f"{field_name} must not be empty or whitespace.")
    if any(ch.isspace() for ch in val):
        raise GuardError(f"{field_name} must not contain whitespace: {host!r}")
    if "://" in val or "/" in val or "@" in val or "?" in val or "#" in val:
        raise GuardError(
            f"{field_name} must be a bare host or IP without scheme, path, or credentials: {host!r}"
        )
    return val


def _validate_service_url(url: str, field_name: str) -> str:
    from src.browser.guards import GuardError

    val = url.strip()
    if not val:
        raise GuardError(f"{field_name} must not be empty or whitespace.")
    if any(ch.isspace() for ch in val):
        raise GuardError(f"{field_name} must not contain whitespace: {url!r}")
    parsed = urlparse(val)
    if parsed.scheme not in {"http", "https"}:
        raise GuardError(
            f"{field_name} must use http or https scheme, got {parsed.scheme!r}."
        )
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise GuardError(f"{field_name} must not contain embedded credentials.")
    if not parsed.hostname:
        raise GuardError(f"{field_name} must include a valid hostname.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise GuardError(f"{field_name} contains an invalid port: {url!r}") from exc
    return val.rstrip("/")


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _validate_loopback_host(host: str, field_name: str) -> str:
    val = _validate_service_host(host, field_name)
    normalized = val[1:-1] if (val.startswith("[") and val.endswith("]")) else val
    if normalized.lower() not in _LOOPBACK_HOSTS:
        from src.browser.guards import GuardError

        raise GuardError(
            f"{field_name} must be a loopback host ({sorted(_LOOPBACK_HOSTS)}), got {host!r}."
        )
    return normalized


def _validate_port(raw_port: str, field_name: str) -> int:
    from src.browser.guards import GuardError

    val = raw_port.strip()
    if not val:
        raise GuardError(f"{field_name} must not be empty or whitespace.")
    try:
        port = int(val)
    except ValueError as exc:
        raise GuardError(f"{field_name} must be an integer port, got {raw_port!r}.") from exc
    if not (1 <= port <= 65535):
        raise GuardError(f"{field_name} must be between 1 and 65535, got {port}.")
    return port


class LlamaConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8080
    base_url_override: str | None = None
    hf_repo: str = "ggml-org/gemma-4-E4B-it-GGUF:Q8_0"
    model_alias: str = "gemma-4-e4b-it"
    ctx_size: int = 16384
    n_gpu_layers: int = 99
    batch_size: int = 2048
    ubatch_size: int = 2048
    image_max_tokens: int = 1120
    temperature: float = 0.2
    enable_jinja: bool = True
    enable_vision: bool = True

    @property
    def base_url(self) -> str:
        if self.base_url_override:
            return self.base_url_override.rstrip("/")
        return f"http://{self.host}:{self.port}/v1"

    @property
    def health_url(self) -> str:
        if self.base_url_override:
            base = self.base_url_override.rstrip("/")
            if base.endswith("/v1"):
                return f"{base[:-3]}/health"
            return f"{base}/health"
        return f"http://{self.host}:{self.port}/health"


class BridgeConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8090
    slim_system_prompt: bool = True
    max_system_chars: int = 3200
    max_tools: int = 12
    priority_tool_prefixes: list[str] = Field(
        default_factory=lambda: [
            "browser_",
            "social_",
            "mcp_social_browser_",
            "mcp_",
            "call_mcp_tool",
            "read_file",
            "view_file",
            "list_dir",
            "list_directory",
            "write_file",
            "run_command",
        ]
    )


class ViewportConfig(BaseModel):
    width: int = 1280
    height: int = 900


class BrowserConfig(BaseModel):
    mode: str = "dedicated_profile"
    cdp_host: str = "127.0.0.1"
    cdp_port: int = 9222
    profile_dir: str = "./chrome-profile"
    chrome_executable: str = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    headless: bool = False
    viewport: ViewportConfig = Field(default_factory=ViewportConfig)
    allowed_domains: list[str] = Field(
        default_factory=lambda: [
            "instagram.com",
            "www.instagram.com",
            "threads.net",
            "www.threads.net",
            "threads.com",
            "www.threads.com",
            "localhost",
            "127.0.0.1",
        ]
    )

    @property
    def cdp_url(self) -> str:
        return f"http://{self.cdp_host}:{self.cdp_port}"

    @property
    def resolved_profile_dir(self) -> Path:
        return _resolve_against_root(self.profile_dir, PROJECT_ROOT)


class SocialConfig(BaseModel):
    default_platform: str = "instagram"
    media_inbox_dir: str = "./media_inbox"
    allowed_media_extensions: list[str] = Field(
        default_factory=lambda: [".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov"]
    )
    max_media_size_mb: int = 100
    max_carousel_items: int = 10
    max_photo_tags: int = 20
    max_inbox_depth: int = 2
    auto_search_coser: bool = True
    default_photo_tag_scope: str = "first"
    publish_approval_required: bool = True
    action_delay_min_sec: float = 0.6
    action_delay_max_sec: float = 1.5
    screenshots_dir: str = "./.runtime/screenshots"
    publish_history_file: str = "./.runtime/publish_history.json"

    def resolved_media_inbox(self, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(self.media_inbox_dir, root)

    def resolved_screenshots_dir(self, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(self.screenshots_dir, root)

    def resolved_publish_history_file(self, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(self.publish_history_file, root)


class SchedulerConfig(BaseModel):
    enabled: bool = True
    default_mode: str = "local_queue"
    default_timezone: str = "Asia/Taipei"
    poll_interval_sec: int = 15
    max_retries: int = 2
    retry_backoff_sec: int = 30
    queue_file: str = "./.runtime/schedule_queue.json"
    pid_file: str = "./.runtime/scheduler.pid"

    def _resolve_path(self, raw: str, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(raw, root)

    def resolved_queue_file(self, root: Path = PROJECT_ROOT) -> Path:
        return self._resolve_path(self.queue_file, root)

    def resolved_pid_file(self, root: Path = PROJECT_ROOT) -> Path:
        return self._resolve_path(self.pid_file, root)


class VerificationConfig(BaseModel):
    templates_dir: str = "./templates"
    events_calendar_path: str = "./config/events_calendar.yaml"
    known_handles_path: str | None = None
    verify_before_stage: bool = True
    strict_verify: bool = False
    exif_max_day_diff: int = 1
    handle_check_timeout_sec: float = 5.0

    def _resolve_path(self, raw: str, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(raw, root)

    def resolved_templates_dir(self, root: Path = PROJECT_ROOT) -> Path:
        return self._resolve_path(self.templates_dir, root)

    def resolved_events_calendar_path(self, root: Path = PROJECT_ROOT) -> Path:
        return self._resolve_path(self.events_calendar_path, root)

    def resolved_known_handles_path(self, root: Path = PROJECT_ROOT) -> Path | None:
        if not self.known_handles_path:
            return None
        return self._resolve_path(self.known_handles_path, root)


class UIConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8095
    token_file: str = "./.runtime/ui.token"
    pid_file: str = "./.runtime/ui.pid"

    @field_validator("host")
    @classmethod
    def _check_host(cls, v: str) -> str:
        return _validate_loopback_host(v, "ui.host")

    @field_validator("port", mode="before")
    @classmethod
    def _check_port(cls, v: Any) -> int:
        if isinstance(v, bool):
            raise ValueError(f"ui.port must be an integer port, got bool {v!r}.")
        if isinstance(v, int):
            if not (1 <= v <= 65535):
                raise ValueError(f"ui.port must be between 1 and 65535, got {v}.")
            return v
        if isinstance(v, str):
            return _validate_port(v, "ui.port")
        raise ValueError(f"ui.port must be an integer port, got {v!r}.")

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"

    @property
    def health_url(self) -> str:
        return f"{self.base_url}/health"

    def resolved_token_file(self, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(self.token_file, root)

    def resolved_pid_file(self, root: Path = PROJECT_ROOT) -> Path:
        return _resolve_against_root(self.pid_file, root)


class AppConfig(BaseModel):
    llama: LlamaConfig = Field(default_factory=LlamaConfig)
    bridge: BridgeConfig = Field(default_factory=BridgeConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    social: SocialConfig = Field(default_factory=SocialConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    verification: VerificationConfig = Field(default_factory=VerificationConfig)
    ui: UIConfig = Field(default_factory=UIConfig)


def load_config(path: Path | str | None = None) -> AppConfig:
    candidates: list[Path] = []
    if path:
        candidates.append(Path(path).expanduser())
    else:
        env_cfg = os.environ.get("LOCAL_AGENT_CONFIG", "").strip()
        if env_cfg:
            env_cfg_path = Path(env_cfg).expanduser()
            if not env_cfg_path.exists():
                logger.warning(
                    "LOCAL_AGENT_CONFIG path does not exist (%s); falling back to %s",
                    env_cfg_path,
                    DEFAULT_CONFIG_PATH,
                )
            candidates.append(env_cfg_path)
        candidates.append(DEFAULT_CONFIG_PATH)

    cfg = AppConfig()
    for cfg_path in candidates:
        if cfg_path.exists():
            raw: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            cfg = AppConfig.model_validate(raw)
            break

    raw_data_dir = os.environ.get("LOCAL_AGENT_DATA_DIR", "").strip()
    if raw_data_dir:
        data_dir = _resolve_against_root(raw_data_dir, PROJECT_ROOT)
        cfg.social.media_inbox_dir = str(data_dir / "media_inbox")
        cfg.social.screenshots_dir = str(data_dir / "runtime" / "screenshots")
        cfg.social.publish_history_file = str(data_dir / "runtime" / "publish_history.json")
        cfg.scheduler.queue_file = str(data_dir / "runtime" / "schedule_queue.json")
        cfg.scheduler.pid_file = str(data_dir / "runtime" / "scheduler.pid")
        cfg.ui.token_file = str(data_dir / "runtime" / "ui.token")
        cfg.ui.pid_file = str(data_dir / "runtime" / "ui.pid")
        cfg.browser.profile_dir = str(data_dir / "chrome-profile")

    raw_runtime_dir = os.environ.get("LOCAL_AGENT_RUNTIME_DIR", "").strip()
    if raw_runtime_dir:
        runtime_dir = _resolve_against_root(raw_runtime_dir, PROJECT_ROOT)
        cfg.social.screenshots_dir = str(runtime_dir / "screenshots")
        cfg.social.publish_history_file = str(runtime_dir / "publish_history.json")
        cfg.scheduler.queue_file = str(runtime_dir / "schedule_queue.json")
        cfg.scheduler.pid_file = str(runtime_dir / "scheduler.pid")
        cfg.ui.token_file = str(runtime_dir / "ui.token")
        cfg.ui.pid_file = str(runtime_dir / "ui.pid")

    raw_media_inbox = os.environ.get("LOCAL_AGENT_MEDIA_INBOX", "").strip()
    if raw_media_inbox:
        cfg.social.media_inbox_dir = str(_resolve_against_root(raw_media_inbox, PROJECT_ROOT))

    raw_chrome_profile = os.environ.get("CHROME_PROFILE_DIR", "").strip()
    if raw_chrome_profile:
        cfg.browser.profile_dir = str(_resolve_against_root(raw_chrome_profile, PROJECT_ROOT))

    llama_host = os.environ.get("LLAMA_HOST")
    if llama_host is not None and llama_host != "":
        cfg.llama.host = _validate_service_host(llama_host, "LLAMA_HOST")

    llama_port = os.environ.get("LLAMA_PORT")
    if llama_port is not None and llama_port != "":
        cfg.llama.port = _validate_port(llama_port, "LLAMA_PORT")

    llama_base_url = os.environ.get("LLAMA_BASE_URL")
    if llama_base_url is not None and llama_base_url != "":
        cfg.llama.base_url_override = _validate_service_url(llama_base_url, "LLAMA_BASE_URL")

    llama_model_alias = os.environ.get("LLAMA_MODEL_ALIAS")
    if llama_model_alias is not None and llama_model_alias.strip() != "":
        cfg.llama.model_alias = llama_model_alias.strip()

    bridge_host = os.environ.get("BRIDGE_HOST")
    if bridge_host is not None and bridge_host != "":
        cfg.bridge.host = _validate_service_host(bridge_host, "BRIDGE_HOST")

    bridge_port = os.environ.get("BRIDGE_PORT")
    if bridge_port is not None and bridge_port != "":
        cfg.bridge.port = _validate_port(bridge_port, "BRIDGE_PORT")

    cdp_host = os.environ.get("CHROME_CDP_HOST")
    if cdp_host is not None and cdp_host != "":
        cfg.browser.cdp_host = _validate_service_host(cdp_host, "CHROME_CDP_HOST")

    cdp_port = os.environ.get("CHROME_CDP_PORT")
    if cdp_port is not None and cdp_port != "":
        cfg.browser.cdp_port = _validate_port(cdp_port, "CHROME_CDP_PORT")

    ui_host = os.environ.get("UI_HOST")
    if ui_host is not None and ui_host != "":
        cfg.ui.host = _validate_loopback_host(ui_host, "UI_HOST")

    ui_port = os.environ.get("UI_PORT")
    if ui_port is not None and ui_port != "":
        cfg.ui.port = _validate_port(ui_port, "UI_PORT")

    if cfg.llama.base_url_override is not None:
        cfg.llama.base_url_override = _validate_service_url(
            cfg.llama.base_url_override, "llama.base_url_override"
        )

    from src.browser.guards import GuardError

    if cfg.social.max_carousel_items < 1:
        raise GuardError(
            f"social.max_carousel_items must be >= 1, got {cfg.social.max_carousel_items}."
        )
    if cfg.social.max_photo_tags < 1:
        raise GuardError(
            f"social.max_photo_tags must be >= 1, got {cfg.social.max_photo_tags}."
        )
    if cfg.social.max_inbox_depth < 1:
        raise GuardError(
            f"social.max_inbox_depth must be >= 1, got {cfg.social.max_inbox_depth}."
        )
    if cfg.social.default_photo_tag_scope not in {"first", "all"}:
        raise GuardError(
            "social.default_photo_tag_scope must be 'first' or 'all', "
            f"got {cfg.social.default_photo_tag_scope!r}."
        )

    return cfg
