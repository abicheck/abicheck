# SPDX-License-Identifier: Apache-2.0
"""Select paired installed header options once, before release fan-out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..compile_context import CompileContext
from ..extract.build.pkg_config import ConsumerLayout, installed_layout

if TYPE_CHECKING:
    from .release_request import ReleaseComparePlan


@dataclass(frozen=True)
class PackageContexts:
    old: CompileContext
    new: CompileContext


def _contract(
    roots: tuple[Path, ...], headers: tuple[Path, ...], binaries: tuple[Path, ...]
) -> ConsumerLayout | None:
    # Only an archive's own extracted headers (including a split -dev
    # package) can nominate a .pc file. Never search the host filesystem
    # around an explicit -H or in the caller's pkg-config environment.
    if not headers or not binaries:
        return None
    for root in roots:
        if all(h.is_relative_to(root) for h in headers):
            prefix = root
            if len(headers) == 1 and headers[0].name == "include":
                prefix = headers[0].parent
            return installed_layout(prefix, binaries)
    return None


def package_contexts(
    plan: ReleaseComparePlan,
    base: CompileContext | None,
    notice: Callable[[str], None],
    warn: Callable[[str], None],
) -> PackageContexts | None:
    ctx = base or CompileContext()
    # An explicit header configuration owns the parse. Do not mix options
    # from two potentially inconsistent contracts or reinterpret device flags.
    if (
        ctx.frontend_context != "host"
        or ctx.defines
        or ctx.gcc_options
        or ctx.gcc_option_tokens
    ):
        return None
    try:
        old = _contract(
            plan.temp_dirs,
            plan.old_headers,
            tuple(plan.scope.old_map[k] for k in plan.compare_keys),
        )
        new = _contract(
            plan.temp_dirs,
            plan.new_headers,
            tuple(plan.scope.new_map[k] for k in plan.compare_keys),
        )
    except (OSError, ValueError) as exc:
        reason = str(exc) if type(exc) is ValueError else "unreadable package metadata"
        warn(
            f"Package layout options unavailable ({reason}). Using configured header contexts on both sides."
        )
        return None
    if old is None or new is None:
        if old is not None or new is not None:
            warn(
                "One-sided pkg-config evidence. Using configured header contexts on both sides."
            )
        return None
    if not (old.options or new.options):
        return None
    notice(
        f"Public header options from pkg-config: old {old.source!r} {old.options!r}, new {new.source!r} {new.options!r}"
    )
    return PackageContexts(
        replace(ctx, gcc_option_tokens=old.options),
        replace(ctx, gcc_option_tokens=new.options),
    )
