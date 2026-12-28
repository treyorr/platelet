"""Narwhals plugin for Platelet. Loaded only when Narwhals asks for it."""

from __future__ import annotations

NATIVE_PACKAGE = "platelet"


def is_native(native_object: object) -> bool:
    import platelet

    return isinstance(native_object, platelet.DataFrame)


def __narwhals_namespace__(version):
    from ._namespace import PlateletNamespace

    return PlateletNamespace(version=version)
