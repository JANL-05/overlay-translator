"""Ventana de historial: frases traducidas con búsqueda, copiar y exportar.

Es una ventana normal (no el overlay): recibe clics, se puede mover a otro
monitor y no es *click-through*. Se excluye de la captura igual que el overlay,
así que aunque quede encima de la región del juego el OCR no la lee.

Cuellos de botella evitados:

- Solo se cargan las últimas ``MAX_ROWS`` entradas; la búsqueda la hace SQLite
  con su índice y no Python sobre miles de filas.
- Las frases nuevas llegan ya hechas desde el hilo de traducción y se añaden al
  modelo sin volver a consultar la base.
- La búsqueda espera a que el usuario deje de teclear (250 ms).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.core.history import HistoryError, format_entries
from overlay_translator.utils import win32

if TYPE_CHECKING:
    from collections.abc import Sequence

    from overlay_translator.core.history import HistoryEntry, HistoryStore

logger = logging.getLogger(__name__)

MAX_ROWS: Final = 1000
SEARCH_DELAY_MS: Final = 250
COLUMNS: Final = ("Hora", "Original", "Traducción", "Intermedia")
PIVOT_COLUMN: Final = 3
"""Traducción intermedia; solo se muestra si alguna fila la tiene."""

type _Index = QModelIndex | QPersistentModelIndex


def _cell(entry: HistoryEntry, column: int, *, tooltip: bool) -> str:
    match column:
        case 0:
            if tooltip:
                return f"{entry.timestamp:%Y-%m-%d %H:%M:%S} · {entry.engine}"
            return f"{entry.timestamp:%H:%M}"
        case 1:
            return entry.source
        case 2:
            if tooltip and entry.pivot:
                return f"{entry.translation}\n\nIntermedia: {entry.pivot}"
            return entry.translation
        case _:
            return entry.pivot or ""


class HistoryModel(QAbstractTableModel):
    """Entradas del historial: hora, original, traducción e intermedia."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries: list[HistoryEntry] = []

    @property
    def entries(self) -> list[HistoryEntry]:
        """Entradas mostradas, de antigua a nueva."""
        return list(self._entries)

    def rowCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Número de filas (0 para índices hijos: es una tabla plana)."""
        if parent is not None and parent.isValid():
            return 0
        return len(self._entries)

    def columnCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Hora, original, traducción e intermedia."""
        if parent is not None and parent.isValid():
            return 0
        return len(COLUMNS)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        """Texto de la celda o su ayuda emergente."""
        if not index.isValid() or role not in {
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.ToolTipRole,
        }:
            return None
        return _cell(
            self._entries[index.row()],
            index.column(),
            tooltip=role == Qt.ItemDataRole.ToolTipRole,
        )

    @property
    def has_pivot(self) -> bool:
        """Alguna fila se tradujo en dos pasos."""
        return any(entry.pivot for entry in self._entries)

    def headerData(  # noqa: N802 - API de Qt
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        """Títulos de las columnas."""
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def reset(self, entries: Sequence[HistoryEntry]) -> None:
        """Sustituye todas las filas."""
        self.beginResetModel()
        self._entries = list(entries)[-MAX_ROWS:]
        self.endResetModel()

    def append(self, entries: Sequence[HistoryEntry]) -> None:
        """Añade filas al final y descarta las más antiguas por encima de ``MAX_ROWS``."""
        if not entries:
            return
        first = len(self._entries)
        self.beginInsertRows(QModelIndex(), first, first + len(entries) - 1)
        self._entries.extend(entries)
        self.endInsertRows()
        overflow = len(self._entries) - MAX_ROWS
        if overflow > 0:
            self.beginRemoveRows(QModelIndex(), 0, overflow - 1)
            del self._entries[:overflow]
            self.endRemoveRows()


class HistoryWindow(QWidget):
    """Lista de diálogos traducidos con búsqueda, copiar, exportar y borrar."""

    add_to_glossary_requested = Signal(str, str)
    """Original y traducción de la fila elegida, para recortarlos como término."""

    def __init__(self, store: HistoryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Historial de traducciones")
        self.resize(760, 520)
        self._store = store
        self._native_ready = False

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Buscar en el original o en la traducción…")
        self.search_edit.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self.reload)
        self.search_edit.textChanged.connect(lambda _text: self._search_timer.start())

        self.model = HistoryModel(self)
        self.table = self._build_table()

        self.status_label = QLabel(self)
        self.on_top_check = QCheckBox("Siempre encima", self)
        self.on_top_check.toggled.connect(self._set_on_top)
        copy_button = QPushButton("Copiar", self)
        copy_button.setToolTip("Copia las filas seleccionadas (o todas) al portapapeles")
        copy_button.clicked.connect(self.copy_selection)
        export_button = QPushButton("Exportar…", self)
        export_button.clicked.connect(self.export_dialog)
        self.glossary_button = QPushButton("Añadir al glosario…", self)
        self.glossary_button.setToolTip(
            "Crea un término a partir de la fila seleccionada (recórtalo al nombre o palabra)"
        )
        self.glossary_button.clicked.connect(self.request_glossary_term)
        clear_button = QPushButton("Borrar historial", self)
        clear_button.clicked.connect(self.confirm_clear)
        QShortcut(QKeySequence.StandardKey.Copy, self.table, self.copy_selection)

        buttons = QHBoxLayout()
        buttons.addWidget(self.status_label, 1)
        buttons.addWidget(self.on_top_check)
        buttons.addWidget(copy_button)
        buttons.addWidget(self.glossary_button)
        buttons.addWidget(export_button)
        buttons.addWidget(clear_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search_edit)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)

    def _build_table(self) -> QTableView:
        table = QTableView(self)
        table.setModel(self.model)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setWordWrap(True)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in range(1, len(COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        table.setColumnHidden(PIVOT_COLUMN, True)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        return table

    @property
    def query(self) -> str:
        """Texto de búsqueda actual."""
        return self.search_edit.text().strip()

    def reload(self) -> None:
        """Vuelve a leer de la base las entradas que coinciden con la búsqueda."""
        try:
            entries = self._store.recent(limit=MAX_ROWS, query=self.query)
        except HistoryError as error:
            logger.exception("No se pudo leer el historial")
            self.status_label.setText(str(error))
            return
        self.model.reset(entries)
        self._update_status()
        self.table.scrollToBottom()

    def add_entries(self, entries: Sequence[HistoryEntry]) -> None:
        """Añade las frases recién traducidas que coinciden con la búsqueda."""
        query = self.query.casefold()
        matching = [
            entry
            for entry in entries
            if not query
            or query in entry.source.casefold()
            or query in entry.translation.casefold()
            or query in (entry.pivot or "").casefold()
        ]
        if not matching:
            return
        scrollbar = self.table.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 2
        self.model.append(matching)
        self._update_status()
        if at_bottom:
            self.table.scrollToBottom()

    def selected_entries(self) -> list[HistoryEntry]:
        """Entradas seleccionadas (todas las visibles si no hay selección)."""
        entries = self.model.entries
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [entries[row] for row in rows] if rows else entries

    def request_glossary_term(self) -> None:
        """Pide añadir al glosario la primera fila seleccionada (o un término vacío)."""
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        entries = self.model.entries
        if rows:
            entry = entries[rows[0]]
            self.add_to_glossary_requested.emit(entry.source, entry.translation)
        else:
            self.add_to_glossary_requested.emit("", "")

    def copy_selection(self) -> None:
        """Copia al portapapeles las entradas seleccionadas."""
        QGuiApplication.clipboard().setText(format_entries(self.selected_entries()))
        self.status_label.setText("Copiado al portapapeles")

    def export_to(self, path: Path) -> None:
        """Exporta a ``path`` todo lo que coincide con la búsqueda (no solo lo visible)."""
        try:
            count = self._store.export(path, query=self.query)
        except HistoryError as error:
            QMessageBox.warning(self, "No se pudo exportar", str(error))
            return
        self.status_label.setText(f"{count} frases exportadas a {path.name}")

    def export_dialog(self) -> None:
        """Pide un archivo y exporta."""
        filename, _filter = QFileDialog.getSaveFileName(
            self, "Exportar historial", "historial.txt", "Texto (*.txt)"
        )
        if filename:
            self.export_to(Path(filename))

    def confirm_clear(self) -> None:
        """Borra todo el historial tras confirmarlo."""
        answer = QMessageBox.question(
            self,
            "Borrar historial",
            "¿Borrar todas las frases del historial? No se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._store.clear()
        except HistoryError as error:
            QMessageBox.warning(self, "No se pudo borrar", str(error))
            return
        self.model.reset([])
        self._update_status()

    def _update_status(self) -> None:
        self.table.setColumnHidden(PIVOT_COLUMN, not self.model.has_pivot)
        self._update_count()

    def _update_count(self) -> None:
        shown = self.model.rowCount()
        suffix = f" que contienen «{self.query}»" if self.query else ""
        self.status_label.setText(f"{shown} frases{suffix}")

    def _set_on_top(self, enabled: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if visible:
            self.show()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - API de Qt
        """Excluye la ventana de la captura para que el OCR no la lea."""
        super().showEvent(event)
        win32.exclude_from_capture(int(self.winId()))

    def present(self) -> None:
        """Muestra la ventana al frente con el historial actualizado."""
        self.reload()
        self.show()
        self.raise_()
        self.activateWindow()
