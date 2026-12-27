"""How the ``cxx_layout`` modules state an edit."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Fixture


def edit(
    name: str,
    cls: str,
    fixture: str,
    outcome: str,
    why: str,
    text: tuple[str | None, str | None],
    kinds: str = "",
    any_of: str = "",
    verdict_max: str | None = None,
    needs: tuple[str, ...] = (),
) -> ApiEdit:
    old, rebuilt = outcome.split("/")
    return ApiEdit(
        name,
        (cls,),
        fixture,
        old,
        rebuilt,
        why,
        *text,
        kinds=tuple(kinds.split()),
        any_of=tuple(tuple(group.split("|")) for group in any_of.split()),
        verdict_max=verdict_max,
        needs=needs,
    )


def swap(f: Fixture, *pairs: tuple[str, str]) -> tuple[str | None, str | None]:
    """The fixture's text with each ``(old, new)`` applied where it occurs."""
    out = []
    for text in (f.header, f.source):
        new = text
        for old, repl in pairs:
            new = new.replace(old, repl)
        out.append(None if new == text else new)
    for old, _ in pairs:
        if old not in f.header + f.source:
            raise ValueError(f"no {old!r}")
    return out[0], out[1]
