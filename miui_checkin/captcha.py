"""Geetest captcha solvers (2Captcha and custom third-party Geetest API)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

import requests

from .config import PreferenceConfig
from .models import GeetestResult

logger = logging.getLogger("miui_checkin")

CAPTCHA_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0"
)


def _substitute_placeholders(obj: Any, replacements: dict[str, str]) -> Any:
    serialized = json.dumps(obj, ensure_ascii=False)
    for token, value in replacements.items():
        serialized = serialized.replace(token, value)
    return json.loads(serialized)


def _extract_jsonpath(payload: Any, expr: str) -> Any:
    if not expr:
        return None
    try:
        from jsonpath_ng import parse as jsonpath_parse
        from jsonpath_ng.exceptions import JsonPathParserError

        try:
            matches = jsonpath_parse(expr).find(payload)
            if matches:
                return matches[0].value
            return None
        except JsonPathParserError as exc:
            logger.warning("无效的 JSONPath 表达式 %s: %s", expr, exc)
            return None
    except ImportError:
        # Lightweight fallback for simple dot-paths such as "$.data.validate"
        path = expr.strip()
        if path == "$":
            return payload
        if path.startswith("$."):
            path = path[2:]
        cur = payload
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return None
        return cur


def solve_by_2captcha(
    gt: str,
    challenge: str,
    website_url: str,
    api_key: str,
) -> GeetestResult:
    """Solve Geetest v3 captcha using 2Captcha."""
    from twocaptcha import TwoCaptcha

    logger.info("检测到极验人机验证，正在使用 2Captcha 求解...")
    solver = TwoCaptcha(apiKey=api_key)
    response = solver.geetest(
        gt=gt,
        challenge=challenge,
        url=website_url,
        apiServer="api.geetest.com",
        userAgent=CAPTCHA_USER_AGENT,
    )
    captcha_id = str(response.get("captchaId") or "")
    code_raw = response.get("code")
    parsed = json.loads(code_raw) if isinstance(code_raw, str) else (code_raw or {})
    solved_challenge = str(parsed.get("geetest_challenge") or challenge)
    solved_validate = str(parsed.get("geetest_validate") or "")
    if not solved_validate:
        raise RuntimeError("2Captcha 返回结果缺少 geetest_validate")
    logger.info("2Captcha 求解成功 (taskId=%s)", captcha_id or "N/A")
    return GeetestResult(validate=solved_validate, challenge=solved_challenge, task_id=captcha_id)


def report_2captcha(api_key: str, task_id: str, success: bool) -> None:
    """Report captcha verification outcome back to 2Captcha."""
    if not api_key or not task_id:
        return
    try:
        from twocaptcha import TwoCaptcha

        solver = TwoCaptcha(apiKey=api_key)
        solver.report(task_id, success)
        logger.debug("已向 2Captcha 上报结果: taskId=%s, success=%s", task_id, success)
    except Exception as exc:  # noqa: BLE001
        logger.debug("向 2Captcha 上报结果失败（可忽略）: %s", exc)


def _poll_custom_geetest(
    gt: str,
    challenge: str,
    initial_result: Any,
    pref: PreferenceConfig,
) -> GeetestResult:
    if not pref.get_geetest_url:
        return GeetestResult(validate="", challenge="")

    replacements = {
        "{gt}": gt,
        "{challenge}": challenge,
        "{result}": str(initial_result),
    }
    params = _substitute_placeholders(pref.get_geetest_params, replacements)
    data = _substitute_placeholders(pref.get_geetest_data, replacements)

    for attempt in range(1, max(1, pref.get_geetest_try_count) + 1):
        logger.info("第 %d 次轮询自定义打码结果...", attempt)
        resp = requests.request(
            pref.get_geetest_method,
            pref.get_geetest_url,
            params=params,
            json=data,
            timeout=20,
        )
        logger.debug("自定义打码轮询返回: %s", resp.text)
        body = resp.json()
        validate = _extract_jsonpath(body, pref.get_geetest_validate_path)
        new_challenge = _extract_jsonpath(body, pref.get_geetest_challenge_path) or challenge
        if validate and new_challenge:
            return GeetestResult(validate=str(validate), challenge=str(new_challenge))
        time.sleep(1)

    return GeetestResult(validate="", challenge="")


def solve_by_custom_api(
    gt: str,
    challenge: str,
    pref: PreferenceConfig,
) -> GeetestResult:
    """Solve Geetest captcha via user-configured third-party HTTP API."""
    if not pref.geetest_url:
        return GeetestResult(validate="", challenge="")

    logger.info("检测到极验人机验证，正在调用自定义打码接口...")
    replacements = {"{gt}": gt, "{challenge}": challenge}
    params = _substitute_placeholders(pref.geetest_params, replacements)
    data = _substitute_placeholders(pref.geetest_data, replacements)

    resp = requests.request(
        pref.geetest_method,
        pref.geetest_url,
        params=params,
        json=data,
        timeout=30,
    )
    logger.debug("自定义打码返回: %s", resp.text)
    body = resp.json()
    validate = _extract_jsonpath(body, pref.geetest_validate_path)
    new_challenge = _extract_jsonpath(body, pref.geetest_challenge_path) or challenge
    intermediate = _extract_jsonpath(body, pref.geetest_result_path)

    if validate and new_challenge:
        return GeetestResult(validate=str(validate), challenge=str(new_challenge))
    return _poll_custom_geetest(gt, str(new_challenge), intermediate, pref)


def solve_geetest(
    gt: str,
    challenge: str,
    website_url: str,
    pref: PreferenceConfig,
) -> Optional[GeetestResult]:
    """Dispatch Geetest solving to 2Captcha or custom Geetest API."""
    if not gt or not challenge:
        logger.error("缺少极验参数 gt 或 challenge，无法过验证")
        return None

    try:
        if pref.two_captcha_api_key:
            return solve_by_2captcha(gt, challenge, website_url, pref.two_captcha_api_key)
        if pref.geetest_url:
            result = solve_by_custom_api(gt, challenge, pref)
            if result.validate:
                return result
            return None
        logger.warning(
            "遇到极验人机验证，但未配置 TWO_CAPTCHA_API_KEY 或自定义打码接口，无法自动过验证"
        )
        return None
    except Exception as exc:  # noqa: BLE001
        logger.exception("人机验证求解异常: %s", exc)
        return None
