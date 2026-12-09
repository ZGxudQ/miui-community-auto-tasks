"""Xiaomi Account authentication & cookie management (GitHub Actions friendly)."""

from __future__ import annotations

import json
import logging
import time
from typing import Callable, Dict, Optional, Tuple

import requests

from .config import AccountConfig, mask_secret
from .models import CheckinInfoResult, LoginResultHandler
from .tasks import BaseTask

logger = logging.getLogger("miui_checkin")

QR_LOGIN_REQUEST_URL = (
    "https://account.xiaomi.com/longPolling/loginUrl?"
    "_group=DEFAULT&_qrsize=240"
    "&qs=%253Fcallback%253Dhttps%25253A%25252F%25252Faccount.xiaomi.com%25252Fsts%25253F"
    "sign%25253DZvAtJIzsDsFe60LdaPa76nNNP58%2525253D%252526followup%25253Dhttps%2525253A"
    "%2525252F%2525252Faccount.xiaomi.com%2525252Fpass%2525252Fauth%2525252Fsecurity"
    "%2525252Fhome%252526sid%25253Dpassport%2526sid%253Dpassport%2526_group%253DDEFAULT"
    "&bizDeviceType="
    "&callback=https:%2F%2Faccount.xiaomi.com%2Fsts%3Fsign%3DZvAtJIzsDsFe60LdaPa76nNNP58"
    "%253D%26followup%3Dhttps%253A%252F%252Faccount.xiaomi.com%252Fpass%252Fauth%252F"
    "security%252Fhome%26sid%3Dpassport"
    "&theme=&sid=passport&needTheme=false&showActiveX=false"
    "&serviceParam=%7B%22checkSafePhone%22:false,%22checkSafeAddress%22:false,%22lsrp_score%22:0.0%7D"
    "&_locale=zh_CN&_sign=2%26V1_passport%26BUcblfwZ4tX84axhVUaw8t6yi2E%3D"
)

DESKTOP_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Pragma": "no-cache",
    "Referer": "https://account.xiaomi.com/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0"
    ),
    "X-Requested-With": "XMLHttpRequest",
}


def strip_xiaomi_prefix(text: str) -> str:
    """Strip Xiaomi's `&&&START&&&` JSONP protection prefix."""
    cleaned = text.strip()
    if cleaned.startswith("&&&START&&&"):
        return cleaned[len("&&&START&&&") :].strip()
    return cleaned.lstrip("&").lstrip("START").lstrip("&").strip()


def render_ascii_qrcode(url: str) -> str:
    """Render a compact Unicode QR code without requiring Pillow."""
    try:
        import qrcode
    except ImportError:
        return f"(未安装 qrcode 库，请直接打开二维码图片链接完成扫码)\n{url}"

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=1,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    lines = []
    # Pair two vertical rows using half-block characters for compact terminal display
    for row_idx in range(0, len(matrix), 2):
        top = matrix[row_idx]
        bottom = matrix[row_idx + 1] if row_idx + 1 < len(matrix) else [False] * len(top)
        chars = []
        for t, b in zip(top, bottom):
            if t and b:
                chars.append("█")
            elif t and not b:
                chars.append("▀")
            elif not t and b:
                chars.append("▄")
            else:
                chars.append(" ")
        lines.append("".join(chars))
    return "\n".join(lines)


class XiaomiAuth:
    """Handles Xiaomi Account login, cookie validation, and passToken refresh."""

    def __init__(
        self,
        account: AccountConfig,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.account = account
        self.session = session or requests.Session()

    def _has_community_cookies(self) -> bool:
        return bool(
            self.account.cookies.get("miui_vip_a_serviceToken")
            or self.account.cookies.get("miui_vip_a_ph")
        )

    def ensure_logged_in(self, force_refresh: bool = False) -> Tuple[bool, str]:
        """Ensure account has valid Xiaomi Community cookies.

        Flow:
        1. Reuse existing cookies if valid.
        2. Refresh cookies using `passToken` + `uid`.
        3. Fall back to `serviceLoginAuth2` password login (if uid + password set).

        Never hangs on interactive QR prompts during unattended runs.
        """
        if not force_refresh and self._has_community_cookies():
            tasks = BaseTask(self.account, session=self.session).check_daily_tasks(quiet=True)
            if tasks:
                logger.info("[%s] 现有 Cookie 有效，跳过登录", self.account.display_name)
                return True, "Cookie 有效（复用缓存）"
            logger.info("[%s] 现有 Cookie 已失效，尝试刷新...", self.account.display_name)

        # Step 2: Refresh via passToken
        pass_token = self.account.cookies.get("passToken", "").strip()
        if pass_token and self.account.uid:
            refreshed = self.get_cookies_by_passtk(self.account.uid, pass_token)
            if refreshed:
                self.account.cookies.update(refreshed)
                self.account.cookies["passToken"] = pass_token
                self.account.mask_all_secrets()
                logger.info("[%s] 已通过 passToken 成功刷新社区 Cookie", self.account.display_name)
                return True, "passToken 刷新成功"
            logger.warning(
                "[%s] passToken 刷新 Cookie 失败（可能已过期或 UA 异常）",
                self.account.display_name,
            )

        # Step 3: Password login
        if not self.account.uid or not self.account.password:
            msg = "未提供有效 Cookie / passToken，且缺少账号密码（请配置 MIUI_PASS_TOKEN 或运行扫码登录工作流）"
            logger.error("[%s] %s", self.account.display_name, msg)
            return False, msg

        return self._login_with_password()

    def _login_with_password(self) -> Tuple[bool, str]:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": self.account.login_user_agent,
            "Host": "account.xiaomi.com",
            "Connection": "Keep-Alive",
        }
        data = {
            "qs": "%3F_json%3Dtrue%26sid%3Dmiui_vip_a%26_locale%3Dzh_CN",
            "callback": "https://api-alpha.vip.miui.com/sts",
            "_json": "true",
            "_sign": "eQzFP7RKdHfN0VKBbp86ZVzlgq0=",
            "user": self.account.uid,
            "hash": self.account.password,
            "sid": "miui_vip_a",
            "_locale": "zh_CN",
        }
        try:
            resp = self.session.post(
                "https://account.xiaomi.com/pass/serviceLoginAuth2",
                headers=headers,
                data=data,
                cookies={"deviceId": "S13aukyf5y2jecCG"},
                timeout=25,
            )
            parsed = json.loads(strip_xiaomi_prefix(resp.text))
            # Mask sensitive fields BEFORE any logging so debug logs can never leak tokens
            mask_secret(parsed.get("passToken"))
            mask_secret(parsed.get("ssecurity"))
            mask_secret(parsed.get("location"))
            api_data = LoginResultHandler(parsed)
            logger.debug(
                "密码登录响应摘要: status=%s, desc=%s, need_captcha=%s",
                api_data.status,
                api_data.message,
                api_data.need_captcha,
            )

            if api_data.success:
                mask_secret(api_data.pass_token)
                self.account.uid = api_data.user_id
                self.account.cookies["passToken"] = api_data.pass_token
                cookies = self.get_cookies_by_passtk(api_data.user_id, api_data.pass_token)
                if cookies:
                    self.account.cookies.update(cookies)
                    self.account.cookies["passToken"] = api_data.pass_token
                    self.account.mask_all_secrets()
                    logger.info("[%s] 小米账号密码登录成功", self.account.display_name)
                    return True, "密码登录成功"
                msg = "密码登录成功但换取社区 Cookie 失败（请检查 login_user_agent 是否为移动端 UA）"
                logger.error("[%s] %s", self.account.display_name, msg)
                return False, msg

            if api_data.pwd_wrong:
                msg = "密码登录失败：用户名或密码错误（建议使用扫码登录工作流或配置 MIUI_PASS_TOKEN）"
                logger.error("[%s] %s", self.account.display_name, msg)
                return False, msg

            if api_data.need_captcha:
                msg = (
                    "密码登录触发小米异地风控/短信验证码（GitHub Actions IP 常见），"
                    "请配置 MIUI_PASS_TOKEN 或手动触发 `QR Login` 工作流扫码登录"
                )
                logger.error("[%s] %s", self.account.display_name, msg)
                return False, msg

            msg = f"小米账号登录失败: {api_data.message or api_data.status}"
            logger.error("[%s] %s", self.account.display_name, msg)
            return False, msg
        except Exception as exc:  # noqa: BLE001
            logger.exception("[%s] 密码登录异常: %s", self.account.display_name, exc)
            return False, f"密码登录异常: {exc}"

    def get_cookies_by_passtk(self, user_id: str, pass_token: str) -> Dict[str, str]:
        """Exchange `(userId, passToken)` for Xiaomi Community `api-alpha.vip.miui.com` cookies."""
        headers = {
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/webp,image/apng,*/*;q=0.8"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Pragma": "no-cache",
            "Referer": "https://web.vip.miui.com/",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-site",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": self.account.login_user_agent,
        }
        params = {
            "destUrl": "https://web.vip.miui.com/page/info/mio/mio/checkIn?app_version=dev.230904",
            "time": round(time.time() * 1000),
        }
        auth_cookies = {"userId": str(user_id), "passToken": str(pass_token)}

        try:
            # Step 1: Request login redirect from api-alpha.vip.miui.com
            resp1 = requests.get(
                "https://api-alpha.vip.miui.com/page/login",
                params=params,
                headers=headers,
                allow_redirects=False,
                timeout=25,
            )
            loc1 = resp1.headers.get("location")
            if not loc1:
                logger.error("passToken 换取 Cookie 第 1 步未返回重定向地址 (HTTP %s)", resp1.status_code)
                return {}

            # Step 2: Authenticate at account.xiaomi.com using userId + passToken
            resp2 = requests.get(
                loc1,
                cookies=auth_cookies,
                headers=headers,
                allow_redirects=False,
                timeout=25,
            )
            loc2 = resp2.headers.get("location")
            if not loc2:
                logger.error(
                    "passToken 换取 Cookie 第 2 步未返回重定向地址 (HTTP %s)，passToken 可能已失效",
                    resp2.status_code,
                )
                return {}

            # Step 3: Follow callback to api-alpha.vip.miui.com/sts to collect session cookies
            resp3 = requests.get(
                loc2,
                cookies=auth_cookies,
                headers=headers,
                allow_redirects=False,
                timeout=25,
            )
            result = dict(resp3.cookies)
            for val in result.values():
                mask_secret(val)
            if not result.get("miui_vip_a_serviceToken") and not result.get("miui_vip_a_ph"):
                logger.warning("passToken 换取 Cookie 未包含社区关键字段: keys=%s", list(result.keys()))
            return result
        except Exception as exc:  # noqa: BLE001
            logger.exception("从 passToken 换取社区 Cookie 异常: %s", exc)
            return {}

    def start_qr_login(self) -> Tuple[str, str, str]:
        """Initiate Xiaomi QR login and return `(qr_image_url, login_url, long_poll_url)`."""
        url = f"{QR_LOGIN_REQUEST_URL}&_dc={round(time.time() * 1000)}"
        resp = requests.get(url, headers=DESKTOP_HEADERS, timeout=25)
        parsed = json.loads(strip_xiaomi_prefix(resp.text))
        qr_img_url = str(parsed.get("qr") or "")
        login_url = str(parsed.get("loginUrl") or "")
        lp_url = str(parsed.get("lp") or "")
        if not lp_url or not login_url:
            raise RuntimeError(f"获取登录二维码失败: {parsed}")
        return qr_img_url, login_url, lp_url

    def wait_for_qr_login(
        self,
        lp_url: str,
        timeout_seconds: int = 180,
        on_poll: Optional[Callable[[int], None]] = None,
    ) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
        """Long-poll Xiaomi QR login endpoint until scanned or timeout."""
        deadline = time.time() + max(30, timeout_seconds)
        attempt = 0
        while time.time() < deadline:
            attempt += 1
            if on_poll:
                on_poll(attempt)
            remaining = max(5, min(35, int(deadline - time.time())))
            try:
                resp = requests.get(lp_url, headers=DESKTOP_HEADERS, timeout=remaining)
                parsed = json.loads(strip_xiaomi_prefix(resp.text))
                mask_secret(parsed.get("passToken"))
                mask_secret(parsed.get("ssecurity"))
                pass_token = parsed.get("passToken")
                user_id = parsed.get("userId")
                if pass_token and user_id:
                    uid_str = str(user_id)
                    token_str = str(pass_token)
                    mask_secret(token_str)
                    cookies = self.get_cookies_by_passtk(uid_str, token_str)
                    cookies["passToken"] = token_str
                    for val in cookies.values():
                        mask_secret(val)
                    return uid_str, cookies
                code = parsed.get("code")
                if code == 70022:
                    logger.info("二维码等待扫码超时，重新轮询...")
                    continue
                if code not in (None, 0):
                    logger.warning("扫码轮询返回状态: code=%s, desc=%s", code, parsed.get("desc"))
                    return None, None
            except requests.Timeout:
                continue
            except Exception as exc:  # noqa: BLE001
                logger.warning("扫码轮询出现异常: %s", exc)
                time.sleep(2)
        return None, None

    def fetch_checkin_info(self) -> CheckinInfoResult:
        """Fetch check-in streak days, status, and rule hints."""
        headers = {
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Origin": "https://web-alpha.vip.miui.com",
            "Pragma": "no-cache",
            "Referer": "https://web-alpha.vip.miui.com/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "User-Agent": self.account.user_agent,
        }
        params = {
            "ref": "",
            "pathname": "/mio/checkIn",
            "version": "dev.20231205",
            "miui_vip_a_ph": self.account.cookies.get("miui_vip_a_ph", ""),
        }
        try:
            resp = self.session.get(
                "https://api-alpha.vip.miui.com/mtop/planet/vip/user/getUserCheckinInfoV2",
                params=params,
                cookies=self.account.cookies,
                headers=headers,
                timeout=20,
            )
            logger.debug("签到公告返回: %s", resp.text)
            data = resp.json()
            entity = data.get("entity") or {}
            info = CheckinInfoResult.from_api(entity)
            if info.streak_days is not None:
                logger.info("[%s] 已连续签到 %d 天", self.account.display_name, info.streak_days)
            return info
        except Exception as exc:  # noqa: BLE001
            logger.warning("[%s] 获取签到公告失败（不影响签到）: %s", self.account.display_name, exc)
            return CheckinInfoResult()
