"""Pruebas de la instancia única."""

from __future__ import annotations

import sys
import uuid

import pytest

from overlay_translator.utils.instance import SingleInstance


def _unique_name() -> str:
    return f"overlay-translator-test-{uuid.uuid4()}"


@pytest.mark.skipif(sys.platform != "win32", reason="mutex de Win32")
def test_second_instance_is_rejected_until_release() -> None:
    name = _unique_name()
    with SingleInstance(name) as first:
        assert first.acquire()
        assert first.held
        second = SingleInstance(name)
        assert not second.acquire()
        assert not second.held
    third = SingleInstance(name)
    try:
        assert third.acquire()
    finally:
        third.release()


@pytest.mark.skipif(sys.platform == "win32", reason="comportamiento fuera de Windows")
def test_other_platforms_always_start() -> None:
    instance = SingleInstance(_unique_name())
    assert instance.acquire()
    assert not instance.held
    instance.release()
