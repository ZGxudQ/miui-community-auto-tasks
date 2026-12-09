"""Unit tests for miui_checkin core modules (no live network requests)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

from miui_checkin.auth import XiaomiAuth, strip_xiaomi_prefix
from miui_checkin.config import (
    AccountConfig,
    PreferenceConfig,
    load_config,
    mask_uid,
    normalize_password,
    parse_cookies,
)
from miui_checkin.crypto_utils import (
    XIAOMI_CAPTCHA_PUBLIC_KEY,
    aes_cbc_encrypt,
    get_checkin_token,
    rsa_encrypt,
)
from miui_checkin.models import (
    GeetestResult,
    LoginResultHandler,
    SignResultHandler,
    TokenResultHandler,
    UserInfoResult,
)
from miui_checkin.notify import dispatch_notifications
from miui_checkin.runner import (
    format_markdown_summary,
    format_plain_report,
    run_checkin,
    run_qr_generate,
    run_qr_login,
)
from miui_checkin.state import EncryptedStateStore, WeakEncryptionKeyError
from miui_checkin.tasks import (
    BaseTask,
    BoardFollow,
    BrowsePost,
    CheckIn,
    ThumbUp,
    WxSign,
    encode_multipart_formdata,
)


class FakeResponse:
    def __init__(self, payload=None, text="", status_code=200, headers=None, cookies=None):
        self._payload = payload
        self.text = text if text else (json.dumps(payload, ensure_ascii=False) if payload is not None else "")
        self.status_code = status_code
        self.headers = headers or {}
        self.cookies = cookies or {}

    def json(self):
        if self._payload is not None:
            return self._payload
        return json.loads(self.text)


class TestConfigAndModels(unittest.TestCase):
    def test_password_normalization(self):
        self.assertEqual(normalize_password(""), "")
        self.assertEqual(normalize_password("   "), "")
        hashed = normalize_password("secret123")
        self.assertEqual(len(hashed), 32)
        self.assertEqual(hashed, hashed.upper())
        # Should NOT double-hash a 32-char hex MD5
        self.assertEqual(normalize_password(hashed.lower()), hashed)

    def test_parse_cookies(self):
        self.assertEqual(
            parse_cookies("passToken=abc123; miui_vip_a_ph=xyz="),
            {"passToken": "abc123", "miui_vip_a_ph": "xyz="},
        )
        self.assertEqual(
            parse_cookies('{"passToken": "tok", "cUserId": "123"}'),
            {"passToken": "tok", "cUserId": "123"},
        )

    def test_mask_uid(self):
        self.assertEqual(mask_uid("1234567890"), "123***890")
        self.assertEqual(mask_uid("12345"), "12***45")
        self.assertEqual(mask_uid("123"), "***")

    def test_load_config_from_single_account_env(self):
        env = {
            "MIUI_UID": "1008611",
            "MIUI_PASS_TOKEN": "pt_demo_token",
            "MIUI_TASKS": "CheckIn,WxSign",
            "TWO_CAPTCHA_API_KEY": "2cap_key",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = load_config()
            self.assertEqual(len(cfg.accounts), 1)
            acc = cfg.accounts[0]
            self.assertEqual(acc.uid, "1008611")
            self.assertEqual(acc.password, "")
            self.assertEqual(acc.cookies.get("passToken"), "pt_demo_token")
            self.assertTrue(acc.CheckIn)
            self.assertTrue(acc.WxSign)
            self.assertFalse(acc.BrowsePost)
            self.assertEqual(cfg.preference.two_captcha_api_key, "2cap_key")

    def test_load_config_from_multi_account_json(self):
        accounts_json = json.dumps(
            [
                {"name": "Main", "uid": "111", "pass_token": "pt1", "CheckIn": True},
                {"name": "Alt", "uid": "222", "password": "pwd", "tasks": ["BrowsePost", "WxSign"]},
            ]
        )
        with patch.dict(os.environ, {"MIUI_ACCOUNTS": accounts_json}, clear=True):
            cfg = load_config()
            self.assertEqual(len(cfg.accounts), 2)
            self.assertTrue(cfg.accounts[0].CheckIn)
            self.assertFalse(cfg.accounts[0].BrowsePost)
            self.assertFalse(cfg.accounts[1].CheckIn)
            self.assertTrue(cfg.accounts[1].BrowsePost)
            self.assertTrue(cfg.accounts[1].WxSign)

    def test_strip_xiaomi_prefix_and_handlers(self):
        raw = '&&&START&&&{"code": 0, "passToken": "abc", "userId": 999}'
        parsed = json.loads(strip_xiaomi_prefix(raw))
        login_res = LoginResultHandler(parsed)
        self.assertTrue(login_res.success)
        self.assertEqual(login_res.user_id, "999")

        sign_res = SignResultHandler({"status": 200, "entity": {"score": 5}})
        self.assertTrue(bool(sign_res))
        self.assertEqual(sign_res.growth, "5")

        token_res = TokenResultHandler({"data": {"result": False, "url": "https://example.com?c=1&l=2&e=3"}})
        self.assertFalse(token_res.success)
        self.assertTrue(token_res.need_verify)

        info = UserInfoResult.from_api({"userInfo": {"userGrowLevelInfo": {"title": "3段", "point": 420}}})
        self.assertEqual(info.title, "3段")
        self.assertEqual(info.point, 420)


class TestEncryptedStateStore(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip_and_wrong_key(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.enc"
            store = EncryptedStateStore(state_path, explicit_key="super-secret-passphrase")
            store.update_account_state(0, "123456", {"passToken": "pt_1", "miui_vip_a_ph": "ph_1"})
            self.assertTrue(store.save())

            raw_text = state_path.read_text(encoding="utf-8")
            self.assertNotIn("pt_1", raw_text)
            self.assertNotIn("ph_1", raw_text)

            # Decrypt with correct key
            store2 = EncryptedStateStore(state_path, explicit_key="super-secret-passphrase")
            self.assertTrue(store2.load())
            acc_state = store2.get_account_state(0, "123456")
            self.assertEqual(acc_state["cookies"]["passToken"], "pt_1")
            self.assertFalse(store2.should_persist())

            # Fail gracefully with wrong key
            store3 = EncryptedStateStore(state_path, explicit_key="wrong-key")
            self.assertFalse(store3.load())

    def test_refuses_weak_key_in_github_actions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.enc"
            env = {
                "GITHUB_ACTIONS": "true",
                "GITHUB_REPOSITORY": "Alice/miui-community-auto-tasks",
                "MIUI_STATE_FILE": str(state_path),
            }
            with patch.dict(os.environ, env, clear=True):
                store = EncryptedStateStore(state_path)
                self.assertFalse(store.is_strong_key)
                store.update_account_state(0, "123", {"passToken": "secret_pt"})
                with self.assertRaises(WeakEncryptionKeyError):
                    store.save()
                self.assertFalse(state_path.exists())

                # QR login must abort before starting when no strong key is configured in Actions
                self.assertEqual(run_qr_login(), 1)

    def test_two_job_qr_login_with_encrypted_lp(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.enc"
            summary_file = Path(tmpdir) / "summary.md"
            gen_output = Path(tmpdir) / "gen_output.txt"
            poll_output = Path(tmpdir) / "poll_output.txt"
            env = {
                "GITHUB_ACTIONS": "true",
                "STATE_ENCRYPTION_KEY": "strong-secret-key",
                "MIUI_STATE_FILE": str(state_path),
                "GITHUB_STEP_SUMMARY": str(summary_file),
                "GITHUB_OUTPUT": str(gen_output),
            }
            with patch.dict(os.environ, env, clear=True):
                with patch.object(
                    XiaomiAuth,
                    "start_qr_login",
                    return_value=("https://account.xiaomi.com/pass/qr/login?ticket=1", "https://lp/login", "https://lp/poll_secret"),
                ):
                    self.assertEqual(run_qr_generate(), 0)
                gen_text = gen_output.read_text(encoding="utf-8").strip()
                self.assertTrue(gen_text.startswith("encrypted_lp="))
                enc_lp = gen_text.split("=", 1)[1]
                self.assertNotIn("poll_secret", enc_lp)
                self.assertIn('<img src="https://account.xiaomi.com/pass/qr/login?ticket=1"', summary_file.read_text(encoding="utf-8"))

            env2 = {**env, "GITHUB_OUTPUT": str(poll_output)}
            with patch.dict(os.environ, env2, clear=True):
                with patch.object(
                    XiaomiAuth,
                    "wait_for_qr_login",
                    return_value=("987654321", {"passToken": "pt_qr", "miui_vip_a_ph": "ph_qr"}),
                ) as mock_wait:
                    self.assertEqual(run_qr_login(encrypted_lp=enc_lp), 0)
                    mock_wait.assert_called_once_with("https://lp/poll_secret", timeout_seconds=180)
                self.assertTrue(state_path.is_file())
                self.assertIn("state_updated=true", poll_output.read_text(encoding="utf-8"))
                self.assertIn("987***321", summary_file.read_text(encoding="utf-8"))


class TestTasksAndRunner(unittest.TestCase):
    def test_host_header_and_board_follow_no_unbound_error(self):
        acc = AccountConfig(uid="123", cookies={"miui_vip_a_ph": "ph_val"})
        mock_session = MagicMock()
        mock_session.post.return_value = FakeResponse({"status": 200, "message": "OK"})

        # BoardFollow has neither FORMDATA nor DATA
        ok, reason, _ = BoardFollow(acc, session=mock_session).execute()
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        call_kwargs = mock_session.post.call_args.kwargs
        self.assertEqual(call_kwargs["headers"]["Host"], "api-alpha.vip.miui.com")
        self.assertIsNone(call_kwargs["data"])
        self.assertIsInstance(call_kwargs["params"]["oaid"], str)

        # WxSign targets api-alpha.vip.miui.com (matching miui_vip_a_* cookies) and uses URL-encoded dict DATA
        ok, reason, _ = WxSign(acc, session=mock_session).execute()
        self.assertTrue(ok)
        wx_kwargs = mock_session.post.call_args.kwargs
        self.assertEqual(wx_kwargs["headers"]["Host"], "api-alpha.vip.miui.com")
        self.assertIsInstance(wx_kwargs["data"], dict)
        self.assertEqual(wx_kwargs["data"]["action"], "WECHAT_CHECKIN_TASK")

        # ThumbUp uses dynamic string timestamp in MultipartEncoder
        ok, reason, _ = ThumbUp(acc, session=mock_session).execute()
        self.assertTrue(ok)

    def test_full_run_checkin_mocked(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.enc"
            output_file = Path(tmpdir) / "github_output.txt"
            summary_file = Path(tmpdir) / "github_summary.md"

            env = {
                "MIUI_UID": "123456789",
                "MIUI_COOKIES": "passToken=pt_test; miui_vip_a_serviceToken=st_test; miui_vip_a_ph=ph_test; cUserId=cid_test",
                "MIUI_TASKS": "CheckIn,BrowsePost,WxSign",
                "MIUI_STATE_FILE": str(state_path),
                "STATE_ENCRYPTION_KEY": "unit-test-key",
                "GITHUB_OUTPUT": str(output_file),
                "GITHUB_STEP_SUMMARY": str(summary_file),
            }

            cake_list_resp = FakeResponse(
                {
                    "status": 200,
                    "entity": [
                        {
                            "cakeType": 1,
                            "head": {"title": "3段 初级成员", "desc": "社区成长等级"},
                        },
                        {
                            "cakeType": 2,
                            "head": {"title": "每日任务"},
                            "data": [
                                {"title": "每日签到", "showType": 1, "desc": "签到"},
                                {"title": "浏览帖子超过10秒", "showType": 1, "desc": "浏览"},
                                {"title": "浏览个人主页10s", "showType": 0, "desc": "已完成"},
                                {"title": "小米社区微信小程序签到获成长值", "showType": 1, "desc": "微信签到"},
                            ],
                        },
                    ],
                }
            )
            checkin_info_resp = FakeResponse(
                {
                    "entity": {
                        "continueCheckInDays": 1,
                        "checkin7DaysDetail": [0, 0, 5, -1, -1, -1, -1],
                        "continueCheckin7DaysDetail": [0, 0, 0, -1, -1, -1, -1],
                        "checkinInfoList": [
                            "签到成长值随机，连续签到有惊喜~",
                            "双重惊喜：每天可在小米社区微信小程序额外签到一次",
                        ],
                    }
                }
            )
            mine_info_resp = FakeResponse(
                {"status": 200, "entity": {"userInfo": {"userGrowLevelInfo": {"title": "4段", "point": 888}}}}
            )
            sign_ok_resp = FakeResponse({"status": 200, "entity": {"score": 2}})

            def fake_get(url, *args, **kwargs):
                if "getCheckinPageCakeList" in url:
                    return cake_list_resp
                if "getUserCheckinInfoV2" in url:
                    return checkin_info_resp
                if "mineInfo" in url:
                    return mine_info_resp
                raise AssertionError(f"Unexpected GET {url}")

            def fake_post(url, *args, **kwargs):
                return sign_ok_resp

            with patch.dict(os.environ, env, clear=True):
                with patch("requests.Session.get", side_effect=fake_get), \
                     patch("requests.Session.post", side_effect=fake_post), \
                     patch("miui_checkin.runner.get_checkin_token", return_value="mock_token_123"):
                    exit_code = run_checkin()

            self.assertEqual(exit_code, 0)
            self.assertTrue(state_path.is_file())
            self.assertIn("state_updated=true", output_file.read_text(encoding="utf-8"))
            summary_md = summary_file.read_text(encoding="utf-8")
            self.assertIn("小米社区自动签到报告", summary_md)
            self.assertIn("123***789", summary_md)
            self.assertIn("3段 初级成员", summary_md)
            self.assertIn("888", summary_md)
            self.assertIn("✅ 今日已签到（+5） · 已连续签到 **1** 天", summary_md)
            self.assertIn("周三 ✅(+5)", summary_md)
            self.assertIn("- **签到信息**: 签到成长值随机", summary_md)
            self.assertNotIn("<details>", summary_md)
            self.assertIn("每日签到", summary_md)
            self.assertIn("浏览帖子超过10秒", summary_md)
            self.assertIn(WxSign.NAME, summary_md)

            # Verify --tasks override disables CheckIn when unselected
            with patch.dict(os.environ, env, clear=True):
                with patch("requests.Session.get", side_effect=fake_get), \
                     patch("requests.Session.post", side_effect=fake_post), \
                     patch("miui_checkin.runner.get_checkin_token") as mock_token:
                    exit_code2 = run_checkin(tasks_override="BrowsePost,WxSign")
                    self.assertEqual(exit_code2, 0)
                    mock_token.assert_not_called()


class TestCryptoAuthAndNotify(unittest.TestCase):
    def test_aes_rsa_and_multipart_encoding(self):
        encrypted_aes = aes_cbc_encrypt("1234567890abcdef", '{"hello":"world"}')
        self.assertTrue(len(encrypted_aes) > 16)
        encrypted_rsa = rsa_encrypt(XIAOMI_CAPTCHA_PUBLIC_KEY, "1234567890abcdef")
        self.assertTrue(len(encrypted_rsa) > 64)

        body, content_type = encode_multipart_formdata(
            {"action": "BROWSE_POST_10S", "miui_vip_a_ph": "ph123"},
            "----WebKitFormBoundaryTest",
        )
        self.assertEqual(content_type, "multipart/form-data; boundary=----WebKitFormBoundaryTest")
        text = body.decode("utf-8")
        self.assertIn('Content-Disposition: form-data; name="action"\r\n\r\nBROWSE_POST_10S\r\n', text)
        self.assertTrue(text.endswith("------WebKitFormBoundaryTest--\r\n"))

    def test_get_checkin_token_with_geetest_solver(self):
        pref = PreferenceConfig(two_captcha_api_key="test-key")
        mock_session = MagicMock()
        mock_session.post.side_effect = [
            FakeResponse(
                {
                    "data": {
                        "result": False,
                        "url": "https://verify.sec.xiaomi.com/page?c=gt_1&l=ch_1&e=e_1",
                    }
                }
            ),
            FakeResponse({"data": {"result": True, "token": "final_tok_999"}}),
        ]
        with patch(
            "miui_checkin.crypto_utils.solve_geetest",
            return_value=GeetestResult(validate="val_1", challenge="ch_1", task_id="task_1"),
        ), patch("miui_checkin.crypto_utils.report_2captcha") as mock_report:
            token = get_checkin_token("uid123", pref, session=mock_session)
            self.assertEqual(token, "final_tok_999")
            mock_report.assert_called_once_with("test-key", "task_1", True)

    def test_passtk_three_hop_redirect(self):
        acc = AccountConfig(uid="123456", cookies={"passToken": "pt_ok"})
        auth = XiaomiAuth(acc)
        hop1 = FakeResponse(status_code=302, headers={"location": "https://account.xiaomi.com/step2"})
        hop2 = FakeResponse(status_code=302, headers={"location": "https://api-alpha.vip.miui.com/sts?ticket=1"})
        hop3 = FakeResponse(
            status_code=302,
            cookies={"miui_vip_a_serviceToken": "st_new", "miui_vip_a_ph": "ph_new", "cUserId": "cid_new"},
        )
        with patch("miui_checkin.auth.requests.get", side_effect=[hop1, hop2, hop3]):
            cookies = auth.get_cookies_by_passtk("123456", "pt_ok")
            self.assertEqual(cookies["miui_vip_a_serviceToken"], "st_new")
            self.assertEqual(cookies["miui_vip_a_ph"], "ph_new")

    def test_password_login_debug_logs_never_leak_tokens(self):
        acc = AccountConfig(uid="123456", password="plain_password")
        mock_session = MagicMock()
        mock_session.post.return_value = FakeResponse(
            text='&&&START&&&{"code": 0, "userId": 123456, "passToken": "SUPER_SECRET_PT", "ssecurity": "SUPER_SECRET_SSEC"}'
        )
        auth = XiaomiAuth(acc, session=mock_session)
        with patch.object(auth, "get_cookies_by_passtk", return_value={"miui_vip_a_ph": "ph1"}):
            with self.assertLogs("miui_checkin", level="DEBUG") as cm:
                ok, _ = auth._login_with_password()
        self.assertTrue(ok)
        joined_logs = "\n".join(cm.output)
        self.assertNotIn("SUPER_SECRET_PT", joined_logs)
        self.assertNotIn("SUPER_SECRET_SSEC", joined_logs)

    def test_notifications_dispatch(self):
        env = {"TG_BOT_TOKEN": "123:abc", "TG_USER_ID": "999", "BARK_PUSH": "bark_key_1"}
        with patch.dict(os.environ, env, clear=True):
            with patch(
                "miui_checkin.notify.requests.post",
                side_effect=[FakeResponse({"ok": True}), FakeResponse({"code": 200})],
            ) as mock_post:
                sent = dispatch_notifications("标题", "内容")
                self.assertEqual(sent, 2)
                self.assertEqual(mock_post.call_count, 2)


class TestWorkflowYamlValid(unittest.TestCase):
    def test_workflows_parse_cleanly(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("checkin.yml", "qr_login.yml"):
            wf_path = root / ".github" / "workflows" / name
            self.assertTrue(wf_path.is_file(), f"Missing workflow {wf_path}")
            parsed = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
            self.assertIsInstance(parsed, dict)
            self.assertIn("jobs", parsed)
            # Ensure no hardcoded anti-GitHub-Actions check exists
            self.assertNotIn("GITHUB_REPOSITORY_OWNER", wf_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
