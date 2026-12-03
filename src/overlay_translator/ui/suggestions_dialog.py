"""Diálogo de sugerencias de términos para el glosario.

Solo muestra y recoge decisiones; buscar candidatos, guardar términos e ignorar
sugerencias lo hacen las funciones que recibe (la ventana de glosarios). Así se
puede probar sin base de datos y sin el diálogo de término.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overlay_translator.core.term_suggestions import TermSuggestion

COLUMNS: Final = ("Término", "Señal", "Frases", "Ejemplo")

type _Index = QModelIndex | QPersistentModelIndex


class SuggestionsModel(QAbstractTableModel):
    """Sugerencias como tabla de solo lectura."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[TermSuggestion] = []

    @property
    def items(self) -> list[TermSuggestion]:
        """Sugerencias mostradas."""
        return list(self._items)

    def rowCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Número de sugerencias (0 para índices hijos: es una tabla plana)."""
        if parent is not None and parent.isValid():
            return 0
        return len(self._items)

    def columnCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Término, señal, frases y ejemplo."""
        if parent is not None and parent.isValid():
            return 0
        return len(COLUMNS)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        """Texto de la celda; la ayuda emergente añade la traducción del ejemplo."""
        if not index.isValid():
            return None
        item = self._items[index.row()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{item.example}\n→ {item.example_translation}"
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 2:  # noqa: PLR2004
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return (item.source, item.kinds_label, item.count, item.example)[index.column()]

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

    def reset(self, items: Sequence[TermSuggestion]) -> None:
        """Sustituye todas las filas."""
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def remove(self, sources: set[str]) -> None:
        """Quita las sugerencias con esos originales."""
        self.reset([item for item in self._items if item.source not in sources])


class SuggestionsDialog(QDialog):
    """Lista de candidatos con Añadir, Ignorar y Restaurar ignoradas."""

    def __init__(
        self,
        glossary: str,
        *,
        load: Callable[[], list[TermSuggestion]],
        add: Callable[[TermSuggestion, QWidget], bool],
        ignore: Callable[[list[str]], bool],
        restore: Callable[[], bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Sugerencias para «{glossary}»")
        self.resize(760, 480)
        self._load = load
        self._add = add
        self._ignore = ignore
        self._restore = restore

        self.model = SuggestionsModel(self)
        self.table = QTableView(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _index: self.add_selected())

        self.add_button = QPushButton("Añadir…", self)
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self.add_selected)
        self.ignore_button = QPushButton("Ignorar", self)
        self.ignore_button.setToolTip("No volver a sugerir los términos seleccionados")
        self.ignore_button.clicked.connect(self.ignore_selected)
        self.restore_button = QPushButton("Restaurar ignoradas", self)
        self.restore_button.clicked.connect(self.restore_ignored)
        close_button = QPushButton("Cerrar", self)
        close_button.clicked.connect(self.accept)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        hint = QLabel(
            "Candidatos sacados del historial: nombres antes de さん, くん, 様…, nombres "
            "que aparecen solos como hablante y palabras en katakana repetidas. Pasa el "
            "ratón por una fila para ver cómo se tradujo el ejemplo.",
            self,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")

        buttons = QHBoxLayout()
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.ignore_button)
        buttons.addStretch(1)
        buttons.addWidget(self.restore_button)
        buttons.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.status_label)
        layout.addLayout(buttons)
        self.reload()

    def reload(self) -> None:
        """Vuelve a buscar candidatos."""
        self.model.reset(self._load())
        self._update_status()

    def selected(self) -> list[TermSuggestion]:
        """Sugerencias seleccionadas."""
        items = self.model.items
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [items[row] for row in rows]

    def add_selected(self) -> None:
        """Abre el diálogo de término con la primera sugerencia seleccionada."""
        selected = self.selected()
        if not selected:
            self.status_label.setText("Selecciona una sugerencia.")
            return
        if self._add(selected[0], self):
            self.model.remove({selected[0].source})
            self._update_status(f"«{selected[0].source}» añadido al glosario.")

    def ignore_selected(self) -> None:
        """Descarta las sugerencias seleccionadas para siempre (en este glosario)."""
        sources = [item.source for item in self.selected()]
        if not sources:
            self.status_label.setText("Selecciona las sugerencias que quieres ignorar.")
            return
        if self._ignore(sources):
            self.model.remove(set(sources))
            self._update_status(f"{len(sources)} sugerencia(s) ignorada(s).")

    def restore_ignored(self) -> None:
        """Vuelve a mostrar las sugerencias ignoradas."""
        if self._restore():
            self.reload()

    def _update_status(self, prefix: str = "") -> None:
        count = self.model.rowCount()
        if count:
            text = f"{count} sugerencias."
        else:
            text = (
                "No hay sugerencias: juega un poco más para llenar el historial, o ya "
                "están todas en el glosario o ignoradas."
            )
        self.status_label.setText(f"{prefix} {text}".strip())
        has_items = count > 0
        self.add_button.setEnabled(has_items)
        self.ignore_button.setEnabled(has_items)
