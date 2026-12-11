"""D45: the student's LLM API key, in the OS keychain (Windows Credential Manager, macOS Keychain, Secret Service).

Rule 2: the key is never written to the data folder, logs, answers or prompts. A keychain that fails reads as no key.
"""

import contextlib
from typing import Protocol

import keyring
from keyring.errors import KeyringError

SERVICE = "BioVidGen"


class Keyring(Protocol):
    def get_password(self, service: str, user: str) -> str | None: ...
    def set_password(self, service: str, user: str, value: str) -> None: ...
    def delete_password(self, service: str, user: str) -> None: ...


class KeyStore:
    def __init__(self, ring: Keyring | None = None) -> None:
        self._ring: Keyring = ring if ring is not None else keyring  # type: ignore[assignment]  # the module is one

    def get(self, provider: str) -> str | None:
        try:
            return self._ring.get_password(SERVICE, provider)
        except KeyringError:
            return None

    def set(self, provider: str, key: str) -> bool:
        try:
            self._ring.set_password(SERVICE, provider, key)
        except KeyringError:
            return False
        return True

    def delete(self, provider: str) -> None:
        with contextlib.suppress(KeyringError):  # PasswordDeleteError (no key) is a KeyringError too
            self._ring.delete_password(SERVICE, provider)
