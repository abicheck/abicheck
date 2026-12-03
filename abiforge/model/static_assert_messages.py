"""Independent dependent assertions with literal and constant-expression messages."""

from __future__ import annotations

from itertools import product

HEAD = "static_assert-message"
MIN_EDITION = 2026
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))
PROBES = (
    ("first", "fixture::First<1> first;"),
    ("second", "fixture::Second<1> second;"),
    ("sibling", "fixture::First<3> first; fixture::Second<3> second;"),
)
_FORMS = ("literal", "raw", "aggregate", "computed")
_PREAMBLE = """extern "C" int anchor();
namespace fixture {
namespace diagnostic {
struct Message {
    const char* text;
    unsigned length;
    constexpr unsigned size() const { return length; }
    constexpr const char* data() const { return text; }
};
template <unsigned Length>
constexpr Message message(const char (&text)[Length]) {
    return {text, Length - 1};
}
}
"""


def reason(probe: str, form: int) -> str:
    return f"forge {probe} {_FORMS[form]}"


def _assertion(name: str, available: bool, form: int) -> str:
    text = reason(name, form)
    messages = (
        f'"{text}"',
        f'R"({text})"',
        f'diagnostic::Message{{"{text}", {len(text)}}}',
        f'diagnostic::message("{text}")',
    )
    minimum = 1 if available else 2
    return (
        f"template <int N> struct {name.title()} {{ "
        f"static_assert(N >= {minimum}, {messages[form]}); }};\n"
    )


def header(state: State) -> str:
    first, second, form = state
    return (
        _PREAMBLE
        + _assertion("first", first, form)
        + _assertion("second", second, form)
        + "}\n"
    )
