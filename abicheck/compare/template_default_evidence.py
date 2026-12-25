# SPDX-License-Identifier: Apache-2.0
"""Whether the headers let a pair of instantiations witness a changed default.

``Vec<int, 4>`` in one build and ``Vec<int, 8>`` in the next look alike
whether ``Vec``'s own default changed or a use site wrote another argument.
Without headers the pair is the only evidence. With both sides' template
heads and defaults recorded the question has an answer, and an instantiation
of a template whose recorded default is absent or the same at every differing
position says nothing about that template.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.export_index import (
    all_export_names,
    build_raw_export_index_from_elf,
    platform_export_read,
)
from ..model.export_read import ExportReadState
from ..model.signature_token_scan import _split_top_level_commas
from ..model.template_default_table import TemplateDefaults, split_template_default_key

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change

__all__ = ["DefaultEvidence", "heads_modelled"]

#: Words of a default whose value no other declaration can change.
_FIXED = frozenset(
    "true false nullptr void bool char signed unsigned short int long float "
    "double const volatile wchar_t char8_t char16_t char32_t".split()
)
_WORD = re.compile(r"(?<![\w.])[A-Za-z_]\w*")
_PLACEHOLDER = re.compile(r"\btype-param(?:eter)?(?:-\d+)+")


def heads_modelled(snap: AbiSnapshot) -> bool:
    """Whether *snap* recorded its public headers' template heads."""
    table = snap.cxx_source_names or {}
    return table.get(keys.TEMPLATES_MODELLED) == keys.HEADS_MODELLED


def _not_exported(snap: AbiSnapshot) -> Callable[[str], bool]:
    """Whether a complete export table shows that a symbol is not in it."""
    if snap.elf is None:
        return lambda _: False
    index = build_raw_export_index_from_elf(snap.elf)
    if platform_export_read(snap.elf, index) != ExportReadState.COMPLETE:
        return lambda _: False
    exported = all_export_names(index)
    return lambda symbol: symbol not in exported


def _names_another_declaration(default: str) -> bool:
    words = _WORD.findall(_PLACEHOLDER.sub(" ", default))
    return any(word not in _FIXED for word in words)


def _may_differ(before: TemplateDefaults, after: TemplateDefaults, at: int) -> bool:
    if before is None or after is None:
        return True  # not known on a side
    if at >= len(before) or at >= len(after):
        # A pack's further arguments: a pack takes no default.
        return False
    if before[at] is None or after[at] is None:
        return before[at] != after[at]
    return before[at] != after[at] or _names_another_declaration(str(before[at]))


class DefaultEvidence:
    """The recorded defaults of the templates both sides declare publicly."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        before, after = old.cxx_template_defaults, new.cxx_template_defaults
        self.known = before is not None and after is not None
        self.known = self.known and all(heads_modelled(side) for side in (old, new))
        self._unexported = _not_exported(old) if self.known else None
        self._rows: dict[str, list[tuple[TemplateDefaults, TemplateDefaults]]] = {}
        for key in (before or {}).keys() & (after or {}).keys():
            family, name = split_template_default_key(key)
            if family == "function":
                name = re.split(r"\((?!anonymous)", name, maxsplit=1)[0]
            if family in {"class", "function"}:
                assert before is not None and after is not None
                self._rows.setdefault(name, []).append((before[key], after[key]))

    def allows(self, stem: str, old_args: str, new_args: str) -> bool:
        """Whether *stem*'s two argument lists can differ by a default."""
        if not self.known:
            return True
        rows = self._rows.get(stem) or self._rows.get(stem.rpartition("::")[0])
        if not rows:
            return False  # not a template of the public headers
        lists = [
            [part.strip() for part in _split_top_level_commas(args)]
            for args in (old_args, new_args)
        ]
        differing = [i for i, (a, b) in enumerate(zip(*lists, strict=False)) if a != b]
        return any(
            _may_differ(before, after, at) for before, after in rows for at in differing
        )

    def supported(self, changes: list[Change], stems: dict[str, str]) -> list[Change]:
        """The *changes* the headers do not contradict; *stems* maps a
        symbol to its qualified callable name without template arguments.

        A copy the library never exported is no instantiation a caller could
        have linked against: each caller emits its own."""
        return [
            change
            for change in changes
            if not (self._unexported and self._unexported(change.symbol))
            and self.allows(
                stems.get(change.symbol, change.symbol),
                change.old_value or "",
                change.new_value or "",
            )
        ]
