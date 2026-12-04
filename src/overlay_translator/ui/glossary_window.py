"""Ventana de glosarios: un glosario por juego con sus términos fijos.

Igual que el historial, es una ventana normal que el filtro de exclusión de
captura saca de lo que lee el OCR.

Las ediciones se guardan al momento en la base (una transacción por cambio) y el
controlador vuelve a traducir lo que hay en pantalla para que se note el efecto.
La ventana nunca toca el hilo de traducción: este lee la instantánea del
glosario activo que publica :class:`~overlay_translator.core.glossary.GlossaryStore`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from overlay_translator.core.glossary import (
    MAX_NAME_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_TERM_LENGTH,
    GlossaryError,
    GlossaryTerm,
    clean_name,
    clean_term,
)
from overlay_translator.core.history import HistoryError
from overlay_translator.core.term_suggestions import MAX_ENTRIES, suggest_terms
from overlay_translator.core.vndb import VndbClient
from overlay_translator.ui.suggestions_dialog import SuggestionsDialog
from overlay_translator.ui.vndb_dialog import VndbImportDialog

if TYPE_CHECKING:
    from collections.abc import Sequence

    from overlay_translator.core.glossary import GlossaryStore
    from overlay_translator.core.history import HistoryStore
    from overlay_translator.core.term_suggestions import TermSuggestion
    from overlay_translator.ui.vndb_dialog import VndbSource

logger = logging.getLogger(__name__)

COLUMNS: Final = ("Original", "Traducción", "Nota")
DEFAULT_GLOSSARY_NAME: Final = "General"
CSV_FILTER: Final = "CSV (*.csv);;Texto (*.txt *.tsv)"

type _Index = QModelIndex | QPersistentModelIndex


class GlossaryModel(QAbstractTableModel):
    """Términos de un glosario como tabla de solo lectura."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._terms: list[GlossaryTerm] = []

    @property
    def terms(self) -> list[GlossaryTerm]:
        """Términos mostrados."""
        return list(self._terms)

    def rowCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Número de términos (0 para índices hijos: es una tabla plana)."""
        if parent is not None and parent.isValid():
            return 0
        return len(self._terms)

    def columnCount(self, parent: _Index | None = None) -> int:  # noqa: N802 - API de Qt
        """Original, traducción y nota."""
        if parent is not None and parent.isValid():
            return 0
        return len(COLUMNS)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        """Texto de la celda (también como ayuda emergente)."""
        if not index.isValid() or role not in {
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.ToolTipRole,
        }:
            return None
        term = self._terms[index.row()]
        return (term.source, term.target, term.note)[index.column()]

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

    def reset(self, terms: Sequence[GlossaryTerm]) -> None:
        """Sustituye todas las filas."""
        self.beginResetModel()
        self._terms = list(terms)
        self.endResetModel()


def filter_terms(terms: Sequence[GlossaryTerm], query: str) -> list[GlossaryTerm]:
    """Términos cuyo original, traducción o nota contienen ``query`` (sin mayúsculas)."""
    needle = query.strip().casefold()
    if not needle:
        return list(terms)
    return [
        term
        for term in terms
        if needle in term.source.casefold()
        or needle in term.target.casefold()
        or needle in term.note.casefold()
    ]


class TermDialog(QDialog):
    """Pide un término: glosario de destino, original, traducción y nota."""

    def __init__(
        self,
        glossaries: Sequence[str],
        glossary: str,
        term: GlossaryTerm | None = None,
        *,
        choose_glossary: bool = True,
        example: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Añadir término" if choose_glossary else "Editar término")
        self.setMinimumWidth(420)

        self.glossary_combo = QComboBox(self)
        self.glossary_combo.setEditable(True)
        self.glossary_combo.addItems(list(glossaries))
        self.glossary_combo.setCurrentText(glossary or DEFAULT_GLOSSARY_NAME)
        self.glossary_combo.setToolTip("Escribe un nombre nuevo para crear otro glosario")
        line_edit = self.glossary_combo.lineEdit()
        if line_edit is not None:
            line_edit.setMaxLength(MAX_NAME_LENGTH)
        self.source_edit = QLineEdit(term.source if term else "", self)
        self.source_edit.setMaxLength(MAX_TERM_LENGTH)
        self.target_edit = QLineEdit(term.target if term else "", self)
        self.target_edit.setMaxLength(MAX_TERM_LENGTH)
        self.note_edit = QLineEdit(term.note if term else "", self)
        self.note_edit.setMaxLength(MAX_NOTE_LENGTH)
        self.note_edit.setPlaceholderText("Opcional: «protagonista, chica», «ciudad»…")
        hint = QLabel(
            "Deja solo el nombre o la palabra, no la frase entera: el término se busca "
            "dentro de cada texto.",
            self,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")
        self.example_label = QLabel(example, self)
        self.example_label.setWordWrap(True)
        self.example_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.example_label.setVisible(bool(example))
        self.error_label = QLabel(self)
        self.error_label.setStyleSheet("color: #c0392b")
        self.error_label.setWordWrap(True)

        form = QFormLayout()
        if choose_glossary:
            form.addRow("Glosario", self.glossary_combo)
        else:
            self.glossary_combo.setVisible(False)
        form.addRow("Original", self.source_edit)
        form.addRow("Traducción", self.target_edit)
        form.addRow("Nota", self.note_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.example_label)
        layout.addWidget(hint)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)

    def glossary_name(self) -> str:
        """Nombre del glosario elegido o escrito."""
        return self.glossary_combo.currentText()

    def term(self) -> GlossaryTerm:
        """Término escrito (sin validar)."""
        return GlossaryTerm(self.source_edit.text(), self.target_edit.text(), self.note_edit.text())

    def accept(self) -> None:
        """Solo cierra si el término y el nombre son válidos."""
        try:
            clean_name(self.glossary_name())
            clean_term(self.term())
        except GlossaryError as error:
            self.error_label.setText(str(error).capitalize() + ".")
            return
        super().accept()


class GlossaryWindow(QWidget):
    """Gestión de glosarios y sus términos."""

    changed = Signal()
    """Cambió algún glosario (términos, nombres o lista)."""
    active_changed = Signal(str)
    """El usuario quiere usar este glosario al traducir (``""`` = ninguno)."""

    def __init__(
        self,
        store: GlossaryStore,
        history: HistoryStore | None = None,
        vndb: VndbSource | None = None,
        parent: QWidget | None = None,
        *,
        source_language: str = "ja",
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Glosarios")
        self.resize(760, 520)
        self._store = store
        self._source_language = source_language
        self._history = history
        self._vndb: VndbSource = vndb or VndbClient()
        self._terms: list[GlossaryTerm] = []

        self.active_check = QCheckBox("Usar este glosario al traducir", self)
        self.active_check.clicked.connect(self._on_active_clicked)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Buscar término…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda _text: self._show_terms())
        self.status_label = QLabel(self)
        hint = QLabel(
            "Crea un glosario por juego con nombres, lugares y términos que deben "
            "traducirse siempre igual. Puedes importar los personajes de una novela "
            "visual desde VNDB. CSV: columnas original, traducción y nota.",
            self,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")

        layout = QVBoxLayout(self)
        layout.addLayout(self._build_glossary_row())
        layout.addWidget(self.active_check)
        layout.addWidget(self.search_edit)
        layout.addWidget(self._build_table(), 1)
        layout.addLayout(self._build_term_buttons())
        layout.addWidget(self.status_label)
        layout.addWidget(hint)
        self.reload()

    def _build_glossary_row(self) -> QHBoxLayout:
        self.glossary_combo = QComboBox(self)
        self.glossary_combo.setMinimumContentsLength(20)
        self.glossary_combo.currentIndexChanged.connect(lambda _index: self.reload_terms())
        self.new_button = QPushButton("Nuevo…", self)
        self.new_button.clicked.connect(self.prompt_new)
        self.rename_button = QPushButton("Renombrar…", self)
        self.rename_button.clicked.connect(self.prompt_rename)
        self.delete_button = QPushButton("Eliminar", self)
        self.delete_button.clicked.connect(self.confirm_delete)
        row = QHBoxLayout()
        row.addWidget(QLabel("Glosario:", self))
        row.addWidget(self.glossary_combo, 1)
        row.addWidget(self.new_button)
        row.addWidget(self.rename_button)
        row.addWidget(self.delete_button)
        return row

    def _build_table(self) -> QTableView:
        self.model = GlossaryModel(self)
        self.table = QTableView(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda _index: self.edit_selected())
        return self.table

    def _build_term_buttons(self) -> QHBoxLayout:
        self.add_button = QPushButton("Añadir…", self)
        self.add_button.clicked.connect(lambda _checked: self.add_dialog())
        self.edit_button = QPushButton("Editar…", self)
        self.edit_button.clicked.connect(self.edit_selected)
        self.remove_button = QPushButton("Quitar", self)
        self.remove_button.clicked.connect(self.confirm_remove)
        self.import_button = QPushButton("Importar CSV…", self)
        self.import_button.clicked.connect(self.import_dialog)
        self.export_button = QPushButton("Exportar CSV…", self)
        self.export_button.clicked.connect(self.export_dialog)
        self.suggest_button = QPushButton("Sugerencias…", self)
        self.suggest_button.setToolTip("Nombres y términos frecuentes del historial")
        self.suggest_button.clicked.connect(self.show_suggestions)
        self.vndb_button = QPushButton("Importar de VNDB…", self)
        self.vndb_button.setToolTip("Nombres de los personajes de una novela visual desde VNDB.org")
        self.vndb_button.clicked.connect(self.show_vndb_import)
        self._update_vndb_button()
        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.edit_button)
        row.addWidget(self.remove_button)
        row.addWidget(self.suggest_button)
        row.addStretch(1)
        row.addWidget(self.vndb_button)
        row.addWidget(self.import_button)
        row.addWidget(self.export_button)
        return row

    # ---------------------------------------------------------------- Estado
    @property
    def current_name(self) -> str:
        """Glosario que se está editando (``""`` si no hay ninguno)."""
        return self.glossary_combo.currentText()

    def reload(self, select: str | None = None) -> None:
        """Vuelve a leer la lista de glosarios y deja elegido ``select`` (o el actual)."""
        wanted = select if select is not None else self.current_name or self._store.active_name
        try:
            names = self._store.names()
        except GlossaryError as error:
            self.status_label.setText(str(error))
            names = []
        self.glossary_combo.blockSignals(True)
        self.glossary_combo.clear()
        self.glossary_combo.addItems(names)
        if wanted in names:
            self.glossary_combo.setCurrentText(wanted)
        self.glossary_combo.blockSignals(False)
        self.reload_terms()

    def reload_terms(self) -> None:
        """Vuelve a leer los términos del glosario elegido."""
        name = self.current_name
        try:
            self._terms = self._store.terms(name) if name else []
        except GlossaryError as error:
            self._terms = []
            self.status_label.setText(str(error))
        has_glossary = bool(name)
        for widget in (
            self.rename_button,
            self.delete_button,
            self.active_check,
            self.edit_button,
            self.remove_button,
            self.import_button,
            self.export_button,
        ):
            widget.setEnabled(has_glossary)
        self.suggest_button.setEnabled(has_glossary and self._history is not None)
        self.sync_active()
        self._show_terms()

    def sync_active(self) -> None:
        """Marca la casilla si el glosario elegido es el activo."""
        self.active_check.setChecked(
            bool(self.current_name) and self.current_name == self._store.active_name
        )

    def selected_terms(self) -> list[GlossaryTerm]:
        """Términos seleccionados en la tabla."""
        terms = self.model.terms
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [terms[row] for row in rows]

    def _show_terms(self) -> None:
        shown = filter_terms(self._terms, self.search_edit.text())
        self.model.reset(shown)
        if self.current_name:
            total = len(self._terms)
            text = f"{total} términos" if len(shown) == total else f"{len(shown)} de {total}"
            self.status_label.setText(text)
        else:
            self.status_label.setText("Crea un glosario para empezar.")

    # --------------------------------------------------------------- Glosarios
    def create_glossary(self, name: str) -> str | None:
        """Crea un glosario y lo deja elegido. Devuelve el nombre o ``None`` si falla."""
        try:
            created = self._store.create(name)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo crear", str(error).capitalize())
            return None
        self.reload(select=created)
        self.changed.emit()
        return created

    def rename_glossary(self, new: str) -> bool:
        """Cambia el nombre del glosario elegido."""
        old = self.current_name
        try:
            renamed = self._store.rename(old, new)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo renombrar", str(error).capitalize())
            return False
        self.reload(select=renamed)
        self.changed.emit()
        if self._store.active_name == renamed:
            self.active_changed.emit(renamed)
        return True

    def delete_glossary(self) -> bool:
        """Borra el glosario elegido con todos sus términos."""
        name = self.current_name
        was_active = name == self._store.active_name
        try:
            self._store.delete(name)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo eliminar", str(error).capitalize())
            return False
        self.reload(select="")
        self.changed.emit()
        if was_active:
            self.active_changed.emit("")
        return True

    def prompt_new(self) -> None:
        """Pide el nombre de un glosario nuevo."""
        name, accepted = QInputDialog.getText(
            self, "Nuevo glosario", "Nombre (por ejemplo, el del juego):"
        )
        if accepted and name.strip():
            self.create_glossary(name)

    def prompt_rename(self) -> None:
        """Pide el nuevo nombre del glosario elegido."""
        name, accepted = QInputDialog.getText(
            self, "Renombrar glosario", "Nuevo nombre:", text=self.current_name
        )
        if accepted and name.strip():
            self.rename_glossary(name)

    def confirm_delete(self) -> None:
        """Borra el glosario elegido tras confirmarlo."""
        name = self.current_name
        answer = QMessageBox.question(
            self,
            "Eliminar glosario",
            f"¿Eliminar el glosario «{name}» y sus {len(self._terms)} términos? "
            "No se puede deshacer (exporta antes un CSV si quieres guardarlo).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_glossary()

    def _on_active_clicked(self, checked: bool) -> None:
        self.active_changed.emit(self.current_name if checked else "")

    # ------------------------------------------------------------------ Términos
    def save_term(self, glossary: str, term: GlossaryTerm, *, replaces: str | None = None) -> bool:
        """Guarda un término; crea el glosario si no existe.

        Si todavía no hay glosario activo, este pasa a serlo: quien añade un
        término espera que se use ya.
        """
        try:
            name = self._store.ensure(glossary)
            self._store.set_term(name, term, replaces=replaces)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo guardar", str(error).capitalize())
            return False
        self.reload(select=name)
        self.changed.emit()
        if not self._store.active_name:
            self.active_changed.emit(name)
        return True

    def term_dialog(
        self,
        term: GlossaryTerm | None = None,
        *,
        example: str = "",
        parent: QWidget | None = None,
    ) -> TermDialog:
        """Diálogo para añadir (o editar, si se pasa ``term``) un término."""
        editing = term is not None and term.source in {t.source for t in self._terms}
        glossary = self.current_name or self._store.active_name
        return TermDialog(
            self._store.names(),
            glossary,
            term,
            choose_glossary=not editing,
            example=example,
            parent=parent or self,
        )

    def add_dialog(
        self,
        source: str = "",
        target: str = "",
        *,
        example: str = "",
        parent: QWidget | None = None,
    ) -> bool:
        """Pide un término nuevo, opcionalmente prerrellenado (historial o sugerencias)."""
        dialog = self.term_dialog(
            GlossaryTerm(source.strip(), target.strip()), example=example, parent=parent
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            return self.save_term(dialog.glossary_name(), dialog.term())
        finally:
            dialog.deleteLater()

    def edit_selected(self) -> None:
        """Edita el primer término seleccionado."""
        selected = self.selected_terms()
        if not selected:
            return
        original = selected[0]
        dialog = self.term_dialog(original)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.save_term(self.current_name, dialog.term(), replaces=original.source)
        finally:
            dialog.deleteLater()

    def remove_selected(self) -> int:
        """Quita los términos seleccionados y devuelve cuántos."""
        selected = self.selected_terms()
        if not selected:
            return 0
        try:
            self._store.remove_terms(self.current_name, [term.source for term in selected])
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo quitar", str(error).capitalize())
            return 0
        self.reload_terms()
        self.changed.emit()
        return len(selected)

    def confirm_remove(self) -> None:
        """Quita los términos seleccionados tras confirmarlo."""
        count = len(self.selected_terms())
        if not count:
            self.status_label.setText("Selecciona los términos que quieres quitar.")
            return
        answer = QMessageBox.question(
            self,
            "Quitar términos",
            f"¿Quitar {count} término(s) del glosario «{self.current_name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.remove_selected()

    # --------------------------------------------------------------- Sugerencias
    def suggestions(self) -> list[TermSuggestion]:
        """Candidatos del historial que no están en el glosario ni se ignoraron."""
        name = self.current_name
        if self._history is None or not name:
            return []
        try:
            entries = self._history.recent(limit=MAX_ENTRIES)
            exclude = {term.source for term in self._store.terms(name)}
            exclude |= self._store.ignored(name)
        except (HistoryError, GlossaryError) as error:
            self.status_label.setText(str(error))
            return []
        return suggest_terms(entries, exclude=exclude, language=self._source_language)

    def add_suggestion(self, suggestion: TermSuggestion, parent: QWidget | None = None) -> bool:
        """Abre el diálogo de término con la sugerencia y su ejemplo."""
        example = (
            f"Ejemplo: {suggestion.example}\n→ {suggestion.example_translation}"
            if suggestion.example
            else ""
        )
        return self.add_dialog(suggestion.source, example=example, parent=parent)

    def ignore_suggestions(self, sources: list[str]) -> bool:
        """No volver a sugerir ``sources`` en el glosario elegido."""
        try:
            self._store.ignore(self.current_name, sources)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo ignorar", str(error).capitalize())
            return False
        return True

    def restore_ignored(self) -> bool:
        """Vuelve a sugerir lo ignorado en el glosario elegido."""
        try:
            self._store.clear_ignored(self.current_name)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo restaurar", str(error).capitalize())
            return False
        return True

    def suggestions_dialog(self) -> SuggestionsDialog:
        """Diálogo de sugerencias para el glosario elegido."""
        return SuggestionsDialog(
            self.current_name,
            load=self.suggestions,
            add=self.add_suggestion,
            ignore=self.ignore_suggestions,
            restore=self.restore_ignored,
            parent=self,
        )

    def show_suggestions(self) -> None:
        """Muestra las sugerencias del historial para el glosario elegido."""
        dialog = self.suggestions_dialog()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    # ---------------------------------------------------------------------- VNDB
    def import_vndb_terms(self, glossary: str, terms: list[GlossaryTerm], overwrite: bool) -> bool:
        """Guarda los términos de VNDB en ``glossary`` (lo crea si falta) y lo activa."""
        try:
            name = self._store.ensure(glossary)
            written = self._store.import_terms(name, terms, overwrite=overwrite)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo importar", str(error).capitalize())
            return False
        self.reload(select=name)
        self.changed.emit()
        if self._store.active_name != name:
            self.active_changed.emit(name)
        kept = len(terms) - written
        suffix = f"; {kept} ya existían y se conservaron" if kept else ""
        self.status_label.setText(f"{written} términos importados de VNDB a «{name}»{suffix}")
        return True

    def vndb_dialog(self) -> VndbImportDialog:
        """Diálogo de importación desde VNDB."""
        return VndbImportDialog(
            self._vndb, self._store.names(), on_import=self.import_vndb_terms, parent=self
        )

    @property
    def source_language(self) -> str:
        """Idioma del juego: decide las reglas de las sugerencias y si VNDB sirve."""
        return self._source_language

    def set_source_language(self, code: str) -> None:
        """Cambia el idioma del juego (desde la ventana principal o los ajustes)."""
        self._source_language = code
        self._update_vndb_button()

    def _update_vndb_button(self) -> None:
        # VNDB trae los nombres originales en japonés: para un juego en otro idioma
        # no habría nada que buscar en el texto.
        japanese = self._source_language == "ja"
        self.vndb_button.setEnabled(japanese)
        self.vndb_button.setToolTip(
            "Nombres de los personajes de una novela visual desde VNDB.org"
            if japanese
            else "Solo para juegos en japonés: VNDB da los nombres originales en japonés"
        )

    def show_vndb_import(self) -> None:
        """Busca una novela visual en VNDB e importa sus personajes."""
        dialog = self.vndb_dialog()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    # ----------------------------------------------------------------------- CSV
    def import_from(self, path: Path) -> bool:
        """Importa un CSV al glosario elegido."""
        try:
            report = self._store.import_csv(self.current_name, path)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo importar", str(error).capitalize())
            return False
        self.reload_terms()
        self.changed.emit()
        skipped = f"; {report.skipped} filas descartadas" if report.skipped else ""
        self.status_label.setText(f"{report.imported} términos importados de {path.name}{skipped}")
        return True

    def export_to(self, path: Path) -> bool:
        """Exporta el glosario elegido a CSV."""
        try:
            count = self._store.export_csv(self.current_name, path)
        except GlossaryError as error:
            QMessageBox.warning(self, "No se pudo exportar", str(error).capitalize())
            return False
        self.status_label.setText(f"{count} términos exportados a {path.name}")
        return True

    def import_dialog(self) -> None:
        """Pide un CSV e importa."""
        filename, _filter = QFileDialog.getOpenFileName(self, "Importar glosario", "", CSV_FILTER)
        if filename:
            self.import_from(Path(filename))

    def export_dialog(self) -> None:
        """Pide un archivo y exporta."""
        filename, _filter = QFileDialog.getSaveFileName(
            self, "Exportar glosario", f"{self.current_name}.csv", CSV_FILTER
        )
        if filename:
            self.export_to(Path(filename))

    # ------------------------------------------------------------- Ciclo de vida
    def present(self, select: str | None = None) -> None:
        """Muestra la ventana al frente con los datos actualizados."""
        self.reload(select=select)
        self.show()
        self.raise_()
        self.activateWindow()
