"""CLI entry point for GitHub Actions Xiaomi Community Check-in."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path


def setup_logging(debug: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="miui-checkin",
        description="完全基于 GitHub Actions 的小米社区自动签到与每日任务脚本",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=os.getenv("MIUI_DEBUG", "").strip().lower() in {"1", "true", "yes"},
        help="输出调试日志",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="可选的本地配置文件路径（默认完全从环境变量 / GitHub Secrets 读取）",
    )

    subparsers = parser.add_subparsers(dest="command")

    checkin_parser = subparsers.add_parser("checkin", help="执行每日签到与社区任务")
    checkin_parser.add_argument(
        "--max-delay",
        type=int,
        default=int(os.getenv("MIUI_MAX_DELAY", "0") or "0"),
        help="随机延迟最大秒数（定时触发时可设置如 300 避免整点并发）",
    )

    qr_parser = subparsers.add_parser("qr-login", help="通过扫码获取 passToken 并加密存入缓存")
    qr_parser.add_argument(
        "--account-index",
        type=int,
        default=0,
        help="目标账号索引（从 0 开始，多账号时用于指定对应账号）",
    )
    qr_parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="等待扫码超时时间（秒）",
    )
    qr_parser.add_argument(
        "--generate-only",
        type=Path,
        default=None,
        help="仅生成二维码并将轮询链接写入指定临时文件（用于 GitHub Actions 立刻展示图片二维码）",
    )
    qr_parser.add_argument(
        "--poll-file",
        type=Path,
        default=None,
        help="从指定临时文件读取轮询链接并等待扫码完成",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(debug=args.debug)

    from miui_checkin.runner import run_checkin, run_qr_generate, run_qr_login

    if args.command == "qr-login":
        if args.generate_only:
            return run_qr_generate(
                account_index=args.account_index,
                timeout_seconds=args.timeout,
                output_file=args.generate_only,
                config_path=args.config,
            )
        return run_qr_login(
            account_index=args.account_index,
            timeout_seconds=args.timeout,
            config_path=args.config,
            poll_file=args.poll_file,
        )

    max_delay = getattr(args, "max_delay", int(os.getenv("MIUI_MAX_DELAY", "0") or "0"))
    return run_checkin(config_path=args.config, max_delay_seconds=max_delay)


if __name__ == "__main__":
    raise SystemExit(main())
