"""Qualified template-template arguments with independently selected identities."""

from __future__ import annotations

from .simple_template_names import State

HEAD = "template-argument-name"
MIN_EDITION = 2026
TYPES = ("Choice<impl::First>", "Choice<impl::Second>")

_DECLARATIONS = """namespace impl {
template<class T> struct First { int value; };
template<class T> struct Second { long value; };
}
namespace lookup = impl;
using impl::First;
using impl::Second;
template<class T> using Alias = impl::First<T>;
template<template<class> class Policy> struct Choice { Policy<int> value; };
struct PublicChoices {
    Choice<impl::First> first;
    Choice<impl::Second> second;
    Choice<Alias> alias;
};
static_assert(sizeof(Choice<Alias>) == sizeof(Choice<impl::First>));
"""


def header(state: State, *, alias_control: bool = False) -> str:
    first, second, form = state
    prefix = ("impl::", "lookup::", "", "impl::template ")[form]
    names = ("First", "Second")
    left = "Alias" if alias_control else prefix + names[first]
    right = prefix + names[second]
    return (
        _DECLARATIONS
        + f"Choice<{left}> first() {{ return {{}}; }}\n"
        + f"Choice<{right}> second() {{ return {{}}; }}\n"
    )
