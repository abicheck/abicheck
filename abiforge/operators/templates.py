"""Edit operators for the ``cxx_tmpl`` seed (``abiforge.model.template_seed``).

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
from abiforge.model.opkit import EditOp, Roles, _set
from abiforge.model.seeds import RoleText

__all__ = ["TEMPLATE_OPERATORS"]

_GATE = "tm.gate"
_IN = "IN_CONTRACT"
_FUNC_GONE = frozenset({"FUNC_REMOVED", "FUNC_REMOVED_ELF_ONLY"})
# A vtable export is an object on ELF but untyped in a Mach-O export trie,
# where its removal reads as a function's.
_ARTIFACT_GONE = _FUNC_GONE | {"VAR_REMOVED", "VAR_REMOVED_ELF_ONLY"}
_BOX_F = "_ZN3BoxI1WE1fEv"
_BOX_VTABLE = "_ZTV3BoxI1WE"
_HBOX_F = "_ZN3BoxIN6detail1HEE1fEv"


def _headers_only(config: Config) -> str | None:
    """The public contract is read from the headers: without them every
    export is unproven (ADR-049 D2), so no placement can be claimed."""
    if config.evidence != "headers":
        return "--contract public places exports only from public headers"
    return None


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
