"""Public constructor and conversion-operator witnesses for C++20 explicit(bool)."""

from __future__ import annotations

GRAMMAR_HEAD = "explicit-specifier"
MIN_EDITION = 2020
FORMS = ("constructor", "conversion")
CLIENTS = ("direct", "implicit")

USES = {
    ("constructor", "direct"): "api::Target value(7); (void)value;",
    ("constructor", "implicit"): "api::Target value = 7; (void)value;",
    (
        "conversion",
        "direct",
    ): "int value = static_cast<int>(api::Source{}); (void)value;",
    ("conversion", "implicit"): "int value = api::Source{}; (void)value;",
}

PROVIDER = """api::Target::Target(int) {}
api::Source::operator int() const { return 41; }
api::Control::operator int() const { return 17; }
int anchor() { return 42; }
"""
EXPORTS = {
    "_ZN3api6TargetC1Ei",
    "_ZN3api6TargetC2Ei",
    "_ZNK3api6SourcecviEv",
    "_ZNK3api7ControlcviEv",
    "anchor",
}


def header(explicit: bool, literal: bool) -> str:
    condition = str(explicit).lower() if literal else f"!({str(not explicit).lower()})"
    return (
        "namespace api {\n"
        f"struct Target {{ explicit({condition}) Target(int); }};\n"
        f"struct Source {{ explicit({condition}) operator int() const; }};\n"
        "struct Control { /* explicit in comment */ operator int() const; };\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


def accepts(explicit: bool, client: str) -> bool:
    return client == "direct" or not explicit
