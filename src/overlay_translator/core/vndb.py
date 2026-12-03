"""Importación de personajes desde VNDB (https://vndb.org) para los glosarios.

Se usa la API pública v2 «Kana» (``https://api.vndb.org/kana``):

- **Sin clave ni cuenta:** solo se envía el texto que el usuario busca.
- **Límites:** 200 peticiones cada 5 minutos. Una importación son 2-6 peticiones
  (una búsqueda y una por cada 100 personajes, con tope de :data:`MAX_PAGES`).
- **Licencia:** la base de datos está bajo la Open Database License y la API es
  gratuita para uso no comercial; cada término importado cita su origen en la nota.

El cliente es síncrono: la interfaz lo llama desde un hilo aparte, así que nunca
congela una ventana esperando a la red.

De cada personaje se generan términos con su nombre en escritura original:

- el nombre completo sin espacios («岡崎朋也» → «Okazaki Tomoya»); el punto
  medio de los nombres en katakana se conserva porque el juego también lo escribe;
- apellido y nombre por separado si VNDB los separa con espacio o «・» y cada
  parte tiene al menos dos caracteres (una sola letra, como «光», coincidiría
  con demasiadas palabras);
- los alias en japonés, desmarcados por defecto porque VNDB no da su lectura
  (se proponen con el nombre completo como traducción para que el usuario la
  revise).

Del sexo solo se usa el valor que VNDB marca como visible sin spoilers.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

import httpx

from overlay_translator import __version__
from overlay_translator.core.glossary import GlossaryTerm
from overlay_translator.core.updates import REPOSITORY

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

logger = logging.getLogger(__name__)

API_URL: Final = "https://api.vndb.org/kana"
SITE_URL: Final = "https://vndb.org"
REQUEST_TIMEOUT_S: Final = 15.0
SEARCH_RESULTS: Final = 20
PAGE_SIZE: Final = 100
MAX_PAGES: Final = 5
MIN_PART_LENGTH: Final = 2
MAX_QUERY_LENGTH: Final = 200
_VN_ID: Final = re.compile(r"^v[1-9][0-9]*$")
_JAPANESE: Final = re.compile(r"[぀-ヿ㐀-鿿々]")
_NAME_SEPARATORS: Final = re.compile(r"[\s・·]+")
_SPACES: Final = re.compile(r"\s+")
_HTTP_TOO_MANY_REQUESTS: Final = 429
_HTTP_ERROR: Final = 400

_ROLE_LABELS: Final = {
    "main": "protagonista",
    "primary": "personaje principal",
    "side": "personaje secundario",
    "appears": "aparece",
}
_ROLE_ORDER: Final = ("main", "primary", "side", "appears")
_SEX_LABELS: Final = {"m": "chico", "f": "chica"}


class VndbError(RuntimeError):
    """No se pudo consultar VNDB (red, límite de peticiones o respuesta inesperada)."""


@dataclass(frozen=True, slots=True)
class VisualNovel:
    """Una novela visual de los resultados de búsqueda."""

    id: str
    title: str
    original_title: str | None = None
    released: str | None = None

    @property
    def label(self) -> str:
        """Título con el original y el año, para la lista de resultados."""
        extra = [part for part in (self.original_title, self.year) if part]
        if self.original_title == self.title:
            extra = [part for part in extra if part != self.title]
        return f"{self.title} ({', '.join(extra)})" if extra else self.title

    @property
    def year(self) -> str | None:
        """Año de salida, si se conoce."""
        if not self.released or not self.released[:4].isdigit():
            return None
        return self.released[:4]

    @property
    def url(self) -> str:
        """Ficha en la web de VNDB."""
        return f"{SITE_URL}/{self.id}"


@dataclass(frozen=True, slots=True)
class Character:
    """Un personaje de una novela visual."""

    id: str
    name: str
    original: str | None = None
    aliases: tuple[str, ...] = ()
    role: str | None = None
    sex: str | None = None
    """Sexo aparente (sin spoilers): ``"m"``, ``"f"`` u otro valor de VNDB."""


class CandidateKind(StrEnum):
    """Qué parte del nombre es un término propuesto."""

    FULL = "nombre completo"
    FAMILY = "apellido"
    GIVEN = "nombre"
    ALIAS = "alias"


@dataclass(frozen=True, slots=True)
class ImportCandidate:
    """Término propuesto para importar y si se marca por defecto."""

    term: GlossaryTerm
    kind: CandidateKind
    character: str
    selected: bool = True


# ------------------------------------------------------------------------ Cliente
def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _results(data: object) -> tuple[list[Mapping[str, object]], bool]:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        msg = "VNDB devolvió una respuesta inesperada"
        raise VndbError(msg)
    items: list[Mapping[str, object]] = [item for item in data["results"] if isinstance(item, dict)]
    return items, bool(data.get("more"))


def parse_visual_novel(item: Mapping[str, object]) -> VisualNovel | None:
    """Novela visual de un resultado de ``/vn`` (``None`` si le falta lo básico)."""
    vn_id, title = _text(item.get("id")), _text(item.get("title"))
    if vn_id is None or title is None or not _VN_ID.match(vn_id):
        return None
    return VisualNovel(vn_id, title, _text(item.get("alttitle")), _text(item.get("released")))


def _role_for(vns: object, vn_id: str) -> str | None:
    if not isinstance(vns, list):
        return None
    roles = [
        entry.get("role") for entry in vns if isinstance(entry, dict) and entry.get("id") == vn_id
    ]
    known = [role for role in roles if isinstance(role, str) and role in _ROLE_LABELS]
    return min(known, key=_ROLE_ORDER.index) if known else None


def parse_character(item: Mapping[str, object], vn_id: str) -> Character | None:
    """Personaje de un resultado de ``/character`` (``None`` si le falta el nombre)."""
    char_id, name = _text(item.get("id")), _text(item.get("name"))
    if char_id is None or name is None:
        return None
    aliases = item.get("aliases")
    sex = item.get("sex")
    apparent = sex[0] if isinstance(sex, list) and sex and isinstance(sex[0], str) else None
    return Character(
        id=char_id,
        name=name,
        original=_text(item.get("original")),
        aliases=tuple(a.strip() for a in aliases if isinstance(a, str) and a.strip())
        if isinstance(aliases, list)
        else (),
        role=_role_for(item.get("vns"), vn_id),
        sex=apparent,
    )


class VndbClient:
    """Cliente mínimo y síncrono de la API Kana (llamar desde un hilo aparte)."""

    def __init__(
        self,
        *,
        base_url: str = API_URL,
        timeout_s: float = REQUEST_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport

    def search(self, query: str, limit: int = SEARCH_RESULTS) -> list[VisualNovel]:
        """Novelas visuales cuyo título o alias coincide con ``query``."""
        query = " ".join(query.split())[:MAX_QUERY_LENGTH]
        if not query:
            return []
        data = self._post(
            "/vn",
            {
                "filters": ["search", "=", query],
                "fields": "title, alttitle, released",
                "sort": "searchrank",
                "results": limit,
            },
        )
        items, _more = _results(data)
        return [vn for vn in map(parse_visual_novel, items) if vn is not None]

    def characters(self, vn_id: str, max_pages: int = MAX_PAGES) -> list[Character]:
        """Personajes de la novela visual ``vn_id`` (hasta ``max_pages`` x 100)."""
        if not _VN_ID.match(vn_id):
            msg = f"identificador de VNDB no válido: {vn_id!r}"
            raise VndbError(msg)
        found: list[Character] = []
        for page in range(1, max_pages + 1):
            data = self._post(
                "/character",
                {
                    "filters": ["vn", "=", ["id", "=", vn_id]],
                    "fields": "name, original, aliases, sex, vns.id, vns.role",
                    "results": PAGE_SIZE,
                    "page": page,
                },
            )
            items, more = _results(data)
            found.extend(c for c in (parse_character(i, vn_id) for i in items) if c is not None)
            if not more:
                break
        else:
            logger.info("VNDB: %s tiene más de %d personajes; se usan esos", vn_id, len(found))
        return found

    def _post(self, path: str, payload: Mapping[str, object]) -> object:
        agent = f"overlay-translator/{__version__} (+https://github.com/{REPOSITORY})"
        headers = {"User-Agent": agent}
        try:
            with httpx.Client(
                timeout=self._timeout_s, transport=self._transport, headers=headers
            ) as client:
                response = client.post(f"{self._base_url}{path}", json=payload)
        except httpx.TimeoutException as error:
            msg = "VNDB no respondió a tiempo; inténtalo de nuevo"
            raise VndbError(msg) from error
        except httpx.HTTPError as error:
            msg = f"no se pudo conectar con VNDB ({type(error).__name__})"
            raise VndbError(msg) from error
        if response.status_code == _HTTP_TOO_MANY_REQUESTS:
            msg = "VNDB limita las peticiones; espera un minuto y vuelve a intentarlo"
            raise VndbError(msg)
        if response.status_code >= _HTTP_ERROR:
            detail = response.text.strip().splitlines()[0][:200] if response.text.strip() else ""
            msg = f"VNDB respondió {response.status_code}" + (f": {detail}" if detail else "")
            raise VndbError(msg)
        try:
            return response.json()
        except ValueError as error:
            msg = "VNDB devolvió una respuesta que no es JSON"
            raise VndbError(msg) from error


# ----------------------------------------------------------------------- Términos
def _has_japanese(text: str) -> bool:
    return bool(_JAPANESE.search(text))


def _note(character: Character, vn: VisualNovel | None, extra: str = "") -> str:
    parts = [extra] if extra else []
    if character.role in _ROLE_LABELS:
        parts.append(_ROLE_LABELS[character.role])
    if character.sex in _SEX_LABELS:
        parts.append(_SEX_LABELS[character.sex])
    source = f"VNDB {character.id}" + (f" ({vn.title})" if vn is not None else "")
    return ", ".join(parts) + (" · " if parts else "") + source


def character_candidates(
    character: Character, *, western_order: bool = False, vn: VisualNovel | None = None
) -> list[ImportCandidate]:
    """Términos que se pueden sacar de un personaje."""
    original = character.original
    if original is None or not _has_japanese(original):
        return []
    source_parts = [part for part in _NAME_SEPARATORS.split(original) if part]
    target_parts = character.name.split()
    split = len(source_parts) == len(target_parts) == 2  # noqa: PLR2004 - apellido y nombre
    full_target = character.name
    if western_order and split:
        full_target = f"{target_parts[1]} {target_parts[0]}"
    candidates = [
        ImportCandidate(
            # 「岡崎 朋也」 se escribe sin espacio en el juego; el punto de los
            # nombres en katakana (「アルトリア・ペンドラゴン」) se conserva.
            GlossaryTerm(_SPACES.sub("", original), full_target, _note(character, vn)),
            CandidateKind.FULL,
            character.name,
        )
    ]
    if split:
        for kind, source, target in (
            (CandidateKind.FAMILY, source_parts[0], target_parts[0]),
            (CandidateKind.GIVEN, source_parts[1], target_parts[1]),
        ):
            if len(source) >= MIN_PART_LENGTH:
                note = _note(character, vn, f"{kind.value} de {character.name}")
                candidates.append(
                    ImportCandidate(GlossaryTerm(source, target, note), kind, character.name)
                )
    for alias in character.aliases:
        compact = _SPACES.sub("", alias)
        if _has_japanese(compact) and len(compact) >= MIN_PART_LENGTH:
            note = _note(character, vn, f"alias de {character.name}; revisa la traducción")
            candidates.append(
                ImportCandidate(
                    GlossaryTerm(compact, full_target, note),
                    CandidateKind.ALIAS,
                    character.name,
                    selected=False,
                )
            )
    return candidates


def build_candidates(
    characters: Iterable[Character],
    *,
    western_order: bool = False,
    vn: VisualNovel | None = None,
) -> list[ImportCandidate]:
    """Términos de todos los personajes, sin repetir originales.

    Los protagonistas y personajes principales van primero: si dos personajes
    comparten apellido (hermanos), gana el más importante.
    """

    def importance(character: Character) -> int:
        role = character.role
        return _ROLE_ORDER.index(role) if role in _ROLE_ORDER else len(_ROLE_ORDER)

    seen: set[str] = set()
    result: list[ImportCandidate] = []
    for character in sorted(characters, key=importance):
        for candidate in character_candidates(character, western_order=western_order, vn=vn):
            key = candidate.term.source.casefold()
            if key not in seen:
                seen.add(key)
                result.append(candidate)
    return result
