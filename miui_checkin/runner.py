"""Main workflow orchestration for GitHub Actions check-in and QR login."""

from __future__ import annotations

import logging
import os
import random
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional

import requests

from .auth import XiaomiAuth, render_ascii_qrcode
from .config import TASK_FLAG_NAMES, AccountConfig, AppConfig, load_config, mask_uid
from .crypto_utils import get_checkin_token
from .models import AccountRunSummary, TaskExecutionRecord
from .notify import dispatch_notifications
from .state import (
    EncryptedStateStore,
    WeakEncryptionKeyError,
    decrypt_secret_token,
    encrypt_secret_token,
)
from .tasks import BaseTask, CheckIn

logger = logging.getLogger("miui_checkin")
BEIJING_TZ = timezone(timedelta(hours=8))


def set_github_output(name: str, value: str) -> None:
    """Write a key=value pair to `$GITHUB_OUTPUT` when running inside GitHub Actions."""
    output_path = os.getenv("GITHUB_OUTPUT")
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as fh:
        fh.write(f"{name}={value}\n")


def write_github_step_summary(markdown: str) -> None:
    """Append Markdown summary to `$GITHUB_STEP_SUMMARY` when running inside GitHub Actions."""
    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write(markdown + "\n")


def _merge_account_with_cache(
    account: AccountConfig,
    index: int,
    store: EncryptedStateStore,
) -> None:
    cached = store.get_account_state(index, account.uid)
    if not cached:
        return

    cached_uid = str(cached.get("uid") or "").strip()
    if not account.uid and cached_uid:
        account.uid = cached_uid

    cached_cookies = cached.get("cookies") or {}
    if not isinstance(cached_cookies, dict) or not cached_cookies:
        return

    secret_pt = account.cookies.get("passToken", "").strip()
    cached_pt = str(cached_cookies.get("passToken") or "").strip()

    if secret_pt and cached_pt and secret_pt != cached_pt:
        # User explicitly updated passToken in Secrets: discard old cached session cookies
        logger.info("[%s] 检测到 Secrets 中的 passToken 已更新，跳过旧缓存 Cookie", account.display_name)
        return

    merged = {**account.cookies, **{str(k): str(v) for k, v in cached_cookies.items() if v}}
    if secret_pt:
        merged["passToken"] = secret_pt
    account.cookies = merged
    account.mask_all_secrets()


def run_single_account(
    account: AccountConfig,
    index: int,
    config: AppConfig,
    store: EncryptedStateStore,
) -> AccountRunSummary:
    """Execute login and all enabled daily tasks for one account."""
    _merge_account_with_cache(account, index, store)
    summary = AccountRunSummary(display_name=account.display_name)
    session = requests.Session()

    for attempt in range(1, 3):
        auth = XiaomiAuth(account, session=session)
        force_refresh = attempt > 1
        ok, login_msg = auth.ensure_logged_in(force_refresh=force_refresh)
        summary.login_ok = ok
        summary.login_message = login_msg
        if not ok:
            summary.errors.append(login_msg)
            return summary

        # Persist potentially updated cookies/uid
        store.update_account_state(index, account.uid, account.cookies)
        summary.display_name = account.display_name

        task_runner = BaseTask(account, session=session)
        daily_tasks = task_runner.check_daily_tasks()
        if not daily_tasks:
            if attempt == 1:
                logger.warning("[%s] 获取每日任务为空，尝试强制刷新 Cookie 重试...", account.display_name)
                account.cookies.pop("miui_vip_a_serviceToken", None)
                continue
            msg = "无法获取每日任务列表（Cookie 可能已失效）"
            summary.errors.append(msg)
            return summary

        cookie_expired = False
        summary.tasks.clear()

        for task in daily_tasks:
            task_cls = BaseTask.AVAILABLE_TASKS.get(task.name)
            if not task_cls:
                logger.info("[%s] 忽略未适配任务: %s", account.display_name, task.name)
                continue

            if task.completed:
                logger.info("[%s] 任务已完成: %s", account.display_name, task.name)
                summary.tasks.append(TaskExecutionRecord(task.name, "already_done", "今日已完成"))
                continue

            if not getattr(account, task_cls.CONFIG_KEY, False):
                logger.info("[%s] 任务已禁用: %s", account.display_name, task.name)
                summary.tasks.append(TaskExecutionRecord(task.name, "skipped", "配置未开启"))
                continue

            token: Optional[str] = None
            if task_cls is CheckIn:
                token_uid = account.cookies.get("cUserId") or account.uid
                token = get_checkin_token(token_uid, config.preference, session=session)

            success, reason, detail = task_cls(account, token=token, session=session).execute()
            if not success and reason == "cookie" and attempt == 1:
                cookie_expired = True
                break

            status = "success" if success else "failed"
            summary.tasks.append(TaskExecutionRecord(task.name, status, detail))
            if not success:
                summary.errors.append(f"{task.name}: {detail}")

        if cookie_expired and attempt == 1:
            logger.warning("[%s] 执行任务时 Cookie 失效，清除会话 Cookie 并重试...", account.display_name)
            account.cookies.pop("miui_vip_a_serviceToken", None)
            continue

        summary.checkin_info = auth.fetch_checkin_info()
        if summary.checkin_info.today_checked_in is None:
            for rec in summary.tasks:
                if rec.name == CheckIn.NAME:
                    summary.checkin_info.today_checked_in = rec.status in ("success", "already_done")
                    break

        user_info = task_runner.fetch_user_info()
        summary.level_title = task_runner.level_display or user_info.title
        summary.growth_points = user_info.point
        logger.info(
            "[%s] 当前等级: %s | 成长值: %d",
            account.display_name,
            summary.level_title,
            summary.growth_points,
        )
        return summary

    return summary


WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _format_checkin_status_parts(item: AccountRunSummary, markdown: bool = False) -> str:
    info = item.checkin_info
    parts: List[str] = []
    if info.today_checked_in is True:
        score_suffix = f"（+{info.today_score}）" if info.today_score else ""
        parts.append((f"✅ 今日已签到{score_suffix}") if markdown else f"今日已签到{score_suffix}")
    elif info.today_checked_in is False:
        parts.append("⬜ 今日未签到" if markdown else "今日未签到")

    if info.streak_days is not None:
        if markdown:
            parts.append(f"已连续签到 **{info.streak_days}** 天")
        else:
            parts.append(f"已连续签到 {info.streak_days} 天")

    return " · ".join(parts)


def _format_week_calendar(week_detail: List[int], markdown: bool = False) -> str:
    if len(week_detail) != 7:
        return ""
    cells: List[str] = []
    for day, val in zip(WEEKDAY_LABELS, week_detail):
        if val > 0:
            cells.append(f"{day} ✅(+{val})" if markdown else f"{day}[+{val}]")
        elif val == 0:
            cells.append(f"{day} ⬜" if markdown else f"{day}[漏]")
        else:
            cells.append(f"{day} ➖" if markdown else f"{day}[-]")
    return " · ".join(cells)


def format_plain_report(summaries: List[AccountRunSummary]) -> str:
    """Format human-readable plain-text report for notifications."""
    now_str = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"执行时间: {now_str} (UTC+8)", ""]
    status_icons = {
        "success": "[成功]",
        "already_done": "[已完成]",
        "skipped": "[跳过]",
        "failed": "[失败]",
    }

    for item in summaries:
        login_tag = "成功" if item.login_ok else "失败"
        lines.append(f"账号: {item.display_name}")
        lines.append(f"登录状态: {login_tag} ({item.login_message})")
        if item.login_ok:
            lines.append(f"社区等级: {item.level_title} | 成长值: {item.growth_points}")
            checkin_status = _format_checkin_status_parts(item, markdown=False)
            if checkin_status:
                lines.append(f"签到状态: {checkin_status}")
            week_line = _format_week_calendar(item.checkin_info.week_detail, markdown=False)
            if week_line:
                lines.append(f"本周签到: {week_line}")
            for rec in item.tasks:
                if rec.status == "skipped":
                    continue
                icon = status_icons.get(rec.status, "[未知]")
                lines.append(f"  {icon} {rec.name}: {rec.detail}")
        if item.errors:
            lines.append("异常信息:")
            for err in item.errors:
                lines.append(f"  - {err}")
        lines.append("")

    return "\n".join(lines).strip()


def format_markdown_summary(summaries: List[AccountRunSummary]) -> str:
    """Format rich Markdown report for GitHub Actions Job Summary."""
    now_str = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "## 小米社区自动签到报告",
        "",
        f"> 运行时间: `{now_str} (UTC+8)`",
        "",
    ]

    status_badge = {
        "success": "✅ 成功",
        "already_done": "☑️ 已完成",
        "skipped": "⏭️ 未开启",
        "failed": "❌ 失败",
    }

    for item in summaries:
        login_badge = "✅" if item.login_ok else "❌"
        lines.append(f"### 账号 `{item.display_name}`")
        lines.append(f"- **登录**: {login_badge} {item.login_message}")
        if item.login_ok:
            lines.append(
                f"- **等级 / 成长值**: `{item.level_title}` / **{item.growth_points}**"
            )
            checkin_status = _format_checkin_status_parts(item, markdown=True)
            if checkin_status:
                lines.append(f"- **签到状态**: {checkin_status}")
            week_line = _format_week_calendar(item.checkin_info.week_detail, markdown=True)
            if week_line:
                lines.append(f"- **本周签到**: {week_line}")
            lines.append("")
            lines.append("| 任务 | 状态 | 结果 |")
            lines.append("| --- | --- | --- |")
            for rec in item.tasks:
                badge = status_badge.get(rec.status, rec.status)
                lines.append(f"| {rec.name} | {badge} | {rec.detail} |")
            if item.checkin_info.rules:
                lines.append("")
                lines.append("<details>")
                lines.append("<summary>签到规则说明</summary>")
                lines.append("")
                for rule in item.checkin_info.rules:
                    lines.append(f"- {rule}")
                lines.append("")
                lines.append("</details>")
        if item.errors:
            lines.append("")
            lines.append("**异常详情:**")
            for err in item.errors:
                lines.append(f"- {err}")
        lines.append("")

    return "\n".join(lines)


def _apply_tasks_override(accounts: List[AccountConfig], tasks_override: str) -> None:
    raw = tasks_override.strip()
    if raw.lower() == "none" or raw == "":
        selected = set()
    elif raw.lower() == "all":
        selected = set(TASK_FLAG_NAMES)
    else:
        selected = {item.strip() for item in raw.split(",") if item.strip()}
    for account in accounts:
        for flag in TASK_FLAG_NAMES:
            setattr(account, flag, flag in selected)


def run_checkin(
    config_path: Optional[Path] = None,
    max_delay_seconds: int = 0,
    tasks_override: Optional[str] = None,
) -> int:
    """Run check-in across all configured accounts. Returns process exit code."""
    if max_delay_seconds > 0:
        delay = random.randint(1, max_delay_seconds)
        logger.info("定时任务随机延迟 %d 秒，避免整点集中请求...", delay)
        time.sleep(delay)

    config = load_config(config_path=config_path)
    store = EncryptedStateStore(config.state_file)
    store.load()

    if not config.accounts:
        # Support pure QR-login-bootstrapped single account stored in encrypted cache
        cached = store.get_account_state(0, "")
        if cached.get("cookies"):
            logger.info("未配置账号 Secret，自动使用加密缓存中的扫码登录账号")
            env_tasks_raw = os.getenv("MIUI_TASKS", "").strip()
            env_tasks = None
            if env_tasks_raw:
                env_tasks = (
                    list(TASK_FLAG_NAMES)
                    if env_tasks_raw.lower() == "all"
                    else [item.strip() for item in env_tasks_raw.split(",") if item.strip()]
                )
            config.accounts.append(
                AccountConfig.from_dict(
                    {"uid": str(cached.get("uid") or ""), "cookies": cached["cookies"]},
                    default_tasks=env_tasks,
                )
            )
        else:
            msg = (
                "未检测到任何账号配置！请在仓库 Secrets 中添加 "
                "`MIUI_ACCOUNTS` 或 `MIUI_UID` + `MIUI_PASS_TOKEN`（或先运行 QR Login 扫码登录）。"
            )
            logger.error(msg)
            write_github_step_summary(f"## 小米社区自动签到失败\n\n> {msg}")
            return 1

    if tasks_override is not None:
        _apply_tasks_override(config.accounts, tasks_override)
        logger.info("本次运行已手动指定任务: %s", tasks_override)

    summaries: List[AccountRunSummary] = []
    for idx, account in enumerate(config.accounts):
        logger.info("========== 开始处理第 %d/%d 个账号: %s ==========", idx + 1, len(config.accounts), account.display_name)
        summary = run_single_account(account, idx, config, store)
        summaries.append(summary)

    try:
        state_saved = store.save()
    except WeakEncryptionKeyError as exc:
        logger.error("%s", exc)
        write_github_step_summary(f"## 缓存保存失败\n\n> {exc}")
        set_github_output("state_updated", "false")
        return 1
    set_github_output("state_updated", "true" if state_saved else "false")

    has_error = any((not s.login_ok) or bool(s.errors) for s in summaries)
    title = "小米社区签到完成" if not has_error else "小米社区签到存在异常"
    plain_report = format_plain_report(summaries)
    md_summary = format_markdown_summary(summaries)

    write_github_step_summary(md_summary)
    dispatch_notifications(title, plain_report, onepush_config=config.onepush)

    fail_on_error = os.getenv("FAIL_ON_ERROR", "true").strip().lower() not in {"0", "false", "no"}
    if has_error and fail_on_error:
        logger.error("存在失败项，以非零状态退出（如需忽略可设置 FAIL_ON_ERROR=false）")
        return 1
    return 0


def _check_qr_encryption_ready(store: EncryptedStateStore) -> bool:
    if os.getenv("GITHUB_ACTIONS") == "true" and not store.is_strong_key:
        msg = "请先在仓库 Secrets 中设置 STATE_ENCRYPTION_KEY"
        logger.error(msg)
        write_github_step_summary(f"## 扫码登录已中止\n\n> {msg}")
        set_github_output("state_updated", "false")
        return False
    return True


def _present_qr_code(
    qr_img_url: str,
    login_url: str,
    timeout_seconds: int,
    config: AppConfig,
    write_summary: bool = False,
) -> None:
    qr_notice = (
        f"请在 {timeout_seconds} 秒内打开下方链接或扫描二维码完成小米账号登录：\n"
        f"{qr_img_url}\n\n"
        f"（登录成功后 passToken 和社区 Cookie 将自动加密保存到 GitHub Actions 缓存）"
    )
    pushed = dispatch_notifications("小米社区扫码登录", qr_notice, onepush_config=config.onepush)

    if os.getenv("GITHUB_ACTIONS") == "true":
        if pushed > 0:
            logger.info("登录二维码已发送到你的通知软件，请直接在手机上打开扫码。")
            if write_summary:
                write_github_step_summary("## 小米社区扫码登录\n\n> 登录二维码已发送到你的通知软件，请直接在手机上打开扫码。")
        else:
            logger.info("请点击下方链接打开高清二维码并扫码确认登录：")
            print(qr_img_url, flush=True)
            if write_summary:
                qr_md = (
                    "## 小米社区扫码登录\n\n"
                    f"请在 **{timeout_seconds} 秒**内使用手机扫描下方二维码确认登录：\n\n"
                    "<p align=\"center\">\n"
                    f"  <img src=\"{qr_img_url}\" alt=\"小米登录二维码\" width=\"240\" />\n"
                    "</p>\n\n"
                    f"如果图片未显示，可直接点此打开：[打开高清二维码]({qr_img_url})\n"
                )
                write_github_step_summary(qr_md)
    else:
        logger.info("请使用手机扫描下方二维码或浏览器打开: %s", qr_img_url)
        print(render_ascii_qrcode(login_url), flush=True)


def run_qr_generate(
    account_index: int = 0,
    timeout_seconds: int = 180,
    config_path: Optional[Path] = None,
) -> int:
    """Job 1 of 2-job QR login: render QR image in Summary immediately and output encrypted lp_url."""
    from .config import mask_secret

    config = load_config(config_path=config_path)
    store = EncryptedStateStore(config.state_file)
    if not _check_qr_encryption_ready(store):
        return 1

    account = config.accounts[account_index] if 0 <= account_index < len(config.accounts) else AccountConfig()
    auth = XiaomiAuth(account)
    qr_img_url, login_url, lp_url = auth.start_qr_login()
    mask_secret(lp_url)

    _present_qr_code(qr_img_url, login_url, timeout_seconds, config, write_summary=True)
    encrypted_lp = encrypt_secret_token(lp_url)
    set_github_output("encrypted_lp", encrypted_lp)
    return 0


def run_qr_login(
    account_index: int = 0,
    timeout_seconds: int = 180,
    config_path: Optional[Path] = None,
    encrypted_lp: Optional[str] = None,
) -> int:
    """Interactive QR login workflow designed for manual GitHub Actions `workflow_dispatch`."""
    from .config import mask_secret

    config = load_config(config_path=config_path)
    store = EncryptedStateStore(config.state_file)
    if not _check_qr_encryption_ready(store):
        return 1
    store.load()

    if 0 <= account_index < len(config.accounts):
        account = config.accounts[account_index]
    else:
        account = AccountConfig()

    auth = XiaomiAuth(account)
    if encrypted_lp:
        try:
            lp_url = decrypt_secret_token(encrypted_lp.strip())
        except Exception as exc:  # noqa: BLE001
            logger.error("解密二维码轮询链接失败: %s", exc)
            set_github_output("state_updated", "false")
            return 1
        mask_secret(lp_url)
    else:
        qr_img_url, login_url, lp_url = auth.start_qr_login()
        mask_secret(lp_url)
        _present_qr_code(qr_img_url, login_url, timeout_seconds, config, write_summary=False)

    logger.info("正在等待扫码确认（最多等待 %d 秒）...", timeout_seconds)
    uid, cookies = auth.wait_for_qr_login(lp_url, timeout_seconds=timeout_seconds)
    if not uid or not cookies:
        msg = "扫码登录超时或已取消，请重新手动运行工作流。"
        logger.error(msg)
        write_github_step_summary(f"## 小米社区扫码登录失败\n\n> {msg}")
        set_github_output("state_updated", "false")
        return 1

    mirror_idx = account_index >= len(config.accounts) or not account.uid
    store.update_account_state(account_index, uid, cookies, mirror_index_key=mirror_idx)

    saved = store.save(force=True)
    set_github_output("state_updated", "true" if saved else "false")

    masked = mask_uid(uid)
    success_md = (
        "## 小米社区扫码登录成功\n\n"
        f"- **账号 UID**: `{masked}`\n"
        f"- **状态**: 已获取 `passToken` 与社区 Cookie，并加密保存至 GitHub Actions 缓存。"
    )
    write_github_step_summary(success_md)
    dispatch_notifications(
        "小米社区扫码登录成功",
        f"账号 {masked} 扫码登录成功，凭据已加密保存至 GitHub Actions 缓存。",
        onepush_config=config.onepush,
    )
    logger.info("账号 %s 扫码登录成功，加密状态已保存！", masked)
    return 0
