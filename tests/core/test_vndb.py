"""Pruebas del cliente de VNDB y de la generación de términos (sin red)."""

from __future__ import annotations

import json

import httpx
import pytest

from overlay_translator.core.glossary import GlossaryTerm
from overlay_translator.core.vndb import (
    API_URL,
    CandidateKind,
    Character,
    VisualNovel,
    VndbClient,
    VndbError,
    build_candidates,
    character_candidates,
    parse_character,
)

CLANNAD = VisualNovel("v4", "Clannad", "クラナド", "2004-04-28")
TOMOYA = Character("c1", "Okazaki Tomoya", "岡崎 朋也", ("トモヤ", "Tomoya-kun"), "main", "m")
NAGISA = Character("c2", "Furukawa Nagisa", "古河 渚", (), "primary", "f")
AKIO = Character("c3", "Furukawa Akio", "古河 秋生", (), "side", "m")


class Api:
    """Transporte simulado que responde por ruta y guarda los cuerpos enviados."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.bodies: list[tuple[str, dict[str, object]]] = []
        self.headers: list[httpx.Headers] = []
        self._responses = list(responses)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append((request.url.path, json.loads(request.content)))
        self.headers.append(request.headers)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def client(api: Api) -> VndbClient:
    return VndbClient(transport=api.transport())


# ------------------------------------------------------------------------ Modelo
def test_visual_novel_label_and_url() -> None:
    assert CLANNAD.label == "Clannad (クラナド, 2004)"
    assert CLANNAD.url == "https://vndb.org/v4"
    assert VisualNovel("v1", "Same", "Same", "TBA").label == "Same"


def test_parse_character_uses_role_for_this_vn_and_apparent_sex() -> None:
    item = {
        "id": "c9",
        "name": "Saber",
        "original": "セイバー",
        "aliases": ["アルトリア", "", 3],
        "sex": ["f", "m"],
        "vns": [{"id": "v1", "role": "side"}, {"id": "v11", "role": "main"}],
    }

    character = parse_character(item, "v11")

    assert character == Character("c9", "Saber", "セイバー", ("アルトリア",), "main", "f")
    assert parse_character({"id": "c1"}, "v1") is None


# ------------------------------------------------------------------------ Cliente
def test_search_sends_filter_and_parses_results() -> None:
    api = Api(
        httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "v4",
                        "title": "Clannad",
                        "alttitle": "クラナド",
                        "released": "2004-04-28",
                    },
                    {"id": "mal", "title": "Sin id válido"},
                ],
                "more": False,
            },
        )
    )

    assert client(api).search("  clan   nad ") == [CLANNAD]
    path, body = api.bodies[0]
    assert path == "/kana/vn"
    assert body["filters"] == ["search", "=", "clan nad"]
    assert "overlay-translator/" in api.headers[0]["User-Agent"]
    assert client(Api()).search("   ") == []


def test_characters_follow_pages() -> None:
    page = {"id": "c1", "name": "Okazaki Tomoya", "original": "岡崎 朋也"}
    api = Api(
        httpx.Response(200, json={"results": [page], "more": True}),
        httpx.Response(200, json={"results": [{**page, "id": "c2"}], "more": False}),
    )

    characters = client(api).characters("v4")

    assert [c.id for c in characters] == ["c1", "c2"]
    assert [body["page"] for _path, body in api.bodies] == [1, 2]
    assert api.bodies[0][1]["filters"] == ["vn", "=", ["id", "=", "v4"]]


def test_characters_stop_at_page_limit() -> None:
    more = httpx.Response(200, json={"results": [], "more": True})
    api = Api(more, more)

    assert client(api).characters("v4", max_pages=2) == []
    assert len(api.bodies) == 2


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(429, text="Throttled"), "limita"),
        (httpx.Response(400, text="Invalid filter\nmore"), "400: Invalid filter"),
        (httpx.Response(200, text="<html>"), "JSON"),
        (httpx.Response(200, json={"nope": 1}), "inesperada"),
        (httpx.ConnectError("sin red"), "conectar"),
        (httpx.ReadTimeout("lento"), "a tiempo"),
    ],
)
def test_errors_become_vndb_error(response: httpx.Response | Exception, message: str) -> None:
    with pytest.raises(VndbError, match=message):
        client(Api(response)).search("clannad")


def test_rejects_bad_vn_id() -> None:
    with pytest.raises(VndbError, match="no válido"):
        client(Api()).characters("v4; DROP")


def test_default_url() -> None:
    api = Api(httpx.Response(200, json={"results": [], "more": False}))
    VndbClient(transport=api.transport()).search("x")
    assert API_URL.endswith("/kana")


# ----------------------------------------------------------------------- Términos
def test_character_candidates_split_names() -> None:
    candidates = character_candidates(TOMOYA, vn=CLANNAD)

    assert [(c.term.source, c.term.target, c.kind, c.selected) for c in candidates] == [
        ("岡崎朋也", "Okazaki Tomoya", CandidateKind.FULL, True),
        ("岡崎", "Okazaki", CandidateKind.FAMILY, True),
        ("朋也", "Tomoya", CandidateKind.GIVEN, True),
        ("トモヤ", "Okazaki Tomoya", CandidateKind.ALIAS, False),
    ]
    assert candidates[0].term.note == "protagonista, chico · VNDB c1 (Clannad)"
    assert candidates[1].term.note.startswith("apellido de Okazaki Tomoya, protagonista")


def test_western_order_and_short_parts() -> None:
    short = Character("c5", "Hayashi Hikari", "林 光", (), None, None)

    assert [c.term for c in character_candidates(short, western_order=True)] == [
        GlossaryTerm("林光", "Hikari Hayashi", "VNDB c5")
    ]


def test_katakana_and_latin_only_names() -> None:
    saber = Character("c9", "Arturia Pendragon", "アルトリア・ペンドラゴン", (), None, "f")
    latin = Character("c10", "John", "John", (), None, None)

    terms = [c.term.source for c in character_candidates(saber)]

    assert terms == ["アルトリア・ペンドラゴン", "アルトリア", "ペンドラゴン"]
    assert character_candidates(latin) == []
    assert character_candidates(Character("c11", "Nadie")) == []


def test_build_candidates_prefers_important_characters() -> None:
    candidates = build_candidates([AKIO, NAGISA, TOMOYA])

    sources = [c.term.source for c in candidates]
    assert sources[:3] == ["岡崎朋也", "岡崎", "朋也"]
    furukawa = next(c for c in candidates if c.term.source == "古河")
    assert furukawa.character == "Furukawa Nagisa"
    assert sources.count("古河") == 1
