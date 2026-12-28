"""Edit operators of the API basis, generated from ``abiforge.model.api_basis``.

Ground truth is the edit's two outcomes (``ApiEdit.old_client`` and
``rebuilt``), which the Lean model computes and the execution oracle measures.
Every edit is visible in the public header or in the export table, so the
evidence floor is the primary ``{B,H}`` configuration.
"""

from __future__ import annotations

from collections.abc import Callable

from abiforge.model.api_basis import FAMILIES, ApiEdit, Family
from abiforge.model.config import Config, StdRange, unmet
from abiforge.model.opkit import EditOp, Roles, _set
from abiforge.model.seeds import RoleText

__all__ = ["API_BASIS_OPERATORS"]

_SINCE = {
    201402: StdRange("c++", "c++14", "ISO/IEC 14882:2014"),
    201703: StdRange("c++", "c++17", "ISO/IEC 14882:2017"),
    202002: StdRange("c++", "c++20", "ISO/IEC 14882:2020"),
    202100: StdRange("c++", "c++23", "ISO/IEC 14882:2024"),
}


def _headers(config: Config) -> str | None:
    if config.evidence != "headers":
        return "the edit is a fact of the public header"
    if config.header_backend == "gcc":
        return "the experimental native GCC backend is not judged on the API basis"
    return None


def _precondition(edit: ApiEdit) -> Callable[[Config], str | None]:
    return lambda config: _headers(config) or unmet(edit.needs, config.flags)


def _operator(family: Family, edit: ApiEdit) -> EditOp:
    fixture = family.fixtures[edit.fixture]
    role = family.role(edit.fixture)
    since = max(fixture.since, edit.since or 0)

    def text(new: str | None) -> str | None:
        return None if new is None else family.guard(new, fixture.since)

    def apply(roles: Roles) -> dict[str, RoleText]:
        new = _set(roles, role, text(edit.header), text(edit.source))
        if edit.file_text is not None:
            new |= _set(roles, family.file_role(edit.fixture), edit.file_text, None)
        return new

    low, high = edit.verdict_bounds
    return EditOp(
        edit.name,
        (
            role,
            *((family.file_role(edit.fixture),) if fixture.file else ()),
            family.gate,
        ),
        apply,
        edit.why,
        expected=frozenset(edit.kinds),
        any_of=tuple(frozenset(group) for group in edit.any_of),
        verdict_min=low,
        verdict_max=edit.verdict_max if high == "BREAKING" else high,
        touches=(
            role,
            *(() if edit.file_text is None else (family.file_role(edit.fixture),)),
        ),
        standards=(_SINCE[since],) if since in _SINCE else (),
        precondition=_precondition(edit),
        syntax=edit.syntax,
        constructs=tuple(dict.fromkeys(c.split("/")[0] for c in edit.classes)),
        edit_classes=edit.classes,
        names_size_t="size_t" in (edit.header or "") and "size_t" not in fixture.header,
    )


API_BASIS_OPERATORS: tuple[EditOp, ...] = tuple(
    _operator(family, edit) for family in FAMILIES for edit in family.edits
)
