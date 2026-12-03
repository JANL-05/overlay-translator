"""Tests del aviso de nuevas versiones (sin red: ``httpx.MockTransport``)."""

from __future__ import annotations

import threading

import httpx
import pytest

from overlay_translator.core.updates import (
    CHECK_INTERVAL_S,
    LATEST_RELEASE_API,
    RELEASES_PAGE,
    Release,
    UpdateCheckError,
    UpdateResult,
    check_in_background,
    fetch_latest_release,
    is_check_due,
    is_newer,
    parse_release,
    parse_version,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("v1.2.3", (1, 2, 3)),
        ("1.0.0", (1, 0, 0)),
        (" v10.20.30 ", (10, 20, 30)),
        ("v1.2", None),
        ("v1.2.3-rc1", None),
        ("latest", None),
    ],
)
def test_parse_version(text: str, expected: tuple[int, int, int] | None) -> None:
    assert parse_version(text) == expected


def test_is_newer_compares_numerically() -> None:
    release = Release((0, 10, 0), "url")
    assert is_newer(release, "0.9.9")
    assert not is_newer(release, "0.10.0")
    assert not is_newer(release, "1.0.0")
    assert not is_newer(release, "dev")


def test_is_check_due() -> None:
    assert is_check_due(0.0, CHECK_INTERVAL_S)
    assert not is_check_due(1000.0, 1000.0 + CHECK_INTERVAL_S - 1)
    assert is_check_due(5000.0, 1000.0), "un reloj que retrocede no bloquea la comprobación"


def test_parse_release_builds_url_from_tag() -> None:
    release = parse_release({"tag_name": "v1.4.0", "html_url": "https://evil.example/x"})
    assert release.version == (1, 4, 0)
    assert release.url == f"{RELEASES_PAGE}tag/v1.4.0"
    assert release.label == "1.4.0"


@pytest.mark.parametrize("payload", [[], {"tag_name": "nightly"}, {"name": "v1.0.0"}])
def test_parse_release_rejects_unexpected_payloads(payload: object) -> None:
    with pytest.raises(UpdateCheckError):
        parse_release(payload)


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def test_fetch_latest_release_sends_api_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"tag_name": "v2.0.1"})

    with _client(httpx.MockTransport(handler)) as client:
        release = fetch_latest_release(client)
    assert release.version == (2, 0, 1)
    request = seen[0]
    assert str(request.url) == LATEST_RELEASE_API
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.headers["User-Agent"].startswith("overlay-translator/")
    assert "Authorization" not in request.headers


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(404, json={"message": "Not Found"}), "404"),
        (httpx.Response(403, json={"message": "rate limit"}), "403"),
        (httpx.Response(200, content=b"<html>"), "no se pudo consultar"),
    ],
)
def test_fetch_latest_release_wraps_errors(response: httpx.Response, message: str) -> None:
    with (
        _client(httpx.MockTransport(lambda _request: response)) as client,
        pytest.raises(UpdateCheckError, match=message),
    ):
        fetch_latest_release(client)


def test_fetch_latest_release_wraps_network_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=request)

    with (
        _client(httpx.MockTransport(handler)) as client,
        pytest.raises(UpdateCheckError, match="sin red"),
    ):
        fetch_latest_release(client)


def test_check_in_background_reports_release() -> None:
    results: list[UpdateResult] = []
    thread = check_in_background(lambda: Release((99, 0, 0), "u"), results.append, lambda: 7.0)
    thread.join(timeout=5)
    assert thread.daemon
    assert results == [UpdateResult(7.0, release=Release((99, 0, 0), "u"))]
    assert results[0].update_available


def test_check_in_background_reports_errors() -> None:
    def fail() -> Release:
        msg = "GitHub respondió 500"
        raise UpdateCheckError(msg)

    done = threading.Event()
    results: list[UpdateResult] = []

    def collect(result: UpdateResult) -> None:
        results.append(result)
        done.set()

    check_in_background(fail, collect, lambda: 1.0)
    assert done.wait(timeout=5)
    assert results[0].error == "GitHub respondió 500"
    assert not results[0].update_available
