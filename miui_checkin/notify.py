"""Multi-channel notification dispatcher configured purely via Environment Variables / Secrets."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import smtplib
import time
import urllib.parse
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Callable, List, Tuple

import requests

from .config import OnePushConfig

logger = logging.getLogger("miui_checkin")


def _send_telegram(title: str, content: str) -> bool:
    token = os.getenv("TG_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TG_USER_ID", "").strip()
    if not token or not chat_id:
        return False
    api_host = os.getenv("TG_API_HOST", "https://api.telegram.org").strip().rstrip("/")
    if not api_host.startswith("http"):
        api_host = f"https://{api_host}"
    url = f"{api_host}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": f"{title}\n\n{content}",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=20)
    data = resp.json()
    if data.get("ok"):
        logger.info("Telegram 推送成功")
        return True
    logger.error("Telegram 推送失败: %s", data)
    return False


def _send_bark(title: str, content: str) -> bool:
    bark_push = os.getenv("BARK_PUSH", "").strip()
    if not bark_push:
        return False
    if bark_push.startswith("http"):
        base = bark_push.rstrip("/")
        # Support both `https://api.day.app/KEY` and `https://api.day.app/push`
        if base.endswith("/push"):
            url = base
            payload = {"title": title, "body": content}
        else:
            parsed = urllib.parse.urlparse(base)
            device_key = parsed.path.strip("/").split("/")[0]
            url = f"{parsed.scheme}://{parsed.netloc}/push"
            payload = {"device_key": device_key, "title": title, "body": content}
    else:
        url = "https://api.day.app/push"
        payload = {"device_key": bark_push, "title": title, "body": content}

    for env_key, field in (
        ("BARK_GROUP", "group"),
        ("BARK_SOUND", "sound"),
        ("BARK_ICON", "icon"),
        ("BARK_LEVEL", "level"),
        ("BARK_URL", "url"),
    ):
        val = os.getenv(env_key, "").strip()
        if val:
            payload[field] = val

    resp = requests.post(url, json=payload, timeout=20)
    data = resp.json()
    if data.get("code") == 200:
        logger.info("Bark 推送成功")
        return True
    logger.error("Bark 推送失败: %s", data)
    return False


def _send_serverchan(title: str, content: str) -> bool:
    key = (os.getenv("SERVERCHAN_KEY") or os.getenv("PUSH_KEY") or "").strip()
    if not key:
        return False
    if key.startswith("sctp"):
        match_prefix = key.split("t", 1)[0][4:]
        url = f"https://{match_prefix}.push.ft07.com/send/{key}.send"
    elif key.startswith("SCT"):
        url = f"https://sctapi.ftqq.com/{key}.send"
    else:
        url = f"https://sc.ftqq.com/{key}.send"

    resp = requests.post(url, data={"title": title, "text": title, "desp": content}, timeout=20)
    data = resp.json()
    if data.get("code") == 0 or data.get("errno") == 0:
        logger.info("Server酱 推送成功")
        return True
    logger.error("Server酱 推送失败: %s", data)
    return False


def _send_pushplus(title: str, content: str) -> bool:
    token = os.getenv("PUSH_PLUS_TOKEN", "").strip()
    if not token:
        return False
    payload = {
        "token": token,
        "title": title,
        "content": content,
        "template": "txt",
    }
    topic = (os.getenv("PUSH_PLUS_TOPIC") or os.getenv("PUSH_PLUS_USER") or "").strip()
    if topic:
        payload["topic"] = topic
    resp = requests.post("https://www.pushplus.plus/send", json=payload, timeout=20)
    data = resp.json()
    if data.get("code") == 200:
        logger.info("PushPlus 推送成功")
        return True
    logger.error("PushPlus 推送失败: %s", data)
    return False


def _send_dingtalk(title: str, content: str) -> bool:
    token = os.getenv("DD_BOT_TOKEN", "").strip()
    if not token:
        return False
    url = f"https://oapi.dingtalk.com/robot/send?access_token={token}"
    secret = os.getenv("DD_BOT_SECRET", "").strip()
    if secret:
        timestamp = str(round(time.time() * 1000))
        sign_str = f"{timestamp}\n{secret}".encode("utf-8")
        hmac_code = hmac.new(secret.encode("utf-8"), sign_str, digestmod=hashlib.sha256).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        url = f"{url}&timestamp={timestamp}&sign={sign}"

    payload = {"msgtype": "text", "text": {"content": f"{title}\n\n{content}"}}
    resp = requests.post(url, json=payload, timeout=20)
    data = resp.json()
    if data.get("errcode") == 0:
        logger.info("钉钉机器人推送成功")
        return True
    logger.error("钉钉机器人推送失败: %s", data)
    return False


def _send_feishu(title: str, content: str) -> bool:
    fskey = os.getenv("FSKEY", "").strip()
    if not fskey:
        return False
    url = fskey if fskey.startswith("http") else f"https://open.feishu.cn/open-apis/bot/v2/hook/{fskey}"
    payload: dict = {
        "msg_type": "text",
        "content": {"text": f"{title}\n\n{content}"},
    }
    secret = os.getenv("FS_SECRET", "").strip()
    if secret:
        timestamp = str(int(time.time()))
        string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
        hmac_code = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
        payload["timestamp"] = timestamp
        payload["sign"] = base64.b64encode(hmac_code).decode("utf-8")

    resp = requests.post(url, json=payload, timeout=20)
    data = resp.json()
    if data.get("code") == 0 or data.get("StatusCode") == 0:
        logger.info("飞书机器人推送成功")
        return True
    logger.error("飞书机器人推送失败: %s", data)
    return False


def _send_wecom_bot(title: str, content: str) -> bool:
    key = os.getenv("QYWX_KEY", "").strip()
    if not key:
        return False
    url = (
        key
        if key.startswith("http")
        else f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={key}"
    )
    payload = {"msgtype": "text", "text": {"content": f"{title}\n\n{content}"}}
    resp = requests.post(url, json=payload, timeout=20)
    data = resp.json()
    if data.get("errcode") == 0:
        logger.info("企业微信机器人推送成功")
        return True
    logger.error("企业微信机器人推送失败: %s", data)
    return False


def _send_ntfy(title: str, content: str) -> bool:
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return False
    base = os.getenv("NTFY_URL", "https://ntfy.sh").strip().rstrip("/")
    url = f"{base}/{topic}"
    headers = {"Title": title.encode("utf-8").decode("latin-1", errors="ignore") or "MIUI Check-in"}
    token = os.getenv("NTFY_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.post(url, data=content.encode("utf-8"), headers=headers, timeout=20)
    if 200 <= resp.status_code < 300:
        logger.info("Ntfy 推送成功")
        return True
    logger.error("Ntfy 推送失败 (HTTP %s): %s", resp.status_code, resp.text)
    return False


def _send_gotify(title: str, content: str) -> bool:
    url_base = os.getenv("GOTIFY_URL", "").strip().rstrip("/")
    token = os.getenv("GOTIFY_TOKEN", "").strip()
    if not url_base or not token:
        return False
    resp = requests.post(
        f"{url_base}/message",
        params={"token": token},
        json={"title": title, "message": content, "priority": int(os.getenv("GOTIFY_PRIORITY", "5"))},
        timeout=20,
    )
    if 200 <= resp.status_code < 300:
        logger.info("Gotify 推送成功")
        return True
    logger.error("Gotify 推送失败 (HTTP %s): %s", resp.status_code, resp.text)
    return False


def _send_pushdeer(title: str, content: str) -> bool:
    key = os.getenv("DEER_KEY", "").strip()
    if not key:
        return False
    url = os.getenv("DEER_URL", "https://api2.pushdeer.com/message/push").strip()
    resp = requests.post(
        url,
        json={"pushkey": key, "text": title, "desp": content, "type": "markdown"},
        timeout=20,
    )
    data = resp.json()
    if data.get("code") == 0:
        logger.info("PushDeer 推送成功")
        return True
    logger.error("PushDeer 推送失败: %s", data)
    return False


def _send_smtp(title: str, content: str) -> bool:
    server_raw = os.getenv("SMTP_SERVER", "").strip()
    email_from = os.getenv("SMTP_EMAIL", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    if not server_raw or not email_from or not password:
        return False

    email_to = os.getenv("SMTP_TO", "").strip() or email_from
    use_ssl = os.getenv("SMTP_SSL", "true").strip().lower() in {"1", "true", "yes"}
    sender_name = os.getenv("SMTP_NAME", "MIUI Check-in").strip()

    if ":" in server_raw:
        host, port_str = server_raw.rsplit(":", 1)
        port = int(port_str)
    else:
        host = server_raw
        port = 465 if use_ssl else 587

    message = MIMEText(content, "plain", "utf-8")
    message["From"] = formataddr((str(Header(sender_name, "utf-8")), email_from))
    message["To"] = email_to
    message["Subject"] = Header(title, "utf-8")

    client = smtplib.SMTP_SSL(host, port, timeout=20) if use_ssl else smtplib.SMTP(host, port, timeout=20)
    try:
        if not use_ssl:
            client.starttls()
        client.login(email_from, password)
        client.sendmail(email_from, [addr.strip() for addr in email_to.split(",")], message.as_string())
        logger.info("SMTP 邮件推送成功")
        return True
    finally:
        try:
            client.quit()
        except Exception:  # noqa: BLE001
            pass


def _send_webhook(title: str, content: str) -> bool:
    url = os.getenv("WEBHOOK_URL", "").strip()
    if not url:
        return False
    method = os.getenv("WEBHOOK_METHOD", "POST").strip().upper()
    headers_raw = os.getenv("WEBHOOK_HEADERS", "").strip()
    headers = {}
    if headers_raw:
        try:
            headers = json.loads(headers_raw)
        except json.JSONDecodeError:
            logger.warning("WEBHOOK_HEADERS 不是合法 JSON，已忽略")

    body_template = os.getenv("WEBHOOK_BODY", "").strip()
    if body_template:
        body = body_template.replace("$title", title).replace("$content", content)
        resp = requests.request(method, url, data=body.encode("utf-8"), headers=headers, timeout=20)
    else:
        resp = requests.request(
            method, url, json={"title": title, "content": content}, headers=headers, timeout=20
        )

    if 200 <= resp.status_code < 300:
        logger.info("自定义 Webhook 推送成功")
        return True
    logger.error("自定义 Webhook 推送失败 (HTTP %s): %s", resp.status_code, resp.text[:200])
    return False


def _send_onepush(title: str, content: str, config: OnePushConfig) -> bool:
    if not config.notifier:
        return False
    from onepush import notify as onepush_notify

    params = dict(config.params)
    params.setdefault("title", title)
    onepush_notify(config.notifier, content=content, **params)
    logger.info("OnePush (%s) 推送已发送", config.notifier)
    return True


def dispatch_notifications(
    title: str,
    content: str,
    onepush_config: OnePushConfig | None = None,
) -> int:
    """Send notifications to all configured channels. Returns number of channels succeeded."""
    channels: List[Tuple[str, Callable[[str, str], bool]]] = [
        ("Telegram", _send_telegram),
        ("Bark", _send_bark),
        ("ServerChan", _send_serverchan),
        ("PushPlus", _send_pushplus),
        ("DingTalk", _send_dingtalk),
        ("Feishu", _send_feishu),
        ("WeCom", _send_wecom_bot),
        ("Ntfy", _send_ntfy),
        ("Gotify", _send_gotify),
        ("PushDeer", _send_pushdeer),
        ("SMTP", _send_smtp),
        ("Webhook", _send_webhook),
    ]

    sent = 0
    for name, sender in channels:
        try:
            if sender(title, content):
                sent += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("%s 推送异常: %s", name, exc)

    if onepush_config and onepush_config.notifier:
        try:
            if _send_onepush(title, content, onepush_config):
                sent += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("OnePush 推送异常: %s", exc)

    if sent == 0:
        logger.info("未配置任何推送渠道，跳过消息推送（可在 GitHub Secrets 中配置）")
    return sent
