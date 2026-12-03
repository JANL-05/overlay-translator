"""Pruebas del almacén de claves (variables de entorno y keyring)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

from overlay_translator.config.secrets import (
    SERVICE,
    KeyringSecretStore,
    SecretName,
    SecretStoreError,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


class MemoryKeyring(KeyringBackend):
    """Backend de keyring en memoria (no toca el almacén real del sistema)."""

    priority = 1

    def __init__(self, *, broken: bool = False) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.passwords: dict[tuple[str, str], str] = {}
        self.broken = broken

    def get_password(self, service: str, username: str) -> str | None:
        if self.broken:
            msg = "bloqueado"
            raise KeyringError(msg)
        return self.passwords.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if self.broken:
            msg = "bloqueado"
            raise KeyringError(msg)
        self.passwords[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if self.broken:
            msg = "bloqueado"
            raise KeyringError(msg)
        if (service, username) not in self.passwords:
            raise PasswordDeleteError(username)
        del self.passwords[(service, username)]


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryKeyring]:
    memory = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(memory)
    for name in SecretName:
        monkeypatch.delenv(name.env_var, raising=False)
    yield memory
    keyring.set_keyring(previous)


def test_env_var_names() -> None:
    assert SecretName.DEEPL.env_var == "OVERLAY_TRANSLATOR_DEEPL_KEY"
    assert SecretName.LLM.env_var == "OVERLAY_TRANSLATOR_LLM_KEY"


def test_set_get_delete(backend: MemoryKeyring) -> None:
    store = KeyringSecretStore()
    store.set(SecretName.DEEPL, "  key:fx  ")

    assert backend.passwords[(SERVICE, "deepl")] == "key:fx"
    assert store.get(SecretName.DEEPL) == "key:fx"
    store.delete(SecretName.DEEPL)
    assert store.get(SecretName.DEEPL) is None
    store.delete(SecretName.DEEPL)


def test_empty_value_deletes(backend: MemoryKeyring) -> None:
    store = KeyringSecretStore()
    store.set(SecretName.GOOGLE, "g")
    store.set(SecretName.GOOGLE, "   ")

    assert (SERVICE, "google") not in backend.passwords


def test_env_var_takes_precedence(backend: MemoryKeyring, monkeypatch: pytest.MonkeyPatch) -> None:
    store = KeyringSecretStore()
    store.set(SecretName.DEEPL, "guardada")
    monkeypatch.setenv(SecretName.DEEPL.env_var, "del-entorno")

    assert store.get(SecretName.DEEPL) == "del-entorno"


def test_read_failure_returns_none(backend: MemoryKeyring) -> None:
    backend.broken = True

    assert KeyringSecretStore().get(SecretName.LLM) is None


def test_write_failure_raises(backend: MemoryKeyring) -> None:
    backend.broken = True
    store = KeyringSecretStore()

    with pytest.raises(SecretStoreError, match="guardar"):
        store.set(SecretName.LLM, "x")
    with pytest.raises(SecretStoreError, match="borrar"):
        store.delete(SecretName.LLM)
