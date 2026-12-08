<div align="center">

<h1>miui-forum-auto-tasks</h1>

<p>Automated Xiaomi Community (MIUI / HyperOS Forum) daily check-in and tasks powered entirely by GitHub Actions.</p>

<p>
  <a href="./README.md">简体中文</a> | <strong>English</strong>
</p>

<p>
  <a href="https://github.com/ZGxudQ/miui-forum-auto-tasks/actions">
    <img src="https://img.shields.io/badge/GitHub%20Actions-Python%203.12+-2088FF?style=flat-square&logo=githubactions&logoColor=white" alt="GitHub Actions" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-forum-auto-tasks/stargazers">
    <img src="https://img.shields.io/github/stars/ZGxudQ/miui-forum-auto-tasks?style=flat-square&logo=github&color=0969da" alt="GitHub Stars" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-forum-auto-tasks/network/members">
    <img src="https://img.shields.io/github/forks/ZGxudQ/miui-forum-auto-tasks?style=flat-square&logo=github&color=0969da" alt="GitHub Forks" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-forum-auto-tasks/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-GPL--3.0-2da44e?style=flat-square" alt="GPL-3.0 License" />
  </a>
</p>

<p>
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#captcha-solving">Captcha</a> ·
  <a href="#notifications">Notifications</a> ·
  <a href="#acknowledgements">Acknowledgements</a>
</p>

</div>

---

## Features

- **100% GitHub Actions Native**: All accounts, captcha keys, and notification credentials are supplied via GitHub Repository Secrets — no server or local machine needed.
- **AES-256-GCM Encrypted Cookie Cache**: Persists refreshed community cookies and `passToken` via `actions/cache` with automatic encryption and 4-day keep-alive renewal to prevent GitHub's 7-day cache eviction.
- **Cloud QR Login Workflow**: Includes a manual `MIUI Account QR Login` workflow to bypass overseas-IP password risk controls completely inside GitHub Actions.
- **Automatic Geetest Captcha Solving**: Supports [2Captcha](https://2captcha.com/) (with automatic good/bad reporting) and custom third-party Geetest APIs.
- **Multi-Channel Notifications & Step Summary**: Built-in support for Telegram, Bark, ServerChan, PushPlus, DingTalk, Feishu, WeCom, Ntfy, Gotify, PushDeer, SMTP, Custom Webhook, OnePush, and GitHub Actions Markdown Job Summary.
- **Automatic Secret Masking**: Masks passwords, `passToken`, community cookies, and API keys via `::add-mask::`.

## Quick Start

1. Fork or import [ZGxudQ/miui-forum-auto-tasks](https://github.com/ZGxudQ/miui-forum-auto-tasks) into your own repository (**Private Repository strongly recommended**).
2. Configure Secrets under `Settings -> Secrets and variables -> Actions`:
   - **Recommended (Cloud QR Login)**: Add `STATE_ENCRYPTION_KEY` (any strong random passphrase), optionally add `TWO_CAPTCHA_API_KEY` and your notification Secrets, then run `Actions -> MIUI Account QR Login -> Run workflow` and scan the QR link on your phone.
   - **Single Account**: Set `MIUI_UID` + `MIUI_PASS_TOKEN` (or `MIUI_PASSWORD` / `MIUI_COOKIES`), and optionally `MIUI_TASKS` (default: `CheckIn,BrowsePost,BrowseUserPage,WxSign`).
   - **Multi-Account**: Set `MIUI_ACCOUNTS` as a JSON/YAML array of account objects (see [README.md](./README.md) for full schema).
3. Run `Actions -> MIUI Community Daily Check-in -> Run workflow` to verify immediately. Scheduled runs trigger daily at `00:17 UTC` (`08:17 UTC+8`).

## Captcha Solving

- **2Captcha**: Set `TWO_CAPTCHA_API_KEY`.
- **Custom Geetest Solver**: Set `MIUI_GEETEST_CONFIG` with JSON (`geetest_url`, `geetest_method`, `geetest_data`, `geetest_validate_path`, `geetest_challenge_path`).

## Notifications

Configure any combination of Secrets to enable notifications:
- Telegram (`TG_BOT_TOKEN`, `TG_USER_ID`), Bark (`BARK_PUSH`), ServerChan (`SERVERCHAN_KEY`), PushPlus (`PUSH_PLUS_TOKEN`), DingTalk (`DD_BOT_TOKEN`, `DD_BOT_SECRET`), Feishu (`FSKEY`, `FS_SECRET`), WeCom (`QYWX_KEY`), Ntfy (`NTFY_TOPIC`), Gotify (`GOTIFY_URL`, `GOTIFY_TOKEN`), PushDeer (`DEER_KEY`), SMTP (`SMTP_SERVER`, `SMTP_EMAIL`, `SMTP_PASSWORD`), Webhook (`WEBHOOK_URL`), or OnePush (`ONEPUSH_NOTIFIER`, `ONEPUSH_PARAMS`).

## Acknowledgements

- [0-8-4/miui-auto-tasks](https://github.com/0-8-4/miui-auto-tasks)
- [LastNever/miui-auto-tasks-2captcha](https://github.com/LastNever/miui-auto-tasks-2captcha)
- [GitHub Actions](https://github.com/features/actions)
- [2Captcha](https://2captcha.com/)
- [PyCryptodome](https://www.pycryptodome.org/)
- [Requests](https://requests.readthedocs.io/)
- [OnePush](https://github.com/y1ndan/onepush)

## Star History

<a href="https://www.star-history.com/#ZGxudQ/miui-forum-auto-tasks&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=ZGxudQ/miui-forum-auto-tasks&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=ZGxudQ/miui-forum-auto-tasks&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=ZGxudQ/miui-forum-auto-tasks&type=Date" />
  </picture>
</a>

## License

This project is licensed under the [GNU General Public License v3.0 (GPL-3.0)](https://github.com/ZGxudQ/miui-forum-auto-tasks/blob/main/LICENSE).
