"""Diálogo para importar personajes de VNDB a un glosario.

Las consultas a la red van en un hilo aparte y vuelven por señales Qt (conexión
en cola), así que la ventana nunca se congela aunque VNDB tarde. Cada consulta
lleva un número: si el usuario busca otra cosa o elige otra novela antes de que
llegue la respuesta anterior, esa respuesta se descarta.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Final, Protocol

from PySide6.QtCore import Qt, Signal, SignalInstance
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.core.glossary import MAX_NAME_LENGTH
from overlay_translator.core.vndb import (
    Character,
    ImportCandidate,
    VisualNovel,
    VndbError,
    build_candidates,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from overlay_translator.core.glossary import GlossaryTerm

logger = logging.getLogger(__name__)

COLUMNS: Final = ("Original", "Traducción", "Tipo", "Personaje")
ATTRIBUTION: Final = (
    "Datos de <a href='https://vndb.org'>VNDB.org</a> "
    "(<a href='https://vndb.org/d17'>Open Database License</a>)."
)


class VndbSource(Protocol):
    """Lo que el diálogo necesita de VNDB (el cliente real o uno de pruebas)."""

    def search(self, query: str) -> list[VisualNovel]:
        """Novelas visuales que coinciden con ``query``."""
        ...

    def characters(self, vn_id: str) -> list[Character]:
        """Personajes de la novela visual ``vn_id``."""
        ...


type ImportCallback = Callable[[str, list[GlossaryTerm], bool], bool]
"""Recibe glosario de destino, términos y si se sobrescriben los existentes."""


def _sentence(message: str) -> str:
    """Pone en mayúscula la primera letra sin tocar siglas como «VNDB»."""
    text = message.strip().rstrip(".")
    return f"{text[:1].upper()}{text[1:]}." if text else ""


class VndbImportDialog(QDialog):
    """Buscar una novela visual, revisar sus términos e importarlos."""

    search_finished = Signal(int, object)
    """Número de consulta y lista de :class:`VisualNovel` o :class:`VndbError`."""
    characters_finished = Signal(int, object)
    """Número de consulta y lista de :class:`Character` o :class:`VndbError`."""

    def __init__(
        self,
        source: VndbSource,
        glossaries: Sequence[str],
        *,
        on_import: ImportCallback,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Importar personajes de VNDB")
        self.resize(820, 600)
        self._source = source
        self._on_import = on_import
        self._request = 0
        self._vn: VisualNovel | None = None
        self._characters: list[Character] = []
        self._candidates: list[ImportCandidate] = []
        self.search_finished.connect(self._on_search_finished)
        self.characters_finished.connect(self._on_characters_finished)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Título en romaji, inglés o japonés…")
        self.search_edit.returnPressed.connect(self.search)
        self.search_button = QPushButton("Buscar", self)
        self.search_button.clicked.connect(self.search)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.search_button)

        self.results_list = QListWidget(self)
        self.results_list.setMaximumHeight(140)
        self.results_list.itemSelectionChanged.connect(self.load_selected)

        self.western_check = QCheckBox("Orden occidental (nombre y después apellido)", self)
        self.western_check.toggled.connect(lambda _checked: self._show_candidates())
        self.table = self._build_table()

        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(search_row)
        layout.addWidget(self.results_list)
        layout.addWidget(self.western_check)
        layout.addWidget(self.table, 1)
        layout.addLayout(self._build_target_form(glossaries))
        layout.addWidget(self.status_label)
        layout.addLayout(self._build_buttons())

    def _build_target_form(self, glossaries: Sequence[str]) -> QFormLayout:
        self.glossary_combo = QComboBox(self)
        self.glossary_combo.setEditable(True)
        self.glossary_combo.addItems(list(glossaries))
        self.glossary_combo.setCurrentText("")
        line_edit = self.glossary_combo.lineEdit()
        if line_edit is not None:
            line_edit.setMaxLength(MAX_NAME_LENGTH)
            line_edit.setPlaceholderText("Nombre del glosario (se crea si no existe)")
        self.overwrite_check = QCheckBox("Sobrescribir los términos que ya existen", self)
        self.overwrite_check.setToolTip(
            "Sin marcar, se conservan los términos que ya corregiste a mano"
        )
        form = QFormLayout()
        form.addRow("Glosario", self.glossary_combo)
        form.addRow(self.overwrite_check)
        return form

    def _build_buttons(self) -> QHBoxLayout:
        attribution = QLabel(ATTRIBUTION, self)
        attribution.setOpenExternalLinks(True)
        attribution.setStyleSheet("color: gray")
        self.import_button = QPushButton("Importar", self)
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.import_selected)
        close_button = QPushButton("Cerrar", self)
        close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(attribution, 1)
        buttons.addWidget(self.import_button)
        buttons.addWidget(close_button)
        return buttons

    def _build_table(self) -> QTableWidget:
        table = QTableWidget(0, len(COLUMNS), self)
        table.setHorizontalHeaderLabels(list(COLUMNS))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        return table

    # ------------------------------------------------------------------ Estado
    @property
    def visual_novel(self) -> VisualNovel | None:
        """Novela visual elegida."""
        return self._vn

    @property
    def busy(self) -> bool:
        """Hay una consulta en curso."""
        return not self.search_button.isEnabled()

    def checked_terms(self) -> list[GlossaryTerm]:
        """Términos marcados en la vista previa."""
        terms: list[GlossaryTerm] = []
        for row, candidate in enumerate(self._candidates):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                terms.append(candidate.term)
        return terms

    # ---------------------------------------------------------------- Acciones
    def search(self) -> None:
        """Busca en VNDB el texto escrito."""
        query = self.search_edit.text().strip()
        if not query:
            self.status_label.setText("Escribe el título del juego.")
            return
        self.results_list.clear()
        self._set_characters(None, [])
        self._run(lambda: self._source.search(query), self.search_finished, "Buscando…")

    def load_selected(self) -> None:
        """Descarga los personajes de la novela visual elegida."""
        items = self.results_list.selectedItems()
        if not items:
            return
        vn = items[0].data(Qt.ItemDataRole.UserRole)
        if not isinstance(vn, VisualNovel):
            return
        self._vn = vn
        self.glossary_combo.setCurrentText(vn.title[:MAX_NAME_LENGTH])
        self._set_characters(vn, [])
        self._run(
            lambda: self._source.characters(vn.id),
            self.characters_finished,
            f"Descargando personajes de {vn.title}…",
        )

    def import_selected(self) -> None:
        """Importa los términos marcados al glosario elegido y cierra."""
        terms = self.checked_terms()
        if not terms:
            self.status_label.setText("Marca al menos un término.")
            return
        name = self.glossary_combo.currentText()
        if self._on_import(name, terms, self.overwrite_check.isChecked()):
            self.accept()

    # ---------------------------------------------------------------- Internos
    def _run(self, call: Callable[[], object], done: SignalInstance, message: str) -> None:
        self._request += 1
        request = self._request
        self._set_busy(busy=True)
        self.status_label.setText(message)

        def work() -> None:
            try:
                result: object = call()
            except VndbError as error:
                result = error
            except Exception as error:  # el hilo no debe morir en silencio
                logger.exception("Fallo inesperado al consultar VNDB")
                result = VndbError(f"fallo inesperado ({type(error).__name__})")
            try:
                done.emit(request, result)
            except RuntimeError:
                logger.debug("El diálogo de VNDB se cerró antes de recibir la respuesta")

        threading.Thread(target=work, name="vndb", daemon=True).start()

    def _set_busy(self, *, busy: bool) -> None:
        self.search_button.setEnabled(not busy)
        self.import_button.setEnabled(not busy and bool(self._candidates))

    def _on_search_finished(self, request: int, result: object) -> None:
        if request != self._request:
            return
        self._set_busy(busy=False)
        if isinstance(result, VndbError):
            self.status_label.setText(_sentence(str(result)))
            return
        found = (
            [vn for vn in result if isinstance(vn, VisualNovel)] if isinstance(result, list) else []
        )
        for vn in found:
            item = QListWidgetItem(vn.label, self.results_list)
            item.setData(Qt.ItemDataRole.UserRole, vn)
            item.setToolTip(vn.url)
        if found:
            self.status_label.setText(f"{len(found)} resultados. Elige el juego.")
        else:
            self.status_label.setText("No se encontró nada. Prueba con otro título.")

    def _on_characters_finished(self, request: int, result: object) -> None:
        if request != self._request:
            return
        self._set_busy(busy=False)
        if isinstance(result, VndbError):
            self.status_label.setText(_sentence(str(result)))
            return
        characters = (
            [c for c in result if isinstance(c, Character)] if isinstance(result, list) else []
        )
        self._set_characters(self._vn, characters)

    def _set_characters(self, vn: VisualNovel | None, characters: list[Character]) -> None:
        self._vn = vn
        self._characters = characters
        self._show_candidates()

    def _show_candidates(self) -> None:
        self._candidates = build_candidates(
            self._characters, western_order=self.western_check.isChecked(), vn=self._vn
        )
        self.table.setRowCount(len(self._candidates))
        for row, candidate in enumerate(self._candidates):
            source = QTableWidgetItem(candidate.term.source)
            source.setFlags(source.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            source.setCheckState(
                Qt.CheckState.Checked if candidate.selected else Qt.CheckState.Unchecked
            )
            source.setToolTip(candidate.term.note)
            self.table.setItem(row, 0, source)
            self.table.setItem(row, 1, QTableWidgetItem(candidate.term.target))
            self.table.setItem(row, 2, QTableWidgetItem(candidate.kind.value))
            self.table.setItem(row, 3, QTableWidgetItem(candidate.character))
        self.import_button.setEnabled(bool(self._candidates) and self.search_button.isEnabled())
        if self._vn is not None and self._candidates:
            selected = sum(candidate.selected for candidate in self._candidates)
            self.status_label.setText(
                f"{len(self._characters)} personajes, {len(self._candidates)} términos "
                f"({selected} marcados). Los alias van desmarcados: revisa su traducción."
            )
        elif self._vn is not None and not self.busy:
            self.status_label.setText(
                "VNDB no tiene personajes con nombre en japonés para este juego."
            )
