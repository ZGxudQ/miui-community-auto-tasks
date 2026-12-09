"""Xiaomi Community daily check-in and growth point tasks."""

from __future__ import annotations

import logging
import string
import time
from typing import Any, Dict, List, Optional, Tuple, Type
from urllib.parse import urlparse

import requests

from .config import AccountConfig
from .crypto_utils import random_chars
from .models import ApiResultHandler, DailyTaskItem, SignResultHandler, UserInfoResult

logger = logging.getLogger("miui_checkin")


def encode_multipart_formdata(fields: Dict[str, str], boundary: str) -> Tuple[bytes, str]:
    """Build a UTF-8 `multipart/form-data` payload matching WebKit FormData."""
    parts: List[bytes] = []
    for key, value in fields.items():
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        parts.append(f"{value}\r\n".encode("utf-8"))
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class BaseTask:
    """Base handler for Xiaomi Community daily tasks."""

    NAME: str = ""
    ALIASES: Tuple[str, ...] = ()
    CONFIG_KEY: str = ""
    PARAMS: Dict[str, Any] = {}
    DATA: Dict[str, Any] = {}
    FORMDATA: Dict[str, Any] = {}
    URL_SIGN: str = ""

    AVAILABLE_TASKS: Dict[str, Type["BaseTask"]] = {}

    def __init__(
        self,
        account: AccountConfig,
        token: Optional[str] = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.account = account
        self.cookies = account.cookies
        self.token = token
        self.user_agent = account.user_agent
        self.session = session or requests.Session()
        self.level_display: str = ""

    def _build_headers(self, url: str) -> Dict[str, str]:
        host = urlparse(url).netloc or "api-alpha.vip.miui.com"
        return {
            "Host": host,
            "Connection": "keep-alive",
            "Pragma": "no-cache",
            "Cache-Control": "no-cache",
            "sec-ch-ua": "Not_A",
            "Accept": "application/json",
            "sec-ch-ua-mobile": "?1",
            "User-Agent": self.user_agent,
            "sec-ch-ua-platform": "Android",
            "Origin": "https://web-alpha.vip.miui.com",
            "X-Requested-With": "com.xiaomi.vipaccount",
            "Sec-Fetch-Site": "same-site",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
            "Referer": "https://web-alpha.vip.miui.com/",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        }

    def _build_base_params(self) -> Dict[str, Any]:
        return {
            "ref": "vipAccountShortcut",
            "pathname": "/mio/detail",
            "version": "dev.20231205",
            "miui_version": "V816.0.23.12.11.DEV",
            "android_version": "14",
            "oaid": random_chars(16, "0123456789abcdefghijklmnopqrstuvwxyz"),
            "device": self.account.device,
            "restrict_imei": "",
            "miui_big_version": "V816",
            "model": self.account.device_model,
            "androidVersion": "14",
            "miuiBigVersion": "V816",
            "miui_vip_a_ph": None,
        }

    def _prepare_form_fields(self, raw_fields: Dict[str, Any]) -> Dict[str, str]:
        fields: Dict[str, str] = {}
        for key, value in raw_fields.items():
            fields[key] = str(value)
        if "miui_vip_a_ph" in self.cookies:
            fields["miui_vip_a_ph"] = self.cookies["miui_vip_a_ph"]
        elif "miui_vip_a_ph" in fields and fields["miui_vip_a_ph"] == "{miui_vip_a_ph}":
            fields["miui_vip_a_ph"] = ""
        if "token" in fields:
            fields["token"] = self.token or ""
        return fields

    def check_daily_tasks(self, quiet: bool = False) -> List[DailyTaskItem]:
        """Query Xiaomi Community daily task status list."""
        tasks_result: List[DailyTaskItem] = []
        last_text = ""
        last_err: Optional[Exception] = None
        for _ in range(3):
            try:
                resp = self.session.get(
                    "https://api-alpha.vip.miui.com/mtop/planet/vip/member/getCheckinPageCakeList",
                    cookies=self.cookies,
                    timeout=20,
                )
                last_text = resp.text
                logger.debug("每日任务列表返回: %s", last_text)
                api_data = ApiResultHandler(resp.json())
                if not api_data.success:
                    if not quiet:
                        logger.error("获取每日任务状态失败: %s", api_data.message)
                    return []

                for section in (api_data.data or []):
                    if isinstance(section, dict) and section.get("cakeType") == 1:
                        head = section.get("head") or {}
                        if head.get("desc") == "社区成长等级" and head.get("title"):
                            self.level_display = str(head["title"]).strip()

                sections = [
                    section
                    for section in (api_data.data or [])
                    if isinstance(section, dict)
                    and section.get("head", {}).get("title") in ("每日任务", "其他任务")
                ]
                seen_names = set()
                for section in sections:
                    for item in section.get("data") or []:
                        name = str(item.get("title") or "").strip()
                        if not name:
                            continue
                        desc = str(item.get("desc") or "")
                        completed = item.get("showType") == 0
                        tasks_result.append(DailyTaskItem(name=name, completed=completed, desc=desc))
                        seen_names.add(name)

                wx_names = {WxSign.NAME, *WxSign.ALIASES}
                if not (seen_names & wx_names):
                    tasks_result.append(
                        DailyTaskItem(name=WxSign.NAME, completed=False, desc=WxSign.NAME)
                    )
                return tasks_result
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not quiet and last_err:
            logger.error("获取每日任务失败: %s (body=%s)", last_err, last_text[:300])
        return []

    def execute(self) -> Tuple[bool, str, str]:
        """Run this task.

        Returns `(success, reason_code, detail_message)` where `reason_code` is
        `"ok"`, `"cookie"`, `"no_token"`, or `"error"`.
        """
        last_text = ""
        last_err: Optional[Exception] = None
        for _ in range(3):
            try:
                headers = self._build_headers(self.URL_SIGN)
                params = self._build_base_params()
                task_params = self.PARAMS.copy()
                if "miui_vip_a_ph" in self.cookies:
                    task_params["miui_vip_a_ph"] = self.cookies["miui_vip_a_ph"]
                elif task_params.get("miui_vip_a_ph") == "{miui_vip_a_ph}":
                    task_params["miui_vip_a_ph"] = ""
                if "token" in task_params:
                    task_params["token"] = self.token
                params.update(task_params)
                params["version"] = self.user_agent.split("/")[-1]

                body: Any = None
                if self.FORMDATA:
                    raw_form = self.get_formdata()
                    if "token" in raw_form and not self.token:
                        logger.warning("未获取到风控 token，跳过任务: %s", self.NAME)
                        return False, "no_token", "未获取到风控 token（可能需要配置 2Captcha）"
                    fields = self._prepare_form_fields(raw_form)
                    boundary = (
                        "----WebKitFormBoundaryZ"
                        + random_chars(16, string.ascii_letters + string.digits)
                    )
                    body, content_type = encode_multipart_formdata(fields, boundary)
                    headers["Content-Type"] = content_type
                elif self.DATA:
                    raw_data = self.get_data()
                    if "token" in raw_data and not self.token:
                        logger.warning("未获取到风控 token，跳过任务: %s", self.NAME)
                        return False, "no_token", "未获取到风控 token"
                    body = self._prepare_form_fields(raw_data)

                resp = self.session.post(
                    self.URL_SIGN,
                    params=params,
                    data=body,
                    cookies=self.cookies,
                    headers=headers,
                    timeout=25,
                )
                last_text = resp.text
                logger.debug("[%s] 响应: %s", self.NAME, last_text)
                api_data = SignResultHandler(resp.json())

                if api_data:
                    if api_data.growth:
                        detail = f"成长值 +{api_data.growth}"
                    else:
                        detail = api_data.message or "完成"
                    logger.info("[%s] %s 成功: %s", self.account.display_name, self.NAME, detail)
                    return True, "ok", detail
                if api_data.cookie_invalid:
                    logger.error("[%s] %s 失败: Cookie 无效 (401)", self.account.display_name, self.NAME)
                    return False, "cookie", "Cookie 无效"
                detail = api_data.message or f"状态码 {api_data.status}"
                logger.error("[%s] %s 失败: %s", self.account.display_name, self.NAME, detail)
                return False, "error", detail
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        logger.error("[%s] %s 重试失败: %s (body=%s)", self.account.display_name, self.NAME, last_err, last_text[:300])
        return False, "error", f"请求异常: {last_err}"

    def get_formdata(self) -> Dict[str, Any]:
        return self.FORMDATA.copy()

    def get_data(self) -> Dict[str, Any]:
        return self.DATA.copy()

    def fetch_user_info(self) -> UserInfoResult:
        """Query current user community level and growth points."""
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": self.user_agent,
            "Request-Container-Mark": "android",
            "Host": "api-alpha.vip.miui.com",
            "Connection": "Keep-Alive",
        }
        last_err: Optional[Exception] = None
        for _ in range(3):
            try:
                resp = self.session.get(
                    "https://api-alpha.vip.miui.com/mtop/planet/vip/homepage/mineInfo",
                    cookies=self.cookies,
                    headers=headers,
                    timeout=20,
                )
                logger.debug("用户信息返回: %s", resp.text)
                api_data = ApiResultHandler(resp.json())
                if api_data.success:
                    return UserInfoResult.from_api(api_data.data)
                logger.error("获取用户信息失败: %s", api_data.message)
                return UserInfoResult()
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if last_err:
            logger.error("获取用户信息重试失败: %s", last_err)
        return UserInfoResult()


class CheckIn(BaseTask):
    NAME = "每日签到"
    CONFIG_KEY = "CheckIn"
    PARAMS = {
        "ref": "vipAccountShortcut",
        "pathname": "/mio/checkIn",
        "version": "dev.231026",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    FORMDATA = {"miui_vip_a_ph": "{miui_vip_a_ph}", "token": "{token}"}
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/user/checkinV2"


class BrowsePost(BaseTask):
    NAME = "浏览帖子超过10秒"
    CONFIG_KEY = "BrowsePost"
    PARAMS = {
        "ref": "vipAccountShortcut",
        "pathname": "/mio/detail",
        "version": "dev.231026",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    FORMDATA = {"action": "BROWSE_POST_10S", "miui_vip_a_ph": "{miui_vip_a_ph}"}
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/member/addCommunityGrowUpPointByActionV2"


class BrowseUserPage(BaseTask):
    NAME = "浏览个人主页10s"
    CONFIG_KEY = "BrowseUserPage"
    PARAMS = {
        "ref": "vipAccountShortcut",
        "pathname": "/mio/detail",
        "version": "dev.231026",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    FORMDATA = {
        "action": "BROWSE_SPECIAL_PAGES_USER_HOME",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/member/addCommunityGrowUpPointByActionV2"


class BrowseSpecialPage(BaseTask):
    NAME = "浏览指定专题页"
    CONFIG_KEY = "BrowseSpecialPage"
    PARAMS = {
        "ref": "vipAccountShortcut",
        "pathname": "/mio/detail",
        "version": "dev.231026",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    FORMDATA = {
        "action": "BROWSE_SPECIAL_PAGES_SPECIAL_PAGE",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/member/addCommunityGrowUpPointByActionV2"


class BrowseVideoPost(BaseTask):
    NAME = "浏览指定页面的多个视频超过5分钟（中途退出重新计算时间）"
    CONFIG_KEY = "BrowseVideoPost"
    PARAMS = {
        "ref": "vipAccountShortcut",
        "pathname": "/mio/detail",
        "version": "dev.231026",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    FORMDATA = {"action": "BROWSE_VIDEO_POST", "miui_vip_a_ph": "{miui_vip_a_ph}"}
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/member/addCommunityGrowUpPointByActionV2"


class BoardFollow(BaseTask):
    NAME = "加入小米圈子"
    CONFIG_KEY = "BoardFollow"
    PARAMS = {
        "pathname": "/mio/allboard",
        "version": "dev.20051",
        "boardId": "558495",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    URL_SIGN = "https://api-alpha.vip.miui.com/api/community/board/follow"


class BoardUnFollow(BaseTask):
    NAME = "退出小米圈子"
    CONFIG_KEY = "BoardFollow"
    PARAMS = {
        "pathname": "/mio/allboard",
        "version": "dev.20051",
        "boardId": "558495",
        "miui_vip_a_ph": "{miui_vip_a_ph}",
    }
    URL_SIGN = "https://api-alpha.vip.miui.com/api/community/board/unfollow"


class ThumbUp(BaseTask):
    NAME = "点赞他人帖子"
    CONFIG_KEY = "ThumbUp"
    FORMDATA = {"postId": "36625780", "sign": "36625780", "timestamp": ""}
    URL_SIGN = "https://api-alpha.vip.miui.com/mtop/planet/vip/content/announceThumbUp"

    def get_formdata(self) -> Dict[str, Any]:
        return {
            "postId": "36625780",
            "sign": "36625780",
            "timestamp": str(int(round(time.time() * 1000))),
        }


class CarrotPull(BaseTask):
    NAME = "参与拔萝卜获得奖励"
    CONFIG_KEY = "CarrotPull"
    FORMDATA = {"miui_vip_a_ph": "{miui_vip_a_ph}"}
    URL_SIGN = "https://api-alpha.vip.miui.com/api/carrot/pull"


class WxSign(BaseTask):
    NAME = "小米社区微信小程序签到获成长值"
    ALIASES = ("小米社区微信小程序签到获额外成长值",)
    CONFIG_KEY = "WxSign"
    PARAMS = {"miui_vip_a_ph": "{miui_vip_a_ph}"}
    DATA = {"action": "WECHAT_CHECKIN_TASK"}
    URL_SIGN = "https://api.vip.miui.com/mtop/planet/vip/member/addCommunityGrowUpPointByActionV2"


for _task_cls in (
    CheckIn,
    BrowsePost,
    BrowseUserPage,
    BrowseSpecialPage,
    BrowseVideoPost,
    BoardFollow,
    BoardUnFollow,
    ThumbUp,
    CarrotPull,
    WxSign,
):
    BaseTask.AVAILABLE_TASKS[_task_cls.NAME] = _task_cls
    for _alias in _task_cls.ALIASES:
        BaseTask.AVAILABLE_TASKS[_alias] = _task_cls
