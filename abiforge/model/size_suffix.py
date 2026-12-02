"""Type, value and spelling of direct C++23 size-suffixed initializers."""

from __future__ import annotations

from itertools import product

HEAD = "size-suffix"
MIN_EDITION = 2023
SUBJECT = "fixture::amount"
MANGLED = "_ZN7fixture6amountE"
TYPES = ("long", "unsigned long")
VALUES = (17, 18)
STATES = tuple(product(range(2), range(2), range(4)))
State = tuple[int, int, int]


def observation(state: State) -> tuple[str, int]:
    signedness, value, _ = state
    return TYPES[signedness], VALUES[value]


def spelling(state: State) -> str:
    signedness, _, form = state
    _, value = observation(state)
    suffixes = ("z", "Z", "z", "Z") if signedness == 0 else ("uz", "ZU", "zU", "Uz")
    numerals = (str(value), f"{value:#x}", f"{value:#b}", f"0{value:o}")
    return numerals[form] + suffixes[form]


def header(expression: str) -> str:
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline constexpr auto amount = {expression}; }}\n"
    )


def client(expected_type: str, expected_value: int) -> str:
    suffix = "ULL" if expected_type == "unsigned long" else "LL"
    return (
        '#include "api.hpp"\n'
        f"static_assert(__is_same(decltype({SUBJECT}), const {expected_type}));\n"
        f"static_assert({SUBJECT} == {expected_value}{suffix});\n"
    )


def expected_pair(
    before: tuple[str, int], after: tuple[str, int], backend: str
) -> tuple[str, list[tuple[str, str, str, str]]]:
    old_type, old_value = before
    new_type, new_value = after
    verdict = "NO_CHANGE"
    findings = []
    if old_type != new_type:
        kind = "var_type_changed"
        verdict = "BREAKING"
        spellings = ("const long", "const unsigned long")
        if backend == "castxml":
            kind = "abi_equivalent_type_changed"
            verdict = "COMPATIBLE_WITH_RISK"
            spellings = ("const long int", "const long unsigned int")
        findings.append(
            (
                kind,
                MANGLED,
                spellings[TYPES.index(old_type)],
                spellings[TYPES.index(new_type)],
            )
        )
    if old_value != new_value:
        if verdict != "BREAKING":
            verdict = "API_BREAK"
        findings.append(("constant_changed", SUBJECT, str(old_value), str(new_value)))
    return verdict, findings
