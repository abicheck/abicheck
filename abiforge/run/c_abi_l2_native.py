# SPDX-License-Identifier: Apache-2.0
"""Native C ABI witnesses for Linux x86-64."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Probe:
    header: str
    body: str
    client: str = "int main(void) { return witness(); }\n"
    # For incompatible call signatures, inspect the compiler's lowering.
    # The frozen caller only invokes the stable witness function.
    ir_check: tuple[str, str, bool] | None = None
    flags: tuple[str, ...] = ()


NATIVE_FINDINGS: dict[str, tuple[str, str]] = {
    "scalar_return": ("func_return_changed", "entry"),
    "scalar_complex": ("func_return_changed", "entry"),
    "long_double": ("func_return_changed", "entry"),
    "bit_precise": ("func_return_changed", "entry"),
    "vector": ("typedef_base_changed", "Vec"),
    "variadic": ("func_variadic_added", "entry"),
    "old_style_parameter": ("func_params_changed", "entry"),
    "callback_parameter": ("func_params_changed", "entry"),
    "callback_return": ("func_return_changed", "entry"),
    "aggregate_argument": ("type_size_changed", "Packet"),
    "aggregate_return": ("type_size_changed", "Packet"),
    "packed": ("type_alignment_changed", "Packet"),
    "union": ("type_size_changed", "Packet"),
    "flexible_array": ("flexible_array_member_changed", "Packet"),
    "flexible_matrix": ("flexible_array_member_changed", "Packet"),
    "flexible_callback": ("flexible_array_member_changed", "Packet"),
    "enum_width": ("enum_underlying_size_changed", "Packet"),
    "c23_fixed_enum": ("enum_underlying_size_changed", "Packet"),
    "c23_typeof_unqual": ("func_return_changed", "entry"),
    "atomic": ("atomic_qualifier_changed", "entry"),
    "array_object": ("var_type_changed", "payload"),
    "array_parameter": ("func_params_changed", "entry"),
    "array_return": ("func_return_changed", "entry"),
    "tls": ("tls_var_size_changed", "payload"),
    "symbol_version": ("symbol_version_node_removed", "WITNESS_1"),
    "visibility": ("func_visibility_changed", "entry"),
    "ifunc": ("ifunc_introduced", "entry"),
}
NATIVE_COMPATIBLE = frozenset({"ifunc"})
_C23_FAMILIES = frozenset({"bit_precise", "c23_fixed_enum", "c23_typeof_unqual"})


def language_standard(family: str) -> str:
    return "c2x" if family in _C23_FAMILIES else "c11"


def _fixture(family: str, changed: bool, control: bool) -> Probe:
    stable = "16 + 1" if control else "17"
    marker = "29" if changed else stable
    scalar_returns = {
        "scalar_return": ("int", "long long", 4, r"\bi64 @entry\("),
        "scalar_complex": (
            "float _Complex",
            "double _Complex",
            8,
            r"^define [^\n]*\bdouble\b",
        ),
        "long_double": (
            "double",
            "long double",
            8,
            r"^define [^\n]*\bx86_fp80 @entry",
        ),
        "bit_precise": (
            "_BitInt(15)",
            "_BitInt(40)",
            2,
            r"^define [^\n]*\bi(?:40|64) @entry",
        ),
    }
    if family in scalar_returns:
        old_type, new_type, old_size, ir_pattern = scalar_returns[family]
        result = new_type if changed else old_type
        return Probe(
            f"{result} entry(void);",
            f"{result} entry(void) {{ return 0; }}\n"
            f"int witness(void) {{ return sizeof(entry()) > {old_size} ? 29 : {stable}; }}",
            ir_check=("entry", ir_pattern, changed),
        )
    if family == "vector":
        size = 16 if changed else 8
        return Probe(
            f"typedef int Vec __attribute__((vector_size({size})));\nVec entry(void);",
            "Vec entry(void) { return (Vec){0}; }\n"
            f"int witness(void) {{ return sizeof(entry()) > 8 ? 29 : {stable}; }}",
            ir_check=("entry", r"^define [^\n]*<4 x i32> @entry", changed),
        )
    if family == "variadic":
        params = "int fixed, ..." if changed else "int fixed"
        return Probe(
            f"int entry({params});",
            f"int entry({params}) {{ return fixed; }}\n"
            f"int witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"\.\.\.", changed),
        )
    if family == "old_style_parameter":
        proto = "int entry(float);" if changed else "int entry();"
        decl = "int entry(float value)" if changed else "int entry(value) float value;"
        return Probe(
            proto,
            f"{decl} {{ return value > 0; }}\nint witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"^define [^\n]*@entry\(float\b", changed),
        )
    if family in {"callback_parameter", "callback_return", "flexible_callback"}:
        arg = "double" if changed else "int"
        if family == "callback_return":
            decl = f"int (*entry(void))({arg})"
            header = f"{decl};"
            body = f"static int invoke({arg} x) {{ return x; }}\n{decl} {{ return invoke; }}"
            lowering = ("invoke", r"^define [^\n]*@invoke\(double\b", changed)
        elif family == "callback_parameter":
            callback = "callback" if control else "(*callback)"
            decl = f"int entry(int {callback}({arg}))"
            header = f"{decl};"
            body = f"{decl} {{ return callback(17); }}"
            lowering = ("entry", r"\bcall i32 %\w+\(double\b", changed)
        else:
            extent = "0" if control else ""
            header = (
                f"struct Packet {{ int count; int (*callbacks[{extent}])({arg}); }};\n"
                "int entry(const struct Packet *p);"
            )
            body = "int entry(const struct Packet *p) { return p->callbacks[0](17); }"
            lowering = ("entry", r"\bcall i32 %\w+\(double\b", changed)
        return Probe(
            header,
            body + f"\nint witness(void) {{ return {marker}; }}",
            ir_check=lowering,
        )
    if family in {"aggregate_argument", "aggregate_return"}:
        bound = 5 if changed else 1
        decl = (
            "int entry(struct Packet value)"
            if family.endswith("argument")
            else "struct Packet entry(void)"
        )
        action = (
            "return value.words[0];"
            if family.endswith("argument")
            else "return (struct Packet){{0}};"
        )
        ir_pattern = (
            r"^define [^\n]*@entry\(ptr\b"
            if family.endswith("argument")
            else r"^define [^\n]*\bsret\b"
        )
        return Probe(
            f"struct Packet {{ long words[{bound}]; }};\n{decl};",
            f"{decl} {{ {action} }}\n"
            f"int witness(void) {{ return sizeof(struct Packet) > sizeof(long) ? 29 : {stable}; }}",
            ir_check=("entry", ir_pattern, changed),
        )
    if family == "packed":
        attr = "__attribute__((packed)) " if changed else ""
        return Probe(
            f"struct {attr}Packet {{ char tag; int value; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->value; }\n"
            f"int witness(void) {{ return __builtin_offsetof(struct Packet, value) == 1 ? 29 : {stable}; }}",
        )
    if family == "union":
        extra = "long wide;" if changed else ""
        return Probe(
            f"union Packet {{ int value; {extra} }};\nint entry(const union Packet *);",
            "int entry(const union Packet *p) { return p->value; }\n"
            f"int witness(void) {{ return sizeof(union Packet) > sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "flexible_array":
        element = "short" if changed else "char"
        return Probe(
            f"struct Packet {{ int length; {element} items[]; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->length; }\n"
            f"int witness(void) {{ return sizeof(((struct Packet *)0)->items[0]) > 1 ? 29 : {stable}; }}",
        )
    if family == "flexible_matrix":
        bound = 4 if changed else 2
        return Probe(
            f"struct Packet {{ int length; int items[][{bound}]; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->length; }\n"
            f"int witness(void) {{ return sizeof(((struct Packet *)0)->items[0]) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "enum_width":
        value = "0x10000" if changed else "7"
        return Probe(
            f"enum __attribute__((packed)) Packet {{ FIRST = 0, LAST = {value} }};\nint entry(enum Packet);",
            "int entry(enum Packet p) { return p == FIRST; }\n"
            f"int witness(void) {{ return sizeof(enum Packet) > 1 ? 29 : {stable}; }}",
        )
    if family == "c23_fixed_enum":
        underlying = "unsigned int" if changed else "unsigned char"
        return Probe(
            f"enum Packet : {underlying} {{ FIRST = 0 }};\nint entry(enum Packet);",
            "int entry(enum Packet p) { return p == FIRST; }\n"
            f"int witness(void) {{ return sizeof(enum Packet) > 1 ? 29 : {stable}; }}",
        )
    if family == "c23_typeof_unqual":
        base = "long long" if changed else "int"
        result = "int" if control else f"typeof_unqual(const {base})"
        return Probe(
            f"{result} entry(void);",
            f"{result} entry(void) {{ return 0; }}\n"
            f"int witness(void) {{ return sizeof(entry()) > 4 ? 29 : {stable}; }}",
            ir_check=("entry", r"\bi64 @entry\(", changed),
        )
    if family == "atomic":
        param = "_Atomic(int) *p" if changed else "int *p"
        return Probe(
            f"int entry({param});",
            f"int entry({param}) {{ return *p; }}\n"
            f"int witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"\bload atomic\b", changed),
        )
    if family in {"array_object", "tls"}:
        storage = "_Thread_local " if family == "tls" else ""
        bound = 4 if changed else 2
        return Probe(
            f"extern {storage}int payload[{bound}];",
            f"{storage}int payload[{bound}] = {{17}};\n"
            f"int witness(void) {{ return sizeof(payload) > 2 * sizeof(int) ? 29 : payload[0]; }}",
        )
    if family == "array_parameter":
        bound = 4 if changed else 2
        declarator = "matrix[]" if control else "(*matrix)"
        return Probe(
            f"int entry(int {declarator}[{bound}]);",
            f"int entry(int {declarator}[{bound}]) {{ return matrix[1][0]; }}\n"
            f"int witness(void) {{ return sizeof(int[{bound}]) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "array_return":
        bound = 4 if changed else 2
        decl = f"int (*entry(void))[{bound}]"
        return Probe(
            f"{decl};",
            f"{decl} {{ static int row[{bound}]; return &row; }}\n"
            f"int witness(void) {{ return sizeof(*entry()) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "symbol_version":
        version = 2 if changed else 1
        return Probe(
            "int entry(void);",
            f"int entry(void) {{ return {stable}; }}\nint witness(void) {{ return 17; }}",
            client="int main(void) { return entry(); }\n",
            flags=(f"-Wl,--version-script=version-{version}.map",),
        )
    if family == "visibility":
        attr = '__attribute__((visibility("hidden"))) ' if changed else ""
        return Probe(
            f"{attr}int entry(void);",
            f"int entry(void) {{ return {stable}; }}\nint witness(void) {{ return 17; }}",
            client="int main(void) { return entry(); }\n",
        )
    if family == "ifunc":
        entry = f"int entry(void) {{ return {stable}; }}\n"
        if changed:
            entry = (
                "static int impl(void) { return 17; }\n"
                "static int (*resolve(void))(void) { return impl; }\n"
                'int entry(void) __attribute__((ifunc("resolve")));\n'
            )
        return Probe(
            "int entry(void);",
            entry + "int witness(void) { return 17; }",
            client="int main(void) { return entry(); }\n",
        )
    raise ValueError(f"unknown native C ABI witness {family!r}")


def build_native(folder: Path, family: str, variant: str, cc: str) -> Probe:
    probe = _fixture(family, variant == "break", variant == "control")
    (folder / "api.h").write_text(probe.header + "\nint witness(void);\n")
    (folder / "api.c").write_text('#include "api.h"\n' + probe.body + "\n")
    if family == "symbol_version":
        for version in (1, 2):
            (folder / f"version-{version}.map").write_text(
                f"WITNESS_{version} {{ global: entry; }};\n"
            )
    subprocess.run(
        [
            cc,
            f"-std={language_standard(family)}",
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            *probe.flags,
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return probe


def check_lowering(folder: Path, family: str, cc: str, probe: Probe) -> str | None:
    if probe.ir_check is None:
        return None
    name, pattern, expected = probe.ir_check
    ir = subprocess.check_output(
        [
            cc,
            f"-std={language_standard(family)}",
            "-S",
            "-emit-llvm",
            "api.c",
            "-o",
            "-",
        ],
        cwd=folder,
        text=True,
    )
    definition = re.search(rf"^define [^\n]*@{name}\([^\n]*\n.*?^}}", ir, re.M | re.S)
    if definition is None or bool(re.search(pattern, definition[0], re.M)) != expected:
        raise ValueError(f"{folder}: compiler IR did not establish {name}: {pattern}")
    return definition[0]
