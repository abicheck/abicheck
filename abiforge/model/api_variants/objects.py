"""Variables, static members, typedefs and callbacks with an operand type."""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.api_variants.callables import K, Param as _Param, sent
from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.records import const, copy_of
from abiforge.model.api_variants.shapes import at_position, lines, operand
from abiforge.model.api_variants.types import VType, valued_as

_SEEN = "int v_seen(void)"


def _types(inst: Instance) -> tuple[VType, VType]:
    old = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    if inst.new_type == "-":
        return old, old
    target = valued_as(inst.new_operand, inst.operand)
    return old, operand(target, inst.position, inst.spelling, inst.std, "VOther_")


def _support(inst: Instance, *types: VType) -> str:
    return includes(lines(*(t.header for t in types)), inst.std)


# --- objects -----------------------------------------------------------------


def _object(
    inst: Instance, t: VType | None, name: str = "v_object", mark: str = ""
) -> tuple[str, str]:
    """``(header, source)`` of a release with the object *name* of type *t*."""
    member = inst.construct == "static_member"
    space = inst.scope
    templated = inst.context == "class_template"
    declared = t.declare(name) if t else ""
    seen = f"{_SEEN};"
    if member:
        inside = f" {mark}static {declared};" if t else ""
        cls = "VApiOf" if templated else "VApi"
        body = f"struct {cls} {{ static int v_seen(void);{inside} }};"
        path = {"class": "VHost::VApi::", "class_template": "VApiOf<X>::"}.get(
            inst.context, "VApi::"
        )
        head = "template <class X> " if templated else ""
        code = []
        if t:
            code.append(f"{head}{t.declare(path + name)} = {t.value};")
        answer = t.test(name) if t else "1"
        code.append(f"{head}int {path}v_seen(void) {{ return {answer}; }}")
        if templated:
            body = f"{head}{body}\nextern template struct VApiOf<int>;"
            code.append("template struct VApiOf<int>;")
            return body, "\n".join(code)
        if not space.reopen:
            return space.wrap(body), "\n".join(code)
        return space.wrap(body), space.wrap("\n".join(code))
    extern = f"extern {declared};\n" if t else ""
    body = f"{mark}{declared} = {t.value};\n" if t else ""
    answer = t.test(name) if t else "1"
    return (
        space.wrap(extern + seen),
        space.wrap(f"{body}{_SEEN} {{ return {answer}; }}"),
    )


_HIDDEN = '__attribute__((visibility("hidden"))) '


def object_pair(inst: Instance) -> Pair:
    a, b = _types(inst)
    edit = inst.edit.replace("static_member", "variable")
    old: tuple[str, str]
    new: tuple[str, str]
    old = new = _object(inst, a)
    first = a
    if edit == "variable_added":
        old = _object(inst, None)
    elif edit == "variable_removed":
        new = _object(inst, None)
    elif edit == "variable_renamed":
        new = _object(inst, a, "v_renamed")
    elif edit in (
        "retyped_same_size",
        "size_grows",
        "size_shrinks",
        "variable_retyped",
    ):
        new = _object(inst, b)
    elif edit == "cv_change":
        first = const(a)
        old = _object(inst, first)
    elif edit == "variable_cv_change":
        new = _object(inst, const(a))
    elif edit == "visibility_change":
        new = _object(inst, a, mark=_HIDDEN)
    elif edit == "variable_access_narrowed":
        new = _object(inst, a, mark="private: ")
    else:
        raise ValueError(inst.cls)
    support = _support(inst, a, b)
    owner = {
        "class": "VHost::VApi::",
        "class_template": "VApiOf<int>::",
    }.get(inst.context, inst.scope.path + "VApi::")
    path = owner if inst.construct == "static_member" else inst.scope.path
    if edit == "variable_added":
        client = f"r += {path}v_seen();"
    else:
        name = f"{path}v_object"
        # No program can fill a const array element by element.
        kept = a if a.category == "array" else first
        client = (
            f"{copy_of(kept, name, 'x')} r += {first.test('x')} + 2 * {path}v_seen();"
        )
        if edit == "variable_cv_change":
            item = "[0]" if a.category == "array" else ""
            client += f" {name}{item} = x{item}; r += 4;"
    return Pair(
        (f"{support}\n{old[0]}", f"{support}\n{new[0]}"),
        (f"{a.defs}\n{old[1]}", f"{b.defs}\n{new[1]}"),
        client,
        a.defs,
    )


# --- typedefs ----------------------------------------------------------------


def _typedef(inst: Instance, name: str, t: VType, using: bool) -> str:
    return f"using {name} = {t.unit};" if using else f"typedef {t.declare(name)};"


def typedef_pair(inst: Instance) -> Pair:
    """The typedef and a function; a retargeted one is the parameter's type,
    otherwise the parameter names the operand itself."""
    a, b = _types(replace(inst, spelling="direct"))
    if inst.edit == "retarget_pointee":
        a, b = at_position(a, "pointee"), at_position(b, "pointee")
    using = inst.spelling == "using"
    space = inst.scope
    qualified = "" if space.reopen else space.path
    named = replace(a, decl=f"{qualified}v_type {{}}")
    retarget = inst.edit.startswith("retarget")

    def side(alias: str, t: VType) -> tuple[str, str]:
        taken = replace(t, decl=named.decl) if retarget else t
        use = f"int v_use({taken.declare('a')}, int k)"
        test = f"{{ return {t.test('a')} + 2 * {K.test('k')}; }}"
        if space.reopen:
            return space.wrap(f"{alias}\n{use};"), space.wrap(f"{use} {test}")
        held = space.wrap(f"typedef int v_other;\n{alias}")
        return f"{held}\n{use};", f"{use} {test}"

    text = _typedef(inst, "v_type", a, using)
    old = side(text, a)
    new = {
        "typedef_added": lambda: side(
            f"{text}\n{_typedef(inst, 'v_more', a, using)}", a
        ),
        "typedef_removed": lambda: side("", a),
        "typedef_renamed": lambda: side(_typedef(inst, "v_renamed", a, using), a),
        "respelled": lambda: side(_typedef(inst, "v_type", a, not using), a),
        "retarget_size_change": lambda: side(_typedef(inst, "v_type", b, using), b),
        "retarget_same_size": lambda: side(_typedef(inst, "v_type", b, using), b),
        "retarget_pointee": lambda: side(_typedef(inst, "v_type", b, using), b),
    }[inst.edit]()
    support = _support(inst, a, b)
    client_type = replace(a, decl=f"{space.path}v_type {{}}")
    given = f"static_cast<{space.path}v_type>(a)" if a.bind == "&&" else "a"
    # A value of the type the client knows, then one of the typedef.
    made = f"{a.declare('x')} = {a.value}; {copy_of(client_type, 'x', 'a')}"
    if inst.type == "bool" and inst.position in ("plain", "referent"):
        # A bool keeps of a number only that it is not zero ([conv.bool]). An
        # object of type bool holds nothing else, so the client writes a number.
        made = f"{client_type.declare('a')} = 2;"
    ns = space.path if space.reopen else ""
    return Pair(
        (f"{support}\n{old[0]}", f"{support}\n{new[0]}"),
        (f"{a.defs}\n{old[1]}", f"{b.defs}\n{new[1]}"),
        f"{made} r += {ns}v_use({given}, 3);",
        a.defs,
    )


# --- callbacks ---------------------------------------------------------------


def callback_pair(inst: Instance) -> Pair:
    """The library calls a function of the client through ``v_callback``."""
    a, b = _types(inst)
    pa, pb, pk = _Param("a", a), _Param("a", b), _Param("k", K)
    edit = inst.edit
    result = edit == "callback_return_changed"
    space = inst.scope
    qualified = "" if space.reopen else space.path

    def side(
        params: tuple[_Param, ...],
        ret: VType | None,
        quals: str = "",
        typedef: bool = True,
        more: str = "",
    ) -> tuple[str, str]:
        args = ", ".join(p.type.unit for p in params)
        pointer = f"(*{{}})({args}){quals}"
        declared = ret.declare(pointer) if ret else f"int {pointer}"
        alias = f"typedef {declared.replace('{}', 'v_callback')};" if typedef else ""
        taken = f"{qualified}v_callback h" if typedef else declared.replace("{}", "h")
        run = f"int v_run({taken})"
        made, given = sent(params, "s_")
        if ret:
            got = copy_of(ret, f"h({given})", "got")
            body = f"{made} {got} return {ret.test('got')};"
        else:
            body = f"{made} return h({given});"
        if space.reopen:
            return (
                space.wrap(f"{alias}{more}\n{run};"),
                space.wrap(f"{run} {{ {body} }}"),
            )
        held = space.wrap(f"typedef int v_other;\n{alias}{more}")
        return f"{held}\n{run};", f"{run} {{ {body} }}"

    both = (pa, pk)
    old = side(both, None)
    mine: tuple[_Param, ...] = both
    if edit == "callback_param_added":
        old, new, mine = side((pk,), None), side((pk, pa), None), (pk,)
    elif edit == "callback_param_removed":
        new = side((pk,), None)
    elif edit == "callback_param_retyped":
        new = side((pb, pk), None)
    elif result:
        old, new, mine = side((pk,), a), side((pk,), b), (pk,)
    elif edit == "callback_noexcept_change":
        new = side(both, None, " noexcept")
    elif edit == "callback_typedef_added":
        old = side(both, None, typedef=False)
        new = side(both, None)
    elif edit == "callback_typedef_removed":
        new = side(both, None, typedef=False)
    elif edit == "callback_param_pointee_cv":
        from abiforge.model.api_variants.callables import _pointed

        plain, constant = _pointed(inst, False), _pointed(inst, True)
        a = b = plain
        mine = (_Param("a", plain), pk)
        old = side(mine, None)
        new = side((_Param("a", constant), pk), None)
    else:
        raise ValueError(inst.cls)
    support = _support(inst, a, b)
    params = ", ".join(p.text(False) for p in mine)
    tests = " + ".join(f"{1 << i} * {p.type.test(p.name)}" for i, p in enumerate(mine))
    if result:
        if a.bind:
            body = f"return {a.value};"
        else:
            body = f"static {a.declare('out')} = {a.value}; return out;"
        handler = f"static {a.declare(f'v_mine({params})')} {{ {body} }}"
    else:
        handler = f"static int v_mine({params}) {{ return {tests}; }}"
    if inst.context == "extern_c":
        handler = f'extern "C" {{ {handler} }}'
    ns = space.path if space.reopen else ""
    named = (
        ""
        if edit == "callback_typedef_added"
        else f"{space.path}v_callback h = v_mine; "
    )
    target = "h" if named else "v_mine"
    return Pair(
        (f"{support}\n{old[0]}", f"{support}\n{new[0]}"),
        (f"{a.defs}\n{old[1]}", f"{b.defs}\n{new[1]}"),
        f"{named}r += {ns}v_run({target});",
        f"{a.defs}\n{handler}",
    )


VARIABLE_EDITS = (
    "variable_added",
    "variable_removed",
    "variable_renamed",
    "retyped_same_size",
    "size_grows",
    "size_shrinks",
    "cv_change",
    "visibility_change",
)
STATIC_MEMBER_EDITS = (
    "static_member_added",
    "static_member_removed",
    "static_member_retyped",
    "static_member_cv_change",
    "static_member_access_narrowed",
)
TYPEDEF_EDITS = (
    "typedef_added",
    "typedef_removed",
    "typedef_renamed",
    "respelled",
    "retarget_size_change",
    "retarget_same_size",
    "retarget_pointee",
)
CALLBACK_EDITS = (
    "callback_param_added",
    "callback_param_removed",
    "callback_param_retyped",
    "callback_param_pointee_cv",
    "callback_return_changed",
    "callback_noexcept_change",
    "callback_typedef_added",
    "callback_typedef_removed",
)
