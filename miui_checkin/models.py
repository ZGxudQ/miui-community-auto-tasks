"""API response data models for Xiaomi Account & Xiaomi Community."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, NamedTuple, Optional


class ApiResultHandler:
    """Generic parser for Xiaomi Community / Account JSON responses."""

    def __init__(self, content: Dict[str, Any]) -> None:
        self.content: Dict[str, Any] = content if isinstance(content, dict) else {}
        self.data: Any = self.content.get("data")
        if self.data is None or self.data == {}:
            self.data = self.content.get("entity", {})

        self.status: Optional[int] = self.content.get("code")
        if self.status is None:
            self.status = self.content.get("status")
        if self.status is None and isinstance(self.data, dict):
            self.status = self.data.get("code")
            if self.status is None:
                self.status = self.data.get("status")

        self.message: str = str(self.content.get("message") or self.content.get("desc") or "")
        if not self.message and isinstance(self.data, dict):
            self.message = str(self.data.get("message") or self.data.get("desc") or "")

    @property
    def success(self) -> bool:
        return (
            self.status in (0, 200) or self.message in ("成功", "OK", "success")
        ) and not self.content.get("notificationUrl")


class LoginResultHandler(ApiResultHandler):
    """Parser for `account.xiaomi.com/pass/serviceLoginAuth2`."""

    def __init__(self, content: Dict[str, Any]) -> None:
        super().__init__(content)
        self.pwd = self.content.get("pwd")
        self.location: str = str(self.content.get("location") or "")
        self.pass_token: str = str(self.content.get("passToken") or "")
        raw_uid = self.content.get("userId")
        self.user_id: str = str(raw_uid) if raw_uid is not None else ""
        self.notification_url: str = str(self.content.get("notificationUrl") or "")

    @property
    def success(self) -> bool:
        return bool(self.pass_token and self.user_id) and not self.notification_url

    @property
    def need_captcha(self) -> bool:
        return (
            self.status == 87001
            or "验证码" in self.message
            or bool(self.notification_url)
        )

    @property
    def pwd_wrong(self) -> bool:
        return self.status == 70016


class DailyTaskItem(NamedTuple):
    """Single task entry returned by Xiaomi Community daily task API."""

    name: str
    completed: bool
    desc: str = ""


class SignResultHandler(ApiResultHandler):
    """Parser for check-in and daily task submission responses."""

    def __init__(self, content: Dict[str, Any]) -> None:
        super().__init__(content)
        entity = self.content.get("entity")
        if isinstance(entity, dict):
            score = entity.get("score")
            self.growth: Optional[str] = str(score) if score is not None else None
        elif isinstance(entity, int):
            self.growth = str(entity)
        else:
            self.growth = None

    def __bool__(self) -> bool:
        return self.success

    @property
    def cookie_invalid(self) -> bool:
        return self.status == 401


class TokenResultHandler(ApiResultHandler):
    """Parser for `verify.sec.xiaomi.com/captcha/v2/*` responses."""

    def __init__(self, content: Dict[str, Any]) -> None:
        super().__init__(content)
        data = self.data if isinstance(self.data, dict) else {}
        self.token: str = str(data.get("token") or "")
        self.verify_url: str = str(data.get("url") or "")
        self.result_flag: Optional[bool] = data.get("result")

    @property
    def need_verify(self) -> bool:
        return self.result_flag is False and bool(self.verify_url)

    @property
    def success(self) -> bool:
        return bool(self.token)


class GeetestResult(NamedTuple):
    """Result from Geetest captcha solver."""

    validate: str
    challenge: str
    task_id: str = ""


@dataclass
class UserInfoResult:
    """User level and growth points."""

    title: str = "未知"
    point: int = 0

    @classmethod
    def from_api(cls, data: Any) -> "UserInfoResult":
        if not isinstance(data, dict):
            return cls()
        level_info = data.get("userInfo", {}).get("userGrowLevelInfo")
        if not isinstance(level_info, dict):
            return cls()
        return cls(
            title=str(level_info.get("title") or "未知"),
            point=int(level_info.get("point") or 0),
        )


@dataclass
class TaskExecutionRecord:
    """Execution outcome of a single task."""

    name: str
    status: str  # "success", "skipped", "already_done", "failed"
    detail: str = ""


@dataclass
class AccountRunSummary:
    """Aggregated outcome for one account."""

    display_name: str
    login_ok: bool = False
    login_message: str = ""
    checkin_notice: str = ""
    level_title: str = "未知"
    growth_points: int = 0
    tasks: List[TaskExecutionRecord] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
