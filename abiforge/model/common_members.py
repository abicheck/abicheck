"""Common edits of the members a class declares or leaves to the compiler."""

from __future__ import annotations

from abiforge.model.common_edits import Form, Step


def _holder(members: str, source: str = "", client: str = "") -> Form:
    return Form(
        f"struct $ {{ {members} int v; }};\nint $_get($ s);",
        f"int $_get($ s) {{ return s.v; }}\n{source}",
        client or "$ s; s.v = 3; $ t(s); t = s; r = $_get(t);",
    )


def member_steps() -> list[Step]:
    out: list[Step] = []

    def by_reference(members: str) -> Form:
        return Form(
            f"struct $ {{ {members} int v; }};\nint $_get(const $ &s);",
            "int $_get(const $ &s) { return s.v; }",
            "$ s; s.v = 3; $ t(s); t = s; r = $_get(t);",
        )

    declared = _holder(
        "$() {} $(const $ &) = default; $ &operator=(const $ &) = default;"
    )
    out += [
        Step(
            "cxx_defaulted_copies_dropped",
            "rule_of_zero",
            declared,
            _holder("$() {}"),
            "none",
            "the compiler declares the same copy operations and adds moves",
            sibling="cxx_copies_deleted",
            edit_classes=("special_member/move_added",),
            fixture="cxx_copies",
        ),
        Step(
            "cxx_copies_deleted",
            "rule_of_zero",
            declared,
            _holder("$() {} $(const $ &) = delete; $ &operator=(const $ &) = delete;"),
            "binary",
            "without a copy or move constructor that is not deleted, the argument "
            "moves to memory (Itanium C++ ABI 3.1.1), and copying clients do not "
            "compile",
            kinds=("FUNC_DELETED INLINE_FUNCTION_REMOVED",),
            sibling="cxx_defaulted_copies_dropped",
            edit_classes=("special_member/copy_deleted",),
            fixture="cxx_copies",
        ),
        *(
            Step(
                f"cxx_copies_{how}_behind_reference",
                "rule_of_zero",
                by_reference(
                    "$() {} $(const $ &) = default; $ &operator=(const $ &) = default;"
                ),
                by_reference(members),
                breaks,
                why,
                kinds=kinds,
                sibling=f"cxx_copies_{other}_behind_reference",
                edit_classes=(
                    "special_member/move_added"
                    if how == "dropped"
                    else "special_member/copy_deleted",
                ),
                fixture="cxx_copies_behind_reference",
            )
            for how, members, breaks, why, kinds, other in (
                (
                    "dropped",
                    "$() {}",
                    "none",
                    "the compiler declares the same copy operations and adds moves",
                    (),
                    "deleted",
                ),
                (
                    "deleted",
                    "$() {} $(const $ &) = delete; $ &operator=(const $ &) = delete;",
                    "source",
                    "the exported function and the layout are the same: only a client "
                    "that copies stops compiling",
                    ("FUNC_DELETED INLINE_FUNCTION_REMOVED",),
                    "dropped",
                ),
            )
        ),
        Step(
            "cxx_empty_inline_destructor_dropped",
            "rule_of_zero",
            Form(
                "struct $ { ~$() {} int v; };\nint $_get(const $ &s);",
                "int $_get(const $ &s) { return s.v; }",
                "$ s; s.v = 3; r = $_get(s);",
            ),
            Form(
                "struct $ { int v; };\nint $_get(const $ &s);",
                "int $_get(const $ &s) { return s.v; }",
            ),
            "none",
            "the implicit destructor does the same, and no entry point passes the "
            "class by value",
            sibling="cxx_destructor_added_to_value_argument",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=("special_member/dtor_removed",),
        ),
    ]
    plain = _holder("")
    out += [
        Step(
            "cxx_destructor_added_to_value_argument",
            "triviality_and_passing",
            plain,
            _holder("~$() {}"),
            "binary",
            "a non-trivial destructor moves the argument from a register to memory "
            "(Itanium C++ ABI 3.1.1)",
            kinds=(
                "TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED "
                "CALLING_CONVENTION_CHANGED",
            ),
            sibling="cxx_copy_assignment_added_to_value_argument",
            edit_classes=("struct/record_triviality_change",),
            fixture="cxx_value_argument",
        ),
        Step(
            "cxx_copy_assignment_added_to_value_argument",
            "triviality_and_passing",
            plain,
            _holder("$ &operator=(const $ &o) { v = o.v; return *this; }"),
            "none",
            "passing depends on the copy and move constructors and the destructor "
            "only; std::is_trivially_copyable flips",
            sibling="cxx_destructor_added_to_value_argument",
            verdict=("NO_CHANGE", "API_BREAK"),
            edit_classes=("struct/record_triviality_change",),
            fixture="cxx_value_argument",
        ),
    ]
    pointed = Form(
        "struct $ { int v; };\nint $_get(const $ *p, const $ &q);",
        "int $_get(const $ *p, const $ &q) { return p->v + q.v; }",
        "$ s; s.v = 3; r = $_get(&s, s);",
    )
    out += [
        Step(
            f"cxx_{name}_added_to_pointed_to_type",
            "triviality_and_passing",
            pointed,
            Form(
                pointed.header.replace("{ int v", f"{{ {members} int v"), pointed.source
            ),
            "none",
            "the library passes the type by address only; std::is_trivially_copyable "
            "flips",
            sibling="cxx_destructor_added_to_value_argument",
            # ``const T *`` may lead to an array the library frees, and an array of
            # a class with a destructor has a cookie (Itanium C++ ABI 2.7).
            verdict=(
                "NO_CHANGE",
                "BREAKING" if name == "destructor" else "API_BREAK",
            ),
            edit_classes=("struct/record_triviality_change",),
            fixture="cxx_pointed_to",
            point={"member": name},
        )
        for name, members in (
            ("destructor", "~$() {}"),
            ("copy_constructor", "$() {} $(const $ &o) : v(o.v) {}"),
        )
    ]
    based = Form(
        "struct $_b { int k; };\nstruct $ : $_b { int v; };\nint $_get($ s);",
        "int $_get($ s) { return s.v; }",
        "$ s; s.v = 3; r = $_get(s);",
    )
    out += [
        Step(
            "cxx_destructor_added_to_derived_value_argument",
            "triviality_and_passing",
            based,
            Form(based.header.replace("{ int v", "{ ~$() {} int v"), based.source),
            "binary",
            "a base does not make a class non-trivial; the destructor does",
            kinds=(
                "TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED "
                "CALLING_CONVENTION_CHANGED",
            ),
            sibling="cxx_base_member_respelled",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
        Step(
            "cxx_copies_deleted_on_derived_value_argument",
            "triviality_and_passing",
            based,
            Form(
                based.header.replace(
                    "{ int v",
                    "{ $() = default; $($ &&) = default; $(const $ &) = delete; int v",
                ),
                based.source,
            ),
            "source",
            "a deleted copy beside a trivial move still passes in registers; only "
            "copying clients fail",
            kinds=("FUNC_DELETED INLINE_FUNCTION_REMOVED",),
            sibling="cxx_base_member_respelled",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
        Step(
            "cxx_base_member_respelled",
            "triviality_and_passing",
            based,
            Form(based.header.replace("int k", "signed int k"), based.source),
            "none",
            "`signed int` is `int`",
            sibling="cxx_copies_deleted_on_derived_value_argument",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
    ]
    aggregate = Form(
        "struct $ { alignas(8) long long w; int h; };\nint $_get(const $ *s);",
        "int $_get(const $ *s) { return s->h; }",
        "$ s = {1, 2}; r = $_get(&s);",
    )
    for name, members, breaks, why, sibling in (
        (
            "private_data_added",
            "",
            "source",
            "a private data member in the tail padding: size and offsets stay, and "
            "`$ s = {1, 2}` no longer compiles",
            "friend_added",
        ),
        (
            "constructor_added",
            "$() : w(0), h(0) {}",
            "source",
            "a user-provided constructor: `$ s = {1, 2}` no longer compiles",
            "method_added",
        ),
        (
            "friend_added",
            "private: friend int $_peek(const $ *); public:",
            "none",
            "a friend and access labels without private data leave an aggregate",
            "constructor_added",
        ),
        (
            "method_added",
            "long area() const { return w * h; }",
            "none",
            "a member function leaves an aggregate",
            "constructor_added",
        ),
    ):
        out.append(
            Step(
                f"cxx_aggregate_{name}",
                "aggregate_status",
                aggregate,
                Form(
                    aggregate.header.replace(
                        "{ alignas(8) long long w; int h;",
                        f"{{ {members} alignas(8) long long w; int h;"
                        + (" private: int hidden;" * (name == "private_data_added")),
                    ),
                    aggregate.source
                    + (
                        # GCC gives a function first declared by a friend
                        # declaration no visibility from the header's pragma.
                        '\n__attribute__((visibility("default"))) '
                        "int $_peek(const $ *s) { return (int)s->w; }"
                        * ("$_peek" in members)
                    ),
                ),
                breaks,
                why.replace("$", "S"),
                kinds=("AGGREGATE_INITIALIZATION_LOST",) if breaks != "none" else (),
                sibling=f"cxx_aggregate_{sibling}",
                edit_classes=(
                    {
                        "private_data_added": "struct/insert_tail_absorbed",
                        "constructor_added": "special_member/ctor_first_added",
                        "friend_added": "class/friend_class_added",
                        "method_added": "method/method_added",
                    }[name],
                ),
                fixture="cxx_aggregate",
                # The tail padding holds the private member.
                needs=("natural_layout",) if name == "private_data_added" else (),
            )
        )
    first_use = Form(
        "struct $ { int x; int y; };\nint $_get(const $ *s);",
        "int $_get(const $ *s) { return s->y; }",
        "$ s; s.x = 1; s.y = 2; r = $_get(&s);",
    )
    out += [
        Step(
            f"cxx_first_use_of_{name}",
            "first_use_of_implicit_member",
            first_use,
            Form(first_use.header + "\n" + use, first_use.source),
            "none",
            "the class text is unchanged; a header use makes the compiler define "
            "what it already declared",
            sibling="cxx_default_constructor_deleted",
            edit_classes=(
                "struct/record_added"
                if name == "base_constructor"
                else "inline_function/inline_added",
            ),
            fixture="cxx_first_use",
            point={"use": name},
        )
        for name, use in (
            (
                "default_constructor",
                "inline $ $_origin() { $ p; p.x = 0; p.y = 0; return p; }",
            ),
            ("copy_assignment", "inline void $_set($ &a, const $ &b) { a = b; }"),
            ("base_constructor", "struct $_d : $ { $_d() : z(0) {} int z; };"),
        )
    ]
    out.append(
        Step(
            "cxx_default_constructor_deleted",
            "first_use_of_implicit_member",
            first_use,
            Form(
                first_use.header.replace("{ int x", "{ $() = delete; int x"),
                first_use.source,
            ),
            "source",
            "`$ s;` no longer compiles".replace("$", "S"),
            kinds=(
                "INLINE_FUNCTION_REMOVED FUNC_DELETED AGGREGATE_INITIALIZATION_LOST "
                "DELETED_OVERLOAD_ADDED",
            ),
            sibling="cxx_first_use_of_default_constructor",
            edit_classes=("special_member/default_ctor_lost",),
            fixture="cxx_first_use",
        )
    )
    return out
