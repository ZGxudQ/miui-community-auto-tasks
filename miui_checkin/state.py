"""Encrypted state persistence for GitHub Actions Cache.

Stores refreshed Xiaomi Community cookies and passTokens encrypted with AES-256-GCM
so that even if a repository is public, the Actions Cache entry cannot be read
without the repository Secrets.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

logger = logging.getLogger("miui_checkin")

# Refresh cache periodically (every 4 days) so GitHub Actions' 7-day unused cache eviction
# never deletes valid long-lived cookies.
CACHE_REFRESH_INTERVAL_SECONDS = 4 * 24 * 3600


class WeakEncryptionKeyError(RuntimeError):
    """Raised when attempting to persist sensitive cache in GitHub Actions without a Secret key."""


def derive_encryption_key(explicit_key: Optional[str] = None) -> tuple[bytes, bool]:
    """Derive a 32-byte AES-256 key from Secrets.

    Returns (key_bytes, is_strong_key).
    """
    candidates = [
        explicit_key,
        os.getenv("STATE_ENCRYPTION_KEY"),
        os.getenv("MIUI_CONFIG"),
        os.getenv("MIUI_ACCOUNTS"),
        os.getenv("MIUI_PASSWORD"),
        os.getenv("MIUI_PASS_TOKEN"),
        os.getenv("MIUI_COOKIES"),
    ]
    non_empty = [c.strip() for c in candidates if c and c.strip()]
    repo_salt = os.getenv("GITHUB_REPOSITORY", "local-miui-community")

    if non_empty:
        material = f"miui-checkin-v1|{repo_salt}|" + "|".join(non_empty)
        return hashlib.sha256(material.encode("utf-8")).digest(), True

    fallback_uid = os.getenv("MIUI_UID", "default")
    material = f"miui-checkin-fallback-v1|{repo_salt}|{fallback_uid}"
    return hashlib.sha256(material.encode("utf-8")).digest(), False


def encrypt_secret_token(plaintext: str, explicit_key: Optional[str] = None) -> str:
    """Encrypt a short string with AES-256-GCM into a compact URL-safe token."""
    key, is_strong = derive_encryption_key(explicit_key)
    if not is_strong and os.getenv("GITHUB_ACTIONS") == "true":
        raise WeakEncryptionKeyError("请先在仓库 Secrets 中设置 STATE_ENCRYPTION_KEY")
    nonce = get_random_bytes(12)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
    return base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")


def decrypt_secret_token(token: str, explicit_key: Optional[str] = None) -> str:
    """Decrypt a token created by `encrypt_secret_token`."""
    key, _ = derive_encryption_key(explicit_key)
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, tag, ciphertext = raw[:12], raw[12:28], raw[28:]
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")


class EncryptedStateStore:
    """AES-256-GCM encrypted JSON state file for cookies/passToken caching."""

    VERSION = 1

    def __init__(self, path: Path, explicit_key: Optional[str] = None) -> None:
        self.path = Path(path)
        self._key, self.is_strong_key = derive_encryption_key(explicit_key)
        self._data: Dict[str, Any] = {"version": self.VERSION, "saved_at": 0, "accounts": {}}
        self._dirty = False
        self._loaded_saved_at = 0

    def load(self) -> bool:
        """Load and decrypt state file if present. Returns True on success."""
        if not self.path.is_file():
            logger.debug("Encrypted state file not found at %s; starting fresh.", self.path)
            return False

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            nonce = base64.b64decode(raw["nonce"])
            tag = base64.b64decode(raw["tag"])
            ciphertext = base64.b64decode(raw["ciphertext"])

            cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
            plaintext = cipher.decrypt_and_verify(ciphertext, tag)
            parsed = json.loads(plaintext.decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("accounts"), dict):
                self._data = parsed
                self._loaded_saved_at = int(parsed.get("saved_at") or 0)
                logger.info("已加载加密缓存状态 (%d 个账号缓存)", len(self._data["accounts"]))
                return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "无法解密缓存状态文件（可能是 Secrets 变更或首次运行），将忽略旧缓存: %s",
                exc.__class__.__name__,
            )
        return False

    @staticmethod
    def account_key(index: int, uid: str) -> str:
        """Build a stable lookup key for an account."""
        clean_uid = str(uid or "").strip()
        return f"uid:{clean_uid}" if clean_uid else f"idx:{index}"

    def get_account_state(self, index: int, uid: str) -> Dict[str, Any]:
        """Retrieve cached cookies & resolved uid for an account."""
        accounts = self._data.get("accounts", {})
        key = self.account_key(index, uid)
        if key in accounts and isinstance(accounts[key], dict):
            return dict(accounts[key])
        # Fallback to index key (e.g., saved via QR login before UID was set)
        idx_key = f"idx:{index}"
        if idx_key in accounts and isinstance(accounts[idx_key], dict):
            return dict(accounts[idx_key])
        return {}

    def update_account_state(
        self,
        index: int,
        uid: str,
        cookies: Dict[str, str],
        mirror_index_key: bool = False,
    ) -> None:
        """Update cached cookies for an account and mark dirty if changed."""
        clean_cookies = {
            str(k): str(v) for k, v in (cookies or {}).items() if k and v is not None and str(v) != ""
        }
        entry = {
            "uid": str(uid or "").strip(),
            "cookies": clean_cookies,
            "updated_at": int(time.time()),
        }
        accounts = self._data.setdefault("accounts", {})
        key = self.account_key(index, uid)
        prev = accounts.get(key)
        if not prev or prev.get("cookies") != clean_cookies or prev.get("uid") != entry["uid"]:
            accounts[key] = entry
            self._dirty = True
        if mirror_index_key or not uid:
            idx_key = f"idx:{index}"
            prev_idx = accounts.get(idx_key)
            if not prev_idx or prev_idx.get("cookies") != clean_cookies or prev_idx.get("uid") != entry["uid"]:
                accounts[idx_key] = entry
                self._dirty = True

    def should_persist(self) -> bool:
        """Return True if state changed or cache is approaching GitHub Actions 7-day TTL."""
        if self._dirty:
            return True
        if self._data.get("accounts") and (
            time.time() - self._loaded_saved_at >= CACHE_REFRESH_INTERVAL_SECONDS
        ):
            return True
        return False

    def save(self, force: bool = False) -> bool:
        """Encrypt and write state file to disk. Returns True if written."""
        if not force and not self.should_persist():
            return False

        if not self.is_strong_key and os.getenv("GITHUB_ACTIONS") == "true":
            raise WeakEncryptionKeyError("请先在仓库 Secrets 中设置 STATE_ENCRYPTION_KEY")

        self._data["version"] = self.VERSION
        self._data["saved_at"] = int(time.time())
        plaintext = json.dumps(self._data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

        nonce = get_random_bytes(12)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
        ciphertext, tag = cipher.encrypt_and_verify(plaintext) if hasattr(cipher, "encrypt_and_verify") else cipher.encrypt_and_digest(plaintext)

        payload = {
            "v": self.VERSION,
            "alg": "AES-256-GCM",
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "tag": base64.b64encode(tag).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        self._dirty = False
        self._loaded_saved_at = self._data["saved_at"]
        logger.info("已更新加密缓存状态文件: %s", self.path)
        return True
