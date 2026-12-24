# SPDX-License-Identifier: Apache-2.0
"""Libraries in which two entities are easy to confuse.

Each scenario states one library as ordered declarations, one edit of one
entity, and rewrites that must change nothing: another spelling, another
declaration order, another name of something private. ``run.identity_campaign``
measures that the edit moves only ``owner`` and that each rewrite moves
nothing, then requires abicheck to say the same for every combination.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from abiforge.model.claim_fixtures import Side

Rewrite = tuple[str, str]


@dataclass(frozen=True)
class Scenario:
    name: str
    #: Public declarations. ``reorder`` lists an equally valid order.
    header: tuple[str, ...]
    source: tuple[str, ...]
    edit: tuple[Rewrite, ...]
    #: The entities whose measured facts the edit changes, and no others.
    owner: frozenset[str]
    reorder: tuple[int, ...] = ()
    #: Another spelling of the same declarations.
    respell: tuple[Rewrite, ...] = ()
    #: A new name for something no consumer can see.
    rename: tuple[Rewrite, ...] = ()
    lang: str = "c++"
    version_script: str = ""
    more_sources: tuple[str, ...] = ()
    #: Entities a wrong match would name instead.
    siblings: frozenset[str] = field(default_factory=frozenset)

    def side(self, *, edited: bool = False, variant: str = "") -> Side:
        order = self.reorder if variant == "reorder" else range(len(self.header))
        blocks = [self.header[i] for i in order]
        rewrites = list(self.edit) if edited else []
        # The edit goes first: a rewrite may touch the same declaration.
        rewrites += {"respell": self.respell, "rename": self.rename}.get(variant, ())
        out = Side(
            "\n".join(blocks) + "\n",
            "\n".join(self.source) + "\n",
            self.version_script,
            self.more_sources,
        )
        if variant == "relink":
            units = (out.source, *out.more_sources)[::-1]
            out = replace(out, source=units[0], more_sources=units[1:])
        for old, new in rewrites:
            changed = replace(
                out,
                header=out.header.replace(old, new),
                source=out.source.replace(old, new),
                version_script=out.version_script.replace(old, new),
                more_sources=tuple(t.replace(old, new) for t in out.more_sources),
            )
            if changed == out:
                raise ValueError(f"{self.name}: rewrite {old!r} matches nothing")
            out = changed
        return out

    def variants(self) -> tuple[str, ...]:
        """The rewrites this scenario has. ``relink`` turns its units around."""
        named = tuple(v for v in ("reorder", "respell", "rename") if getattr(self, v))
        return (*named, "relink") if self.more_sources else named


def _named(*names: str) -> frozenset[str]:
    return frozenset(names)


SCENARIOS = (
    Scenario(
        "same_leaf_in_two_namespaces",
        (
            "namespace a { struct R { int x; int y; }; int use(R *); }",
            "namespace b { struct R { int x; int y; }; int use(R *); }",
        ),
        (
            "namespace a { int use(R *r) { return r != 0; } }",
            "namespace b { int use(R *r) { return r != 0; } }",
        ),
        (("namespace b { struct R { int x;", "namespace b { struct R { int x, gap;"),),
        _named("b::R"),
        (1, 0),
        (("int use(R *);", "int use(struct R *);"),),
        (("(R *r)", "(R *renamed)"), ("return r !=", "return renamed !=")),
        siblings=_named("a::R"),
    ),
    Scenario(
        "nested_namespace_and_nested_class",
        (
            "namespace a { struct R { int x; }; }",
            "namespace a { namespace a { struct R { int x; }; } }",
            "struct Outer { struct R { int x; } in; };",
            "int f(a::R *); int g(a::a::R *); int h(Outer *);",
        ),
        (
            "int f(a::R *p) { return p != 0; }",
            "int g(a::a::R *p) { return p != 0; }",
            "int h(Outer *p) { return p != 0; }",
        ),
        (
            (
                "namespace a { namespace a { struct R { int x; }",
                "namespace a { namespace a { struct R { int x; int w; }",
            ),
        ),
        _named("a::a::R"),
        (2, 1, 0, 3),
        (("int g(a::a::R *);", "int g(::a::a::R *);"),),
        (("(Outer *p) { return p", "(Outer *q) { return q"),),
        siblings=_named("a::R", "Outer::R", "Outer"),
    ),
    Scenario(
        "anonymous_namespace_twin",
        ("struct R { int x; int y; };", "int use(R *); int size();"),
        (
            "namespace { namespace d { struct R { char c; }; } int hidden(d::R *r) "
            "{ return r != 0; } }",
            "int use(R *r) { return r != 0; }",
            "int size() { d::R r; return hidden(&r); }",
        ),
        (("struct R { int x; int y; };", "struct R { int y; int x; };"),),
        _named("R"),
        (),
        (("int use(R *);", "int use(struct R *);"),),
        (("hidden", "secret"), ("namespace d", "namespace e"), ("d::R", "e::R")),
    ),
    Scenario(
        "local_and_unnamed_records",
        (
            "struct R { struct { int x; int y; } first; struct { int x; int y; } second; };",
            "int use(R *);",
        ),
        ("int use(R *r) { struct R2 { char x; } l = {1}; return r != 0 && l.x; }",),
        (("{ int x; int y; } second", "{ int x; int gap; int y; } second"),),
        _named("R"),
        (),
        (("int use(R *);", "int use(struct R *);"),),
        (("R2", "R3"),),
    ),
    Scenario(
        "forward_declaration",
        (
            "struct R; struct S;",
            "int use(R *, S *);",
            "struct R { int x; int y; };",
            "struct S { int x; int y; };",
        ),
        ("int use(R *r, S *s) { return r && s; }",),
        (("struct S { int x; int y; };", "struct S { int x; long y; };"),),
        _named("S"),
        (0, 3, 2, 1),
        (("struct R; struct S;", "class S; struct R; struct S; struct R;"),),
        (("(R *r, S *s) { return r && s", "(R *p, S *q) { return p && q"),),
        siblings=_named("R"),
    ),
    Scenario(
        "typedef_chain",
        (
            "typedef struct R { int x; int y; } R0; typedef R0 R1; typedef R1 *R2;",
            "struct S { R1 a; }; int use(R2, struct S *);",
        ),
        ("int use(R2 r, struct S *s) { return r && s; }",),
        (("{ int x; int y; } R0", "{ int x; int gap; int y; } R0"),),
        _named("R", "S"),
        # No respelling. An alias can carry an attribute that the header
        # frontends do not record, so abicheck reports another alias.
        rename=(
            (
                "R2 r, struct S *s) { return r && s",
                "R2 p, struct S *q) { return p && q",
            ),
        ),
        lang="c",
    ),
    Scenario(
        "alias_template",
        (
            "template <class T> struct Box { T v; int tag; };",
            "template <class T> using Alias = Box<T>;",
            "int f(Alias<int> *); int g(Alias<double> *);",
        ),
        (
            "int f(Alias<int> *p) { return p != 0; }",
            "int g(Alias<double> *p) { return p != 0; }",
            "template struct Box<int>; template struct Box<double>;",
        ),
        (("{ T v; int tag; }", "{ int tag; T v; }"),),
        _named("Box<int>", "Box<double>"),
        (),
        (("int f(Alias<int> *);", "int f(Box<int> *);"),),
        (("(Alias<int> *p) { return p", "(Alias<int> *q) { return q"),),
    ),
    Scenario(
        "one_specialization_of_two",
        (
            "template <class T> struct Box { T v; int tag; };",
            "template <> struct Box<int> { int v; int tag; };",
            "int f(Box<int> *); int g(Box<unsigned> *);",
        ),
        (
            "int f(Box<int> *p) { return p != 0; }",
            "int g(Box<unsigned> *p) { return p != 0; }",
            "template struct Box<unsigned>;",
        ),
        (("Box<int> { int v; int tag; }", "Box<int> { int tag; int v; }"),),
        _named("Box<int>"),
        (),
        (("int g(Box<unsigned> *);", "int g(Box<unsigned int> *);"),),
        (("(Box<int> *p) { return p", "(Box<int> *q) { return q"),),
        siblings=_named("Box<unsigned int>"),
    ),
    Scenario(
        "overload_set",
        ("int f(int);", "int f(long);", "int f(int, int);", "int f(const char *);"),
        (
            "int f(int) { return 1; }",
            "int f(long) { return 2; }",
            "int f(int, int) { return 3; }",
            "int f(const char *) { return 4; }",
        ),
        (("int f(long)", "int f(double)"),),
        _named("_Z1fl", "_Z1fd"),
        (3, 2, 1, 0),
        (("int f(const char *);", "int f(char const *);"),),
        (("int f(int) {", "int f(int named) { (void)named;"),),
        siblings=_named("_Z1fi", "_Z1fii", "_Z1fPKc"),
    ),
    Scenario(
        "two_translation_units",
        (
            "struct R { int x; int y; }; struct S { int x; int y; };",
            "int f(R *); int g(S *);",
        ),
        (
            "static int helper(R *r) { return r != 0; }",
            "int f(R *r) { return helper(r); }",
        ),
        (("struct S { int x; int y; }", "struct S { int y; int x; }"),),
        _named("S"),
        (),
        (("int g(S *);", "int g(struct S *);"),),
        (("helper", "assist"),),
        more_sources=(
            "static int helper(S *s) { return s != 0; }\nint g(S *s) { return helper(s); }\n",
        ),
        siblings=_named("R"),
    ),  # fmt: skip
    Scenario(
        "equivalent_parameter_spellings",
        (
            "enum E { E_A, E_B }; typedef unsigned int u32;",
            "int f(unsigned, const char *, int[4], int (*)(int)); int g(u32, enum E);",
        ),
        (
            "int f(unsigned a, const char *b, int *c, int (*d)(int)) "
            "{ return a && b && c && d; }",
            "int g(u32 a, enum E e) { return a && e; }",
        ),
        (("typedef unsigned int u32;", "typedef unsigned long u32;"),),
        _named("g"),
        (),
        (
            (
                "int f(unsigned, const char *, int[4], int (*)(int));",
                "int f(unsigned int x, char const *, int *, int (int));",
            ),
        ),
        (("E_A, E_B };", "E_A, E_B, };"),),
        lang="c",
        siblings=_named("f"),
    ),  # fmt: skip
    Scenario(
        "repeated_member_names",
        (
            "struct A { int value; int size; }; struct B { int value; int size; };",
            "union C { int value; int size; }; int use(struct A *, struct B *, union C *);",
        ),
        ("int use(struct A *a, struct B *b, union C *c) { return a && b && c; }",),
        (("struct B { int value; int size; }", "struct B { int size; int value; }"),),
        _named("B"),
        (),
        (("struct A { int value; int size; }", "struct A { int value, size; }"),),
        (
            (
                "struct A *a, struct B *b, union C *c) { return a && b && c",
                "struct A *p, struct B *q, union C *r) { return p && q && r",
            ),
        ),
        lang="c",
        siblings=_named("A", "C"),
    ),  # fmt: skip
    Scenario(
        "shadowed_base_member",
        (
            "struct Base { int value; int own; };",
            "struct Derived : Base { int value; int extra; };",
            "int use(Derived *);",
        ),
        ("int use(Derived *d) { return d != 0; }",),
        (("Base { int value; int extra; }", "Base { int extra; int value; }"),),
        _named("Derived"),
        (),
        (("Derived : Base", "Derived : public Base"),),
        (("(Derived *d) { return d", "(Derived *p) { return p"),),
        siblings=_named("Base"),
    ),
    Scenario(
        "elf_aliases",
        ("int first(int); int second(int); int third(int);",),
        (
            "int first(int v) { return v; }",
            'int second(int v) __attribute__((alias("first")));',
            "int third(int v) { return v + 1; }",
        ),
        (
            (" int second(int);", ""),
            ('int second(int v) __attribute__((alias("first")));', ""),
        ),
        _named("second"),
        (),
        (("int first(int);", "int first(signed int);"),),
        (("int third(int v) { return v +", "int third(int w) { return w +"),),
        lang="c",
        siblings=_named("first", "third"),
    ),
    Scenario(
        "symbol_versions",
        ("int f(int); int g(int);",),
        (
            "int f_v1(int v) { return v; } int f_v2(int v) { return v + 1; }",
            '__asm__(".symver f_v1,f@V1"); __asm__(".symver f_v2,f@@V2");',
            "int g(int v) { return v; }",
        ),
        (
            ('__asm__(".symver f_v1,f@V1"); ', '__asm__(".symver f_v1,f@V0"); '),
            ("V1 {", "V0 { }; V1 {"),
        ),
        _named("f", "V0"),
        (),
        (("int g(int);", "int g(signed int);"),),
        (("int g(int v) { return v;", "int g(int w) { return w;"),),
        lang="c",
        version_script="V1 { global: g; local: f_v1; f_v2; }; V2 { } V1;\n",
        siblings=_named("g"),
    ),
    Scenario(
        "private_twin_in_another_unit",
        (
            "struct S { int a; int b; };",
            "int use(struct S *); extern int (*const looks)(void);",
        ),
        ("int use(struct S *s) { return s->a; }",),
        (("S { int a; int b; }", "S { int b; int a; }"),),
        _named("S"),
        (),
        (("int use(struct S *); ", "extern int use(struct S *); "),),
        (("int x; int y;", "int u; int v;"),),
        lang="c",
        more_sources=(
            # No ``api.h`` layout reaches this one: the tag is its own scope.
            "static int look(void) { struct S { int x; int y; } s = {1, 2};"
            " return *(int *)&s; } int (*const looks)(void) = look;",
        ),
    ),
)
