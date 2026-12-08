"""Cryptographic helpers and Xiaomi risk-control check-in token retrieval."""

from __future__ import annotations

import base64
import logging
import random
import string
import time
from typing import Optional
from urllib.parse import parse_qsl, urlparse

import requests
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

from .captcha import CAPTCHA_USER_AGENT, report_2captcha, solve_geetest
from .config import PreferenceConfig
from .models import TokenResultHandler

logger = logging.getLogger("miui_checkin")

XIAOMI_CAPTCHA_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArxfNLkuAQ/BYHzkzVwtu
g+0abmYRBVCEScSzGxJIOsfxVzcuqaKO87H2o2wBcacD3bRHhMjTkhSEqxPjQ/FE
XuJ1cdbmr3+b3EQR6wf/cYcMx2468/QyVoQ7BADLSPecQhtgGOllkC+cLYN6Md34
Uii6U+VJf0p0q/saxUTZvhR2ka9fqJ4+6C6cOghIecjMYQNHIaNW+eSKunfFsXVU
+QfMD0q2EM9wo20aLnos24yDzRjh9HJc6xfr37jRlv1/boG/EABMG9FnTm35xWrV
R0nw3cpYF7GZg13QicS/ZwEsSd4HyboAruMxJBPvK3Jdr4ZS23bpN0cavWOJsBqZ
VwIDAQAB
-----END PUBLIC KEY-----"""

XIAOMI_CAPTCHA_APP_KEY = "3dc42a135a8d45118034d1ab68213073"

CAPTCHA_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": "https://web.vip.miui.com",
    "Pragma": "no-cache",
    "Referer": "https://web.vip.miui.com/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "cross-site",
    "User-Agent": CAPTCHA_USER_AGENT,
}


def random_chars(
    length: int,
    alphabet: str = string.ascii_letters + string.digits,
) -> str:
    """Return a random string of the requested length."""
    return "".join(random.choice(alphabet) for _ in range(length))


def aes_cbc_encrypt(key: str, data: str) -> str:
    """AES-128-CBC encrypt with Xiaomi's fixed IV and PKCS7 padding."""
    iv = b"0102030405060708"
    cipher = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv)
    padded = pad(data.encode("utf-8"), AES.block_size, style="pkcs7")
    return base64.b64encode(cipher.encrypt(padded)).decode("ascii")


def rsa_encrypt(public_key_pem: str, data: str) -> str:
    """RSA PKCS1v1.5 encrypt base64-encoded data."""
    public_key = RSA.import_key(public_key_pem)
    cipher = PKCS1_v1_5.new(public_key)
    encrypted = cipher.encrypt(base64.b64encode(data.encode("utf-8")))
    return base64.b64encode(encrypted).decode("ascii")


def _verify_geetest_for_token(
    verify_url: str,
    pref: PreferenceConfig,
    session: Optional[requests.Session] = None,
) -> Optional[str]:
    parsed_url = urlparse(verify_url)
    query = dict(parse_qsl(parsed_url.query))
    gt = query.get("c", "")
    challenge = query.get("l", "")
    e_param = query.get("e", "")

    geetest_res = solve_geetest(gt, challenge, verify_url, pref)
    if not geetest_res or not geetest_res.validate:
        return None

    params = {
        "k": XIAOMI_CAPTCHA_APP_KEY,
        "locale": "zh_CN",
        "_t": round(time.time() * 1000),
    }
    payload = {
        "e": e_param,
        "challenge": geetest_res.challenge,
        "seccode": f"{geetest_res.validate}|jordan",
    }

    http = session or requests
    resp = http.post(
        "https://verify.sec.xiaomi.com/captcha/v2/gt/dk/verify",
        params=params,
        headers=CAPTCHA_HEADERS,
        data=payload,
        timeout=25,
    )
    logger.debug("极验校验响应: %s", resp.text)
    api_data = TokenResultHandler(resp.json())

    if api_data.success:
        report_2captcha(pref.two_captcha_api_key, geetest_res.task_id, True)
        return api_data.token

    report_2captcha(pref.two_captcha_api_key, geetest_res.task_id, False)
    logger.error("极验校验未通过: %s", api_data.message or resp.text)
    return None


def get_checkin_token(
    uid: str,
    pref: PreferenceConfig,
    session: Optional[requests.Session] = None,
) -> Optional[str]:
    """Acquire Xiaomi risk-control verification token required by CheckIn."""
    http = session or requests
    last_err: Optional[Exception] = None
    for _ in range(3):
        try:
            now_ms = round(time.time() * 1000)
            now_s = round(time.time())
            env_payload = {
                "type": 0,
                "startTs": now_ms,
                "endTs": now_ms,
                "env": {
                    **{f"p{i}": "" for i in range(1, 27)},
                    **{f"p{i}": "" for i in range(28, 33)},
                    "p33": [],
                    "p34": "",
                },
                "action": {f"a{i}": [] for i in range(1, 15)},
                "force": False,
                "talkBack": False,
                "uid": uid,
                "nonce": {"t": now_s, "r": now_s},
                "version": "2.0",
                "scene": "GROW_UP_CHECKIN",
            }

            aes_key = random_chars(16, string.ascii_letters + string.digits + string.punctuation)
            params = {
                "k": XIAOMI_CAPTCHA_APP_KEY,
                "locale": "zh_CN",
                "_t": round(time.time() * 1000),
            }
            form_data = {
                "s": rsa_encrypt(XIAOMI_CAPTCHA_PUBLIC_KEY, aes_key),
                "d": aes_cbc_encrypt(aes_key, str(env_payload)),
                "a": "GROW_UP_CHECKIN",
            }
            resp = http.post(
                "https://verify.sec.xiaomi.com/captcha/v2/data",
                params=params,
                headers=CAPTCHA_HEADERS,
                data=form_data,
                timeout=25,
            )
            logger.debug("风控 Token 响应: %s", resp.text)
            api_data = TokenResultHandler(resp.json())
            if api_data.success:
                return api_data.token
            if api_data.need_verify:
                logger.info("签到触发极验人机验证，尝试自动求解...")
                token = _verify_geetest_for_token(api_data.verify_url, pref, session=session)
                if token:
                    return token
                if not pref.two_captcha_api_key and not pref.geetest_url:
                    return None
                last_err = RuntimeError("极验人机验证失败")
                continue
            logger.error("获取签到 Token 失败: %s", api_data.message or resp.text)
            return None
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    if last_err:
        logger.error("获取签到 Token 重试耗尽: %s", last_err)
    return None
