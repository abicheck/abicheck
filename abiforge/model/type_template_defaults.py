"""Type template-template parameters with independently selected defaults."""

from __future__ import annotations

from .simple_template_names import State

HEADS = ("type-tt-parameter", "type-tt-parameter-default")
MIN_EDITION = 2026
HOLDERS = ("FirstHolder", "SecondHolder")
DEFAULTS = ("choices::First", "choices::Second")


def header(state: State) -> str:
    first, second, form = state

    def holder(name: str, selected: int) -> str:
        template = DEFAULTS[selected].split("::")[1]
        default = (
            DEFAULTS[selected],
            f"choices::template {template}",
            f"choices /* scope */ :: {template}",
            f"choices :: template /* name */ {template}",
        )[form]
        key = ("class", "typename", "typename", "class")[form]
        return (
            f"template<template<class> {key} C = {default}> "
            f"struct {name} {{ using result = C<int>; }};\n"
        )

    return (
        'extern "C" int anchor();\n'
        "namespace choices {\n"
        "template<class T> struct First { T value; };\n"
        "template<class T> struct Second { T value; };\n"
        "struct NotATemplate {};\n"
        "}\n" + holder(HOLDERS[0], first) + holder(HOLDERS[1], second)
    )
