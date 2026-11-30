"""Unified Fernet-backed SecretStore with restrictive directory (0700) and key file (0600) permissions."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet

_KEY_INIT_LOCK = threading.Lock()


class SecretStore:
    """Encrypted secret helper backed by a local Fernet master key file."""

    def __init__(self, key_path: Path):
        self.key_path = Path(key_path)
        with _KEY_INIT_LOCK:
            self.key_path.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(self.key_path.parent, 0o700)
            try:
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                try:
                    os.write(fd, Fernet.generate_key())
                finally:
                    os.close(fd)
            os.chmod(self.key_path, 0o600)
            key_bytes = self.key_path.read_bytes()
        self.fernet = Fernet(key_bytes)

    def encrypt(self, plaintext: str) -> str:
        return self.fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str | bytes) -> str:
        raw = token.encode("ascii") if isinstance(token, str) else token
        return self.fernet.decrypt(raw).decode("utf-8")
