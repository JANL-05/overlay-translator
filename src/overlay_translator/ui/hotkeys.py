"""Atajos de teclado globales mediante ``RegisterHotKey`` de Win32.

Se eligió ``RegisterHotKey`` en lugar de un hook de teclado (``SetWindowsHookEx``)
porque:

- no necesita permisos de administrador;
- no intercepta cada pulsación del sistema, así que no añade latencia a los juegos;
- los anti-cheat no lo consideran sospechoso, a diferencia de los hooks globales.

La contrapartida es que si otra aplicación ya registró la misma combinación, el
registro falla. Por eso los atajos son configurables y los errores se informan.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QByteArray,
    QCoreApplication,
    QObject,
    Signal,
)

from overlay_translator.config.hotkeys import (
    MOD_NOREPEAT,
    Hotkey,
    HotkeyParseError,
    parse_hotkey,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

logger = logging.getLogger(__name__)

WM_HOTKEY: Final = 0x0312
_WINDOWS_MSG_EVENT: Final = b"windows_generic_MSG"


class _WmHotkeyFilter(QAbstractNativeEventFilter):
    """Intercepta ``WM_HOTKEY`` en el bucle de mensajes de Qt (hilo principal)."""

    def __init__(self, on_hotkey: Callable[[int], None]) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey

    def nativeEventFilter(  # noqa: N802 - nombre impuesto por Qt
        self,
        eventType: QByteArray | bytes | bytearray | memoryview,  # noqa: N803 - impuesto por Qt
        message: int,
        /,
    ) -> object:
        raw = eventType.data() if isinstance(eventType, QByteArray) else bytes(eventType)
        if raw == _WINDOWS_MSG_EVENT:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                self._on_hotkey(int(msg.wParam))
                return True, 0
        return False, 0


class GlobalHotkeyManager(QObject):
    """Registra atajos globales y emite :attr:`activated` con el nombre de la acción.

    Debe usarse desde el hilo principal de Qt: Windows entrega ``WM_HOTKEY`` al
    hilo que llamó a ``RegisterHotKey``. Fuera de Windows no registra nada y cada
    atajo se informa como error, para que la interfaz lo muestre.
    """

    activated = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._actions: dict[int, str] = {}
        self.supported = sys.platform == "win32"
        self._filter = _WmHotkeyFilter(self._dispatch)
        app = QCoreApplication.instance()
        if self.supported and app is not None:
            app.installNativeEventFilter(self._filter)

    def register_all(self, bindings: Mapping[str, str]) -> dict[str, str]:
        """Reemplaza todos los atajos. Devuelve ``{acción: error}`` de los que fallaron."""
        self.unregister_all()
        errors: dict[str, str] = {}
        for hotkey_id, (action, text) in enumerate(bindings.items(), start=1):
            try:
                hotkey = parse_hotkey(text)
            except HotkeyParseError as exc:
                errors[action] = str(exc)
                continue
            error = self._register(hotkey_id, hotkey)
            if error is None:
                self._actions[hotkey_id] = action
                logger.info("Atajo %s → %s", hotkey.text, action)
            else:
                errors[action] = error
                logger.warning("No se pudo registrar %s (%s): %s", hotkey.text, action, error)
        return errors

    def unregister_all(self) -> None:
        """Libera todos los atajos registrados."""
        if sys.platform == "win32":
            for hotkey_id in self._actions:
                ctypes.windll.user32.UnregisterHotKey(None, hotkey_id)
        self._actions.clear()

    def close(self) -> None:
        """Libera los atajos y retira el filtro de eventos."""
        self.unregister_all()
        app = QCoreApplication.instance()
        if self.supported and app is not None:
            app.removeNativeEventFilter(self._filter)

    def _register(self, hotkey_id: int, hotkey: Hotkey) -> str | None:
        error: str | None = "Los atajos globales solo están disponibles en Windows"
        if sys.platform == "win32":
            ok = ctypes.windll.user32.RegisterHotKey(
                None, hotkey_id, hotkey.modifiers | MOD_NOREPEAT, hotkey.vk
            )
            error = None if ok else f"{hotkey.text} ya está en uso por otra aplicación"
        return error

    def _dispatch(self, hotkey_id: int) -> None:
        action = self._actions.get(hotkey_id)
        if action is not None:
            self.activated.emit(action)
