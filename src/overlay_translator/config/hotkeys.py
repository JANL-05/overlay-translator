"""Formato y validación de atajos de teclado, sin dependencias de Qt.

Los atajos se guardan en el formato de texto de Qt (``"Ctrl+Alt+R"``) para que
``QKeySequenceEdit`` los muestre y edite sin conversiones, y se traducen a los
códigos que espera ``RegisterHotKey`` de Win32.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

MOD_ALT: Final = 0x0001
MOD_CONTROL: Final = 0x0002
MOD_SHIFT: Final = 0x0004
MOD_WIN: Final = 0x0008
MOD_NOREPEAT: Final = 0x4000

# Orden canónico de los modificadores al normalizar, el mismo que usa Qt.
_MODIFIERS: Final[tuple[tuple[str, int, frozenset[str]], ...]] = (
    ("Ctrl", MOD_CONTROL, frozenset({"ctrl", "control"})),
    ("Alt", MOD_ALT, frozenset({"alt"})),
    ("Shift", MOD_SHIFT, frozenset({"shift"})),
    ("Meta", MOD_WIN, frozenset({"meta", "win", "super"})),
)

# Teclas con nombre: (nombre canónico de Qt, virtual-key code, alias aceptados).
_NAMED_KEYS: Final[tuple[tuple[str, int, frozenset[str]], ...]] = (
    ("Space", 0x20, frozenset({"space"})),
    ("Tab", 0x09, frozenset({"tab"})),
    ("Backspace", 0x08, frozenset({"backspace"})),
    ("Return", 0x0D, frozenset({"return", "enter"})),
    ("Ins", 0x2D, frozenset({"ins", "insert"})),
    ("Del", 0x2E, frozenset({"del", "delete"})),
    ("Home", 0x24, frozenset({"home"})),
    ("End", 0x23, frozenset({"end"})),
    ("PgUp", 0x21, frozenset({"pgup", "pageup"})),
    ("PgDown", 0x22, frozenset({"pgdown", "pagedown"})),
    ("Left", 0x25, frozenset({"left"})),
    ("Up", 0x26, frozenset({"up"})),
    ("Right", 0x27, frozenset({"right"})),
    ("Down", 0x28, frozenset({"down"})),
    ("Pause", 0x13, frozenset({"pause"})),
    ("Print", 0x2C, frozenset({"print", "printscreen"})),
)
_F_KEY_BASE: Final = 0x70  # VK_F1
_MAX_F_KEY: Final = 24


class HotkeyParseError(ValueError):
    """El texto no describe un atajo válido."""


@dataclass(frozen=True, slots=True)
class Hotkey:
    """Atajo normalizado listo para ``RegisterHotKey``."""

    modifiers: int
    vk: int
    text: str


def _parse_key(token: str) -> tuple[str, int] | None:
    upper = token.upper()
    if len(upper) == 1 and (upper.isascii() and upper.isalnum()):
        # Para A-Z y 0-9 el virtual-key code coincide con el código ASCII.
        return upper, ord(upper)
    if upper.startswith("F") and upper[1:].isdigit():
        number = int(upper[1:])
        if 1 <= number <= _MAX_F_KEY:
            return f"F{number}", _F_KEY_BASE + number - 1
        return None
    lower = token.lower()
    for name, vk, aliases in _NAMED_KEYS:
        if lower in aliases:
            return name, vk
    return None


def parse_hotkey(text: str) -> Hotkey:
    """Convierte ``"Ctrl+Alt+R"`` (formato de Qt) en un :class:`Hotkey`.

    Se exige al menos un modificador: un atajo global de una sola tecla dejaría de
    funcionar en todos los juegos y programas.

    Raises:
        HotkeyParseError: si el formato no es válido.
    """
    tokens = [token.strip() for token in text.split("+")]
    if len(tokens) < 2 or any(not token for token in tokens):  # noqa: PLR2004
        msg = f"Atajo inválido {text!r}: usa el formato Modificador+Tecla, p. ej. Ctrl+Alt+R"
        raise HotkeyParseError(msg)

    *modifier_tokens, key_token = tokens
    modifiers = 0
    for token in modifier_tokens:
        match = next((m for m in _MODIFIERS if token.lower() in m[2]), None)
        if match is None:
            msg = f"Modificador desconocido {token!r} en {text!r}"
            raise HotkeyParseError(msg)
        if modifiers & match[1]:
            msg = f"Modificador repetido {token!r} en {text!r}"
            raise HotkeyParseError(msg)
        modifiers |= match[1]

    key = _parse_key(key_token)
    if key is None:
        msg = f"Tecla no soportada {key_token!r} en {text!r}"
        raise HotkeyParseError(msg)
    key_name, vk = key

    names = [name for name, flag, _ in _MODIFIERS if modifiers & flag]
    return Hotkey(modifiers=modifiers, vk=vk, text="+".join([*names, key_name]))
