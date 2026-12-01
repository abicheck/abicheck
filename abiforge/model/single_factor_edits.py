"""Single-factor edits and their applicable C++ editions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ParameterEdit:
    name: str
    before: str
    after: str
    grammar: str
    compatible: bool = False
    since: int = 2011
    through: int | None = None


@dataclass(frozen=True)
class HeaderEdit:
    name: str
    grammar: str
    before: str
    after: str
    client: str
    compatible: bool = False
    since: int = 2011
    through: int | None = None
    include_files: tuple[tuple[str, str], ...] = ()


def applies_in(edit: HeaderEdit | ParameterEdit, year: int) -> bool:
    """Restrict a witness to editions with both its syntax and its mapped head."""
    return edit.since <= year and (edit.through is None or year <= edit.through)
