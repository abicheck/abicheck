"""The ``cxx_tmpl`` seed: explicit class-template instantiations behind an
umbrella header.

The layout oneDAL ships and the edit corpus did not cover: the dump is given
one umbrella header (``edit_seed.h``) that includes the header declaring the
templates (``api/box.h``), with the library's directory as the include root.
``Box`` is polymorphic, so an explicit instantiation exports its structors,
members, vtable, typeinfo and typeinfo name. ``Box<W>`` instantiates it over
a public type (part of the public contract), ``Box<detail::H>`` over a type
in an internal namespace (outside it). ``api/hidden.h`` declares a further
template the umbrella never reaches: an export instantiating it is one the
contract cannot place. Gated (``tm.gate``): only
``abiforge.operators.templates`` edits it.
"""

from __future__ import annotations

UMBRELLA_INCLUDE = "api/box.h"
HIDDEN_HEADER = "api/hidden.h"


def helper_role(name: str, parameter: str) -> tuple[str, str]:
    """Declaration and explicit instantiation of one library helper."""
    return (
        f"namespace detail {{ template<class T> struct {name} {{"
        f" static int value(T, {parameter}); }}; }}",
        f"template<class T> int detail::{name}<T>::value(T v, {parameter} n)"
        f" {{ return int(v + n); }}\ntemplate struct detail::{name}<int>;",
    )


ROLES: dict[str, tuple[str, str]] = {
    "tm.gate": ("", ""),
    "tm.types": ("struct W { int a; };\nnamespace detail { struct H { int a; }; }", ""),
    "tm.box": (
        "template <class T> struct Box {\n"
        "  Box();\n  virtual ~Box();\n  virtual int f();\n  T t;\n};",
        "template <class T> Box<T>::Box() : t() {}\n"
        "template <class T> Box<T>::~Box() {}\n"
        "template <class T> int Box<T>::f() { return 1; }",
    ),
    "tm.inst": ("", "template struct Box<W>;\ntemplate struct Box<detail::H>;"),
    "tm.hid": (
        "template <class T> struct Hid { virtual ~Hid(); virtual int g(); T t; };",
        "template <class T> Hid<T>::~Hid() {}\ntemplate <class T> int Hid<T>::g() { return 2; }",
    ),
    # Instantiations of the hidden template (none in the baseline).
    "tm.hidinst": ("", ""),
    "tm.reached": helper_role("ReachProbe", "int"),
    "tm.unreached": helper_role("UnusedProbe", "int"),
    "tm.inline": (
        "template<class T> struct ReachApi {\n"
        "  using Impl = detail::ReachProbe<T>;\n"
        "  int run(T v) const { return Impl::value(v, 2); }\n"
        "};",
        "",
    ),
    "tm.base_dtor": (
        "namespace detail { struct LifeBase { ~LifeBase(); }; }\n"
        "struct LifeDerived : detail::LifeBase {};",
        "detail::LifeBase::~LifeBase() {}",
    ),
    "tm.complete_dtor": (
        "struct LifeValue { ~LifeValue(); };",
        "LifeValue::~LifeValue() {}",
    ),
    "tm.fn": ("int tm_count(int v);", "int tm_count(int v) { return v; }"),
}

# The library exports these whatever -fvisibility the cell builds with (the
# other seeds' header pragma): "hidden" here means outside the public header.
_VIS_OPEN = "#pragma GCC visibility push(default)"
_VIS_CLOSE = "#pragma GCC visibility pop"

HEADER: tuple[str, ...] = (
    "#ifndef EDIT_SEED_TMPL_H",
    "#define EDIT_SEED_TMPL_H",
    f'#include "{UMBRELLA_INCLUDE}"',
    _VIS_OPEN,
    "@@tm.fn@@",
    _VIS_CLOSE,
    "#endif",
)

SOURCE: tuple[str, ...] = (
    '#include "edit_seed.h"',
    f'#include "{HIDDEN_HEADER}"',
    "@@tm.box@@",
    "@@tm.hid@@",
    "@@tm.inst@@",
    "@@tm.hidinst@@",
    "@@tm.reached@@",
    "@@tm.unreached@@",
    "@@tm.base_dtor@@",
    "@@tm.complete_dtor@@",
    "@@tm.fn@@",
)

EXTRA_FILES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        UMBRELLA_INCLUDE,
        (
            "#ifndef EDIT_SEED_TMPL_BOX_H",
            "#define EDIT_SEED_TMPL_BOX_H",
            _VIS_OPEN,
            "@@tm.types@@",
            "@@tm.box@@",
            "@@tm.reached@@",
            "@@tm.unreached@@",
            "@@tm.inline@@",
            "@@tm.base_dtor@@",
            "@@tm.complete_dtor@@",
            _VIS_CLOSE,
            "#endif",
        ),
    ),
    (
        HIDDEN_HEADER,
        (
            "#ifndef EDIT_SEED_TMPL_HIDDEN_H",
            "#define EDIT_SEED_TMPL_HIDDEN_H",
            f'#include "{UMBRELLA_INCLUDE}"',
            _VIS_OPEN,
            "@@tm.hid@@",
            _VIS_CLOSE,
            "#endif",
        ),
    ),
)
