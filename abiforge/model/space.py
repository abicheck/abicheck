"""The language space the generated edit corpus samples, and which of it is feasible.

A *point* in the space is one combination of six axes::

    construct x language x standard x config feature x build toolchain
      x consumer toolchain x evidence x edit

- **construct** (``CONSTRUCTS``): the language construct an edit operator
  changes, read off the operator's roles (``ROLE_CONSTRUCT``) or, when it needs
  a language feature, off that feature (``FEATURE_CONSTRUCT``);
- **edit** (``edit_values``): the class of the edit within its construct, as
  ``abiforge.model.edit_model`` defines it from C/C++ layout rules, not from the
  operators. The constructs ``edit_model.EDIT_MODEL`` names are split; every
  other construct has the single value ``any``. A model class no operator generates stays in the denominator and
  is listed by ``edit_classes_without_operator``;
- **language** / **standard**: ``abiforge.model.config.STANDARDS``;
- **config feature** (``CONFIG_FEATURES``): one ABI-relevant setting the cell
  turns on (``baseline`` = none of them), on either side of a rebuild;
- **build** / **consumer** toolchain: the family that builds the library and
  the one that builds its consumers (``abiforge.model.config.FAMILIES``); a
  (build, consumer) pair that cannot work is infeasible through
  ``PAIR_RULES``;
- **evidence**: ``abiforge.model.config.EVIDENCE``, with ``headers`` split by
  the backend that dumps them (``SPACE_EVIDENCE``: ``headers.castxml``,
  ``headers.clang``, ``headers.gcc``), so a header backend no cell ran shows
  as an uncovered axis value rather than vanishing from the denominator.

``infeasible(point)`` says why a point cannot be a meaningful cell (concepts
before C++20, a C++-only construct in C, ``-fabi-version`` on clang, a family
that does not target Linux ELF), or ``None``. ``cell_points`` maps one corpus
cell (operator, seed, config) onto the points it exercises. The generator
(``abiforge.run.cells.seed_conflict``) and the coverage report
(``abiforge.coverage``) both read this module, so a rule changes in one
place.

What a covered fraction of this space does NOT mean: a covered point is one
that some cell *ran*, not one where abicheck was right (that is the ChangeKind
and mismatch report). A construct's edit sub-classes are covered only where
the edit axis splits it; a construct with a single ``any`` value is covered by
any one of its operators. The axes are the corpus's
own; a dimension the corpus cannot vary (OS, architecture beyond -m32, link
order) is not in the denominator at all.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from heapq import nsmallest
from operator import getitem, itemgetter
from typing import TYPE_CHECKING, NamedTuple

from abiforge.model import edit_model as _model
from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.api_names_seed import CONSTRUCTS as API_NAME_CONSTRUCTS
from abiforge.model.binary_facts_seed import CONSTRUCTS as BINARY_FACT_CONSTRUCTS
from abiforge.model.common_seeds import (
    CONSTRUCTS as COMMON_CONSTRUCTS,
    GATES as COMMON_GATES,
)
from abiforge.model.config import (
    EVIDENCE,
    FAMILIES,
    FEATURES,
    HEADER_BACKENDS,
    STANDARDS,
    Config,
    Consumer,
    Flags,
    ResolvedConsumer,
    Standard,
    StdRange,
    in_standards,
)

if TYPE_CHECKING:
    from abiforge.model.seeds import Seed
    from abiforge.operators import EditOp

AXES: tuple[str, ...] = (
    "construct",
    "lang",
    "std",
    "config",
    "build",
    "consumer",
    "evidence",
    "edit",
)

#: The evidence axis: ``headers`` once per header backend.
# The stripped {B,H} primary configuration is a header-evidence value of its own
# (``Config.space_evidence``: ``headers.stripped.<backend>``), so each backend
# has a stripped spelling as well as the unstripped one.
SPACE_EVIDENCE: tuple[str, ...] = tuple(
    ev
    for e in EVIDENCE
    for ev in (
        [f"headers.{b}" for b in HEADER_BACKENDS]
        + [f"headers.stripped.{b}" for b in HEADER_BACKENDS]
        if e == "headers"
        else [e]
    )
)

# The corpus builds and runs Linux ELF shared libraries only.
TARGET_FAMILIES: frozenset[str] = frozenset({"gcc", "clang"})
LANGS: tuple[str, ...] = ("c", "c++")


@dataclass(frozen=True)
class Construct:
    name: str
    langs: frozenset[str]
    # The ``abiforge.model.config.FEATURES`` entry the construct needs, if any.
    feature: str | None = None


_BOTH = frozenset(LANGS)
_CXX = frozenset({"c++"})
_C = frozenset({"c"})

# Where each language feature (``config.FEATURES``) is defined, with the source
# of each end: the first standard that has it and, when a standard removed it,
# the last one that still does. The ``first`` years must equal ``FEATURES``
# (``tests/test_abiforge_standards.py`` checks that), which the feature check
# in ``EditOp.requires`` and ``has_feature`` read.
FEATURE_STANDARDS: dict[str, tuple[StdRange, ...]] = {
    "inline": (
        StdRange("c", "c99", "ISO/IEC 9899:1999 6.7.4 (function specifiers)"),
        StdRange(
            "c++",
            "c++11",
            "ISO/IEC 14882:1998 [dcl.fct.spec] (inline functions, C++98)",
        ),
    ),
    "enum_class": (
        StdRange("c++", "c++11", "ISO/IEC 14882:2011 [dcl.enum] (scoped enumerations)"),
    ),
    "enum_underlying": (
        StdRange(
            "c",
            "c23",
            "ISO/IEC 9899:2024 6.7.2.2 (fixed underlying type of an enumeration)",
        ),
        StdRange("c++", "c++11", "ISO/IEC 14882:2011 [dcl.enum] (underlying type)"),
    ),
    "deduced_return": (
        StdRange("c++", "c++14", "N3638 (return type deduction), [dcl.spec.auto]"),
    ),
    "noexcept_in_type": (
        StdRange(
            "c++", "c++17", "P0012R1 (noexcept in the type system), [except.spec]"
        ),
    ),
    "concepts": (StdRange("c++", "c++20", "P0734R0 (concepts), [temp.concept]"),),
    "coroutines": (StdRange("c++", "c++20", "P0912R5, [dcl.fct.def.coroutine]"),),
    "no_unique_address": (
        StdRange(
            "c++", "c++20", "P0840R2 ([[no_unique_address]]), [dcl.attr.nouniqueaddr]"
        ),
    ),
    "std_string": (
        StdRange(
            "c++",
            "c++11",
            "N2668 (copy-on-write made non-conforming, C++11 string layout), N3337 [string.require]",
        ),
    ),
    "restrict": (StdRange("c", "c99", "ISO/IEC 9899:1999 6.7.3.1 (restrict)"),),
    "flexible_array": (
        StdRange("c", "c99", "ISO/IEC 9899:1999 6.7.2.1 (flexible array member)"),
    ),
    "atomic": (
        StdRange("c", "c11", "ISO/IEC 9899:2011 6.7.2.4 (atomic type specifiers)"),
    ),
    "char8_t": (StdRange("c++", "c++20", "P0482R6 (char8_t), [lex.ccon]"),),
    "bit_int": (
        StdRange("c", "c23", "ISO/IEC 9899:2024 6.2.5 (bit-precise integer types)"),
    ),
}


def feature_standards(feature: str) -> tuple[StdRange, ...]:
    """The standard ranges a language feature is defined in (see ``FEATURE_STANDARDS``)."""
    return FEATURE_STANDARDS[feature]


CONSTRUCTS: tuple[Construct, ...] = (
    Construct("struct", _BOTH),
    Construct("enum", _BOTH),
    Construct("enum_fixed_underlying", _BOTH, "enum_underlying"),
    Construct("enum_class", _CXX, "enum_class"),
    Construct("typedef", _BOTH),
    Construct("function", _BOTH),
    # The C89 fixtures use __inline__, which both corpus compilers accept.
    # Operators spelling the ISO keyword still require the inline feature.
    Construct("inline_function", _BOTH),
    Construct("variable", _BOTH),
    Construct("visibility_block", _BOTH),
    Construct("class_virtual", _CXX),
    Construct("template", _CXX),
    Construct("concept", _CXX, "concepts"),
    Construct("no_unique_address", _CXX, "no_unique_address"),
    Construct("deduced_return", _CXX, "deduced_return"),
    Construct("noexcept_type", _CXX, "noexcept_in_type"),
    Construct("std_string", _CXX, "std_string"),
    Construct("restrict_pointer", _C, "restrict"),
    Construct("flexible_array", _C, "flexible_array"),
    Construct("atomic", _C, "atomic"),
    Construct("bit_int", _C, "bit_int"),
    Construct("char8_t", _CXX, "char8_t"),
    Construct("union", _BOTH),
    Construct("header_constant", _BOTH),
    Construct("deprecation", _BOTH),
    Construct("tls_variable", _BOTH),
    Construct("symbol_version", _BOTH),
    Construct("soname", _BOTH),
    Construct("link_option", _BOTH),
    Construct("compile_option", _BOTH),
    # An embedded offload image (a SYCL device image section): a binary fact.
    Construct("device_image", _BOTH),
    # A runtime component installed beside the library (a SYCL plugin).
    Construct("runtime_component", _BOTH),
    Construct("class", _CXX),
    Construct("inheritance", _CXX),
    Construct("inline_namespace", _CXX),
    Construct("abi_tag", _CXX),
    Construct("hidden_friend", _CXX),
    Construct("using_declaration", _CXX),
    # The members, callback types and names of ``edit_model_api``.
    Construct("method", _CXX),
    Construct("special_member", _CXX),
    Construct("operator_function", _CXX),
    Construct("static_member", _CXX),
    Construct("callback", _BOTH),
    Construct("anonymous_member", _BOTH),
    Construct("forward_declaration", _BOTH),
    Construct("attribute", _BOTH),
    # A type whose promise makes a function a coroutine, and an awaitable.
    Construct("coroutine", _CXX, "coroutines"),
    # What a header file offers beside its own declarations.
    Construct("header_file", _BOTH),
)
CONSTRUCT_BY_NAME: dict[str, Construct] = {c.name: c for c in CONSTRUCTS}

# Seed role -> construct. An exact role wins over its ``prefix.``; a role the
# map cannot place fails ``test_edit_corpus_space`` (a new seed role must say
# what it is).
ROLE_CONSTRUCT: dict[str, str] = {
    "struct": "struct",
    "enum.color": "enum",
    "enum.mode": "enum_class",
    "typedef": "typedef",
    "func": "function",
    "func.greet": "std_string",
    "func.name_len": "std_string",
    "var": "variable",
    "hidden": "visibility_block",
    "base": "class_virtual",
    "shape": "class_virtual",
    "buf": "template",
    "tmpl": "template",
    # c_elf
    "build.vscript": "symbol_version",
    "build.soname": "soname",
    "build.ldflags": "link_option",
    "build.cflags": "compile_option",
    "elf.sycl": "device_image",
    "elf.sycl_props": "device_image",
    "build.siblings": "runtime_component",
    "sy": "function",
    "sq": "function",
    "elf.const": "header_constant",
    "elf.union": "union",
    "elf.flags": "struct",
    "elf.buf": "struct",
    "elf.ctx": "struct",
    "elf.level": "enum",
    "elf.count_t": "typedef",
    "elf.legacy": "deprecation",
    "elf.tls": "tls_variable",
    "elf.obj": "variable",
    "elf.tab": "variable",
    "elf.k": "variable",
    "elf.al": "variable",
    "elf.banner": "variable",
    "elf": "function",
    # c_elf_alt (alt.gate admits an operator to the seed: no construct)
    "alt.obj": "variable",
    "alt.tls": "tls_variable",
    "alt.pair": "struct",
    "alt.int": "typedef",
    "alt.time": "typedef",
    "alt.inl": "inline_function",
    "alt": "function",
    # c_opaque / c_byval (entity-attributed layout edits)
    "opq.s": "struct",
    "opq.api": "function",
    "opq": "function",
    "map.gate": "function",
    "map.pressure": "struct",
    "map.data": "struct",
    "map.array": "struct",
    "map.exception": "inheritance",
    "map.method": "class_virtual",
    "bv.s": "struct",
    "bv.api": "function",
    "bv": "function",
    # c_layout (union and bit-field fragments; lf.gate admits an operator)
    "lf": "struct",
    # cxx_dialect (a rebuild under a newer standard; dl.gate admits an operator)
    "dl": "function",
    # cxx_alt
    "xa.uniq": "inline_function",
    "xa.str": "std_string",
    "xa.tv": "struct",
    "xa.leak": "struct",
    "xa.inl": "inline_function",
    "xa.tmpl": "template",
    "xa": "function",
    # cxx_more
    "x.widget": "class",
    "x.gadget": "class",
    "x.sealed": "class",
    "x.calc": "class",
    "x.plain": "class",
    "x.poly": "class_virtual",
    "x.vbase": "inheritance",
    "x.multi": "inheritance",
    "x.ns": "inline_namespace",
    "x.tagged": "abi_tag",
    "x.cmp": "hidden_friend",
    "x.tone": "enum",
    "x.shade": "enum_class",
    "x.quals": "class",
    "x.shape": "class_virtual",
    "x.ovr": "class_virtual",
    "x.defs": "class",
    "x.vnx": "class_virtual",
    "x.ctor2": "class",
    "x.vtt": "inheritance",
    "x.tailpad": "struct",
    "x.inspad": "struct",
    "x.rmpad": "struct",
    "x.helper": "function",
    "lay": "struct",
    "layb": "inheritance",
    "x": "function",
    # cxx_more: one baseline per ChangeKind operator (operators/kinds.py)
    "k.vbo": "inheritance",
    "k.vtt": "inheritance",
    "k.svg": "inheritance",
    "k.tpr": "struct",
    "k.rsv": "struct",
    "k.tvs": "typedef",
    "k.hnd": "typedef",
    "k.opq": "struct",
    "k.isa": "function",
    "k.inst": "template",
    "k.dta": "template",
    "k.ovl": "function",
    "k.inv": "inline_namespace",
    "k.exp": "function",
    "k.tag": "template",
    "k.cpo": "function",
    "k.ret": "function",
    "k.tpp": "function",
    "k.slk": "struct",
    "k.mtp": "template",
    "k.aeq": "struct",
    "k.del": "function",
    "k.ibr": "inline_function",
    "k.tvz": "class_virtual",
    "k.evd": "struct",
    "k.urt": "deduced_return",
    "k.rex": "using_declaration",
    "k.pnv": "class_virtual",
    "k.stl": "std_string",
    "k.anon": "function",
    # cxx_more: edit-class probes (abiforge/model/probes.py)
    "vt": "class_virtual",
    "en": "enum",
    "ef": "enum_fixed_underlying",
    "ec": "enum_class",
    "vr": "variable",
    "td": "typedef",
    "tp": "template",
    # cxx_lifetime and cxx_tmpl (abiforge.operators.templates)
    "life.base_dtor": "function",
    "life.complete_dtor": "function",
    "tm": "template",
    # cxx_callback (abiforge.model.callback_seed)
    "cb.overload": "function",
    "cb.wrap": "inline_function",
    # cxx_names (abiforge.operators.api_names)
    "nm": "function",
    **API_NAME_CONSTRUCTS,
    # c_facts, c_btf, c_sycl_mod (abiforge.operators.binary_facts)
    "bf": "function",
    "bt": "struct",
    "sm": "function",
    **BINARY_FACT_CONSTRUCTS,
    # c_common, c_versions, cxx_common, cxx_common_std,
    # cxx_common_body (abiforge.operators.common)
    **COMMON_CONSTRUCTS,
    # The API basis seeds (abiforge.model.api_basis)
    **{
        family.role(name): fixture.construct
        for family in API_FAMILIES
        for name, fixture in family.fixtures.items()
    },
    **{
        family.file_role(name): fixture.construct
        for family in API_FAMILIES
        for name, fixture in family.fixtures.items()
        if fixture.file
    },
    # cxx_src (abiforge.operators.source_evidence)
    "src.macro": "header_constant",
    "src.inl": "inline_function",
    "src.tmpl": "template",
    "src.vd": "class_virtual",
    "src": "function",
    # cxx_tree (abiforge.operators.source_tree)
    "tree.anon": "struct",
    "tree.pair": "struct",
    "tree.rtti": "class_virtual",
    "tree.ren": "struct",
    "tree.priv": "struct",
    "tree.privref": "struct",
    "tree": "function",
}

# Roles that only admit an operator to a seed (``Seed.gate_role``).
GATE_ROLES = frozenset(
    {
        *(family.gate for family in API_FAMILIES),
        "alt.gate",
        "xa.gate",
        "src.gate",
        "cb.gate",
        "tree.gate",
        "opq.gate",
        "bv.gate",
        "map.gate",
        "lf.gate",
        "dl.gate",
        "sy.gate",
        "sq.gate",
        "tm.gate",
        "life.gate",
        "nm.gate",
        "bf.gate",
        "bt.gate",
        "sm.gate",
        *COMMON_GATES,
    }
)

# Language feature an operator needs -> the construct it exercises.
FEATURE_CONSTRUCT: dict[str, str] = {
    # ISO inline edits map here even though GNU __inline__ widens coverage.
    "inline": "inline_function",
    **{c.feature: c.name for c in CONSTRUCTS if c.feature is not None},
}


def role_construct(role: str) -> str:
    if role in ROLE_CONSTRUCT:
        return ROLE_CONSTRUCT[role]
    prefix = role.split(".", 1)[0]
    if prefix in ROLE_CONSTRUCT:
        return ROLE_CONSTRUCT[prefix]
    raise KeyError(f"seed role {role!r} has no construct in ROLE_CONSTRUCT")


def op_constructs(op: EditOp) -> tuple[str, ...]:
    """The constructs *op* exercises: as declared (``EditOp.constructs``, which
    also names a carrier operator's real construct), else its features', else
    its roles'."""
    if op.constructs:
        names = list(op.constructs)
    elif op.features:
        names = [FEATURE_CONSTRUCT[f] for f in op.features]
    else:
        names = [role_construct(r) for r in op.roles if r not in GATE_ROLES]
    return tuple(dict.fromkeys(names))


# --- edit sub-classes -------------------------------------------------------
#
# A construct says what an edit touches, not how. The classes an edit can
# fall into are defined by ``abiforge.model.edit_model`` from C/C++ layout rules,
# independently of the operators: every class there is a value of the edit
# axis, and so enters the denominator, whether or not an operator generates
# it. ``formal/EXPERIMENTS.md`` (E4) shows why a single representative per
# construct is unsound: the same edit can be absorbed or not depending on the
# layout it lands in.
#
# Each operator of a split construct declares the class it generates in
# ``EditOp.edit_classes`` (``"<construct>/<class>"``); the model above stays the
# only source of class names, and ``tests/test_edit_corpus_edit_axis.py``
# checks every declaration names one and every split construct is covered.

ANY_EDIT = _model.ANY_EDIT


def edit_values(construct: str) -> tuple[str, ...]:
    """The edit classes a construct's points are split into: the model's."""
    return _model.model_classes(construct)


def _registry() -> tuple[EditOp, ...]:
    """The operator registry. Imported on use: the operators import ``EditOp``,
    which imports this module, so a module-level import would be a cycle."""
    from abiforge.operators import OPERATORS

    return OPERATORS


def edit_class(op: EditOp, construct: str) -> str:
    """The edit class *op* exercises under *construct*: its ``EditOp.edit_classes``
    entry for that construct, or ``any`` when the construct is not split.

    Raises ``KeyError`` for an operator of a split construct that declares no
    class for it (``test_edit_corpus_edit_axis`` checks that none does).
    """
    if construct not in _model.EDIT_MODEL:
        return ANY_EDIT
    prefix = f"{construct}/"
    for entry in op.edit_classes:
        if entry.startswith(prefix):
            return entry[len(prefix) :]
    raise KeyError(
        f"operator {op.name!r} edits {construct!r} but has no edit class "
        "(EditOp.edit_classes)"
    )


def edit_classes_without_operator() -> tuple[str, ...]:
    """Model classes (``construct/class``) no operator generates: the gaps."""
    mapped = {
        tuple(entry.split("/", 1)) for op in _registry() for entry in op.edit_classes
    }
    return tuple(
        c.id for c in _model.all_model_classes() if (c.construct, c.name) not in mapped
    )


def edit_class_report() -> dict[str, dict[str, list[str]]]:
    """Per split construct, each model class and the operators that generate it
    (an empty list is a gap)."""
    registry = _registry()
    return {
        con: {
            c.name: sorted(
                op.name for op in registry if f"{con}/{c.name}" in op.edit_classes
            )
            for c in classes
        }
        for con, classes in _model.EDIT_MODEL.items()
    }


# --- config features --------------------------------------------------------


@dataclass(frozen=True)
class ConfigFeature:
    name: str
    on: Callable[[Flags], bool]
    # Why the feature cannot apply to (lang, family), or None.
    gate: Callable[[str, str], str | None] = lambda _lang, _family: None


def _cxx_only(lang: str, _family: str) -> str | None:
    return None if lang == "c++" else "_GLIBCXX_USE_CXX11_ABI is a libstdc++ C++ macro"


def _gcc_only(_lang: str, family: str) -> str | None:
    return None if family == "gcc" else "-fabi-version is a gcc flag"


# One entry per ABI-relevant setting a cell can turn on, on either side.
CONFIG_FEATURES: tuple[ConfigFeature, ...] = (
    ConfigFeature("O2", lambda f: f.opt == "O2"),
    ConfigFeature("hidden_visibility", lambda f: f.visibility == "hidden"),
    ConfigFeature("m32", lambda f: f.bits == 32),
    ConfigFeature("short_enums", lambda f: f.short_enums),
    ConfigFeature("packed", lambda f: f.pack is not None),
    ConfigFeature("cxx11_abi_0", lambda f: f.cxx11_abi == 0, _cxx_only),
    ConfigFeature("fabi_version", lambda f: f.abi_version is not None, _gcc_only),
)
# A setting of the consumer rather than of the flags: consumer flags that
# differ from the producer's. (The consumer's toolchain is its own axis.)
CONSUMER_FEATURES: tuple[str, ...] = ("consumer_flags",)
CONFIG_AXIS: tuple[str, ...] = (
    "baseline",
    *(f.name for f in CONFIG_FEATURES),
    *CONSUMER_FEATURES,
)
_FEATURE_BY_NAME = {f.name: f for f in CONFIG_FEATURES}

# Constructs a config feature cannot be combined with, and why. The generator
# refuses these cells (``abiforge.run.cells.seed_conflict`` and ``pair_blocked``
# call ``seed_flags_conflict``).
CONSTRUCT_CONFIG_CONFLICTS: dict[tuple[str, str], str] = {
    ("std_string", "packed"): (
        "-fpack-struct makes std::string incompatible with the installed libstdc++"
    ),
    ("std_string", "short_enums"): (
        "-fshort-enums makes std::string incompatible with the installed libstdc++"
    ),
}


def config_features(
    config: Config,
    new_flags: Flags | None = None,
    consumer: ResolvedConsumer | None = None,
) -> tuple[str, ...]:
    """The config features a cell turns on: on the build (either side of a
    rebuild) or on *consumer* (every consumer of the build when None)."""
    consumers = (consumer,) if consumer is not None else config.consumer_set
    sides = [config.flags, *(c.flags for c in consumers)]
    if new_flags is not None:
        sides.append(new_flags)
    out = [f.name for f in CONFIG_FEATURES if any(f.on(s) for s in sides)]
    # Flags differing from what that consumer's family would build the seed with.
    if any(
        c.flags != config.resolve(Consumer(toolchain=c.toolchain)).flags
        for c in consumers
    ):
        out.append("consumer_flags")
    return tuple(out) or ("baseline",)


# --- points -----------------------------------------------------------------


class Point(NamedTuple):
    """One cell of the space. A tuple, in ``AXES`` order: a report builds over a
    million of them."""

    construct: str
    lang: str
    std: str
    config: str
    build: str
    consumer: str
    evidence: str
    # The edit sub-class (``edit_values``); ``any`` for constructs not split.
    edit: str = ANY_EDIT

    def axis(self, name: str) -> str:
        return str(getattr(self, name))

    @property
    def id(self) -> str:
        return "/".join(self)


_STD_BY_NAME: dict[str, Standard] = {s.name: s for s in STANDARDS}


# (build, consumer) pairs that cannot work, whatever the edit: each rule
# returns why, or None. The toolchain axes (C++ standard library, dual ABI,
# word size, a consumer standard lacking a feature) plug their pair rules in
# here, so the generator and the report agree on what is feasible.
PAIR_RULES: tuple[Callable[[Point], str | None], ...] = ()


def infeasible(p: Point) -> str | None:
    """Why *p* cannot be a meaningful corpus cell, or ``None`` when it can."""
    std = _STD_BY_NAME[p.std]
    if std.lang != p.lang:
        return f"{p.std} is not a {p.lang} standard"
    for side in (p.build, p.consumer):
        if side not in TARGET_FAMILIES:
            return f"{side} does not target Linux ELF, the corpus's only platform"
    for rule in PAIR_RULES:
        if (why := rule(p)) is not None:
            return why
    con = CONSTRUCT_BY_NAME[p.construct]
    if p.lang not in con.langs:
        return f"{p.construct} is not a {p.lang} construct"
    if con.feature is not None and not in_standards(
        feature_standards(con.feature), std
    ):
        return f"{p.construct} needs {con.feature}, which {p.std} lacks"
    feat = _FEATURE_BY_NAME.get(p.config)
    if feat is not None and (why := feat.gate(p.lang, p.build)):
        return why
    if (why := CONSTRUCT_CONFIG_CONFLICTS.get((p.construct, p.config))) is not None:
        return why
    if p.edit not in edit_values(p.construct):
        return f"{p.edit} is not an edit sub-class of {p.construct}"
    langs = _model.edit_langs(p.construct, p.edit)
    if langs is not None and p.lang not in langs:
        return f"{p.construct}/{p.edit} has no {p.lang} spelling"
    return None


def all_points() -> Iterator[Point]:
    for con in CONSTRUCTS:
        for std in STANDARDS:
            for cfg in CONFIG_AXIS:
                for build in FAMILIES:
                    for consumer in FAMILIES:
                        for ev in SPACE_EVIDENCE:
                            for edit in edit_values(con.name):
                                yield Point(
                                    con.name,
                                    std.lang,
                                    std.name,
                                    cfg,
                                    build,
                                    consumer,
                                    ev,
                                    edit,
                                )


def feasible_points() -> frozenset[Point]:
    return frozenset(p for p in all_points() if infeasible(p) is None)


def cell_points(
    op: EditOp, config: Config, ran_consumers: frozenset[str] = frozenset()
) -> tuple[Point, ...]:
    """The points one corpus cell exercises: its constructs x its config
    features, once per (build, consumer) pair that ran (``ran_consumers``, by
    ``ResolvedConsumer.id``). An allow-list: a pair that was infeasible or
    unavailable, or a cell with no execution evidence at all (a non-ELF host,
    no oracle), exercises nothing."""
    new = op.new_flags(config.flags) if op.rebuild is not None else None
    points = (
        Point(
            con,
            config.lang,
            config.std.name,
            cfg,
            config.producer.family,
            c.toolchain.family,
            config.space_evidence,
            edit_class(op, con),
        )
        for c in config.consumer_set
        if c.id in ran_consumers
        for con in op_constructs(op)
        for cfg in config_features(config, new, c)
    )
    return tuple(dict.fromkeys(points))


def seed_constructs(seed: Seed, op: EditOp | None = None) -> tuple[str, ...]:
    """Every construct the translation units of a cell contain.

    The seed's baseline contributes the roles it actually spells (a role
    whose baseline text is empty, filled only by an operator, contains
    nothing); *op*, when given, adds what the edit introduces, since the new
    side is built and consumed too.
    """
    names = [role_construct(r) for r, (h, c) in seed.roles.items() if h or c]
    if op is not None:
        names.extend(op_constructs(op))
    return tuple(dict.fromkeys(names))


#: Containers whose node handling libstdc++ keeps in its own binary.
_NODE_CONTAINER = re.compile(r"\bstd::(?:multi)?(?:map|set)\b|\bstd::list\b")


def uses_containers(seed: Seed) -> bool:
    """Whether *seed*'s own code uses a node-based standard container."""
    return _spells(seed, _NODE_CONTAINER)


#: A class whose only declared copy or move is ``C(const C &) = delete;``, with
#: a function that takes or returns it by value.
_ONLY_DELETED_COPIES = re.compile(
    r"\b(\w+)\(const \1 &\) = delete;(?!.*\b\1\(\1 &&)"
    r"(?=.*(?:^\1 \w+\(|[(,]\s*\1(?: \w+)?[,)]))",
    re.S | re.M,
)


def _older_class_rule(flags: Flags) -> bool:
    """Whether *flags* select the rule gcc had before -fabi-version=12 (0 is the
    newest version)."""
    return flags.abi_version is not None and 0 < flags.abi_version < 12


def _spells(seed: Seed, pattern: re.Pattern[str]) -> bool:
    texts = [*seed.header_template, *seed.source_template]
    texts += [text for pair in seed.roles.values() for text in pair]
    return any(pattern.search(text) for text in texts)


def seed_flags_conflict(
    seed: Seed, flags: Flags, op: EditOp | None = None
) -> str | None:
    """Why a cell of *seed* (edited by *op*) cannot be built or consumed under *flags*.

    The rule is a property of what the translation units contain: one that
    uses ``std::string`` anywhere, in the baseline or through the edit,
    cannot be built with a flag that breaks the installed libstdc++'s layout,
    even when the edited role is a plain function. The generator applies it
    to the build and to every consumer.
    """
    feats = [f.name for f in CONFIG_FEATURES if f.on(flags)]
    for con in seed_constructs(seed, op):
        for cfg in feats:
            why = CONSTRUCT_CONFIG_CONFLICTS.get((con, cfg))
            if why is not None:
                return why
    if flags.pack is not None and uses_containers(seed):
        return (
            "-fpack-struct moves the members of a standard container's nodes, "
            "which the installed libstdc++ links at their own offsets"
        )
    return None


def consumer_conflict(
    seed: Seed, config: Config, consumer: ResolvedConsumer, op: EditOp | None = None
) -> str | None:
    """Why *consumer* cannot use the library of *config* whatever the edit."""
    ours, theirs = config.flags, consumer.flags
    packed = ours.pack is not None or theirs.pack is not None
    enums = _spells(seed, re.compile(r"\benum\b")) or any(
        c.startswith("enum") for c in seed_constructs(seed, op)
    )
    if packed and enums and ours.short_enums != theirs.short_enums:
        return (
            "the library and the consumer give an enum different sizes, and "
            "-fpack-struct leaves no padding to absorb the difference"
        )
    # No standard before C++17 returns a class that has only deleted copies.
    if (
        min(config.std.year, consumer.std.year) >= 2017
        and _older_class_rule(ours) != _older_class_rule(theirs)
        and _spells(seed, _ONLY_DELETED_COPIES)
    ):
        return (
            "gcc passes a class whose copies are all deleted in registers up to "
            "-fabi-version=11, and by address from version 12 on, as clang does"
        )
    if (
        theirs.bits == 32
        and "coroutine" in seed_constructs(seed, op)
        and min(config.std.year, consumer.std.year) >= FEATURES["coroutines"]["c++"]
        and (config.producer.family == "gcc") != (consumer.toolchain.family == "gcc")
    ):
        return (
            "gcc and clang place a coroutine's promise at different offsets of "
            "its frame on i386"
        )
    return None


# --- the report -------------------------------------------------------------


def _counts(
    points: Collection[Point],
) -> tuple[dict[str, Counter[str]], Counter[tuple[str, str]]]:
    by_axis = {axis: Counter(map(itemgetter(i), points)) for i, axis in enumerate(AXES)}
    construct_edit = itemgetter(AXES.index("construct"), AXES.index("edit"))
    return by_axis, Counter(map(construct_edit, points))


class CoverageSpace:
    """A report's shared denominator under the current feasibility rules."""

    def __init__(self) -> None:
        self._total = 0
        self._feasible: set[Point] = set()
        for point in all_points():
            self._total += 1
            if infeasible(point) is None:
                self._feasible.add(point)
        self._by_axis, self._by_edit = _counts(self._feasible)

    def coverage(self, covered: Iterable[Point], top: int = 20) -> dict[str, object]:
        """Count covered points and rank the least covered regions first."""
        got = set(covered)
        impossible = sorted(p.id for p in got - self._feasible)
        got &= self._feasible
        axes, edits = _counts(got)
        ratios = {
            axis: {
                value: axes[axis][value] / count for value, count in feasible.items()
            }
            for axis, feasible in self._by_axis.items()
        }

        by_position = [ratios[a] for a in AXES]

        def rank(p: Point) -> tuple[float, Point]:
            return sum(map(getitem, by_position, p)), p

        gaps = self._feasible.difference(got) if top else ()
        ranked = (
            nsmallest(top, gaps, key=rank) if top >= 0 else sorted(gaps, key=rank)[:top]
        )
        return {
            "feasible": len(self._feasible),
            "covered": len(got),
            "total": self._total,
            "per_axis": {
                axis: {
                    value: {"covered": axes[axis][value], "feasible": count}
                    for value, count in sorted(feasible.items())
                }
                for axis, feasible in self._by_axis.items()
            },
            "top_uncovered": [p.id for p in ranked],
            "covered_but_infeasible": impossible,
            "edit_classes": {
                con: {
                    cls: {
                        "operators": ops,
                        "covered": edits[con, cls],
                        "feasible": self._by_edit[con, cls],
                    }
                    for cls, ops in classes.items()
                }
                for con, classes in edit_class_report().items()
            },
            "edit_classes_without_operator": list(edit_classes_without_operator()),
        }


def coverage(covered: Iterable[Point], top: int = 20) -> dict[str, object]:
    """Covered against the current feasible space."""
    return CoverageSpace().coverage(covered, top)


def point_from_id(ident: str) -> Point:
    parts = ident.split("/")
    if len(parts) == len(AXES) - 1:
        # A pre-edit-axis record cannot be mapped: `any` is infeasible for a
        # struct, so guessing it would report covered-but-infeasible points.
        raise ValueError(
            f"point id {ident!r} predates the edit axis; re-record the coverage"
        )
    if len(parts) != len(AXES):
        raise ValueError(f"not a space point id: {ident!r}")
    return Point(*parts)


__all__ = [
    "ANY_EDIT",
    "AXES",
    "CONFIG_AXIS",
    "CONSTRUCTS",
    "Point",
    "edit_class",
    "edit_class_report",
    "edit_classes_without_operator",
    "edit_values",
    "SPACE_EVIDENCE",
    "all_points",
    "cell_points",
    "config_features",
    "seed_flags_conflict",
    "consumer_conflict",
    "uses_containers",
    "seed_constructs",
    "coverage",
    "feasible_points",
    "infeasible",
    "op_constructs",
    "point_from_id",
]
