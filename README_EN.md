<div align="center">

<h1>miui-community-auto-tasks</h1>

<p>Automated Xiaomi Community (MIUI / HyperOS Forum) daily check-in and tasks powered entirely by GitHub Actions.</p>

<p>
  <a href="./README.md">简体中文</a> | <strong>English</strong>
</p>

<p>
  <a href="https://github.com/ZGxudQ/miui-community-auto-tasks/actions">
    <img src="https://img.shields.io/badge/GitHub%20Actions-Python%203.12+-2088FF?style=flat-square&logo=githubactions&logoColor=white" alt="GitHub Actions" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-community-auto-tasks/stargazers">
    <img src="https://img.shields.io/github/stars/ZGxudQ/miui-community-auto-tasks?style=flat-square&logo=github&color=0969da" alt="GitHub Stars" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-community-auto-tasks/network/members">
    <img src="https://img.shields.io/github/forks/ZGxudQ/miui-community-auto-tasks?style=flat-square&logo=github&color=0969da" alt="GitHub Forks" />
  </a>
  <a href="https://github.com/ZGxudQ/miui-community-auto-tasks/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-GPL--3.0-2da44e?style=flat-square" alt="GPL-3.0 License" />
  </a>
</p>

<p>
  <a href="#features">Features</a> ·
  <a href="#quick-start-3-minute-setup">Quick Start</a> ·
  <a href="#captcha-solving">Captcha</a> ·
  <a href="#notification-secrets">Notifications</a> ·
  <a href="#schedule--notes">Notes</a> ·
  <a href="#acknowledgements">Acknowledgements</a>
</p>

</div>

---

## Features

- **100% GitHub Actions Native**: All account credentials, captcha API keys, and notification settings are stored in GitHub Secrets — no passwords or cookies in repo files, no server, and no Qinglong panel needed.
- **AES-256-GCM Encrypted Cookie Cache**: Persists refreshed community cookies and `passToken` via `actions/cache` with local AES-256-GCM encryption and automatic 4-day keep-alive renewal to prevent GitHub Actions' 7-day unused cache eviction and protect cookies even in public repositories.
- **Cloud-Only QR Login Workflow**: Includes a manual `MIUI Account QR Login` workflow to bypass Xiaomi's SMS/risk-control checks commonly triggered by password logins from overseas GitHub Actions IPs — simply scan the QR link on your phone to store `passToken` in encrypted cache without ever running Python locally.
- **Automatic Geetest Captcha Solving**: Supports [2Captcha](https://2captcha.com/) (automatically reporting solve success/failure to reduce cost) as well as custom third-party Geetest solver HTTP APIs.
- **Multi-Channel Notifications & Job Summary**: Built-in support for Telegram, Bark, ServerChan, PushPlus, DingTalk, Feishu, WeCom Bot, Ntfy, Gotify, PushDeer, SMTP Email, Custom Webhook, and OnePush, plus a Markdown report table rendered in `$GITHUB_STEP_SUMMARY` on every run.
- **Automatic Secret Masking**: Automatically registers passwords, `passToken`, community cookies, and API keys with `::add-mask::` so sensitive values are never leaked in logs.

## Supported Community Tasks

| Task Key (`MIUI_TASKS`) | Community Task | Enabled by Default |
| --- | --- | --- |
| `CheckIn` | Daily Check-in (requires risk-control token; may trigger Geetest) | Yes |
| `BrowsePost` | Browse post for over 10 seconds | Yes |
| `BrowseUserPage` | Browse user profile page for 10 seconds | Yes |
| `WxSign` | Xiaomi Community WeChat Mini-Program extra check-in | Yes |
| `BrowseVideoPost` | Watch video posts for over 5 minutes | No |
| `BrowseSpecialPage` | Browse designated featured topic page | No |
| `ThumbUp` | Like another user's post | No |
| `BoardFollow` | Join / leave Xiaomi circle | No |
| `CarrotPull` | Carrot pull reward event | No |

> [!WARNING]
> Simulating community task requests may carry account risk-control consequences. Enable tasks as needed and use at your own risk.

---

## Quick Start (3-Minute Setup)

### Step 1: Import or Fork the Repository

- **Private Repository (Recommended)**: Open [GitHub Import](https://github.com/new/import), enter `https://github.com/ZGxudQ/miui-community-auto-tasks`, and choose **Private** (GitHub does not allow changing a public Fork to Private).
- **Public Fork**: You can also Fork this repo directly — just **put all account info in GitHub Secrets** (never hardcode it in code or `.yml` files) and set a custom encryption password in `STATE_ENCRYPTION_KEY`.

### Step 2: Configure GitHub Secrets

Go to `Settings -> Secrets and variables -> Actions -> New repository secret` and choose one of the three setup methods below:

#### Option A: Cloud QR Login (Recommended — Avoids Overseas Password Risk Control)

1. Add `STATE_ENCRYPTION_KEY` and set it to any random password only you know (used to encrypt saved login cookies).
2. *(Optional)* Add `TWO_CAPTCHA_API_KEY` (to solve Geetest captcha during daily check-in) and any notification Secret (e.g., `BARK_PUSH` or `TG_BOT_TOKEN` + `TG_USER_ID`).
3. Go to `Actions -> MIUI Account QR Login -> Run workflow`:
   - If a notification channel is configured, the QR image URL will be pushed directly to your phone; otherwise, open the QR URL or scan the terminal QR code from the workflow logs.
   - Once confirmed on your phone, `passToken` and community cookies are automatically encrypted and saved to the Actions cache.
4. Go to `Actions -> MIUI Community Daily Check-in -> Run workflow` to test immediately!

#### Option B: Single-Account Secrets

| Secret Name | Required | Description |
| --- | --- | --- |
| `MIUI_UID` | Yes | Numeric Xiaomi Account UID (not phone number) |
| `MIUI_PASS_TOKEN` | Recommended | Xiaomi `passToken` for refreshing community cookies directly without triggering password risk control |
| `MIUI_PASSWORD` | Optional | Plaintext password or 32-char uppercase MD5 hash (used when `MIUI_PASS_TOKEN` is not provided) |
| `MIUI_COOKIES` | Optional | Full community Cookie header string or JSON object |
| `MIUI_TASKS` | Optional | Comma-separated list of enabled tasks; defaults to `CheckIn,BrowsePost,BrowseUserPage,WxSign` (`all` enables every task) |
| `STATE_ENCRYPTION_KEY` | Recommended | Custom password used to encrypt cached cookies (can be left empty if password or `passToken` is already set) |

#### Option C: Multi-Account Configuration (`MIUI_ACCOUNTS`)

Create a Secret named `MIUI_ACCOUNTS` containing a JSON (or YAML) array:

```json
[
  {
    "name": "Main",
    "uid": "123456789",
    "pass_token": "your_pass_token_recommended",
    "password": "optional_plaintext_or_32char_md5",
    "CheckIn": true,
    "BrowsePost": true,
    "BrowseUserPage": true,
    "WxSign": true,
    "BrowseVideoPost": false,
    "ThumbUp": false
  },
  {
    "name": "Alt",
    "uid": "987654321",
    "pass_token": "another_account_pass_token",
    "tasks": ["CheckIn", "BrowsePost", "WxSign"]
  }
]
```

> Full `miui-auto-tasks` `config.yaml` / `config.json` files are also supported by pasting them directly into the `MIUI_CONFIG` Secret.

---

## Captcha Solving

Xiaomi Community daily check-in (`CheckIn`) frequently triggers Geetest verification:

- **2Captcha (Recommended)**: Register at [2Captcha](https://2captcha.com/), obtain an API key, and set the `TWO_CAPTCHA_API_KEY` Secret.
- **Custom Geetest Solver API**: Set the `MIUI_GEETEST_CONFIG` Secret with a JSON object:
  ```json
  {
    "geetest_url": "https://your-solver.example.com/solve",
    "geetest_method": "post",
    "geetest_data": {"gt": "{gt}", "challenge": "{challenge}"},
    "geetest_validate_path": "$.data.validate",
    "geetest_challenge_path": "$.data.challenge"
  }
  ```

---

## Notification Secrets

Configure any combination of Secrets below to enable push notifications (multiple channels can be active simultaneously):

| Channel | Required Secrets | Optional Secrets |
| --- | --- | --- |
| Telegram | `TG_BOT_TOKEN`, `TG_USER_ID` | `TG_API_HOST` |
| Bark | `BARK_PUSH` | `BARK_GROUP`, `BARK_SOUND`, `BARK_ICON`, `BARK_LEVEL` |
| ServerChan | `SERVERCHAN_KEY` (or `PUSH_KEY`) | - |
| PushPlus | `PUSH_PLUS_TOKEN` | `PUSH_PLUS_TOPIC` |
| DingTalk Bot | `DD_BOT_TOKEN` | `DD_BOT_SECRET` |
| Feishu Bot | `FSKEY` | `FS_SECRET` |
| WeCom Bot | `QYWX_KEY` | - |
| Ntfy | `NTFY_TOPIC` | `NTFY_URL`, `NTFY_TOKEN` |
| Gotify | `GOTIFY_URL`, `GOTIFY_TOKEN` | - |
| PushDeer | `DEER_KEY` | `DEER_URL` |
| SMTP Email | `SMTP_SERVER`, `SMTP_EMAIL`, `SMTP_PASSWORD` | `SMTP_TO`, `SMTP_SSL`, `SMTP_NAME` |
| Custom Webhook | `WEBHOOK_URL` | `WEBHOOK_METHOD`, `WEBHOOK_HEADERS`, `WEBHOOK_BODY` |
| OnePush | `ONEPUSH_NOTIFIER`, `ONEPUSH_PARAMS` (JSON) | - |

---

## Schedule & Notes

1. **Default Schedule**: `.github/workflows/checkin.yml` triggers daily at `00:17 UTC` (**08:17 UTC+8 / Beijing Time**) with a random `1–300` second delay to avoid peak-hour traffic. Adjust the `cron` expression as needed.
2. **GitHub 60-Day Inactivity Pause**: If a repository has no commits for 60 consecutive days, GitHub automatically disables scheduled workflows. Click **Enable workflow** in the Actions tab after receiving GitHub's reminder email to resume.
3. **Local Debugging** *(Optional)*:
   ```bash
   pip install -r requirements.txt
   MIUI_UID=123456 MIUI_PASS_TOKEN=xxx python main.py --debug checkin
   ```

---

## Acknowledgements

- [0-8-4/miui-auto-tasks](https://github.com/0-8-4/miui-auto-tasks)
- [LastNever/miui-auto-tasks-2captcha](https://github.com/LastNever/miui-auto-tasks-2captcha)
- [GitHub Actions](https://github.com/features/actions)
- [2Captcha](https://2captcha.com/)
- [PyCryptodome](https://www.pycryptodome.org/)
- [Requests](https://requests.readthedocs.io/)
- [OnePush](https://github.com/y1ndan/onepush)

## Star History

<a href="https://www.star-history.com/#ZGxudQ/miui-community-auto-tasks&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=ZGxudQ/miui-community-auto-tasks&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=ZGxudQ/miui-community-auto-tasks&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=ZGxudQ/miui-community-auto-tasks&type=Date" />
  </picture>
</a>

## License

This project is licensed under the [GNU General Public License v3.0 (GPL-3.0)](https://github.com/ZGxudQ/miui-community-auto-tasks/blob/main/LICENSE).
