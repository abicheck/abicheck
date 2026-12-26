# SPDX-License-Identifier: Apache-2.0
"""A header's parameter spelling read against the type its mangled name encodes.

The encoded side is what ``c++filt`` prints. Each negative case is a different
type that one careless rule would accept. The compiled counterpart of the whole
class is ``tests/test_sycl_surface_goal.py``.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare.implicit_member_surface import drop_orphan_implicit_members
from abicheck.compare.template_instance_absence import TemplateInstanceAbsence
from abicheck.compare.template_pattern_arity import (
    ArityEvidence,
    collect_arity_observations,
)
from abicheck.compare.typedef_respelling import (
    all_respelled,
    elided_default_templates,
    encodes_result,
    template_like,
)
from abicheck.compare.uninstantiated_records import (
    spelling_key,
    uninstantiated,
    unmeasured_pair_changes,
)
from abicheck.idioms import _is_pointer
from abicheck.model import AbiSnapshot, Function
from abicheck.model.encoded_type_match import SpellingMatch, spelling_match
from abicheck.model.entities import RecordType
from abicheck.model.fact import Fact
from abicheck.model.source_graph import GraphEdge, GraphNode, SourceGraphSummary
from abicheck.model.special_member_identity import (
    resolve_special_member_linker_names,
    split_demangled_signature,
)
from abicheck.model.vocabulary import ScopeOrigin, Visibility
from tests.test_special_member_identity import needs_demangler

BUFFER = (
    "sycl::_V1::buffer<float, 1, sycl::_V1::detail::aligned_allocator<float>, void>"
)
VEC = "sycl::_V1::vec<float, 4>"
FN = f"void (*)({VEC} const&)"
HOOK = "std::function<void (sycl::_V1::exception_list)>"


@pytest.mark.parametrize(
    ("spelled", "encoded"),
    [
        ("sycl::buffer<float> &", f"{BUFFER}&"),
        ("sycl::buffer<float, 1> &", f"{BUFFER}&"),
        ("const sycl::vec<float, 4> &", f"{VEC} const&"),
        ("sycl::vec<float, 4> const &", f"{VEC} const&"),
        ("const ::sycl::vec<float, 4> &", f"{VEC} const&"),
        ("const Box<sycl::buffer<float>> &", f"Box<{BUFFER} > const&"),
        ("const ::Box<sycl::buffer<float, 1>> &", f"Box<{BUFFER} > const&"),
        ("sycl::vec<float, 4> *const *", f"{VEC}* const*"),
        ("const sycl::vec<float, 4>", VEC),  # a parameter's own const is dropped
        ("const function<void (sycl::exception_list)>&", f"{HOOK} const&"),
        ("std::function<void(sycl::exception_list)> const &", f"{HOOK} const&"),
        ("function<vec<float, 4> (int, int)>", f"std::function<{VEC} (int, int)>"),
        ("function<int (void)>", "std::function<int ()>"),
        (f"function<void (const {HOOK}&)>", f"std::function<void ({HOOK} const&)>"),
        ("function<void (void (*)(int))>", "std::function<void (void (*)(int))>"),
    ],
)
def test_one_type_is_named(spelled: str, encoded: str) -> None:
    assert spelling_match(spelled, encoded) is SpellingMatch.NAMED


@pytest.mark.parametrize(
    ("spelled", "encoded"),
    [
        ("sycl::buffer<double> &", f"{BUFFER}&"),
        ("sycl::buffer<float, 2> &", f"{BUFFER}&"),
        ("sycl::buffer<float> *", f"{BUFFER}&"),
        ("const sycl::buffer<float> &", f"{BUFFER}&"),
        ("sycl::vec<float, 4> *const *", f"{VEC}**"),
        ("sycl::vec<double, 4>", VEC),
        ("sycl::vec<float, 4, 5>", VEC),
        ("sycl::marray<float, 4>", VEC),
        ("const ::Box<sycl::buffer<double>> &", f"Box<{BUFFER} > const&"),
        ("function<int (sycl::exception_list)>", HOOK),
        ("function<void (sycl::exception_list, int)>", HOOK),
        ("function<void (sycl::exception_list&)>", HOOK),
        ("function<void ()>", HOOK),
        ("function<void (*)(sycl::exception_list)>", HOOK),
        ("function<void>", HOOK),
    ],
)
def test_another_type_is_not(spelled: str, encoded: str) -> None:
    assert spelling_match(spelled, encoded) not in (
        SpellingMatch.NAMED,
        SpellingMatch.CONSTANT,
    )


@pytest.mark.parametrize("spelled", ["Foo", "Foo *", "Foo &", "const Foo", "x::Bar"])
@pytest.mark.parametrize("encoded", ["Bar", "Bar*", "4", "(mode)4", "y::Bar"])
def test_an_argument_with_another_name_does_not_identify_the_type(
    spelled: str, encoded: str
) -> None:
    """Only a plain name can be a constant, and only for an encoded value."""
    match = spelling_match(f"Box<{spelled}>", f"Box<{encoded}>")
    constant = spelled in ("Foo", "x::Bar") and "4" in encoded
    if (spelled, encoded) == ("x::Bar", "Bar"):
        constant = False
    assert (match is SpellingMatch.CONSTANT) is constant
    assert match is not SpellingMatch.NAMED


@pytest.mark.parametrize(
    ("spelled", "encoded"),
    [
        ("a::Box<int> &", "b::Box<int>&"),
        ("Outer<int>::In &", "Outer<double>::In&"),
        ("Outer<Foo>::In &", "Outer<Bar>::In&"),
    ],
)
def test_another_scope_does_not_identify_the_type(spelled: str, encoded: str) -> None:
    assert spelling_match(spelled, encoded) in (None, SpellingMatch.TEMPLATE)


@pytest.mark.parametrize(
    ("spelling", "answer"),
    [("Box<int> &", True), ("float4", True), ("int", False), ("const char *", False)],
)
def test_only_a_template_or_a_user_type_can_be_respelled(
    spelling: str, answer: bool
) -> None:
    assert template_like(spelling) is answer


@needs_demangler
@pytest.mark.parametrize(
    ("others", "paired"),
    [
        ((), True),
        (("const S&", "S&&"), True),  # the class itself is no alias
        (("int",), True),
        (("const Pair&",), False),  # an alias of Box<float, 2>
        (("const Box<Real>&",), False),
        (("const Box<float,2>&",), False),  # the export's own declaration
        (("const Box<float,opts::S>&",), False),  # a constant, not the class
        (("const Box<float,S>&",), False),
        (("const opts::S&",), False),  # an alias in another scope
        (("const class ::S&",), True),
    ],
)
def test_an_elided_constructor_argument_needs_the_only_candidate(
    others: tuple[str, ...], paired: bool
) -> None:
    """``Box<float>`` alone does not say whether its default is 1 or 2."""
    keys = [f"__abicheck_ctor__S({p})" for p in ("const Box<float>&", *others)]
    declared = [Function("S", key, "void") for key in keys]
    exports = ["_ZN1SC1ERK3BoxIfLi2EE", "_ZN1SC2ERK3BoxIfLi2EE"]
    assert (0 in resolve_special_member_linker_names(declared, exports)) is paired


@needs_demangler
def test_a_constructor_is_not_paired_with_another_overloads_export() -> None:
    declared = [Function("S", "__abicheck_ctor__S(const Box<Foo>&)", "void")]
    exports = ["_ZN1SC1ERK3BoxI3BarE", "_ZN1SC2ERK3BoxI3BarE"]
    assert not resolve_special_member_linker_names(declared, exports)
    declared = [Function("S", "__abicheck_ctor__S(const Box<Bar>&)", "void")]
    assert resolve_special_member_linker_names(declared, exports)


@needs_demangler
def test_an_elided_default_is_not_a_mandatory_parameter() -> None:
    symbol = "_Z4takeR3BoxIfLi1EE"

    def side(spelling: str) -> list[Function]:
        from abicheck.model import Param

        return [Function("take", symbol, "void", params=[Param("b", spelling)])]

    assert elided_default_templates(side("Box<float> &"), side("Box<float, 1> &")) == {
        ("Box",)
    }
    assert not elided_default_templates(side("Box<float> &"), side("Box<double, 1> &"))


@pytest.mark.parametrize(
    ("scopes", "stem", "count"),
    [
        (("_V1", "_V2"), "sdk::_V1::item", 1),
        (("_V1", "_V2"), "sdk::_V2::item", 2),
        (("_V1", "_V2"), "sdk::item", None),  # either one
        (("_V2",), "sdk::item", 2),
        (("_V2",), "sdk::_V1::item", 2),  # the namespace was bumped
        (("_V1", "_V2"), "other::item", None),
    ],
)
def test_a_template_has_the_count_of_its_own_inline_namespace(
    scopes: tuple[str, ...], stem: str, count: int | None
) -> None:
    nodes = [
        (
            f"template_decl://sdk::{scope}::item",
            "template_decl",
            {"defined": True, "min_args": int(scope[-1])},
        )
        for scope in scopes
    ]
    for order in itertools.permutations(nodes):
        record = RecordType("item<1>", "class", qualified_name=f"{stem}<1>")
        snapshot = _snapshot(record, surface_graph=_graph(*order))
        kinds = collect_arity_observations(snapshot, []).arities[stem]
        expected = set() if count is None else {count}
        assert set(kinds.get(ArityEvidence.EXACT_PATTERN, ())) == expected


def _snapshot(record: RecordType, **facts: object) -> AbiSnapshot:
    snapshot = AbiSnapshot(library="l", version="1", **facts)  # type: ignore[arg-type]
    snapshot.declarations.types = [record]
    return snapshot


def _record(origin: ScopeOrigin, *, opaque: bool) -> RecordType:
    return RecordType(
        "item<1>",
        "class",
        is_opaque=opaque,
        qualified_name="sdk::_V1::item<1>",
        origin=origin,
    )


def _graph(*nodes: tuple[str, str, dict[str, object]]) -> SourceGraphSummary:
    graph = SourceGraphSummary()
    for node_id, kind, attrs in nodes:
        label = node_id.partition("://")[2]
        graph.add_node(GraphNode(id=node_id, kind=kind, label=label, attrs=attrs))
    return graph


DECLARED = ("template_decl://sdk::_V1::item", "template_decl", {})
DEFINED = (
    "template_decl://sdk::_V1::item",
    "template_decl",
    {"defined": True, "min_args": 1},
)
IMPLICIT = (
    "template_instantiation://sdk::_V1::item<2>",
    "template_instantiation",
    {"instantiated_from": "primary"},
)
EXPLICIT = ("template_instantiation://sdk::_V1::item<3>", "template_instantiation", {})


@pytest.mark.parametrize("origin", list(ScopeOrigin))
@pytest.mark.parametrize(
    ("nodes", "public", "defined"),
    [
        ((), None, False),
        ((), {}, False),
        ((), {"sdk::_V1::item": True}, True),
        ((DECLARED,), {}, False),
        ((DEFINED,), {}, True),
        ((DECLARED, IMPLICIT), {}, True),
        # An explicit specialization does not define its template.
        ((DECLARED, EXPLICIT), {}, False),
        ((DECLARED, EXPLICIT, IMPLICIT), {}, True),
    ],
)
def test_an_incomplete_specialization_is_unmeasured_only_if_its_template_is_defined(
    origin: ScopeOrigin,
    nodes: tuple[tuple[str, str, dict[str, object]], ...],
    public: dict[str, bool] | None,
    defined: bool,
) -> None:
    """A template that is only declared stays opaque: ``type_became_opaque``.

    A snapshot lists only the library's own templates, so a system header's
    specialization is unmeasured whatever the listing says."""
    record = _record(origin, opaque=True)
    graph = _graph(*nodes) if nodes else None
    snapshot = _snapshot(record, class_template_defined=public, surface_graph=graph)
    unmeasured = defined or origin is ScopeOrigin.SYSTEM_HEADER
    assert uninstantiated(snapshot, record, _snapshot(record)) is unmeasured


@pytest.mark.parametrize(
    ("spelling", "key"),
    [
        ("Acc<float, 1, n::mode(4)>", "Acc<float,1,4>"),
        ("Acc<float, 1, (n::mode)4>", "Acc<float,1,4>"),
        ("Acc<float, 1, 4>", "Acc<float,1,4>"),
        ("Acc<mode(-1), mode(2), Box<mode(3)>>", "Acc<-1,2,Box<3>>"),
        # Not constants: a function type and an array of pointers.
        ("Acc<void (int)>", "Acc<void(int)>"),
        ("Acc<int *[4]>", "Acc<int*[4]>"),
    ],
)
def test_an_enumeration_argument_is_keyed_by_its_value(spelling: str, key: str) -> None:
    assert spelling_key(spelling) == key


@pytest.mark.parametrize("here", [True, False])
@pytest.mark.parametrize("there", ["#T *", "#T &", None])
def test_a_partial_specialization_is_the_one_the_other_side_instantiates(
    here: bool, there: str | None
) -> None:
    """``std::function``: only a partial specialization has a body."""
    pattern = "template_decl://sdk::_V1::item"
    own = _graph(
        (pattern, "template_decl", {}),
        (f"{pattern}#T *", "template_decl", {"defined": True} if here else {}),
    )
    name = "template_instantiation://sdk::_V1::item<1>"
    origin = {"instantiated_from": "partial"} if there else {}
    other = _graph((name, "template_instantiation", origin))
    other.add_edge(
        GraphEdge(name, f"{pattern}{there or ''}", "DECL_INSTANTIATES_TEMPLATE")
    )
    record = _record(ScopeOrigin.UNKNOWN, opaque=True)
    snapshot = _snapshot(record, class_template_defined={}, surface_graph=own)
    peer = _snapshot(record, class_template_defined={}, surface_graph=other)
    assert uninstantiated(snapshot, record, peer) is (here and there == "#T *")


@pytest.mark.parametrize("listed", [{}, None, {"sdk::_V1::item": 0}])
def test_a_lost_definition_needs_a_side_that_lists_the_template(
    listed: dict[str, int] | None,
) -> None:
    """An older baseline names no template, so it proves none undefined."""
    record = _record(ScopeOrigin.UNKNOWN, opaque=True)
    old = _snapshot(record, class_template_defined={}, surface_graph=_graph(DEFINED))
    new = _snapshot(record, class_template_defined={}, class_template_min_args=listed)
    changes = unmeasured_pair_changes(old, new, record, record)
    assert bool(changes) is bool(listed)


def test_a_nonpublic_specialization_that_gains_its_definition_adds_no_members() -> None:
    graph = _graph(DEFINED)
    old, new = (
        _snapshot(
            _record(ScopeOrigin.UNKNOWN, opaque=opaque),
            class_template_defined={},
            surface_graph=graph,
        )
        for opaque in (True, False)
    )
    key = "__abicheck_ctor__sdk::_V1::item<1>()"
    members = {key: Function("item", key, "void", visibility=Visibility.HIDDEN)}
    assert drop_orphan_implicit_members({}, members, old, new) == ({}, {})
    assert drop_orphan_implicit_members(members, {}, new, old) == ({}, {})
    # Both sides list the members: a lost constructor is a real change.
    kept, _ = drop_orphan_implicit_members(members, {}, new, new)
    assert kept == members


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("template", ["sdk::item", "sdk::other"])
def test_a_specialization_that_is_no_longer_named(
    explicit: bool, template: str
) -> None:
    """It is removed if it was written out or if its template is gone."""
    record = _record(ScopeOrigin.UNKNOWN, opaque=False)
    record.specialization_declared_fact = Fact.present(explicit, producer="castxml")
    old = _snapshot(record, class_template_defined={})
    absence = TemplateInstanceAbsence(AbiSnapshot(library="l", version="2"), old)
    absence._node_ids = frozenset({f"type://{template}"})
    vanished = not explicit and template == "sdk::item"
    assert absence.specialization_vanished(record) is vanished


@pytest.mark.parametrize(
    ("spelling", "pointer"),
    [
        ("void *", True),
        ("Impl *", True),
        ("Box<int> *", True),
        ("Box<int *> *", True),
        ("void (*)(Box<int *>)", True),
        ("std::iterator_traits<const Impl *>", False),
        ("Box<Pair<int *, Box<int *> >, int>", False),
    ],
)
def test_a_template_arguments_pointer_is_not_the_types(
    spelling: str, pointer: bool
) -> None:
    assert _is_pointer(spelling) is pointer


@needs_demangler
@pytest.mark.parametrize(
    ("mangled", "encoded"),
    [
        ("_ZNK3ApicvfEv", True),  # Api::operator float() const
        ("_ZNK3ApicvRKN4sycl3_V15queueEEv", True),
        ("_ZNK3BoxIiEcviEv", True),
        ("_ZNK3ApicvSt8functionIFvN4sycl3_V114exception_listEEEEv", True),
        ("_ZN3ApilsERKi", False),  # operator<<
        ("_ZN3ApiclEv", False),  # operator()
        ("_ZN3ApinwEm", False),  # operator new
        ("_ZN3Api2cvEv", False),  # a function named cv
        ("_ZNK3Api3getEv", False),
        ("Api_cv", False),
    ],
)
def test_only_a_conversion_functions_name_states_its_result(
    mangled: str, encoded: bool
) -> None:
    assert encodes_result(mangled) is encoded


@pytest.mark.parametrize("qualifiers", ["", " const", " volatile", " const &", " &&"])
@pytest.mark.parametrize(
    ("parameters", "count"),
    [("()", 0), ("(int)", 1), (f"({HOOK} const&, void (*)(int))", 2)],
)
def test_a_member_functions_own_qualifiers_do_not_hide_its_parameters(
    qualifiers: str, parameters: str, count: int
) -> None:
    signature = split_demangled_signature(f"Api::take{parameters}{qualifiers}")
    assert signature is not None
    assert (signature[0], len(signature[1])) == ("Api::take", count)


@needs_demangler
@pytest.mark.parametrize("cv", ["", "K", "VK"])
@pytest.mark.parametrize(
    ("encoded", "old", "new", "same"),
    [
        ("RKN4sycl3_V13vecIfLi4EEE", "const float4&", "const vec<float, 4>&", True),
        ("RKN4sycl3_V13vecIfLi4EEE", "const vec<int, 4>&", "const float4&", False),
        ("m", "std::size_t", "unsigned long", True),
    ],
)
def test_a_respelled_parameter_of_a_const_method_is_one_type(
    cv: str, encoded: str, old: str, new: str, same: bool
) -> None:
    mangled = f"_ZN{cv}3Api4takeE{encoded}"
    assert all_respelled(mangled, (old,), (new,), [0]) is same


@pytest.mark.parametrize("tail", ["&&", "&", " const", " ", " const volatile &"])
def test_a_malformed_qualifier_list_is_read_in_linear_time(tail: str) -> None:
    """Exponential backtracking would not finish on this name."""
    assert split_demangled_signature("f(int)" + tail * 2000 + "!") is None
