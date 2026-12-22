# SPDX-License-Identifier: Apache-2.0
"""Paired Clang driver interventions on Linux AMD64, independent of the checker.

Every axis supplies a compiler or loader observation for both states. Header
selectors exercise a particular installed API, not a universal effect of a flag.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class Axis:
    flags: tuple[str, str]
    header: str
    body: str
    probe: str
    values: tuple[str, str]
    kind: str | None
    subject: str

    def arguments(self, state: bool) -> tuple[str, ...]:
        return tuple(self.flags[int(state)].split())


@dataclass(frozen=True)
class Pair:
    name: str
    std: str
    first: Axis
    second: Axis

    @property
    def axes(self) -> tuple[Axis, Axis]:
        return self.first, self.second

    @property
    def cxx(self) -> bool:
        return self.std.startswith("c++")


def export(
    flags: tuple[str, str], header: str, body: str, name: str, kind: str
) -> Axis:
    return Axis(flags, header, body, "export", ("present", "absent"), kind, name)


def feature(flags: tuple[str, str], macro: str, name: str) -> Axis:
    return export(
        flags,
        f'#ifdef {macro}\nextern "C" int {name}();\n#endif',
        f"#ifdef {macro}\nint {name}() {{return 13;}}\n#endif",
        name,
        "FUNC_REMOVED",
    )


def vector(flags: tuple[str, str], width: int) -> Axis:
    name = f"blend{width}"
    return Axis(
        flags,
        f"typedef float Vec{width} __attribute__((vector_size({width})));\nVec{width} {name}(Vec{width});",
        f"Vec{width} {name}(Vec{width} v) {{return v;}}",
        "ir",
        ("byval", f"<{width // 4} x float>"),
        "CALLING_CONVENTION_CHANGED",
        name,
    )


def precision(width: int) -> Axis:
    return Axis(
        ("-mlong-double-80", f"-mlong-double-{width}"),
        "long double scale(long double);",
        "long double scale(long double v) {return v;}",
        "ir",
        ("x86_fp80", "fp128" if width == 128 else "double"),
        "LONG_DOUBLE_ABI_CHANGED",
        "scale",
    )


def layout(
    flags: tuple[str, str], name: str, fields: str, sizes: tuple[str, str]
) -> Axis:
    return Axis(
        flags,
        f"struct {name} {{ {fields} }};\nint use_{name}(struct {name} *);",
        f"int use_{name}(struct {name} *p) {{return p != 0;}}",
        "sizeof",
        sizes,
        "TYPE_SIZE_CHANGED",
        name,
    )


PAIRS = (
    Pair(
        "scalar",
        "c17",
        Axis(
            ("-fsigned-char", "-fno-signed-char"),
            "char decode(char);",
            "char decode(char x){return x;}",
            "ir",
            ("signext", "zeroext"),
            "CHAR_SIGNEDNESS_CHANGED",
            "<char>",
        ),
        precision(64),
    ),
    Pair("wide", "c17", precision(128), vector(("-mno-avx", "-mavx"), 32)),
    Pair(
        "simd",
        "c17",
        vector(("-mno-avx512f", "-mavx512f"), 64),
        Axis(
            ("-fno-short-enums", "-fshort-enums"),
            "enum Mode { cold, hot }; enum Mode step(enum Mode);",
            "enum Mode step(enum Mode m){return m;}",
            "enum",
            ("4", "1"),
            "ENUM_UNDERLYING_SIZE_CHANGED",
            "Mode",
        ),
    ),
    Pair(
        "packing",
        "c17",
        layout(
            ("-fpack-struct=0", "-fpack-struct=2"),
            "Frame",
            "char c; unsigned long word;",
            ("16", "10"),
        ),
        layout(
            ("-mno-ms-bitfields", "-mms-bitfields"),
            "Bits",
            "unsigned char a:3; unsigned int b:5; unsigned char tail;",
            ("4", "12"),
        ),
    ),
    Pair(
        "characters",
        "c++20",
        layout(
            ("-fno-short-wchar", "-fshort-wchar"),
            "Text",
            "wchar_t text[4];",
            ("16", "8"),
        ),
        feature(("-fchar8_t", "-fno-char8_t"), "__cpp_char8_t", "utf8_entry"),
    ),
    Pair(
        "object-model",
        "c++20",
        Axis(
            ("-fclang-abi-compat=latest", "-fclang-abi-compat=3.8"),
            "struct Token {Token(const Token&)=delete; int x;}; int send(Token);",
            "int send(Token t){return t.x;}",
            "ir",
            ("ptr", "i32"),
            "CALLING_CONVENTION_CHANGED",
            "_Z4send5Token",
        ),
        Axis(
            (
                "-fno-experimental-relative-c++-abi-vtables",
                "-fexperimental-relative-c++-abi-vtables",
            ),
            "struct View {virtual int read();};",
            "int View::read(){return 7;}",
            "elf-size",
            ("24", "12"),
            "VTABLE_SLOT_COUNT_CHANGED",
            "_ZTV4View",
        ),
    ),
    Pair(
        "linkage",
        "c++17",
        export(
            ("-frtti", "-fno-rtti"),
            "struct Node {virtual int code();};",
            "int Node::code(){return 1;}",
            "_ZTI4Node",
            "VAR_REMOVED_ELF_ONLY",
        ),
        export(
            ("-fno-visibility-inlines-hidden", "-fvisibility-inlines-hidden"),
            "inline __attribute__((used)) int identity(){return 5;}",
            "",
            "_Z8identityv",
            "FUNC_VISIBILITY_CHANGED",
        ),
    ),
    Pair(
        "tls",
        "c17",
        export(
            ("-fvisibility=default", "-fvisibility=hidden"),
            "int open_session(void);",
            "int open_session(void){return 1;}",
            "open_session",
            "FUNC_VISIBILITY_CHANGED",
        ),
        export(
            ("-fno-emulated-tls", "-femulated-tls"),
            'extern __attribute__((visibility("default"))) _Thread_local int session;',
            "_Thread_local int session=7;",
            "session",
            "VAR_VISIBILITY_CHANGED",
        ),
    ),
    Pair(
        "runtime",
        "c++20",
        feature(("-fexceptions", "-fno-exceptions"), "__cpp_exceptions", "recover"),
        feature(
            ("-fthreadsafe-statics", "-fno-threadsafe-statics"),
            "__cpp_threadsafe_static_init",
            "lazy_init",
        ),
    ),
    Pair(
        "allocation",
        "c++17",
        feature(
            ("-fsized-deallocation", "-fno-sized-deallocation"),
            "__cpp_sized_deallocation",
            "free_sized",
        ),
        feature(
            ("-faligned-allocation", "-fno-aligned-allocation"),
            "__cpp_aligned_new",
            "allocate_aligned",
        ),
    ),
    Pair(
        "dispatch",
        "c++20",
        feature(("-march=x86-64-v3", "-march=x86-64"), "__AVX2__", "fast_path"),
        feature(("-std=c++20", "-std=c++17"), "__cpp_concepts", "concept_entry"),
    ),
    Pair(
        "c-inline",
        "c17",
        export(
            ("-fgnu89-inline", "-fno-gnu89-inline"),
            "inline int next_id(void){return 9;}",
            "",
            "next_id",
            "FUNC_VISIBILITY_CHANGED",
        ),
        export(
            ("-D_GNU_SOURCE", "-U_GNU_SOURCE"),
            "#ifdef _GNU_SOURCE\nint extension(void);\n#endif",
            "#ifdef _GNU_SOURCE\nint extension(void){return 8;}\n#endif",
            "extension",
            "FUNC_REMOVED",
        ),
    ),
    Pair(
        "libstdcxx",
        "c++17",
        export(
            (
                "-U_GLIBCXX_USE_CXX11_ABI -D_GLIBCXX_USE_CXX11_ABI=1",
                "-U_GLIBCXX_USE_CXX11_ABI -D_GLIBCXX_USE_CXX11_ABI=0",
            ),
            "#include <iosfwd>\nint call(const std::string *);",
            "int call(const std::string *){return 11;}",
            "_Z4callPKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE",
            "FUNC_REMOVED",
        ),
        export(
            ("-U_GLIBCXX_DEBUG", "-D_GLIBCXX_DEBUG"),
            "#include <vector>\nint visit(const std::vector<int> *);",
            "int visit(const std::vector<int> *){return 12;}",
            "_Z5visitPKSt6vectorIiSaIiEE",
            "FUNC_REMOVED",
        ),
    ),
    Pair(
        "inline-storage",
        "c++17",
        export(
            (
                "-fvisibility-inlines-hidden -fno-visibility-inlines-hidden-static-local-var",
                "-fvisibility-inlines-hidden -fvisibility-inlines-hidden-static-local-var",
            ),
            "inline __attribute__((used)) int& counter() {static int n; return n;}",
            "",
            "_ZZ7countervE1n",
            "VAR_REMOVED_ELF_ONLY",
        ),
        feature(
            ("-fcxx-exceptions", "-fno-cxx-exceptions"),
            "__cpp_exceptions",
            "raise_error",
        ),
    ),
    Pair(
        "local-storage",
        "c17",
        Axis(
            ("-fcommon", "-fno-common"),
            "extern int ticket;",
            "int ticket;",
            "common",
            ("common", "global"),
            None,
            "ticket",
        ),
        Axis(
            ("-fplt", "-fno-plt"),
            "int write_note(void);",
            'extern int puts(const char *); int write_note(void) {return puts("hello");}',
            "plt",
            ("plt", "nonlazybind"),
            None,
            "write_note",
        ),
    ),
    Pair(
        "local-stack",
        "c17",
        Axis(
            ("-fomit-frame-pointer", "-fno-omit-frame-pointer"),
            "int bump(int);",
            "int bump(int n){return n+1;}",
            "frame",
            ("omit", "all"),
            None,
            "bump",
        ),
        Axis(
            ("-mred-zone", "-mno-red-zone"),
            "int twice(int);",
            "int twice(int n){return 2*n;}",
            "red-zone",
            ("enabled", "disabled"),
            None,
            "twice",
        ),
    ),
)

# In each two-switch history the last setting overrides its opposite.
HISTORIES = ((False,), (True,), (True, False), (False, True))
BASIS = tuple(product(range(2), repeat=2))
FULL = tuple(product(range(4), repeat=2))


def key(cell: tuple[int, int]) -> tuple[int, int]:
    return int(HISTORIES[cell[0]][-1]), int(HISTORIES[cell[1]][-1])


def flags(pair: Pair, cell: tuple[int, int]) -> tuple[str, ...]:
    result = [f"-std={pair.std}", "-O2"]
    for axis, index in zip(pair.axes, cell, strict=True):
        for state in HISTORIES[index]:
            result.extend(axis.arguments(state))
    return tuple(result)


def expected(pair: Pair, cell: tuple[int, int]) -> tuple[str, str]:
    first, second = key(cell)
    # Packing also caps the alignment of the separate Microsoft bit-field unit.
    if pair.name == "packing" and first:
        return "10", "8" if second else "2"
    return pair.first.values[first], pair.second.values[second]


def mode(pair: Pair) -> str:
    # ADR-050 compares the sequence of non-runtime macro operations. A
    # cancelling pair can be refused even though the final value agrees.
    return {"c-inline": "macro", "libstdcxx": "dual"}.get(pair.name, "simple")


def representative(pair: Pair, cell: tuple[int, int]) -> tuple[int, int]:
    # The dual ABI selector waiver is itself reported if comparison runs.
    if mode(pair) == "dual" and cell == (2, 0):
        return cell
    a, b = key(cell)
    return a, 2 if mode(pair) != "simple" and cell[1] == 2 else b


def schedule(pair: Pair, full: bool) -> tuple[tuple[int, int], ...]:
    if full:
        return FULL
    return tuple(cell for cell in FULL if representative(pair, cell) == cell)
