#!/usr/bin/env python3
"""Count the declaration edits real library releases make in their public headers.

Reads two header trees (one distribution release each), parses every sampled
header with libclang and classifies the difference of each declaration. Nothing
here imports abicheck or abiforge: the labels describe the source edit, and
``labels.csv`` maps them to abiforge edit classes afterwards.

    survey.py scan TREE OUT.json --packages packages.txt [--shard K/N]
    survey.py diff OLD.json NEW.json RESULT.csv PATTERNS.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

PER_LIBRARY = 60  # headers sampled per library, the same names in both trees


def libraries(path: Path) -> list[dict]:
    """One library per line: name | language | header globs (under usr/include)."""
    rows = []
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, lang, globs, *extra = (p.strip() for p in line.split("|"))
            rows.append(
                {
                    "name": name,
                    "lang": lang,
                    "globs": globs.split(),
                    "args": extra[0].split() if extra else [],
                }
            )
    return rows


def include_roots(tree: Path) -> list[Path]:
    base = tree / "usr/include"
    return [base, base / "x86_64-linux-gnu", *sorted(tree.glob("usr/lib/llvm-*/include"))]


def headers(tree: Path, lib: dict) -> dict[str, Path]:
    """Sampled headers by the path a consumer writes, stable across releases."""
    found = {}
    for root in include_roots(tree):
        for pattern in lib["globs"]:
            for p in sorted(root.glob(pattern)):
                rel = str(p.relative_to(root))
                if "*" in pattern.split("/")[0]:  # include/NAME-9.1/...: one name
                    rel = re.sub(r"^([^/]*?)-\d+(\.\d+)*/", r"\1/", rel)
                if p.is_file() and not re.search(
                    r"(^|/)(detail|details|impl|internal|private|test|tests)/", rel
                ):
                    found.setdefault(rel, p)
    keep = sorted(found, key=lambda r: hashlib.sha256(r.encode()).hexdigest())
    return {r: found[r] for r in keep}


def system_args(lang: str) -> list[str]:
    driver = ["clang", "-x", lang, "-E", "-v", "/dev/null"]
    text = subprocess.run(driver, capture_output=True, text=True, check=True).stderr
    block = text.split("search starts here:")[-1].split("End of search list")[0]
    return [f"-isystem{p.strip()}" for p in block.splitlines() if p.strip()]


def scan(tree: Path, lib: dict, common: set[str], ci) -> dict:
    lang = "c++" if lib["lang"] == "c++" else "c"
    args = ["-x", lang, "-std=" + ("c++20" if lang == "c++" else "gnu17"), "-w"]
    args += [f"-I{r}" for r in include_roots(tree)]
    for extra in lib["args"]:
        args += [f"-I{r / extra}" for r in include_roots(tree)]
    # Generated configuration headers and C++ wrapper configs live beside the library.
    args += [f"-I{p}" for p in sorted(tree.glob("usr/lib/x86_64-linux-gnu/*/include"))]
    args += system_args(lang)
    opts = (
        ci.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES
        | ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD
        | ci.TranslationUnit.PARSE_INCOMPLETE
    )
    index = ci.Index.create()
    decls: dict[str, dict] = {}
    status = Counter()
    good = []
    texts: dict[str, str] = {}
    for rel, path in headers(tree, lib).items():
        if rel not in common:
            continue
        try:
            unit = index.parse(str(path), args=args, options=opts)
        except ci.TranslationUnitLoadError:
            status["unparsed"] += 1
            continue
        fatal = any(d.severity >= 4 for d in unit.diagnostics)
        status["fatal" if fatal else "parsed"] += 1
        if not fatal:
            good.append(rel)
            walker = Walker(str(path), rel, ci, decls, tokens(unit, str(path), ci))
            walker.run(unit.cursor)
            texts[rel] = hashlib.sha256("\n".join(walker.spelled).encode()).hexdigest()[:16]
    return {"status": dict(status), "headers": good, "decls": decls, "texts": texts,
            "files": sorted(headers(tree, lib))}


def tokens(unit, path: str, ci) -> list[tuple[int, str]]:
    """The header's tokens without comments, each with its offset."""
    file = unit.get_file(path)
    whole = ci.SourceRange.from_locations(
        ci.SourceLocation.from_offset(unit, file, 0),
        ci.SourceLocation.from_offset(unit, file, Path(path).stat().st_size))
    return [(t.extent.start.offset, t.spelling) for t in unit.get_tokens(extent=whole)
            if t.kind != ci.TokenKind.COMMENT]


def unplaced(fact):
    """*fact* without the file and line clang names an unnamed type by."""
    if isinstance(fact, str):
        return re.sub(r"\((unnamed|anonymous)( \w+)? at [^)]*\)", r"(\1\2)", fact)
    if isinstance(fact, dict):
        return {k: unplaced(v) for k, v in fact.items()}
    return [unplaced(v) for v in fact] if isinstance(fact, list) else fact


#: What an attribute, or the macro a library gives one through, is about.
ATTRIBUTES = {
    "deprecat": "deprecated", "inline": "always_inline", "flatten": "always_inline",
    "nonnull": "nonnull", "nodiscard": "warn_unused_result", "warn_unused": "warn_unused_result",
    "must_use": "warn_unused_result", "unused": "unused", "sanitize": "no_sanitize",
    "ubsan": "no_sanitize", "unavailable": "unavailable", "noreturn": "noreturn",
    "printf": "format", "format": "format", "malloc": "malloc", "alloc_": "malloc",
    "visib": "visibility", "export": "visibility", "_api": "visibility", "_dll": "visibility",
    "packed": "packed", "align": "aligned", "abi_tag": "abi_tag", "asm": "asm",
}


def attribute_name(text: str) -> str:
    low = text.lower()
    return next((name for part, name in ATTRIBUTES.items() if part in low), "other")


class Walker:
    """Collect the facts of every declaration written in one header."""

    def __init__(self, path: str, rel: str, ci, out: dict, toks: list[tuple[int, str]]) -> None:
        self.offsets, self.spelled = [o for o, _ in toks], [t for _, t in toks]
        self.path, self.rel, self.k, self.ci, self.out = path, rel, ci.CursorKind, ci, out
        k = self.k
        self.records = {
            k.STRUCT_DECL: "struct",
            k.CLASS_DECL: "class",
            k.UNION_DECL: "union",
            k.CLASS_TEMPLATE: "class_template",
            k.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION: "partial_specialization",
        }
        self.functions = {
            k.FUNCTION_DECL,
            k.CXX_METHOD,
            k.CONSTRUCTOR,
            k.DESTRUCTOR,
            k.CONVERSION_FUNCTION,
            k.FUNCTION_TEMPLATE,
        }

    def run(self, root) -> None:
        for c in root.get_children():
            if not self.is_own(c):
                continue
            if c.kind == self.k.MACRO_DEFINITION:
                self.macro(c)
            elif c.kind == self.k.INCLUSION_DIRECTIVE:
                self.add("include", (), f"{self.rel}: {c.spelling}")
            else:
                self.visit(c, (), "")

    def add(self, kind: str, scope: tuple, name: str, key: str = "", **facts) -> None:
        full = "::".join((*scope, name))
        self.out.setdefault(f"{kind} {full}{key}", {"kind": kind, "name": full, "header": self.rel, **unplaced(facts)})

    def macro(self, c) -> None:
        toks = self.words(c)
        if len(toks) > 1:  # a guard or an empty marker carries no value
            func = c.is_macro_function_like() if hasattr(c, "is_macro_function_like") else bool(self.ci.conf.lib.clang_Cursor_isMacroFunctionLike(c))
            self.add("macro", (), c.spelling, function_like=func, body=" ".join(toks[1:]))

    def own_children(self, c):
        """What a namespace or linkage block holds, but for what a header
        included inside it declares."""
        return (d for d in c.get_children() if self.is_own(d))

    def is_own(self, c) -> bool:
        """Written in this header, or by a macro it uses."""
        lib, loc = self.ci.conf.lib, c.location
        if lib.clang_Location_isFromMainFile(loc):
            return True
        if lib.clang_Location_isInSystemHeader(loc):
            return False
        return loc.file is not None and loc.file.name == self.path

    def visit(self, c, scope: tuple, access: str) -> None:
        k, kind = self.k, c.kind
        if kind == k.NAMESPACE:
            inline = bool(self.ci.conf.lib.clang_Cursor_isInlineNamespace(c))
            inner = scope if inline or not c.spelling else (*scope, c.spelling)
            if inline:
                self.add("inline_namespace", scope, c.spelling)
            for d in self.own_children(c):
                self.visit(d, inner, "")
        elif "deduction guide" in c.spelling:
            self.add("deduction_guide", scope, self.text(c)[:200])
        elif kind == k.USING_DIRECTIVE:
            self.add("using_directive", scope, self.text(c))
        elif kind == k.STATIC_ASSERT:
            self.add("static_assert", scope, self.text(c)[:200])
        elif kind in (k.LINKAGE_SPEC, k.UNEXPOSED_DECL):
            for d in self.own_children(c):
                self.visit(d, scope, access)
        elif kind in self.records:
            self.record(c, scope, access)
        elif kind in self.functions:
            self.function(c, scope, access)
        elif kind == k.ENUM_DECL:
            self.enum(c, scope, access)
        elif kind in (k.TYPEDEF_DECL, k.TYPE_ALIAS_DECL):
            self.add("typedef", scope, c.spelling, alias=kind == k.TYPE_ALIAS_DECL,
                     access=access, type=c.underlying_typedef_type.spelling, fnptr=self.fnptr(c.underlying_typedef_type))
        elif kind == k.TYPE_ALIAS_TEMPLATE_DECL:
            self.add("alias_template", scope, c.spelling, access=access, text=self.text(c))
        elif kind == k.VAR_DECL:
            self.variable(c, scope, access)
        elif kind == k.USING_DECLARATION:
            self.add("using_declaration", scope, self.text(c), access=access)
        elif kind == k.NAMESPACE_ALIAS:
            self.add("namespace_alias", scope, c.spelling, text=self.text(c))
        elif kind == k.CONCEPT_DECL:
            self.add("concept", scope, c.spelling, text=self.text(c))
        elif kind == k.FRIEND_DECL:
            self.add("friend", scope, self.text(c)[:120])

    def words(self, c) -> list[str]:
        """The tokens of one declaration, from the one reading of the file."""
        extent = c.extent
        return self.spelled[bisect_left(self.offsets, extent.start.offset)
                            : bisect_left(self.offsets, extent.end.offset)]

    def text(self, c) -> str:
        return " ".join(self.words(c))

    def fnptr(self, t) -> bool:
        t = t.get_canonical()
        kinds = self.ci.TypeKind
        return t.kind == kinds.POINTER and t.get_pointee().kind in (
            kinds.FUNCTIONPROTO, kinds.FUNCTIONNOPROTO)

    def attributes(self, c) -> list[str]:
        out = set()
        for d in c.get_children():
            if d.kind.is_attribute():
                out.add(d.kind.name.lower() if d.kind != self.k.UNEXPOSED_ATTR else attribute_name(self.text(d)))
        if c.availability == self.ci.AvailabilityKind.DEPRECATED:
            out.add("deprecated")
        return sorted(out)

    def template_parameters(self, c) -> list[list[str]]:
        k = self.k
        out = []
        for d in c.get_children():
            if d.kind in (k.TEMPLATE_TYPE_PARAMETER, k.TEMPLATE_NON_TYPE_PARAMETER,
                          k.TEMPLATE_TEMPLATE_PARAMETER):
                text = self.text(d)
                head, _, default = text.partition("=")
                kind = d.kind.name.split("_")[1] + (" ..." if "..." in head else "")
                plain = {"typename", "class", "...", d.spelling, "template", "<", ">", ",", ""}
                bound = "" if kind.startswith("NON") else " ".join(
                    w for w in head.split() if w not in plain)
                out.append([kind, d.type.spelling if kind.startswith("NON") else "", default.strip(), bound])
        return out

    def function(self, c, scope: tuple, access: str) -> None:
        k = self.k
        params = []
        head = []
        for t in self.words(c):
            if t == "{":
                break
            head.append(t)
        for p in (d for d in c.get_children() if d.kind == k.PARM_DECL):
            text = self.text(p)
            _, eq, default = text.partition("=")
            params.append([p.type.spelling, p.spelling, default.strip() if eq else None])
        template = c.kind == k.FUNCTION_TEMPLATE
        tail = " ".join(head).rpartition(")")[2]
        member = bool(access)
        kind = {
            k.CONSTRUCTOR: "constructor", k.DESTRUCTOR: "destructor",
            k.CONVERSION_FUNCTION: "conversion",
        }.get(c.kind, "method" if member else "function")
        cv = " const" if c.is_const_method() else ""
        ref = re.search(r"\)[^()]*?(&&?)", " ".join(head)[-40:])
        name = "~" + scope[-1] if kind == "destructor" and scope else c.spelling
        facts = dict(
            params=params, result=c.result_type.spelling, const=bool(cv),
            ref=ref.group(1) if ref and member else "",
            variadic=c.type.kind == self.ci.TypeKind.FUNCTIONPROTO and c.type.is_function_variadic(),
            static=c.is_static_method() or c.storage_class == self.ci.StorageClass.STATIC,
            virtual=c.is_virtual_method(), pure=c.is_pure_virtual_method(),
            override="override" in head, final="final" in head,
            noexcept=" ".join(re.findall(r"noexcept(?: \( .*? \))?|throw \( \)", " ".join(head))),
            explicit="explicit" in head, constexpr="constexpr" in head or "consteval" in head,
            consteval="consteval" in head,
            explicit_if=re.search(r"explicit \((.*?)\)", " ".join(head)) is not None,
            deduced=c.result_type.spelling in ("auto", "decltype(auto)", "const auto", "auto &", "auto &&"),
            object_parameter=re.search(r"\( this ", " ".join(head)) is not None,
            asm_label=next((head[i + 2] for i, t in enumerate(head[:-2])
                            if t in ("asm", "__asm__", "__asm")), ""),
            constraint=self.constraint(head, c.spelling),
            literal=c.spelling.startswith('operator""'),
            specialization=head[:3] == ["template", "<", ">"],
            inline="inline" in head, body="{" in self.words(c)[len(head):len(head) + 1],
            deleted=tail.endswith("= delete ;") or " ".join(head).endswith("= delete"),
            defaulted=" ".join(head).endswith("= default"),
            requires="requires" in head, access=access, attributes=self.attributes(c),
            operator=c.spelling.startswith("operator"), member=member,
            template=self.template_parameters(c) if template else None, special=kind,
            coroutine=False,
        )
        key = f"({','.join(p[0] for p in params)}){cv}" + (f"<{len(facts['template'])}>" if template else "")
        self.add("function", scope, name, key, **facts)

    @staticmethod
    def constraint(head: list[str], name: str) -> str:
        """The text of a requires-clause, before the name or after the parameters."""
        if "requires" not in head:
            return ""
        rest = head[head.index("requires"):]
        return " ".join(rest[:rest.index(name)] if name in rest else rest)

    def record(self, c, scope: tuple, access: str) -> None:
        k = self.k
        if not c.spelling or c.is_anonymous():
            return
        tag = self.records[c.kind]
        # A specialization shares its primary template's name; its arguments tell them apart.
        special = tag == "partial_specialization" or ("<" in c.displayname and tag != "class_template")
        name = c.displayname if special else c.spelling
        if special and tag != "partial_specialization":
            words = self.text(c).split()[:4]
            if words[:2] == ["extern", "template"] or (words[:1] == ["template"] and words[1:2] != ["<"]):
                self.add("instantiation", scope, name, declared=words[0] == "extern")
                return
        if not c.is_definition():
            self.add("forward", scope, name, tag=tag)
            return
        fields, bases, statics = [], [], []
        inner = (*scope, name)
        for d in c.get_children():
            acc = d.access_specifier.name.lower()
            if d.kind == k.FIELD_DECL:
                fields.append(dict(
                    name=d.spelling, type=d.type.spelling, access=acc,
                    bits=d.get_bitfield_width() if d.is_bitfield() else None,
                    mutable=d.is_mutable_field(), fnptr=self.fnptr(d.type),
                    array=d.type.kind == self.ci.TypeKind.CONSTANTARRAY,
                    init="=" in self.text(d) or "{" in self.text(d),
                    attributes=self.attributes(d)))
            elif d.kind == k.CXX_BASE_SPECIFIER:
                bases.append([d.type.spelling, bool(self.ci.conf.lib.clang_isVirtualBase(d)), acc])
            elif d.kind == k.VAR_DECL:
                self.variable(d, inner, acc)
            elif d.kind in self.records and d.is_anonymous():
                fields.append(dict(name="<anonymous>", type=tag, access=acc, bits=None, mutable=False,
                                   fnptr=False, array=False, init=False, attributes=[],
                                   text=self.text(d)))
            else:
                self.visit(d, inner, acc)
        head = []
        for t in self.words(c):
            if t == "{":
                break
            head.append(t)
        self.add("record", scope, name, tag="specialization" if special and tag != "partial_specialization" else tag,
                 constraint=self.constraint(head, c.spelling), fields=fields, bases=bases, statics=statics,
                 final="final" in head, attributes=self.attributes(c), access=access,
                 template=self.template_parameters(c) if "template" in tag else None)

    def enum(self, c, scope: tuple, access: str) -> None:
        values = [[d.spelling, d.enum_value] for d in c.get_children() if d.kind == self.k.ENUM_CONSTANT_DECL]
        name = c.spelling if c.spelling and not c.is_anonymous() else "<" + (values[0][0] if values else "") + ">"
        scoped = c.is_scoped_enum()
        self.add("enum", scope, name, values=values, scoped=scoped, access=access,
                 underlying=c.enum_type.spelling, fixed=":" in self.text(c).split("{")[0].replace("::", ""),
                 attributes=self.attributes(c), opaque=not c.is_definition())

    def variable(self, c, scope: tuple, access: str) -> None:
        text = self.text(c)
        head, _, init = text.partition("=")
        words = head.split()
        self.add("variable", scope, c.spelling, type=c.type.spelling, constexpr="constexpr" in words,
                 constinit="constinit" in words,
                 inline="inline" in words, tls="thread_local" in words or "__thread" in words,
                 static="static" in words, extern="extern" in words, init=init.strip(),
                 member=bool(access), access=access, attributes=self.attributes(c),
                 template=self.template_parameters(c) or None)


# --- comparison ---------------------------------------------------------------


def base_type(t: str) -> str:
    return re.sub(r"\b(const|volatile)\b|[&*\s]", "", t)


def type_edit(old: str, new: str) -> str:
    """How one written type differs from another, from the outside in."""
    if old.replace(" ", "") == new.replace(" ", ""):
        return "respelled"
    strip = lambda t: re.sub(r"\b(const|volatile)\b|\s", "", t)  # noqa: E731
    if strip(old) == strip(new):
        indirect = "*" in old or "&" in old
        return "pointee_cv" if indirect else "top_level_cv"
    if base_type(old) == base_type(new):
        if "&" in strip(old) + strip(new):
            return "reference_change"
        return "pointer_level"
    last = lambda t: base_type(t).split("::")[-1]  # noqa: E731
    if last(old) == last(new):
        return "respelled_qualifier"
    if "<" in old and "<" in new and old.split("<")[0] == new.split("<")[0]:
        return "template_argument"
    if "[" in old and "[" in new:
        return "array_bound"
    return "retyped"


def compare_function(o: dict, n: dict):
    who = o["special"] if o["special"] != "function" else "function"
    po, pn = o["params"], n["params"]
    if [p[0] for p in po] != [p[0] for p in pn]:
        to, tn = [p[0] for p in po], [p[0] for p in pn]
        if len(to) != len(tn):
            more = "param_added" if len(tn) > len(to) else "param_removed"
            longer = pn if len(tn) > len(to) else po
            tail = longer[min(len(to), len(tn)):]
            at_end = (tn[: len(to)] == to) if len(tn) > len(to) else (to[: len(tn)] == tn)
            yield who, more + ("_defaulted" if at_end and all(p[2] is not None for p in tail) else "")
        elif Counter(to) == Counter(tn):
            yield who, "params_reordered"
        else:
            for a, b in zip(to, tn):
                if a != b:
                    yield who, "param_" + type_edit(a, b)
    else:
        for a, b in zip(po, pn):
            if a[1] != b[1]:
                yield who, "param_renamed"
            if a[2] != b[2]:
                yield who, "default_argument_" + ("added" if a[2] is None else "removed" if b[2] is None else "changed")
    if o["special"] in ("method", "function", "conversion") and o["result"] != n["result"]:
        yield who, "return_" + type_edit(o["result"], n["result"])
    for fact in ("const", "static", "virtual", "pure", "override", "final", "explicit", "constexpr",
                 "variadic", "deleted", "defaulted", "requires"):
        if o[fact] != n[fact]:
            yield who, f"{fact}_{'added' if n[fact] else 'removed'}"
    for fact in ("consteval", "explicit_if", "deduced", "object_parameter", "asm_label", "literal"):
        if o[fact] != n[fact]:
            yield who, f"{fact}_{'added' if not o[fact] else 'removed' if not n[fact] else 'changed'}"
    if o["constraint"] != n["constraint"] and o["requires"] and n["requires"]:
        yield who, "requires_changed"
    if o["ref"] != n["ref"]:
        yield who, "ref_qualifier_changed"
    if o["noexcept"] != n["noexcept"]:
        yield who, "noexcept_" + ("added" if not o["noexcept"] else "removed" if not n["noexcept"] else "changed")
    if o["access"] != n["access"] and o["access"]:
        yield who, f"access_{o['access']}_to_{n['access']}"
    if o["body"] != n["body"] and not (o["defaulted"] or n["defaulted"]):
        yield who, "became_inline" if n["body"] else "became_out_of_line"
    yield from ((who, e) for e in attribute_edits(o, n))
    if (o["template"] is None) != (n["template"] is None):
        yield who, "became_template" if n["template"] is not None else "lost_template"
    elif o["template"]:
        yield from ((f"{who}_template", e) for e in template_edits(o["template"], n["template"]))


def attribute_edits(o: dict, n: dict):
    for name in sorted(set(o["attributes"]) ^ set(n["attributes"])):
        sign = "added" if name in n["attributes"] else "removed"
        word = re.split(r"[\s(]", name)[0]
        yield f"attribute_{word}_{sign}"


def template_edits(o: list, n: list):
    if len(o) != len(n):
        more = n[len(o):] if len(n) > len(o) else o[len(n):]
        sign = "added" if len(n) > len(o) else "removed"
        yield f"parameter_{sign}" + ("_defaulted" if all(p[2] for p in more) else "")
        return
    for a, b in zip(o, n):
        if a[:2] != b[:2]:
            yield "parameter_kind_changed"
        if a[2] != b[2]:
            yield "parameter_default_changed"
        if a[3] != b[3]:
            yield "parameter_constraint_" + ("added" if not a[3] else "removed" if not b[3] else "changed")


def compare_record(o: dict, n: dict):
    tag = o["tag"]
    who = {"class": "record", "struct": "record"}.get(tag, tag)
    if o["tag"] != n["tag"]:
        yield who, f"kind_{o['tag']}_to_{n['tag']}"
    fo = {f["name"]: f for f in o["fields"]}
    fn = {f["name"]: f for f in n["fields"]}
    gone, new = [f for f in fo if f not in fn], [f for f in fn if f not in fo]
    if gone and new:
        for g in list(gone):
            match = next((x for x in new if fo[g]["type"] == fn[x]["type"]
                          and list(fo).index(g) == list(fn).index(x)), None)
            if match:
                yield who, "field_renamed"
                gone.remove(g), new.remove(match)
    order = list(fn)
    for f in new:
        where = "tail" if all(order.index(f) > order.index(k) for k in fo if k in fn) else "inside"
        yield who, f"field_added_{fn[f]['access'] if fn[f]['access'] != 'public' else 'public'}_{where}"
    for f in gone:
        yield who, f"field_removed_{fo[f]['access']}"
    shared = [f for f in fo if f in fn]
    if shared != [f for f in fn if f in fo]:
        yield who, "fields_reordered"
    for f in shared:
        a, b = fo[f], fn[f]
        if f == "<anonymous>":
            if a.get("text") != b.get("text"):
                yield who, "anonymous_member_changed"
            continue
        if a["type"] != b["type"]:
            label = "function_pointer_field_retyped" if a["fnptr"] and b["fnptr"] else "field_" + type_edit(a["type"], b["type"])
            yield who, label
        if a["bits"] != b["bits"]:
            yield who, "bitfield_width_changed" if a["bits"] and b["bits"] else "field_bitfield_changed"
        for fact in ("access", "mutable", "init"):
            if a[fact] != b[fact]:
                yield who, f"field_{fact}_changed"
        if a["attributes"] != b["attributes"]:
            yield who, "field_attribute_changed"
    names_o, names_n = [b[0] for b in o["bases"]], [b[0] for b in n["bases"]]
    if sorted(names_o) != sorted(names_n):
        extra = len(names_n) - len(names_o)
        yield who, "base_added" if extra > 0 else "base_removed" if extra < 0 else "base_replaced"
    elif names_o != names_n:
        yield who, "bases_reordered"
    else:
        for a, b in zip(o["bases"], n["bases"]):
            if a[1] != b[1]:
                yield who, "base_virtual_changed"
            if a[2] != b[2]:
                yield who, "base_access_changed"
    if o["constraint"] != n["constraint"]:
        yield who, "requires_" + (
            "added" if not o["constraint"] else "removed" if not n["constraint"] else "changed")
    if o["final"] != n["final"]:
        yield who, "final_added" if n["final"] else "final_removed"
    yield from ((who, e) for e in attribute_edits(o, n))
    if o["template"] and n["template"]:
        yield from ((who, e) for e in template_edits(o["template"], n["template"]))


def compare_enum(o: dict, n: dict):
    who = "enum_class" if o["scoped"] else "enum"
    vo, vn = dict(map(tuple, o["values"])), dict(map(tuple, n["values"]))
    if o["opaque"] != n["opaque"]:
        yield who, "opaque_changed"
        return
    names = list(vn)
    kept = [x for x in vo if x in vn]
    for x in vn:
        if x not in vo:
            renamed = [g for g in vo if g not in vn and vo[g] == vn[x]]
            if renamed:
                yield who, "enumerator_renamed"
            elif vn[x] in vo.values():
                yield who, "enumerator_alias_added"
            else:
                tail = all(names.index(x) > names.index(k) for k in kept)
                yield who, "enumerator_appended" if tail else "enumerator_inserted"
    for x in vo:
        if x not in vn and vo[x] not in [vn[y] for y in vn if y not in vo]:
            yield who, "enumerator_removed"
    for x in kept:
        if vo[x] != vn[x]:
            last = x == list(vo)[-1] or re.search(r"(?i)(max|count|last|num|end|sentinel|nb)", x)
            yield who, "sentinel_value_changed" if last else "enumerator_value_changed"
    if o["underlying"] != n["underlying"]:
        yield who, "underlying_type_changed"
    if o["fixed"] != n["fixed"]:
        yield who, "fixed_underlying_changed"
    if o["scoped"] != n["scoped"]:
        yield who, "scoped_changed"
    yield from ((who, e) for e in attribute_edits(o, n))


def compare_macro(o: dict, n: dict):
    if o["function_like"] != n["function_like"]:
        yield "macro", "function_likeness_changed"
    elif o["body"] != n["body"]:
        if re.search(r"(?i)version|release|_minor|_major|_patch|_micro", o["name"]):
            yield "macro", "version_value_changed"
        else:
            yield "function_macro" if o["function_like"] else "macro", "value_changed"


def compare_variable(o: dict, n: dict):
    who = "static_member" if o["member"] else "variable"
    if o["type"] != n["type"]:
        yield who, type_edit(o["type"], n["type"])
    for fact in ("constexpr", "constinit", "inline", "tls", "static", "extern"):
        if o[fact] != n[fact]:
            yield who, f"{fact}_{'added' if n[fact] else 'removed'}"
    if o["init"] != n["init"]:
        yield who, "initializer_changed"
    if o["access"] != n["access"]:
        yield who, "access_changed"
    yield from ((who, e) for e in attribute_edits(o, n))


def compare_typedef(o: dict, n: dict):
    if o["alias"] != n["alias"]:
        yield "typedef", "became_alias_declaration"
    if o["type"] != n["type"]:
        if o["fnptr"] or n["fnptr"]:
            yield "callback_typedef", "signature_changed"
        else:
            yield "typedef", "target_" + type_edit(o["type"], n["type"])


def compare_text(o: dict, n: dict):
    if o["text"] != n["text"]:
        yield o["kind"], "definition_changed"


COMPARE = {
    "function": compare_function, "record": compare_record, "enum": compare_enum,
    "macro": compare_macro, "variable": compare_variable, "typedef": compare_typedef,
    "alias_template": compare_text, "namespace_alias": compare_text, "concept": compare_text,
}


def subject(d: dict) -> str:
    """The construct an added or removed declaration belongs to."""
    if d["kind"] == "function":
        who = d["special"]
        if d["virtual"]:
            who = "pure_virtual" if d["pure"] else "virtual_override" if d["override"] else "virtual_method"
        elif d["operator"] and who != "conversion":
            who = "operator" if not d["member"] else "member_operator"
        elif who == "method" and d["static"]:
            who = "static_method"
        elif d["deleted"]:
            who = f"deleted_{who}"
        if d["literal"]:
            who = "literal_operator"
        elif d["specialization"]:
            who = f"{who}_specialization"
        if d["template"] is not None:
            who += "_template"
        elif d["body"] or d["defaulted"]:
            who = f"inline_{who}"
        return who + ("_nonpublic" if d["access"] == "private" else "")
    if d["kind"] == "record":
        return {"class": "record", "struct": "record"}.get(d["tag"], d["tag"])
    if d["kind"] == "macro":
        return "function_macro" if d["function_like"] else "macro"
    if d["kind"] == "variable":
        return "static_member" if d["member"] else "variable"
    if d["kind"] == "typedef":
        return "callback_typedef" if d["fnptr"] else "typedef"
    if d["kind"] == "enum":
        return "enum_class" if d["scoped"] else "enum"
    return d["kind"]


def file_edits(old: list[str], new: list[str]):
    """Public headers that came or went between two releases."""
    for name in sorted(set(old) ^ set(new)):
        yield "header_file", "added" if name in set(new) else "removed", name


def edits(old: dict, new: dict):
    """Every edit between two scans of one library, as (construct, edit, example)."""
    records = {d["name"] for d in new.values() if d["kind"] == "record"}
    records_old = {d["name"] for d in old.values() if d["kind"] == "record"}
    gone, fresh = defaultdict(list), defaultdict(list)
    for key, o in old.items():
        n = new.get(key)
        if n is None:
            gone[o["kind"], o["name"]].append(o)
        elif o["kind"] in COMPARE:
            for who, what in COMPARE[o["kind"]](o, n):
                yield who, what, o["name"]
    for key, n in new.items():
        if key not in old:
            fresh[n["kind"], n["name"]].append(n)
    overloads_old = Counter((d["kind"], d["name"]) for d in old.values())
    for group in sorted(gone.keys() | fresh.keys()):
        a, b = gone[group], fresh[group]
        parent = group[1].rpartition("::")[0]
        if len(a) == len(b) == 1 and group[0] == "function":
            for who, what in compare_function(a[0], b[0]):
                yield who, what, group[1]
            continue
        # A member of a record that came or went with it is that record's edit.
        if parent and (parent in records) != (parent in records_old):
            continue
        for d in a:
            opaque = d["kind"] == "record" and any(k == f"forward {group[1]}" for k in new)
            yield subject(d), "became_opaque" if opaque else "removed", group[1]
        for d in b:
            if d["kind"] == "record" and f"forward {group[1]}" in old:
                yield subject(d), "became_defined", group[1]
            elif d["kind"] == "function" and overloads_old[group]:
                yield subject(d), "overload_added", group[1]
            else:
                yield subject(d), "added", group[1]


def patterns(decls: dict):
    """What each declaration of one release uses, for how common a construct is."""
    for d in decls.values():
        yield subject(d)
        if d["kind"] == "function":
            for flag in ("noexcept", "variadic", "constexpr", "explicit", "requires", "ref", "consteval",
                         "explicit_if", "deduced", "object_parameter", "asm_label", "literal"):
                if d[flag]:
                    yield f"function:{flag}"
            if any(p[2] is not None for p in d["params"]):
                yield "function:default_argument"
            if any("(*)" in p[0] for p in d["params"]):
                yield "function:callback_parameter"
        elif d["kind"] == "record":
            fields = d["fields"]
            for flag, seen in {
                "bitfield": any(f["bits"] is not None for f in fields),
                "function_pointer_field": any(f["fnptr"] for f in fields),
                "array_field": any(f["array"] for f in fields),
                "anonymous_member": any(f["name"] == "<anonymous>" for f in fields),
                "single_base": len(d["bases"]) == 1, "multiple_bases": len(d["bases"]) > 1,
                "virtual_base": any(b[1] for b in d["bases"]), "final": d["final"],
                "nonpublic_field": any(f["access"] in ("private", "protected") for f in fields),
                "default_member_initializer": any(f["init"] for f in fields),
            }.items():
                if seen:
                    yield f"record:{flag}"


def write(path: Path, header: list[str], counts: dict, per_lib: dict, examples: dict) -> None:
    rows = sorted(counts, key=lambda k: (-len(per_lib[k]), -counts[k], k))
    with path.open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(header)
        for key in rows:
            tup = key if isinstance(key, tuple) else (key,)
            tail = [examples[key]] if key in examples else []
            w.writerow([*tup, len(per_lib[key]), counts[key], *tail])


def write_together(path: Path, steps: dict, classes: dict) -> None:
    """One row per library and class: two classes occur together where a
    library has a row of each, and one class twice where its count is over 1."""
    with path.open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["library", "class", "count"])
        for library in sorted(steps):
            seen = Counter()
            for label, count in steps[library].items():
                for cls in classes[label]:
                    seen[cls] += count
            w.writerows([library, cls, seen[cls]] for cls in sorted(seen))


def write_same(path: Path, places: dict, classes: dict) -> None:
    """The pairs of classes, of two labels, some library made on one declaration."""
    pairs = Counter()
    for library in places.values():
        pairs.update(
            {
                tuple(sorted((a, b)))
                for labels in library.values()
                for one, two in combinations(sorted(labels), 2)
                for a in classes[one]
                for b in classes[two]
                if a != b
            }
        )
    with path.open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["first", "second", "libraries"])
        w.writerows([*p, n] for p, n in sorted(pairs.items(), key=lambda x: (-x[1], x[0])))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("old_tree", type=Path)
    s.add_argument("new_tree", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--packages", type=Path, required=True)
    s.add_argument("--shard", default="0/1")
    d = sub.add_parser("diff")
    d.add_argument("scans", type=Path, nargs="+")
    d.add_argument("--edits", type=Path, required=True)
    d.add_argument("--patterns", type=Path, required=True)
    d.add_argument("--labels", type=Path, help="observed label -> edit classes")
    d.add_argument("--classes", type=Path, help="write how many libraries make each class")
    d.add_argument("--together", type=Path, help="write the classes each library's step holds")
    d.add_argument("--same", type=Path, help="write the pairs of classes seen on one declaration")
    args = parser.parse_args()
    if args.cmd == "scan":
        import clang.cindex as ci

        ci.conf.lib.clang_Cursor_isInlineNamespace.restype = int
        ci.conf.lib.clang_Location_isFromMainFile.restype = int
        ci.conf.lib.clang_Location_isInSystemHeader.restype = int
        for new in range(1, 800):  # kinds the 18 bindings do not name
            try:
                ci.CursorKind.from_id(new)
            except ValueError:
                setattr(ci.CursorKind, f"UNNAMED_{new}", ci.CursorKind(new))
        k, n = map(int, args.shard.split("/"))
        result = {}
        for i, lib in enumerate(libraries(args.packages)):
            if i % n != k:
                continue
            both = headers(args.old_tree, lib).keys() & headers(args.new_tree, lib).keys()
            ordered = [h for h in headers(args.old_tree, lib) if h in both]
            common = set(ordered[:PER_LIBRARY])
            result[lib["name"]] = {
                side: scan(tree, lib, common, ci)
                for side, tree in (("old", args.old_tree), ("new", args.new_tree))
            }
            print(lib["name"], len(common), {s: r["status"] for s, r in result[lib["name"]].items()},
                  file=sys.stderr, flush=True)
        args.out.write_text(json.dumps(result))
        return 0
    counts, libs, examples = Counter(), defaultdict(set), {}
    # Library -> label -> how often; library -> declaration -> its labels.
    steps, places = defaultdict(Counter), defaultdict(lambda: defaultdict(set))
    pcounts, plibs = Counter(), defaultdict(set)
    for path in args.scans:
        for name, sides in json.loads(path.read_text()).items():
            both = set(sides["old"]["headers"]) & set(sides["new"]["headers"])
            old, new = ({key: d for key, d in sides[side]["decls"].items() if d["header"] in both}
                        for side in ("old", "new"))
            for who, what, where in edits(old, new):
                counts[who, what] += 1
                libs[who, what].add(name)
                steps[name][who, what] += 1
                places[name][where].add((who, what))
                examples.setdefault((who, what), f"{name}: {where}")
            for who, what, where in file_edits(sides["old"]["files"], sides["new"]["files"]):
                counts[who, what] += 1
                libs[who, what].add(name)
                examples.setdefault((who, what), f"{name}: {where}")
            for p in patterns(new):
                pcounts[p] += 1
                plibs[p].add(name)
    write(args.edits, ["construct", "edit", "libraries", "count", "example"], counts, libs, examples)
    write(args.patterns, ["pattern", "libraries", "count"], pcounts, plibs, {})
    if args.labels:
        with args.labels.open(newline="") as f:
            classes = {(r["construct"], r["edit"]): r["classes"].split() for r in csv.DictReader(f)}
        for label in sorted(counts.keys() - classes.keys()):
            # A package updated since: name its label in LABELS to count it.
            print(f"no row for {label}: {examples[label]}", file=sys.stderr)
            classes[label] = []
        if args.classes:
            ccounts, clibs = Counter(), defaultdict(set)
            for label, count in counts.items():
                for cls in classes[label]:
                    ccounts[cls] += count
                    clibs[cls] |= libs[label]
            write(args.classes, ["class", "libraries", "count"], ccounts, clibs, {})
        if args.together:
            write_together(args.together, steps, classes)
        if args.same:
            write_same(args.same, places, classes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
