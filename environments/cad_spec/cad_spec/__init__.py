"""cad-spec: an RL reward environment for dimensioned CadQuery parts.

The scorer (measure, rubric, tasks) needs only cadquery. The Verifiers
environment is imported lazily, so `from cad_spec.rubric import score` works
without verifiers or datasets installed.

verifiers v1 (0.4 and later) finds an environment by importing the package
named by its taskset id ("cad-spec" -> this package) and reading `__all__`:
CadSpecTaskset and CadSpecHarness resolve lazily from cad_spec.v1. Where
verifiers.v1 cannot be imported (not installed, or Windows: it needs fcntl),
they are absent (AttributeError, and left out of `__all__`), and the v0 path
and the scorer are unaffected.
"""

from __future__ import annotations

from importlib.util import find_spec
from typing import Any

__version__ = "0.6.1"

_V1_EXPORTS = ("CadSpecHarness", "CadSpecTaskset")
# Advertised only where verifiers.v1 can load (verifiers installed, fcntl
# present), so `from cad_spec import *` keeps working on Windows. find_spec on
# top-level names imports nothing.
_V1_LOADABLE = find_spec("fcntl") is not None and find_spec("verifiers") is not None
__all__ = [*(_V1_EXPORTS if _V1_LOADABLE else ()), "__version__", "load_environment"]


def __getattr__(name: str) -> Any:
    if name == "load_environment":
        from .environment import load_environment

        return load_environment
    if name in _V1_EXPORTS:
        try:
            from . import v1
        except ImportError as exc:
            raise AttributeError(f"cad_spec.{name} needs verifiers.v1, which cannot be imported: {exc}") from exc
        return getattr(v1, name)
    raise AttributeError(f"module 'cad_spec' has no attribute {name!r}")
