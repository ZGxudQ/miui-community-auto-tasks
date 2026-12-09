"""Configuration loading from GitHub Actions Secrets / Environment Variables."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

DEFAULT_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 14; 23116PN5BC Build/UKQ1.230804.001; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/126.0.6478.186 "
    "Mobile Safari/537.36"
)

DEFAULT_COMMUNITY_UA = (
    "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Version/4.0 Chrome/126.0.6478.186 Mobile Safari/537.36"
)

TASK_FLAG_NAMES = (
    "CheckIn",
    "BrowseUserPage",
    "BrowsePost",
    "BrowseVideoPost",
    "ThumbUp",
    "BrowseSpecialPage",
    "BoardFollow",
    "CarrotPull",
    "WxSign",
)

DEFAULT_ENABLED_TASKS = ("CheckIn", "BrowsePost", "BrowseUserPage", "WxSign")

_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")

logger = logging.getLogger("miui_checkin")


def mask_secret(value: Optional[str]) -> None:
    """Register a sensitive string with GitHub Actions log masker."""
    if not value or os.getenv("GITHUB_ACTIONS") != "true":
        return
    clean = str(value).strip()
    if len(clean) >= 4:
        print(f"::add-mask::{clean}", flush=True)


def mask_uid(uid: str) -> str:
    """Mask a UID for display in summaries/logs."""
    text = str(uid or "").strip()
    if not text:
        return "unknown"
    if len(text) <= 4:
        return "*" * len(text)
    if len(text) <= 7:
        return f"{text[:2]}***{text[-2:]}"
    return f"{text[:3]}***{text[-3:]}"


def md5_upper(raw: str) -> str:
    """Return uppercase 32-char MD5 hex digest."""
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


def normalize_password(password: Optional[str]) -> str:
    """Convert plaintext password to uppercase MD5; preserve empty or 32-char hex."""
    if not password:
        return ""
    value = str(password).strip()
    if not value:
        return ""
    if _HEX32_RE.match(value):
        return value.upper()
    return md5_upper(value)


def parse_cookies(cookies: Union[Dict[str, Any], str, None]) -> Dict[str, str]:
    """Parse cookie dict, JSON string, or HTTP Cookie header string into dict."""
    if not cookies:
        return {}
    if isinstance(cookies, dict):
        return {
            str(k).strip(): str(v).strip()
            for k, v in cookies.items()
            if k is not None and v is not None and str(v).strip() != ""
        }
    text = str(cookies).strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                return parse_cookies(loaded)
        except json.JSONDecodeError:
            pass
    result: Dict[str, str] = {}
    for part in text.split(";"):
        part = part.strip()
        if "=" in part:
            key, val = part.split("=", 1)
            key = key.strip()
            val = val.strip()
            if key and val:
                result[key] = val
    return result


def parse_structured_env(raw: Optional[str]) -> Any:
    """Parse a JSON or YAML string from an environment variable."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return yaml.safe_load(text)


def _to_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


@dataclass
class AccountConfig:
    """Single Xiaomi Community account configuration."""

    uid: str = ""
    password: str = ""
    cookies: Dict[str, str] = field(default_factory=dict)
    login_user_agent: str = DEFAULT_MOBILE_UA
    user_agent: str = DEFAULT_COMMUNITY_UA
    device: str = ""
    device_model: str = ""
    name: str = ""

    CheckIn: bool = True
    BrowseUserPage: bool = True
    BrowsePost: bool = True
    BrowseVideoPost: bool = False
    ThumbUp: bool = False
    BrowseSpecialPage: bool = False
    BoardFollow: bool = False
    CarrotPull: bool = False
    WxSign: bool = True

    def __post_init__(self) -> None:
        self.uid = str(self.uid or "").strip()
        self.password = normalize_password(self.password)
        self.cookies = parse_cookies(self.cookies)
        if not self.login_user_agent or not str(self.login_user_agent).strip():
            self.login_user_agent = DEFAULT_MOBILE_UA
        if not self.user_agent or not str(self.user_agent).strip():
            self.user_agent = DEFAULT_COMMUNITY_UA

    @property
    def display_name(self) -> str:
        if self.name:
            return self.name
        return mask_uid(self.uid) if self.uid else "Account"

    def mask_all_secrets(self) -> None:
        mask_secret(self.password)
        for key in (
            "passToken",
            "miui_vip_a_serviceToken",
            "miui_vip_a_slh",
            "miui_vip_a_ph",
            "cUserId",
        ):
            mask_secret(self.cookies.get(key))

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_tasks: Optional[List[str]] = None) -> "AccountConfig":
        raw = dict(data or {})
        cookies = parse_cookies(raw.get("cookies"))
        pass_token = raw.get("pass_token") or raw.get("passToken")
        if pass_token and not cookies.get("passToken"):
            cookies["passToken"] = str(pass_token).strip()

        enabled_defaults = set(default_tasks if default_tasks is not None else DEFAULT_ENABLED_TASKS)
        has_explicit_task_flag = any(flag in raw for flag in TASK_FLAG_NAMES)

        task_kwargs: Dict[str, bool] = {}
        for flag in TASK_FLAG_NAMES:
            if flag in raw:
                task_kwargs[flag] = _to_bool(raw[flag])
            elif has_explicit_task_flag:
                # If the user explicitly configured task flags in their dict, unset flags default to False
                task_kwargs[flag] = False
            else:
                task_kwargs[flag] = flag in enabled_defaults

        # Support shorthand `tasks: ["CheckIn", "BrowsePost"]` or `"CheckIn,BrowsePost"`
        if "tasks" in raw and raw["tasks"] is not None:
            tasks_val = raw["tasks"]
            if isinstance(tasks_val, str):
                selected = {item.strip() for item in tasks_val.split(",") if item.strip()}
            elif isinstance(tasks_val, list):
                selected = {str(item).strip() for item in tasks_val if str(item).strip()}
            else:
                selected = set()
            for flag in TASK_FLAG_NAMES:
                task_kwargs[flag] = flag in selected

        return cls(
            uid=str(raw.get("uid", "")).strip(),
            password=str(raw.get("password", "")),
            cookies=cookies,
            login_user_agent=str(raw.get("login_user_agent") or DEFAULT_MOBILE_UA),
            user_agent=str(raw.get("user_agent") or DEFAULT_COMMUNITY_UA),
            device=str(raw.get("device", "")),
            device_model=str(raw.get("device_model", "")),
            name=str(raw.get("name", "")),
            **task_kwargs,
        )


@dataclass
class PreferenceConfig:
    """Captcha solver and runtime preference settings."""

    two_captcha_api_key: str = ""
    geetest_url: str = ""
    geetest_method: str = "post"
    geetest_params: Dict[str, Any] = field(default_factory=dict)
    geetest_data: Dict[str, Any] = field(default_factory=dict)
    geetest_validate_path: str = "$.data.validate"
    geetest_challenge_path: str = "$.data.challenge"
    geetest_result_path: str = "$"
    get_geetest_url: str = ""
    get_geetest_method: str = "post"
    get_geetest_params: Dict[str, Any] = field(default_factory=dict)
    get_geetest_data: Dict[str, Any] = field(default_factory=dict)
    get_geetest_validate_path: str = "$"
    get_geetest_challenge_path: str = "$"
    get_geetest_try_count: int = 20

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "PreferenceConfig":
        raw = dict(data or {})
        api_key = (
            raw.get("two_captcha_api_key")
            or raw.get("api_key")
            or os.getenv("TWO_CAPTCHA_API_KEY")
            or os.getenv("MIUI_2CAPTCHA_KEY")
            or ""
        )
        return cls(
            two_captcha_api_key=str(api_key).strip(),
            geetest_url=str(raw.get("geetest_url") or os.getenv("GEETEST_URL") or "").strip(),
            geetest_method=str(raw.get("geetest_method") or os.getenv("GEETEST_METHOD") or "post").lower(),
            geetest_params=dict(raw.get("geetest_params") or parse_structured_env(os.getenv("GEETEST_PARAMS")) or {}),
            geetest_data=dict(raw.get("geetest_data") or parse_structured_env(os.getenv("GEETEST_DATA")) or {}),
            geetest_validate_path=str(raw.get("geetest_validate_path") or os.getenv("GEETEST_VALIDATE_PATH") or "$.data.validate"),
            geetest_challenge_path=str(raw.get("geetest_challenge_path") or os.getenv("GEETEST_CHALLENGE_PATH") or "$.data.challenge"),
            geetest_result_path=str(raw.get("geetest_result_path") or os.getenv("GEETEST_RESULT_PATH") or "$"),
            get_geetest_url=str(raw.get("get_geetest_url") or os.getenv("GET_GEETEST_URL") or "").strip(),
            get_geetest_method=str(raw.get("get_geetest_method") or os.getenv("GET_GEETEST_METHOD") or "post").lower(),
            get_geetest_params=dict(raw.get("get_geetest_params") or parse_structured_env(os.getenv("GET_GEETEST_PARAMS")) or {}),
            get_geetest_data=dict(raw.get("get_geetest_data") or parse_structured_env(os.getenv("GET_GEETEST_DATA")) or {}),
            get_geetest_validate_path=str(raw.get("get_geetest_validate_path") or os.getenv("GET_GEETEST_VALIDATE_PATH") or "$"),
            get_geetest_challenge_path=str(raw.get("get_geetest_challenge_path") or os.getenv("GET_GEETEST_CHALLENGE_PATH") or "$"),
            get_geetest_try_count=int(raw.get("get_geetest_try_count") or os.getenv("GET_GEETEST_TRY_COUNT") or 20),
        )


@dataclass
class OnePushConfig:
    """Optional onepush configuration."""

    notifier: str = ""
    params: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "OnePushConfig":
        raw = dict(data or {})
        notifier = str(raw.get("notifier") or os.getenv("ONEPUSH_NOTIFIER") or "").strip()
        params = raw.get("params")
        if not params:
            params = parse_structured_env(os.getenv("ONEPUSH_PARAMS")) or {}
        if not isinstance(params, dict):
            params = {}
        return cls(notifier=notifier, params=params)


@dataclass
class AppConfig:
    """Top-level application configuration."""

    accounts: List[AccountConfig] = field(default_factory=list)
    preference: PreferenceConfig = field(default_factory=PreferenceConfig)
    onepush: OnePushConfig = field(default_factory=OnePushConfig)
    state_file: Path = Path(".miui_state/state.enc")

    def mask_all_secrets(self) -> None:
        mask_secret(self.preference.two_captcha_api_key)
        for account in self.accounts:
            account.mask_all_secrets()
        for key, val in (self.onepush.params or {}).items():
            if isinstance(val, str) and any(
                s in key.lower() for s in ("token", "key", "secret", "pass", "hook", "url")
            ):
                mask_secret(val)
        for mapping in (
            self.preference.geetest_params,
            self.preference.geetest_data,
            self.preference.get_geetest_params,
            self.preference.get_geetest_data,
        ):
            for key, val in (mapping or {}).items():
                if isinstance(val, str) and any(
                    s in key.lower() for s in ("token", "key", "secret", "pass", "auth")
                ):
                    mask_secret(val)


def _parse_default_tasks_env() -> Optional[List[str]]:
    raw = os.getenv("MIUI_TASKS", "").strip()
    if not raw:
        return None
    if raw.lower() == "all":
        return list(TASK_FLAG_NAMES)
    return [item.strip() for item in raw.split(",") if item.strip()]


def load_config(config_path: Optional[Union[str, Path]] = None) -> AppConfig:
    """Load configuration with precedence:
    1. `MIUI_CONFIG` (full JSON/YAML config in a single Secret)
    2. `MIUI_ACCOUNTS` (JSON/YAML account list Secret) + global env vars
    3. Single-account env vars (`MIUI_UID`, `MIUI_PASSWORD`, `MIUI_PASS_TOKEN`, `MIUI_COOKIES`)
    4. Optional local config file (`config_path` or `data/config.yaml` / `data/config.json`)
    """
    state_file = Path(os.getenv("MIUI_STATE_FILE", ".miui_state/state.enc"))
    default_tasks = _parse_default_tasks_env()

    # 1. Full config in MIUI_CONFIG
    raw_full = parse_structured_env(os.getenv("MIUI_CONFIG"))
    if isinstance(raw_full, dict):
        pref_dict = raw_full.get("preference") or {}
        geetest_override = parse_structured_env(os.getenv("MIUI_GEETEST_CONFIG"))
        if isinstance(geetest_override, dict):
            pref_dict = {**pref_dict, **geetest_override}

        accounts_raw = raw_full.get("accounts") or []
        accounts = [
            AccountConfig.from_dict(item, default_tasks=default_tasks)
            for item in accounts_raw
            if isinstance(item, dict)
        ]
        cfg = AppConfig(
            accounts=accounts,
            preference=PreferenceConfig.from_dict(pref_dict),
            onepush=OnePushConfig.from_dict(raw_full.get("ONEPUSH") or raw_full.get("onepush")),
            state_file=state_file,
        )
        cfg.mask_all_secrets()
        return cfg

    # Shared preference & onepush from env
    geetest_cfg = parse_structured_env(os.getenv("MIUI_GEETEST_CONFIG"))
    pref = PreferenceConfig.from_dict(geetest_cfg if isinstance(geetest_cfg, dict) else {})
    onepush = OnePushConfig.from_dict({})

    # 2. MIUI_ACCOUNTS JSON/YAML list
    raw_accounts = parse_structured_env(os.getenv("MIUI_ACCOUNTS"))
    if isinstance(raw_accounts, dict):
        raw_accounts = [raw_accounts]
    if isinstance(raw_accounts, list) and raw_accounts:
        accounts = [
            AccountConfig.from_dict(item, default_tasks=default_tasks)
            for item in raw_accounts
            if isinstance(item, dict)
        ]
        cfg = AppConfig(accounts=accounts, preference=pref, onepush=onepush, state_file=state_file)
        cfg.mask_all_secrets()
        return cfg

    # 3. Single-account simple Secrets
    uid = os.getenv("MIUI_UID", "").strip()
    password = os.getenv("MIUI_PASSWORD", "").strip()
    pass_token = os.getenv("MIUI_PASS_TOKEN", "").strip()
    cookies_env = os.getenv("MIUI_COOKIES", "").strip()

    if any((uid, password, pass_token, cookies_env)):
        account_dict: Dict[str, Any] = {
            "uid": uid,
            "password": password,
            "pass_token": pass_token,
            "cookies": cookies_env,
            "login_user_agent": os.getenv("MIUI_LOGIN_UA", "").strip() or DEFAULT_MOBILE_UA,
            "user_agent": os.getenv("MIUI_USER_AGENT", "").strip() or DEFAULT_COMMUNITY_UA,
            "device": os.getenv("MIUI_DEVICE", "").strip(),
            "device_model": os.getenv("MIUI_DEVICE_MODEL", "").strip(),
            "name": os.getenv("MIUI_ACCOUNT_NAME", "").strip(),
        }
        if default_tasks is not None:
            account_dict["tasks"] = default_tasks
        cfg = AppConfig(
            accounts=[AccountConfig.from_dict(account_dict, default_tasks=default_tasks)],
            preference=pref,
            onepush=onepush,
            state_file=state_file,
        )
        cfg.mask_all_secrets()
        return cfg

    # 4. Optional local config file fallback (convenient for local dev/testing)
    candidates: List[Path] = []
    if config_path:
        candidates.append(Path(config_path))
    env_path = os.getenv("MIUITASK_CONFIG_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend([Path("data/config.yaml"), Path("data/config.json")])

    for path in candidates:
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            parsed = parse_structured_env(content)
            if isinstance(parsed, dict):
                accounts_raw = parsed.get("accounts") or []
                accounts = [
                    AccountConfig.from_dict(item, default_tasks=default_tasks)
                    for item in accounts_raw
                    if isinstance(item, dict)
                ]
                cfg = AppConfig(
                    accounts=accounts,
                    preference=PreferenceConfig.from_dict(parsed.get("preference")),
                    onepush=OnePushConfig.from_dict(parsed.get("ONEPUSH") or parsed.get("onepush")),
                    state_file=state_file,
                )
                cfg.mask_all_secrets()
                return cfg

    # Return empty config (e.g., for initial QR login mode before secrets are set)
    cfg = AppConfig(accounts=[], preference=pref, onepush=onepush, state_file=state_file)
    cfg.mask_all_secrets()
    return cfg
