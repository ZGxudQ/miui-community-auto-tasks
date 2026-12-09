"""API response data models for Xiaomi Account & Xiaomi Community."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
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


_STREAK_TEXT_RE = re.compile(r"连续签到\s*(\d+)\s*天")


@dataclass
class CheckinInfoResult:
    """Structured check-in status, streak days, weekly record, and rule hints."""

    streak_days: Optional[int] = None
    today_checked_in: Optional[bool] = None
    today_score: Optional[int] = None
    week_detail: List[int] = field(default_factory=list)
    week_bonus_detail: List[int] = field(default_factory=list)
    rules: List[str] = field(default_factory=list)

    @classmethod
    def from_api(cls, entity: Any) -> "CheckinInfoResult":
        if not isinstance(entity, dict):
            return cls()

        streak_days: Optional[int] = None
        for key in (
            "continueCheckInDays",
            "continuousCheckinDays",
            "continueCheckinDays",
            "continuousCheckinCount",
            "continuousDays",
            "checkinDays",
            "serialCheckinDays",
            "consecutiveDays",
            "continueDays",
            "keepDays",
            "checkinCount",
        ):
            val = entity.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                streak_days = val
                break
            if isinstance(val, str) and val.strip().isdigit():
                streak_days = int(val.strip())
                break

        if streak_days is None:
            for key in ("title", "checkinTitle", "subTitle", "desc", "text"):
                val = entity.get(key)
                if isinstance(val, str):
                    match = _STREAK_TEXT_RE.search(val)
                    if match:
                        streak_days = int(match.group(1))
                        break

        raw_week = entity.get("checkin7DaysDetail")
        week_detail = [int(x) for x in raw_week] if isinstance(raw_week, list) else []
        raw_bonus = entity.get("continueCheckin7DaysDetail")
        week_bonus_detail = [int(x) for x in raw_bonus] if isinstance(raw_bonus, list) else []

        today_checked_in: Optional[bool] = None
        today_score: Optional[int] = None
        for key in ("isCheckin", "hasCheckin", "todayCheckin", "checkedIn", "isCheckedIn", "checkin"):
            val = entity.get(key)
            if isinstance(val, bool):
                today_checked_in = val
                break
            if isinstance(val, int) and val in (0, 1):
                today_checked_in = bool(val)
                break

        # Derive today's status & earned score from `checkin7DaysDetail` (Mon..Sun; -1 = future)
        if week_detail:
            past_or_today = [v for v in week_detail if v != -1]
            if past_or_today:
                today_val = past_or_today[-1]
                if today_checked_in is None:
                    today_checked_in = today_val > 0
                if today_val > 0:
                    today_score = today_val

        raw_list = entity.get("checkinInfoList") or []
        rules: List[str] = []
        for item in raw_list:
            text = str(item or "").strip()
            if not text:
                continue
            if streak_days is None:
                match = _STREAK_TEXT_RE.search(text)
                if match:
                    streak_days = int(match.group(1))
                    continue
            rules.append(text)

        return cls(
            streak_days=streak_days,
            today_checked_in=today_checked_in,
            today_score=today_score,
            week_detail=week_detail,
            week_bonus_detail=week_bonus_detail,
            rules=rules,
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
    checkin_info: CheckinInfoResult = field(default_factory=CheckinInfoResult)
    level_title: str = "未知"
    growth_points: int = 0
    tasks: List[TaskExecutionRecord] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
