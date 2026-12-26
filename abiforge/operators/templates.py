"""Public-contract operators for the ``cxx_tmpl`` and ``cxx_lifetime`` seeds.

The seed is the layout oneDAL ships: one umbrella header, the library's
directory as its include root, and explicit instantiations of a polymorphic
class template over a public type (``Box<W>``) and over an internal one
(``Box<detail::H>``). Every operator is judged under ``--contract public``,
because what the corpus had not checked is *where* each export lands:

- an instantiation of a public template over public arguments is in the
  public contract (ADR-049's 2026-12-06 amendment), so its removal is
  BREAKING and attributed ``IN_CONTRACT``, vtable and typeinfo included;
- one over an internal argument is not, so its removal is never claimed as
  a contract break;
- an instantiation of a template the public headers never declare is an
  export the contract cannot place, which the unresolved-export signal
  reports.

Ground truth comes from the Itanium C++ ABI: an explicit instantiation
definition of a polymorphic class emits its member functions, structors,
vtable, typeinfo and typeinfo name, and a consumer that used them binds to
those symbols.
"""

from __future__ import annotations

from abiforge.model.config import Config
from abiforge.model.finding import EntityClaim, EntityRef
from abiforge.model.opkit import Edit, EditOp, Roles, _set
from abiforge.model.seeds import RoleText
from abiforge.model.template_seed import helper_role

__all__ = ["TEMPLATE_OPERATORS"]

_GATE = "tm.gate"
_IN = "IN_CONTRACT"
_FUNC_GONE = frozenset({"FUNC_REMOVED", "FUNC_REMOVED_ELF_ONLY"})
# A matching inline declaration can survive after its binary export is lost.
_DTOR_EXPORT_GONE = _FUNC_GONE | {"FUNC_VISIBILITY_CHANGED"}
_HELPER_RETYPED = _FUNC_GONE | {"FUNC_PARAMS_CHANGED"}
# A vtable export is an object on ELF but untyped in a Mach-O export trie,
# where its removal reads as a function's.
_ARTIFACT_GONE = _FUNC_GONE | {"VAR_REMOVED", "VAR_REMOVED_ELF_ONLY"}
_BOX_F = "_ZN3BoxI1WE1fEv"
_BOX_VTABLE = "_ZTV3BoxI1WE"
_HBOX_F = "_ZN3BoxIN6detail1HEE1fEv"
_REACHED_VALUE = "_ZN6detail10ReachProbeIiE5valueEii"
_UNREACHED_VALUE = "_ZN6detail11UnusedProbeIiE5valueEii"
_BASE_DTOR = "_ZN6detail8LifeBaseD2Ev"
_COMPLETE_DTOR = "_ZN9LifeValueD1Ev"


def _headers_only(config: Config) -> str | None:
    """The public contract is read from the headers: without them every
    export is unproven (ADR-049 D2), so no placement can be claimed."""
    if config.evidence != "headers":
        return "--contract public places exports only from public headers"
    return None


def _has_inline_reach(config: Config) -> str | None:
    if config.header_backend == "gcc":
        return "the native GCC header plugin does not emit inline body dependencies"
    return _headers_only(config)


def _inst(source: str):  # noqa: ANN202 - an Edit
    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(r, "tm.inst", None, source)

    return edit


def _hidden_inst(r: Roles) -> dict[str, RoleText]:
    return _set(r, "tm.hidinst", None, "template struct Hid<W>;")


def _member_retyped(r: Roles) -> dict[str, RoleText]:
    return _set(
        r,
        "tm.box",
        "template <class T> struct Box {\n"
        "  Box();\n  virtual ~Box();\n  virtual int f(int);\n  T t;\n};",
        "template <class T> Box<T>::Box() : t() {}\n"
        "template <class T> Box<T>::~Box() {}\n"
        "template <class T> int Box<T>::f(int) { return 1; }",
    )


def _reached_retyped(r: Roles) -> dict[str, RoleText]:
    return _set(r, "tm.reached", *helper_role("ReachProbe", "long"))


def _unreached_retyped(r: Roles) -> dict[str, RoleText]:
    return _set(r, "tm.unreached", *helper_role("UnusedProbe", "long"))


def _inline_destructor(role: str) -> Edit:
    def edit(roles: Roles) -> dict[str, RoleText]:
        header, _ = roles[role]
        return _set(roles, role, header.replace("();", "() {}"), "")

    return edit


def _in_contract(symbol: str, kinds: frozenset[str], why: str) -> EntityClaim:
    return EntityClaim(
        EntityRef(symbol, symbol=symbol),
        required=True,
        kinds=kinds,
        relevance=_IN,
        needs=frozenset({"H"}),
        why=why,
    )


TEMPLATE_OPERATORS: tuple[EditOp, ...] = (
    EditOp(
        "inline_base_destructor_export_removed",
        ("life.base_dtor", "life.gate"),
        _inline_destructor("life.base_dtor"),
        "the old implicit derived destructor imports the base-object destructor",
        any_of=(_FUNC_GONE,),
        contract="public",
        precondition=_has_inline_reach,
        touches=("life.base_dtor",),
        constructs=("function",),
        edit_classes=("function/became_inline",),
        claims=(_in_contract(_BASE_DTOR, _FUNC_GONE, "the old client imports D2"),),
    ),
    EditOp(
        "inline_complete_destructor_export_removed",
        ("life.complete_dtor", "life.gate"),
        _inline_destructor("life.complete_dtor"),
        "the old client destroys a complete public value through its exported destructor",
        any_of=(_DTOR_EXPORT_GONE,),
        contract="public",
        precondition=_headers_only,
        touches=("life.complete_dtor",),
        constructs=("function",),
        edit_classes=("function/became_inline",),
        claims=(
            _in_contract(
                _COMPLETE_DTOR, _DTOR_EXPORT_GONE, "the old client imports D1"
            ),
        ),
    ),
    EditOp(
        "inline_template_helper_retyped",
        ("tm.reached", _GATE),
        _reached_retyped,
        "a public template's inline body reaches an internal member through its dependent type alias",
        any_of=(_HELPER_RETYPED,),
        verdict_min="BREAKING",
        contract="public",
        precondition=_has_inline_reach,
        touches=("tm.reached",),
        claims=(
            _in_contract(
                _REACHED_VALUE, _HELPER_RETYPED, "ReachApi calls the old helper"
            ),
        ),
        edit_classes=("template/definition_changed",),
    ),
    EditOp(
        "unreached_template_helper_retyped",
        ("tm.unreached", _GATE),
        _unreached_retyped,
        # ``int (*p)(int, int) = &detail::UnusedProbe<int>::value;`` stops
        # compiling, and a public header declares the helper: a source break is
        # right, a binary one is not.
        "the corresponding unused helper has no consumer linkage dependency",
        verdict_min="NO_CHANGE",
        verdict_max="API_BREAK",
        contract="public",
        precondition=_has_inline_reach,
        touches=("tm.unreached",),
        claims=(
            EntityClaim(
                EntityRef(_UNREACHED_VALUE, symbol=_UNREACHED_VALUE),
                required=False,
                relevance=_IN,
                needs=frozenset({"H"}),
                why="no public body reaches the unused helper",
            ),
        ),
        edit_classes=("template/definition_changed",),
    ),
    EditOp(
        "public_template_instantiation_dropped",
        ("tm.inst", _GATE),
        _inst("template struct Box<detail::H>;"),
        "the library stops instantiating Box<W>, a public template over a "
        "public argument: a consumer calling Box<W>::f or deriving from "
        "Box<W> no longer finds its members, vtable or typeinfo",
        any_of=(_FUNC_GONE,),
        verdict_min="BREAKING",
        contract="public",
        resolved_exports=True,
        precondition=_headers_only,
        touches=("tm.inst",),
        claims=(
            _in_contract(_BOX_F, _FUNC_GONE, "Box<W>::f is in the contract"),
            _in_contract(_BOX_VTABLE, _ARTIFACT_GONE, "Box<W>'s vtable is too"),
        ),
        edit_classes=("template/instantiation_dropped",),
    ),
    EditOp(
        "internal_template_instantiation_dropped",
        ("tm.inst", _GATE),
        _inst("template struct Box<W>;"),
        "Box<detail::H> instantiates a public template over an internal "
        "argument, outside the public contract: dropping it is not a "
        "contract break, and every export still resolves (internal)",
        verdict_min="NO_CHANGE",
        verdict_max="COMPATIBLE_WITH_RISK",
        contract="public",
        resolved_exports=True,
        precondition=_headers_only,
        touches=("tm.inst",),
        claims=(
            EntityClaim(
                EntityRef(_HBOX_F, symbol=_HBOX_F),
                required=False,
                relevance=_IN,
                needs=frozenset({"H"}),
                why="Box<detail::H> is not in the public contract",
            ),
        ),
        edit_classes=("template/instantiation_dropped",),
    ),
    EditOp(
        "public_template_member_retyped",
        ("tm.box", _GATE),
        _member_retyped,
        "Box<T>::f gains a parameter: Box<W>::f re-mangles, so a consumer "
        "calling the old Box<W>::f() no longer links",
        any_of=(frozenset({"FUNC_PARAMS_CHANGED", *_FUNC_GONE}),),
        verdict_min="BREAKING",
        contract="public",
        resolved_exports=True,
        precondition=_headers_only,
        touches=("tm.box",),
        claims=(
            _in_contract(
                _BOX_F,
                frozenset({"FUNC_PARAMS_CHANGED", *_FUNC_GONE}),
                "Box<W>::f is in the contract",
            ),
        ),
        edit_classes=("template/definition_changed",),
    ),
    EditOp(
        "undeclared_template_instantiation_added",
        ("tm.hidinst", _GATE),
        _hidden_inst,
        "the library exports Hid<W>, a template no public header the dump "
        "parses declares: the exports are additions the contract cannot "
        "place, so the unresolved share rises; nothing breaks",
        expected=frozenset({"UNRESOLVED_EXPORT_RATIO_INCREASED"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        contract="public",
        precondition=_headers_only,
        touches=("tm.hidinst",),
        edit_classes=("template/instantiation_added",),
    ),
)
