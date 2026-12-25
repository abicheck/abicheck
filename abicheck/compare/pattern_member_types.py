# SPDX-License-Identifier: Apache-2.0
"""Read the aliases in a template pattern's signature through to their types.

``model/source_name_table`` records a pattern's member as its header spells it.
``int size() const`` and ``size_type size() const`` under
``typedef int size_type;`` are one declaration ([dcl.typedef]), so the rows are
also compared with the alias names replaced.

Only an alias of a plain type name is replaced, because a qualifier in front of
an alias applies to the whole type and not to the first word of its text. An
alias of a template parameter is not replaced either: a row does not say whether
its own function is a template, so a position in the alias and the same position
in the row can be two parameters.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ..model.source_name_table import TEMPLATE_ALIAS, family_rows
from .typedef_type_identity import ARITHMETIC

#: One unqualified name that no scope, template argument list or tag surrounds.
_NAME = re.compile(r"(?<![\w:$-])(?<!struct )(?<!enum )[A-Za-z_]\w*(?![\w<-]|::)")
_PLAIN = re.compile(r"(?:::)?[A-Za-z_][\w:]*(?: [a-z]+)*")
_MAX_CHAIN = 8


class PatternAliases:
    """The aliases of one snapshot that a pattern's signature can name."""

    def __init__(self, typedefs: Mapping[str, str], table: Mapping[str, str]) -> None:
        self._targets = {**typedefs, **family_rows(table, TEMPLATE_ALIAS)}
        self._namesakes: dict[str, set[str]] = {}
        for key, target in self._targets.items():
            self._namesakes.setdefault(key.rpartition("::")[2], set()).add(target)

    def read(self, text: str, owner: str) -> str:
        """*text* with the names that *owner* can see replaced by their types."""
        for _ in range(_MAX_CHAIN):
            expanded = _NAME.sub(lambda m: self._target(m[0], owner), text)
            if expanded == text:
                break
            text = expanded
        return text

    def _target(self, name: str, owner: str) -> str:
        if name in ARITHMETIC or name not in self._namesakes:
            return name
        target = self._targets.get(f"{owner}::{name}")
        if target is None:
            # An enclosing scope or a base declares it: which one does not
            # matter while all of them agree.
            if len(self._namesakes[name]) != 1:
                return name
            (target,) = self._namesakes[name]
        words = target.split()
        plain = _PLAIN.fullmatch(target) and (len(words) == 1 or words[0] in ARITHMETIC)
        if not plain or "type-param-" in target:
            return name
        if len(words) == 1:
            return target
        kept = sorted(w for w in words if w != "int")
        return " ".join(kept)
