# SPDX-License-Identifier: Apache-2.0
"""[temp.explicit]. Only the DSO defines take, so clients import it."""

from __future__ import annotations

from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.shapes import operand

EDITS = ("instantiation_added", "instantiation_dropped")


def pair(inst: Instance) -> Pair:
    if inst.edit not in EDITS or inst.context == "extern_c" or inst.is_c:
        raise ValueError(inst.key)
    dropping = inst.edit == "instantiation_dropped"
    t = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    scope = inst.scope
    nested = inst.context == "class_template"
    outer = "VHostOf<X>::" if nested else scope.inner
    decl = "template<class T, int I> struct VPool { static int take(T x); };"
    definition = (
        ("template<class X> " if nested else "")
        + f"template<class T, int I> int {outer}VPool<T,I>::take(T x)"
        + f" {{ return {t.test('x')} + I; }}"
    )
    pools = [f"{scope.path}VPool<{t.unit}, {i}>" for i in (0, 1)]

    def side(new: bool) -> tuple[str, str]:
        # Drop only a definition. Retain the promise in the installed header.
        declared = (0, 1) if dropping or new else (0,)
        defined = (1,) if dropping and new else declared
        header = [includes(t.header, inst.std), scope.wrap(decl)]
        source = [t.defs, definition]
        for i in declared:
            header.append(f"extern template struct {pools[i]};")
        for i in defined:
            source.append(f"template struct {pools[i]};")
        return "\n".join(header), "\n".join(source)

    a, b = side(False), side(True)
    client = f"r += {pools[0]}::take({t.value});"
    return Pair((a[0], b[0]), (a[1], b[1]), client, t.defs)
