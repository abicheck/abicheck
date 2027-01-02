"""Functions, member functions and constructors with an operand in their type.

One ``Fn`` renders as a free function, a member function or a constructor, so
the edits of a parameter list or of a result are written once. The library's
function answers which arguments arrived as sent; the client adds that up.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from abiforge.model.api_variants.core import Instance, Pair, includes, number, total
from abiforge.model.api_variants.records import const, copy_of
from abiforge.model.api_variants.shapes import lines, operand
from abiforge.model.api_variants.types import TYPES, VType, valued_as

NAME = "v_call"
K = number("k", 3)


@dataclass(frozen=True)
class Param:
    name: str
    type: VType
    #: A default argument, or ``""``.
    default: str = ""

    def text(self, defaults: bool) -> str:
        shown = f" = {self.default}" if defaults and self.default else ""
        return self.type.declare(self.name) + shown


@dataclass(frozen=True)
class Fn:
    params: tuple[Param, ...]
    #: The result type; ``None``: ``int``, the sum of what arrived.
    result: VType | None = None
    name: str = NAME
    #: ``const``, ``&``, ``noexcept`` behind the parameter list.
    quals: str = ""
    #: ``static``, ``explicit`` or an attribute before the declaration.
    before: str = ""
    inline: bool = False
    #: ``= delete``.
    deleted: bool = False
    access: str = ""
    #: Declared, but with no definition in the library.
    undefined: bool = False
    #: The definition alone is hidden from the symbol table.
    hidden: bool = False
    c_linkage: bool = False
    variadic: bool = False
    comment: str = ""
    #: Parameters the function answers for.
    checks: tuple[str, ...] = ()

    def answer(self) -> str:
        names = self.checks or tuple(p.name for p in self.params)
        return total([p.type.test(p.name) for p in self.params if p.name in names])


#: The declarations of one release: usually one function, two for an overload.
Release = tuple[Fn, ...]


def _signature(fn: Fn, owner: str, trailing: bool, in_header: bool) -> str:
    """The declarator of *fn*; *owner* is the path before its name."""
    params = ", ".join(p.text(in_header) for p in fn.params) or "void"
    if fn.variadic:
        params += ", ..."
    name = f"{owner}{fn.name}({params}){' ' + fn.quals if fn.quals else ''}"
    result = fn.result or VType("int", "int {}", "", "")
    if trailing:
        return f"auto {name} -> {result.unit}"
    return result.declare(name)


def _body(fn: Fn) -> str:
    if fn.result is None:
        return f"{{ return {fn.answer()}; }}"
    t = fn.result
    if t.bind:
        return f"{{ return {t.value}; }}"
    return f"{{ static {t.declare('out')} = {t.value}; return out; }}"


@dataclass(frozen=True)
class Owner:
    """How a construct holds its function: at a scope, or in a class."""

    #: ``""`` for a function, ``VApi`` for a member.
    cls: str = ""
    ctor: bool = False
    friend: bool = False


FUNCTION, METHOD, CTOR = Owner(), Owner("VApi"), Owner("VApi", ctor=True)
FRIEND = Owner("VApi", friend=True)


def _definitions(release: Release) -> str:
    """The objects a program needs for the test values of *release*."""
    used = [p.type for fn in release for p in fn.params]
    used += [fn.result for fn in release if fn.result]
    return lines(*(t.defs for t in used))


def pair(inst: Instance, owner: Owner, old: Release, new: Release, client: str) -> Pair:
    """The library pair whose release *old* becomes *new*."""
    used = [p.type for fn in (*old, *new) for p in fn.params]
    used += [fn.result for fn in (*old, *new) if fn.result]
    support = includes(lines(*(t.header for t in used)), inst.std)
    defs = [_definitions(release) for release in (old, new)]
    heads = [support, support]
    in_header = owner.friend and inst.context == "class_template"
    if in_header or any(fn.inline for fn in (*old, *new)):
        # An inline body needs the objects its test names in the header, where
        # they stand in for those of a program that includes it.
        same = not defs[0] or not defs[1] or defs[0] == defs[1]
        guards = ("V_OBJECTS", "V_OBJECTS" if same else "V_OTHERS")
        defs = [
            f"#ifndef {g}\n#define {g}\n{d}\n#endif" if d else ""
            for g, d in zip(guards, defs)
        ]
        heads = [f"{support}\n{d}" for d in defs]
    render = _member if owner.cls else _free
    sides = [render(inst, owner, release) for release in (old, new)]
    return Pair(
        (f"{heads[0]}\n{sides[0][0]}", f"{heads[1]}\n{sides[1][0]}"),
        (f"{defs[0]}\n{sides[0][1]}", f"{defs[1]}\n{sides[1][1]}"),
        client,
        defs[0],
    )


_HIDDEN = '__attribute__((visibility("hidden"))) '


def _free(inst: Instance, owner: Owner, release: Release) -> tuple[str, str]:
    del owner
    trailing = inst.spelling == "trailing_result"
    header, source = ["int v_version(void);"], []
    for fn in release:
        declared = _signature(fn, "", trailing, True)
        before = (fn.before + " ") if fn.before else ""
        linkage = 'extern "C" ' if fn.c_linkage else ""
        if fn.inline:
            header.append(f"static inline {before}{declared} {_body(fn)}{fn.comment}")
            continue
        header.append(f"{linkage}{before}{declared};{fn.comment}")
        if not fn.undefined:
            hidden = _HIDDEN if fn.hidden else ""
            defined = _signature(fn, "", trailing, False)
            source.append(f"{linkage}{hidden}{defined} {_body(fn)}")
    source.append("int v_version(void) { return 1; }")
    space = inst.scope
    return space.wrap("\n".join(header)), space.wrap("\n".join(source))


def _friend(inst: Instance, release: Release) -> tuple[str, str]:
    """A class whose friends no declaration outside it shows: only a lookup by
    the type of an argument finds them ([namespace.memdef]/3)."""
    trailing = inst.spelling == "trailing_result"
    templated = inst.context == "class_template"
    cls = "VApiOf" if templated else "VApi"
    inside, source = [], ["int v_version(void) { return 1; }"]
    for fn in release:
        this = Param("s", VType(cls, f"{cls} &{{}}", "", "({}.seed == 5)"))
        fn = replace(fn, params=(this, *fn.params))
        if templated:
            # Every instance declares a friend of its own, defined on the spot.
            inside.append(f"friend {_signature(fn, '', trailing, True)} {_body(fn)}")
            continue
        inside.append(f"friend {_signature(fn, '', trailing, True)};")
        out = replace(this, type=replace(this.type, decl=f"{_path(inst)}{cls} &{{}}"))
        fn = replace(fn, params=(out, *fn.params[1:]))
        source.append(f"{_signature(fn, '', trailing, False)} {_body(fn)}")
    text = f"struct {cls} {{ {' '.join([*inside, 'int seed;'])} }};"
    space = inst.scope
    if templated:
        return f"int v_version(void);\ntemplate <class X> {text}", source[0]
    header = space.wrap(text)
    if inst.context == "class":
        return f"int v_version(void);\n{header}", "\n".join(source)
    return f"{space.wrap('int v_version(void);')}\n{header}", space.wrap(
        "\n".join(source)
    )


def _path(inst: Instance) -> str:
    return "VHost::" if inst.context == "class" else ""


def _member(inst: Instance, owner: Owner, release: Release) -> tuple[str, str]:
    if owner.friend:
        return _friend(inst, release)
    trailing = inst.spelling == "trailing_result"
    templated = inst.context == "class_template"
    nested = inst.context == "class"
    cls = "VApiOf" if templated else owner.cls
    path = {"class": "VHost::VApi::", "class_template": "VApiOf<X>::"}.get(
        inst.context, "VApi::"
    )
    members, source = [], []
    for fn in release:
        fn = replace(fn, name=cls) if owner.ctor else fn
        suffix = f" {fn.quals}" if fn.quals else ""
        before = (fn.before + " ") if fn.before else ""
        access = f"{fn.access}: " if fn.access else ""
        end = " = delete;" if fn.deleted else ";"
        if owner.ctor:
            args = ", ".join(p.text(True) for p in fn.params)
            text = f"{before}{cls}({args}){suffix}"
        else:
            text = before + _signature(fn, "", trailing, True)
        if fn.inline:
            body = f": seed({fn.answer()}) {{}}" if owner.ctor else _body(fn)
            members.append(f"{access}{text} {body}{fn.comment}")
            continue
        members.append(f"{access}{text}{end}{fn.comment}")
        if fn.deleted or fn.undefined:
            continue
        if owner.ctor:
            args = ", ".join(p.text(False) for p in fn.params)
            code = f"{path}{cls}({args}){suffix} : seed({fn.answer()}) {{}}"
        else:
            code = f"{_signature(fn, path, trailing, False)} {_body(fn)}"
        source.append(("template <class X> " if templated else "") + code)
    body = " ".join([*members, "public: int seed;"])
    text = f"struct {cls} {{ {body} }};"
    space = inst.scope
    if templated:
        text = f"template <class X> {text}\nextern template struct VApiOf<int>;"
        source.append("template struct VApiOf<int>;")
        return text, "\n".join(source)
    if nested:
        return space.wrap(text), "\n".join(source)
    return space.wrap(text), space.wrap("\n".join(source))


# --- clients -----------------------------------------------------------------


def sent(params: tuple[Param, ...], prefix: str = "") -> tuple[str, str]:
    """``(declarations, arguments)`` of a call that sends each test value."""
    made, args = [], []
    for p in params:
        if p.type.name == "k":
            args.append(p.type.value)
            continue
        name = prefix + p.name
        made.append(f"{p.type.declare(name)} = {p.type.value};")
        args.append(
            f"static_cast<{p.type.unit}>({name})" if p.type.bind == "&&" else name
        )
    return " ".join(made), ", ".join(args)


def object_type(inst: Instance) -> str:
    return {"class": "VHost::VApi", "class_template": "VApiOf<int>"}.get(
        inst.context, f"{inst.scope.path}VApi"
    )


def call(inst: Instance, owner: Owner, fn: Fn, given: tuple[Param, ...]) -> str:
    """Client statements that call *fn* and add up what it answered."""
    made, args = sent(given)
    cls = object_type(inst)
    if owner.ctor:
        if inst.edit == "explicit_added":
            return f"{made} {cls} o = {{{args}}}; r += o.seed;"
        if not args:
            return f"{made} {cls} o; r += o.seed;"
        return f"{made} {cls} o({args}); r += o.seed;"
    if owner.friend:
        made += f" {cls} s = {cls}(); s.seed = 5;"
        target = fn.name
        args = f"s, {args}"
    elif not owner.cls:
        target = inst.scope.path + fn.name
    elif "static" in fn.before:
        target = f"{cls}::{fn.name}"
    else:
        qualifier = "const " if "const" in fn.quals else ""
        made += f" {cls} s = {cls}(); s.seed = 5; {qualifier}{cls} &o = s;"
        target = f"o.{fn.name}"
    if fn.result is None:
        return f"{made} r += {target}({args});"
    got = copy_of(fn.result, f"{target}({args})", "got")
    return f"{made} {got} r += {fn.result.test('got')};"


# --- the edits ---------------------------------------------------------------


def _operands(inst: Instance) -> tuple[Param, Param]:
    """The operand parameter of both releases."""
    old = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    if inst.new_type == "-":
        return Param("a", old), Param("a", old)
    target = valued_as(inst.new_operand, inst.operand)
    new = operand(target, inst.position, inst.spelling, inst.std, "VOther_")
    return Param("a", old), Param("a", new)


def default_of(t: VType, position: str = "plain") -> str:
    """A default argument a header can state, or ``""``: a reference to
    non-const needs an object of its own."""
    if position in ("pointee", "callback_parameter"):
        return "nullptr"
    if position == "template_argument":
        return "{}"
    if t.name == "ref":
        return ""
    if t.category == "reference":
        return "7"
    if t.defs or t.category in ("pointer to function", "pointer to member"):
        return "nullptr"
    if t.category == "array":
        return "{7, 7}" if position == "referent" else "nullptr"
    return "{}" if t.value.startswith("{") else t.value


Edit = Callable[[Instance, Param, Param], tuple[Release, Release]]
_K = Param("k", K)


def _pointed(inst: Instance, constant: bool, level: int = 1) -> VType:
    """A pointer to the operand, to a const one, or to such a pointer."""
    base = operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias")
    plain = operand(inst.operand, "plain", "direct", inst.std, "VAlias")
    stored = f"static {plain.declare('v_obj')} = {plain.value};"
    star = "(*{})" if base.category == "array" else "*{}"
    target = const(base) if constant else base
    one = replace(
        target,
        decl=target.decl.replace("{}", star),
        value="&v_obj",
        holds=base.test("(*{})"),
        defs=lines(base.defs, stored),
        category="pointer",
    )
    if level == 1:
        return one
    held = replace(plain, decl=plain.decl.replace("{}", star))
    return replace(
        one,
        decl=target.decl.replace("{}", "(**{})" if star == "(*{})" else "**{}"),
        value="&v_link",
        holds=base.test("(**{})"),
        defs=lines(base.defs, stored, f"static {held.declare('v_link')} = &v_obj;"),
    )


def _shared(inst: Instance, a: Param, b: Param) -> dict[str, tuple[Release, Release]]:
    """Edits a free and a member function have in common."""
    one, other = Fn((a, _K)), Fn((b, _K))
    first, bare = Fn((_K, a)), Fn((_K,))
    return {
        "added": ((bare,), (bare, replace(one, name="v_more"))),
        "removed": ((one,), ()),
        "renamed": ((one,), (replace(one, name="v_called"),)),
        "overload_added": ((bare,), (bare, one)),
        "overload_removed": ((bare, one), (bare,)),
        "param_added": ((bare,), (first,)),
        "param_added_defaulted": (
            (bare,),
            (
                Fn(
                    (_K, replace(a, default=default_of(inst.operand, inst.position))),
                    checks=("k",),
                ),
            ),
        ),
        "param_removed": ((one,), (bare,)),
        "param_retyped": ((one,), (other,)),
        "param_renamed": (
            (one,),
            (Fn((replace(a, name="renamed"), _K)),),
        ),
        "params_reordered": ((one,), (first,)),
        "default_argument_changed": (
            (Fn((a, replace(_K, default="3"))),),
            (Fn((a, replace(_K, default="4"))),),
        ),
        "became_inline": ((one,), (replace(one, inline=True),)),
        "became_out_of_line": ((replace(one, inline=True),), (one,)),
        "declaration_text_only": ((one,), (replace(one, comment=" /* a, k */"),)),
        "noexcept_added": ((one,), (replace(one, quals="noexcept"),)),
        "noexcept_removed": ((replace(one, quals="noexcept"),), (one,)),
    }


def _result_edits(inst: Instance, edit: str) -> tuple[Release, Release] | None:
    a, b = _operands(inst)
    if edit == "return_retyped":
        return (Fn((_K,), a.type),), (Fn((_K,), b.type),)
    if edit == "return_pointee_cv":
        return (Fn((_K,), _pointed(inst, False)),), (Fn((_K,), _pointed(inst, True)),)
    if edit == "return_pointer_level":
        return (
            (Fn((_K,), _pointed(inst, False)),),
            (Fn((_K,), _pointed(inst, False, 2)),),
        )
    return None


def _pointer_edits(inst: Instance, edit: str) -> tuple[Release, Release] | None:
    def one(t: VType) -> Release:
        return (Fn((Param("a", t), _K)),)

    if edit == "param_pointee_cv":
        return one(_pointed(inst, False)), one(_pointed(inst, True))
    if edit == "param_pointer_level":
        return one(_pointed(inst, False)), one(_pointed(inst, False, 2))
    if edit == "param_qualifier_change":
        param, _ = _operands(inst)
        return one(param.type), one(const(param.type))
    if edit == "param_reference_change":
        a = operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias")
        amp = "(&{})" if a.category == "array" else "&{}"
        by_ref = const(a)
        by_ref = replace(by_ref, decl=by_ref.decl.replace("{}", amp), bind="&")
        return one(a), one(by_ref)
    return None


_FUNCTION_NAMES = {
    "function_added": "added",
    "function_removed": "removed",
    "function_renamed": "renamed",
    "exception_spec_change": "noexcept_added",
}
_METHOD_NAMES = {
    "method_added": "added",
    "method_removed": "removed",
    "method_renamed": "renamed",
}


def _function_only(inst: Instance) -> dict[str, tuple[Release, Release]]:
    a, _ = _operands(inst)
    one = Fn((a, _K))
    return {
        "visibility_change": ((one,), (replace(one, hidden=True),)),
        "export_declaration_mismatch": ((one,), (replace(one, undefined=True),)),
        "language_linkage_change": ((one,), (replace(one, c_linkage=True),)),
        "variadic_change": (
            (Fn((a, _K)),),
            (Fn((a, _K), variadic=True),),
        ),
    }


def _method_only(inst: Instance) -> dict[str, tuple[Release, Release]]:
    a, _ = _operands(inst)
    one = Fn((a, _K))
    constant = replace(one, quals="const")
    static = replace(one, before="static")
    bare = Fn((_K,))
    more = replace(one, name="v_more")
    # The client calls the member it can reach, so that one stands last.
    return {
        "nonpublic_method_added": (
            (bare,),
            (bare, replace(more, access="private")),
        ),
        "nonpublic_method_removed": (
            (replace(more, access="private"), replace(bare, access="public")),
            (bare,),
        ),
        "access_widened": (
            (replace(more, access="protected"), replace(bare, access="public")),
            (more, bare),
        ),
        "default_argument_added": (
            (one,),
            (Fn((a, replace(_K, default="3"))),),
        ),
        "default_argument_removed": (
            (Fn((a, replace(_K, default="3"))),),
            (one,),
        ),
        "const_added": ((one,), (constant,)),
        "const_removed": ((constant,), (one,)),
        "static_added": ((one,), (static,)),
        "static_removed": ((static,), (one,)),
        "ref_qualifier_change": ((one,), (replace(one, quals="&"),)),
        "access_narrowed": ((one,), (replace(one, access="private"),)),
        "deleted": ((one,), (replace(one, deleted=True),)),
    }


_CTOR_NAMES = {
    "ctor_overload_added": "overload_added",
    "ctor_param_added": "param_added",
    "ctor_param_added_defaulted": "param_added_defaulted",
    "ctor_param_retyped": "param_retyped",
    "ctor_removed": "removed_keeping_other",
    "ctor_became_inline": "became_inline",
    "ctor_became_out_of_line": "became_out_of_line",
    "ctor_text_only": "param_renamed",
}


def _render(inst: Instance, owner: Owner, old: Release, new: Release) -> Pair:
    # The function an old client calls: the one the edit is of, or its neighbour.
    called = old[-1]
    given = tuple(p for p in called.params if not p.default)
    return pair(inst, owner, old, new, call(inst, owner, called, given))


def function_pair(inst: Instance) -> Pair:
    a, b = _operands(inst)
    edit = _FUNCTION_NAMES.get(inst.edit, inst.edit)
    found = (
        _result_edits(inst, edit)
        or _pointer_edits(inst, edit)
        or _function_only(inst).get(edit)
        or _shared(inst, a, b)[edit]
    )
    return _render(inst, FUNCTION, *found)


def method_pair(inst: Instance) -> Pair:
    a, b = _operands(inst)
    edit = _METHOD_NAMES.get(inst.edit, inst.edit)
    found = (
        _result_edits(inst, edit)
        or _pointer_edits(inst, edit)
        or _method_only(inst).get(edit)
        or _shared(inst, a, b)[edit]
    )
    return _render(inst, METHOD, *found)


def _own_objects(p: Param) -> Param:
    """*p* with its test objects under names of their own."""

    def renamed(text: str) -> str:
        return re.sub(r"\bv_(obj|cell|hook|link|same|has)\b", r"v_\1_new", text)

    t = p.type
    return replace(
        p,
        type=replace(
            t, value=renamed(t.value), holds=renamed(t.holds), defs=renamed(t.defs)
        ),
    )


def inline_pair(inst: Instance) -> Pair:
    a, b = _operands(inst)
    if b != a:
        b = _own_objects(b)
    one, other = (Fn((p, _K), inline=True) for p in (a, b))
    return _render(
        inst,
        FUNCTION,
        *{
            "inline_added": ((Fn((_K,)),), (Fn((_K,)), replace(one, name="v_more"))),
            "inline_removed": ((one,), ()),
            "inline_signature_changed": ((one,), (other,)),
        }[inst.edit],
    )


def operator_pair(inst: Instance) -> Pair:
    """``<<`` with the operand on its right; a class ``VPoint`` on its left, or
    the class it is a member of."""
    a, _ = _operands(inst)
    member = inst.edit.startswith("member_")
    left = () if member else (Param("s", TYPES["point"]),)
    shift = Fn((*left, a), name="operator<<")
    old: Release = (Fn((_K,)),)
    new: Release = (*old, shift)
    if inst.edit.endswith("_removed"):
        old, new = (*old, shift), old
    return _render(inst, METHOD if member else FUNCTION, old, new)


def friend_pair(inst: Instance) -> Pair:
    a, _ = _operands(inst)
    bare = Fn((_K,))
    if inst.edit == "friend_function_added":
        return _render(inst, FRIEND, (bare,), (bare, Fn((a, _K), name="v_more")))
    return _render(inst, FRIEND, (Fn((a, _K)),), ())


def _first_ctor(inst: Instance, one: Fn) -> Pair:
    """The class had none, so its object could be made of nothing."""
    cls = object_type(inst)
    client = f"{cls} o = {cls}(); o.seed = 5; r += o.seed;"
    return pair(inst, CTOR, (), (one,), client)


def ctor_pair(inst: Instance) -> Pair:
    a, b = _operands(inst)
    if inst.edit == "ctor_first_added":
        return _first_ctor(inst, Fn((a, _K)))
    if inst.edit.startswith("explicit_"):
        plain, marked = Fn((a, _K)), Fn((a, _K), before="explicit")
        if inst.edit == "explicit_added":
            return _render(inst, CTOR, (plain,), (marked,))
        return _render(inst, CTOR, (marked,), (plain,))
    edit = _CTOR_NAMES[inst.edit]
    one, bare = Fn((a, _K)), Fn((_K,))
    if edit == "removed_keeping_other":
        return _render(inst, CTOR, (bare, one), (bare,))
    return _render(inst, CTOR, *_shared(inst, a, b)[edit])


FUNCTION_EDITS = (
    "function_added",
    "function_removed",
    "function_renamed",
    "overload_added",
    "param_added",
    "param_removed",
    "param_retyped",
    "param_renamed",
    "params_reordered",
    "param_pointee_cv",
    "param_pointer_level",
    "param_qualifier_change",
    "default_argument_changed",
    "return_retyped",
    "return_pointee_cv",
    "return_pointer_level",
    "became_inline",
    "became_out_of_line",
    "declaration_text_only",
    "exception_spec_change",
    "visibility_change",
    "export_declaration_mismatch",
    "language_linkage_change",
    "variadic_change",
)
METHOD_EDITS = (
    "nonpublic_method_added",
    "nonpublic_method_removed",
    "access_widened",
    "default_argument_added",
    "default_argument_removed",
    "method_added",
    "method_removed",
    "method_renamed",
    "overload_added",
    "overload_removed",
    "param_added",
    "param_added_defaulted",
    "param_removed",
    "param_retyped",
    "param_reference_change",
    "param_pointee_cv",
    "param_renamed",
    "default_argument_changed",
    "const_added",
    "const_removed",
    "static_added",
    "static_removed",
    "ref_qualifier_change",
    "access_narrowed",
    "deleted",
    "return_retyped",
    "noexcept_added",
    "noexcept_removed",
    "became_inline",
    "became_out_of_line",
    "declaration_text_only",
)
CTOR_EDITS = (
    *_CTOR_NAMES,
    "ctor_first_added",
    "explicit_added",
    "explicit_removed",
)
INLINE_EDITS = ("inline_added", "inline_removed", "inline_signature_changed")
OPERATOR_EDITS = (
    "operator_added",
    "operator_removed",
    "member_operator_added",
    "member_operator_removed",
)
FRIEND_EDITS = ("friend_function_added", "friend_function_removed")
