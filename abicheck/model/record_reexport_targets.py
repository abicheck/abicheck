# SPDX-License-Identifier: Apache-2.0
"""The records a public namespace using-declaration makes nameable."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping

from .specialization_spelling import specialized_template


def reexported_records(
    reexports: Mapping[str, str] | None,
    records: Collection[str],
    internal: Callable[[str], bool],
) -> dict[str, str]:
    """``{record: public name}`` for *reexports* (``{alias: target}``).

    A client that can name a template can name each of its specializations,
    so ``using detail::Range;`` reaches ``detail::Range<int, 2>`` too.
    An alias that is itself *internal* publishes nothing."""
    named = {
        target: alias
        for alias, target in (reexports or {}).items()
        if target in records and not internal(alias)
    }
    if not named:
        return named
    out = dict(named)
    for name in records:
        template = specialized_template(name)
        if template in named:
            out[name] = named[template] + name[name.index("<") :]
    return out
