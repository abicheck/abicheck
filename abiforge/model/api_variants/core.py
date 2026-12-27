"""One instance of an edit class, and the library pair it stands for."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import astuple, dataclass, fields

from abiforge.model.api_variants.shapes import Scope, lines, scope
from abiforge.model.api_variants.types import ALL_TYPES, VType, lang


@dataclass(frozen=True, order=True)
class Instance:
    """An edit class with a value for each factor; ``-`` where a stated rule
    says that the factor does not exist for the class."""

    cls: str
    #: The operand type, and what a retype makes of it. A row that carries the
    #: basis edit has no operand (``-``) and names that edit instead.
    type: str = "-"
    new_type: str = "-"
    position: str = "-"
    context: str = "-"
    spelling: str = "-"
    std: str = "c++17"

    @property
    def key(self) -> str:
        return ",".join(astuple(self))

    @classmethod
    def parse(cls, key: str) -> Instance:
        return cls(*key.split(","))

    @property
    def construct(self) -> str:
        return self.cls.split("/")[0]

    @property
    def edit(self) -> str:
        return self.cls.split("/")[1]

    @property
    def is_c(self) -> bool:
        return lang(self.std) == "c"

    @property
    def operand(self) -> VType:
        return ALL_TYPES[self.type]

    @property
    def new_operand(self) -> VType:
        return ALL_TYPES[self.new_type]

    @property
    def scope(self) -> Scope:
        return scope(self.context)


FACTORS = tuple(f.name for f in fields(Instance) if f.name not in ("cls", "new_type"))


@dataclass(frozen=True)
class Pair:
    """Two releases of one library and a client that uses the edited entity."""

    header: tuple[str, str]
    source: tuple[str, str]
    #: Statements of ``main`` that add to ``r``, which it prints.
    client: str
    client_decl: str = ""
    #: Each release's further installed headers, as ``(name, text)``.
    files: tuple[tuple[tuple[str, str], ...], ...] = ((), ())


#: A schema renders the instances of the classes it names.
Render = Callable[[Instance], Pair]


def includes(text: str, std: str) -> str:
    """*text* with its ``@`` requests as the includes the language needs."""
    out = []
    for line in text.split("\n"):
        if line == "@bool":
            line = "" if std == "c23" or lang(std) == "c++" else "#include <stdbool.h>"
        elif line == "@uchar":
            line = "" if lang(std) == "c++" else "#include <uchar.h>"
        out.append(line)
    text = lines(*(line for line in out if line))
    # Includes come first: the scopes below them must not hold a system header.
    found = [x for x in text.split("\n") if x.startswith("#include")]
    rest = [x for x in text.split("\n") if x and not x.startswith("#include")]
    return lines(*found, *rest) if found or rest else ""


def number(name: str, value: int) -> VType:
    """A neighbour of the operand: an ``int`` whose value no operand has."""
    return VType(name, "int {}", str(value), f"({{}} == {value})", size=4, align=4)


def total(tests: list[str]) -> str:
    """One bit of the result for each test."""
    return " + ".join(f"{1 << k} * {test}" for k, test in enumerate(tests)) or "0"
