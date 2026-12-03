"""Overlapping aggregate fields with independently changing names and order."""

from __future__ import annotations

HEADS = ("designator", "designated-initializer-list")
N5054_HEAD = "designated-only-initializer-list"
MIN_EDITION = 2020
CLIENTS = ("stable", "single", "list")
State = tuple[bool, bool]


def field_name(state: State) -> str:
    return "alpha" if state[0] else "a"


def order(state: State) -> tuple[str, str]:
    left = field_name(state)
    return ("b", left) if state[1] else (left, "b")


def header(state: State) -> str:
    fields = {field_name(state): "A", "b": "B"}
    members = " ".join(
        f"[[no_unique_address]] {fields[name]} {name};" for name in order(state)
    )
    return (
        "namespace api { struct A {}; struct B {}; "
        f"struct Packet {{ {members} int value; }}; }}\n"
        'extern "C" int anchor(const api::Packet&);\n'
    )


def client(old: State, role: str) -> str:
    fields = {
        "stable": (),
        "single": (field_name(old),),
        "list": order(old),
    }[role]
    initializers = ", ".join([*(f".{name} = {{}}" for name in fields), ".value = 7"])
    return f"constexpr api::Packet packet{{{initializers}}};\nstatic_assert(packet.value == 7);\n"


def accepts(old: State, new: State, role: str) -> bool:
    return role == "stable" or (
        old[0] == new[0] and (role == "single" or old[1] == new[1])
    )
