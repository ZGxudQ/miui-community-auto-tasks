<div align="center">

<h1>miui-community-auto-tasks</h1>

<p>完全依赖 GitHub Actions 运行的小米社区（MIUI / HyperOS 社区）自动签到与每日任务脚本。</p>

<p>
  <strong>简体中文</strong> | <a href="./README_EN.md">English</a>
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
  <a href="#核心特性">核心特性</a> ·
  <a href="#快速开始3-分钟部署">快速开始</a> ·
  <a href="#人机验证配置">人机验证</a> ·
  <a href="#消息推送-secrets">消息推送</a> ·
  <a href="#定时时间与注意事项">注意事项</a> ·
  <a href="#致谢">致谢</a>
</p>

</div>

---

## 核心特性

- **100% GitHub Actions 原生运行**：所有账号、验证码 Key、推送配置均通过 GitHub Secrets 填写，仓库文件里不保存任何密码或 Cookie，无需服务器、无需青龙面板。
- **AES-256-GCM 加密缓存持久化**：利用 `actions/cache` 持久化刷新后的社区 Cookie 与 `passToken`，本地加密后写入缓存并自动每 4 天保活，避免 GitHub Actions 7 天缓存淘汰，也避免公开仓库泄露 Cookie。
- **纯云端扫码登录工作流**：内置 `MIUI Account QR Login` 手动工作流，解决 GitHub Actions 海外 IP 密码登录易触发短信风控的问题——手机扫码即可将 `passToken` 自动加密存入缓存，全程无需本地跑 Python。
- **自动人机验证**：支持 [2Captcha](https://2captcha.com/) 极验自动打码（自动上报成功/失败以降低费用），并兼容自定义第三方 Geetest 打码接口。
- **多渠道消息推送 + Job Summary 报表**：内置 Telegram、Bark、Server酱、PushPlus、钉钉、飞书、企业微信、Ntfy、Gotify、PushDeer、SMTP 邮件、自定义 Webhook 及 OnePush，同时在每次 Actions 运行页生成 Markdown 签到表格。
- **日志自动脱敏**：运行期间自动通过 `::add-mask::` 屏蔽密码、`passToken`、社区 Cookie 与 API Key。

## 支持的社区任务

| 任务键名 (`MIUI_TASKS`) | 社区任务名称 | 默认开启 |
| --- | --- | --- |
| `CheckIn` | 每日签到（需风控 Token，可能触发极验） | 是 |
| `BrowsePost` | 浏览帖子超过10秒 | 是 |
| `BrowseUserPage` | 浏览个人主页10s | 是 |
| `WxSign` | 小米社区微信小程序签到获额外成长值 | 是 |
| `BrowseVideoPost` | 浏览指定页面的多个视频超过5分钟 | 否 |
| `BrowseSpecialPage` | 浏览指定专题页 | 否 |
| `ThumbUp` | 点赞他人帖子 | 否 |
| `BoardFollow` | 加入/退出小米圈子 | 否 |
| `CarrotPull` | 参与拔萝卜获得奖励 | 否 |

> [!WARNING]
> 模拟社区任务请求可能存在一定账号风控风险，请按需开启并自行承担相关风险。

---

## 快速开始（3 分钟部署）

### 第 1 步：导入或 Fork 仓库

- **推荐导入为私有仓库**：打开 [GitHub Import](https://github.com/new/import)，填入 `https://github.com/ZGxudQ/miui-community-auto-tasks`，选择 **Private（私有）** 导入（GitHub 不允许把公开 Fork 改成私有）。
- **直接公开 Fork**：也可以直接 Fork 本仓库，只需注意**所有账号信息都填在仓库的 Secrets 里**（千万不要直接写进代码或 `.yml` 文件），并设置一个自己的加密密码 `STATE_ENCRYPTION_KEY`。

### 第 2 步：配置 GitHub Secrets

进入仓库的 `Settings -> Secrets and variables -> Actions -> New repository secret`，按需添加配置：

#### 方式 A：最简云端扫码登录（推荐，避开异地密码风控）

1. 添加 `STATE_ENCRYPTION_KEY`，值随便填一串只有你自己知道的复杂密码（用来给缓存里的登录信息加密）。
2. （可选）添加 `TWO_CAPTCHA_API_KEY`（用于过签到极验人机验证）和任意推送 Secret（如 `BARK_PUSH` / `TG_BOT_TOKEN` + `TG_USER_ID`）。
3. 进入仓库 `Actions -> MIUI Account QR Login -> Run workflow`：
   - 如果配置了推送，手机会直接收到二维码图片链接；也可在 Actions 日志中点击二维码链接或直接扫描终端二维码。
   - 使用手机确认登录后，`passToken` 和社区 Cookie 会自动加密保存到 Actions 缓存。
4. 进入 `Actions -> MIUI Community Daily Check-in -> Run workflow` 立即测试签到！

#### 方式 B：单账号 Secrets 配置

| Secret 名称 | 必填 | 说明 |
| --- | --- | --- |
| `MIUI_UID` | 是 | 小米账号纯数字 UID（非手机号） |
| `MIUI_PASS_TOKEN` | 推荐 | 小米账号 `passToken`，可直接刷新社区 Cookie，避开异地登录风控 |
| `MIUI_PASSWORD` | 可选 | 密码明文或 32 位大写 MD5（未填 `MIUI_PASS_TOKEN` 时使用） |
| `MIUI_COOKIES` | 可选 | 社区完整 Cookie 字符串或 JSON |
| `MIUI_TASKS` | 可选 | 逗号分隔的启用任务，默认 `CheckIn,BrowsePost,BrowseUserPage,WxSign`；填 `all` 开启全部 |
| `STATE_ENCRYPTION_KEY` | 推荐 | 给缓存加密用的自定义密码（随便填一串复杂密码；若配了密码或 `passToken` 也可留空） |

#### 方式 C：多账号配置（`MIUI_ACCOUNTS`）

添加一个名为 `MIUI_ACCOUNTS` 的 Secret，填入 JSON（或 YAML）数组：

```json
[
  {
    "name": "主号",
    "uid": "123456789",
    "pass_token": "你的passToken（推荐）",
    "password": "可选，密码明文或32位MD5",
    "CheckIn": true,
    "BrowsePost": true,
    "BrowseUserPage": true,
    "WxSign": true,
    "BrowseVideoPost": false,
    "ThumbUp": false
  },
  {
    "name": "小号",
    "uid": "987654321",
    "pass_token": "另一个账号的passToken",
    "tasks": ["CheckIn", "BrowsePost", "WxSign"]
  }
]
```

> 也兼容直接将原版 `miui-auto-tasks` 的整份 `config.yaml` / `config.json` 粘贴进 `MIUI_CONFIG` Secret。

---

## 人机验证配置

小米社区每日签到（`CheckIn`）经常触发极验（Geetest）人机验证：

- **2Captcha（推荐）**：注册 [2Captcha](https://2captcha.com/) 获取 API Key，添加 Secret `TWO_CAPTCHA_API_KEY`。
- **自定义打码接口**：添加 Secret `MIUI_GEETEST_CONFIG`，填入 JSON：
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

## 消息推送 Secrets

配置任意一组即可自动启用推送（支持同时配置多个渠道）：

| 渠道 | 必填 Secret | 可选 Secret |
| --- | --- | --- |
| Telegram | `TG_BOT_TOKEN`, `TG_USER_ID` | `TG_API_HOST` |
| Bark | `BARK_PUSH` | `BARK_GROUP`, `BARK_SOUND`, `BARK_ICON`, `BARK_LEVEL` |
| Server酱 | `SERVERCHAN_KEY` (或 `PUSH_KEY`) | - |
| PushPlus | `PUSH_PLUS_TOKEN` | `PUSH_PLUS_TOPIC` |
| 钉钉机器人 | `DD_BOT_TOKEN` | `DD_BOT_SECRET` |
| 飞书机器人 | `FSKEY` | `FS_SECRET` |
| 企业微信机器人 | `QYWX_KEY` | - |
| Ntfy | `NTFY_TOPIC` | `NTFY_URL`, `NTFY_TOKEN` |
| Gotify | `GOTIFY_URL`, `GOTIFY_TOKEN` | - |
| PushDeer | `DEER_KEY` | `DEER_URL` |
| SMTP 邮件 | `SMTP_SERVER`, `SMTP_EMAIL`, `SMTP_PASSWORD` | `SMTP_TO`, `SMTP_SSL`, `SMTP_NAME` |
| 自定义 Webhook | `WEBHOOK_URL` | `WEBHOOK_METHOD`, `WEBHOOK_HEADERS`, `WEBHOOK_BODY` |
| OnePush | `ONEPUSH_NOTIFIER`, `ONEPUSH_PARAMS` (JSON) | - |

---

## 定时时间与注意事项

1. **默认定时**：`.github/workflows/checkin.yml` 默认在每天 `UTC 00:17`（**北京时间 08:17**）触发，并附加 `1~300` 秒随机延迟。可按需修改 `cron` 表达式。
2. **GitHub 60 天不活跃停用定时任务**：如果仓库连续 60 天没有任何 commit，GitHub 会自动暂停 `schedule` 定时工作流，收到提醒邮件后在 Actions 页面点击 "Enable workflow" 恢复即可。
3. **本地调试**（可选）：
   ```bash
   pip install -r requirements.txt
   MIUI_UID=123456 MIUI_PASS_TOKEN=xxx python main.py --debug checkin
   ```

---

## 致谢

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

## 许可证

本项目基于 [GNU General Public License v3.0 (GPL-3.0)](https://github.com/ZGxudQ/miui-community-auto-tasks/blob/main/LICENSE) 开源。
