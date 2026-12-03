# SPDX-License-Identifier: Apache-2.0
"""Exact callable pointer aliases from a Clang parameter's own type."""

from __future__ import annotations

from typing import Any

from ....model.callback_noexcept import callable_pointer_type


def callable_alias_target(param: dict[str, Any]) -> str | None:
    info = param.get("type")
    if not isinstance(info, dict) or not isinstance(info.get("typeAliasDeclId"), str):
        return None
    desugared = info.get("desugaredQualType")
    return callable_pointer_type(desugared) if isinstance(desugared, str) else None
