# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The ABI fact of a clang-spelled builtin type (schema v69).

Both header frontends need the same fact for a builtin: the clang AST (direct
frontend, and the castxml<-clang sidecar) names a builtin in its canonical
spelling (``unsigned int``, ``_Bool``), and gives no size or alignment. Those
come from the compiler itself. :func:`probe_builtin_abi` reads target
``sizeof``/``_Alignof`` constants from Clang IR or from a compiled program,
and reads ``__CHAR_UNSIGNED__`` for a plain ``char``. The
encoding class is the closed set of builtin names below (the C type system's
own names, never a user spelling).

A spelling that is not a builtin, a vector, or an ``_Atomic`` of one has no
fact, so the caller keeps its name-based verdict.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.execution_cache import memoized, path_witness
from ..model.fact import Fact

__all__ = [
    "builtin_layout_options",
    "BUILTIN_ENCODING",
    "BuiltinAbi",
    "builtin_type_fact",
    "dpcpp_rejects_c_probe",
    "plain_char_is_unsigned",
    "probe_builtin_abi",
]


_LANGUAGE_STANDARD_PREFIXES = ("-std=", "--std=")
_FORCED_INCLUDE_SEPARATE = ("-include", "-imacros", "-include-pch")
_FORCED_INCLUDE_JOINED = ("-include", "-imacros", "--include=", "--imacros=")


def builtin_layout_options(tokens: tuple[str, ...]) -> tuple[str, ...]:
    """Keep target flags while removing language modes and forced headers.

    The layout probe compiles C. A C++ standard or forced C++ header would
    make that translation unit fail before it can measure the target.
    """
    kept: list[str] = []
    drop_next = False
    for token in tokens:
        if drop_next:
            drop_next = False
            continue
        if token in _FORCED_INCLUDE_SEPARATE:
            drop_next = True
            continue
        if token.startswith(_FORCED_INCLUDE_JOINED):
            continue
        if token.startswith(_LANGUAGE_STANDARD_PREFIXES):
            continue
        kept.append(token)
    return tuple(kept)


_SIGNED = FundamentalEncoding.SIGNED
_UNSIGNED = FundamentalEncoding.UNSIGNED
_FLOAT = FundamentalEncoding.FLOAT

#: The closed set of C/C++ builtin spellings a compiler names a fundamental by,
#: with the encoding class each is. ``char`` is absent: its signedness is the
#: target's (see :func:`plain_char_is_unsigned`). ``wchar_t`` is absent: it is a
#: typedef in C, and its signedness is the target's.
BUILTIN_ENCODING: dict[str, FundamentalEncoding] = {
    "signed char": _SIGNED,
    "unsigned char": _UNSIGNED,
    "short int": _SIGNED,
    "short": _SIGNED,
    "int": _SIGNED,
    "signed int": _SIGNED,
    "long int": _SIGNED,
    "long": _SIGNED,
    "long long int": _SIGNED,
    "long long": _SIGNED,
    "__int128": _SIGNED,
    "short unsigned int": _UNSIGNED,
    "unsigned short": _UNSIGNED,
    "unsigned int": _UNSIGNED,
    "unsigned": _UNSIGNED,
    "long unsigned int": _UNSIGNED,
    "unsigned long": _UNSIGNED,
    "long long unsigned int": _UNSIGNED,
    "unsigned long long": _UNSIGNED,
    "unsigned __int128": _UNSIGNED,
    "char16_t": _UNSIGNED,
    "char32_t": _UNSIGNED,
    "char8_t": _UNSIGNED,
    "_Bool": FundamentalEncoding.BOOLEAN,
    "bool": FundamentalEncoding.BOOLEAN,
    "float": _FLOAT,
    "double": _FLOAT,
    "long double": _FLOAT,
    "_Float16": _FLOAT,
    "_Float32": _FLOAT,
    "_Float64": _FLOAT,
    "_Float128": _FLOAT,
    "_Float32x": _FLOAT,
    "_Float64x": _FLOAT,
    "__float128": _FLOAT,
}

_VECTOR_SPELLING = re.compile(
    r"^\s*(?P<element>.+?)\s*__attribute__\(\(vector_size\((?P<bytes>\d+)\)\)\)\s*$"
)
#: clang spells a vector attribute-first, with a byte count that may be an
#: expression (``__attribute__((__vector_size__(2 * sizeof(float)))) float``).
_CLANG_VECTOR_ATTRIBUTE = re.compile(
    r"__attribute__\(\(\s*(?:__)?vector_size__?\((?P<expr>.*)\)\s*\)\)", re.DOTALL
)
_SIZEOF_CALL = re.compile(r"sizeof\s*\(\s*(?P<type>[^()]+?)\s*\)")
_ATOMIC_SPELLING = re.compile(
    r"^\s*_Atomic\s*(?:\((?P<inner>.+)\)|\s+(?P<bare>.+?))\s*$"
)

#: The builtins the layout probe reports, in the spelling the clang AST uses.
_PROBED = (
    "char",
    "signed char",
    "unsigned char",
    "short",
    "unsigned short",
    "int",
    "unsigned int",
    "long",
    "unsigned long",
    "long long",
    "unsigned long long",
    "float",
    "double",
    "long double",
    "_Bool",
    "void *",
    "__int128",
    "unsigned __int128",
)

_PROBE_SOURCE = """\
#include <stdio.h>
#define P(T) printf("%s %zu %zu\\n", #T, sizeof(T), _Alignof(T));
int main(void) {
@BODY@
return 0;
}
"""


#: Builtins a target may lack. ``__int128`` is absent on 32-bit targets (i386
#: clang rejects it outright), and one rejected spelling fails the whole probe
#: compile, so each is guarded by the target's own capability macro: where
#: absent it is simply not reported, which reads as "no fact" downstream.
_TARGET_GUARDED = {
    "__int128": "__SIZEOF_INT128__",
    "unsigned __int128": "__SIZEOF_INT128__",
    "__float128": "__SIZEOF_FLOAT128__",
}


def _probe_line(name: str) -> str:
    guard = _TARGET_GUARDED.get(name)
    line = f"P({name})"
    return line if guard is None else f"#ifdef {guard}\n{line}\n#endif"


@dataclass(frozen=True)
class BuiltinAbi:
    """What the compiler decided about builtins on one target.

    ``layout`` maps each probed builtin spelling to ``(size, alignment)`` in
    bytes; ``plain_char_unsigned`` is the target's plain ``char`` signedness.
    """

    plain_char_unsigned: bool
    layout: Mapping[str, tuple[int, int]]
    sysv_long_double_encoding: FundamentalEncoding | None = None


def builtin_encoding(
    name: str,
    plain_char_unsigned: bool | None,
    sysv_long_double_encoding: FundamentalEncoding | None,
) -> FundamentalEncoding | None:
    """Encoding of a canonical builtin in the captured compiler profile."""
    if name == "char":
        if plain_char_unsigned is None:
            return None
        return _UNSIGNED if plain_char_unsigned else _SIGNED
    if sysv_long_double_encoding is not None:
        if name == "long double":
            return sysv_long_double_encoding
        if name in {"__float128", "_Float128"}:
            return FundamentalEncoding.IEEE_BINARY128
    return BUILTIN_ENCODING.get(name)


def _compiler_witness(cc_bin: str, option_tokens: tuple[str, ...]) -> object:
    """Revision of the compiler that a probe runs.

    The probe reads the answer from the binary, so a replaced compiler at the
    same name must not return the old answer. ``option_tokens`` do not change
    what the binary is, so only the binary is witnessed here.
    """
    del option_tokens
    return path_witness(cc_bin)


def sysv_long_double_from_macros(macros: frozenset[str]) -> FundamentalEncoding | None:
    """Get the selected format from native Linux AMD64 LP64 compiler predefines."""
    if (
        not {"#define __linux__ 1", "#define __x86_64__ 1", "#define __LP64__ 1"}
        <= macros
    ):
        return None
    if "#define __LDBL_MANT_DIG__ 64" in macros:
        return FundamentalEncoding.X87_EXTENDED
    if "#define __LDBL_MANT_DIG__ 113" in macros:
        return FundamentalEncoding.IEEE_BINARY128
    if "#define __LDBL_MANT_DIG__ 53" in macros:
        return FundamentalEncoding.FLOAT
    return None


@memoized(witness=_compiler_witness)
def _plain_char_probe(
    cc_bin: str, option_tokens: tuple[str, ...]
) -> tuple[bool | None, bool, FundamentalEncoding | None]:
    proc = _run([cc_bin, *option_tokens, "-dM", "-E", "-x", "c", os.devnull])
    if proc is None:
        return None, False, None
    if proc.returncode != 0:
        sycl_rejected = any(
            line.endswith(
                "error: '-x c' must not be used in conjunction with '-fsycl', "
                "which expects C++ source"
            )
            for line in proc.stderr.splitlines()
        )
        return None, sycl_rejected, None
    macros = frozenset(proc.stdout.splitlines())
    return (
        any(
            line == "#define __CHAR_UNSIGNED__"
            or line.startswith("#define __CHAR_UNSIGNED__ ")
            for line in macros
        ),
        False,
        sysv_long_double_from_macros(macros),
    )


def sysv_long_double_encoding(
    cc_bin: str, option_tokens: tuple[str, ...]
) -> FundamentalEncoding | None:
    """Compiler-reported long double format on Linux x86-64 LP64."""
    return _plain_char_probe(cc_bin, option_tokens)[2]


def dpcpp_rejects_c_probe(cc_bin: str, option_tokens: tuple[str, ...]) -> bool:
    """Whether this toolchain rejected C mode specifically because it enables SYCL."""
    return _plain_char_probe(cc_bin, option_tokens)[1]


@memoized(witness=_compiler_witness)
def plain_char_is_unsigned(cc_bin: str, option_tokens: tuple[str, ...]) -> bool | None:
    """Whether a plain ``char`` is unsigned under *cc_bin* with *option_tokens*.

    The compiler's predefined macro ``__CHAR_UNSIGNED__``, defined by GCC and
    Clang exactly when plain ``char`` is unsigned. ``None`` when the compiler
    does not run.
    """
    return _plain_char_probe(cc_bin, option_tokens)[0]


def _ir_builtin_layout(
    cc_bin: str,
    options: tuple[str, ...],
    src: Path,
    plain_char: bool,
    types: tuple[str, ...],
    encoding: FundamentalEncoding | None,
) -> BuiltinAbi | None:
    """Read constants for a cross target without its CRT or a target runner."""
    triple = (
        r"x86_64-[a-zA-Z0-9_]+-linux-gnu"
        if encoding is not None
        else r'[^"]+-windows-gnu[^"]*'
    )
    rows = []
    for i, name in enumerate(types):
        row = f"const int abi_layout_{i}[] = {{sizeof({name}), _Alignof({name})}};"
        if guard := _TARGET_GUARDED.get(name):
            row = f"#ifdef {guard}\n{row}\n#endif"
        rows.append(row)
    src.write_text("\n".join(rows), encoding="utf-8")
    ir = _run([cc_bin, *options, "-x", "c", "-S", "-emit-llvm", str(src), "-o", "-"])
    if (
        ir is None
        or ir.returncode
        or not re.search(rf'^target triple = "{triple}"$', ir.stdout, re.MULTILINE)
    ):
        return None
    layout = {}
    for i, name in enumerate(types):
        match = re.search(
            rf"^@abi_layout_{i} = .*constant \[2 x i32\] \[i32 (\d+), i32 (\d+)\]",
            ir.stdout,
            re.MULTILINE,
        )
        if match:
            layout[name] = (int(match[1]), int(match[2]))
        elif name not in _TARGET_GUARDED:
            return None
    return BuiltinAbi(plain_char, layout, encoding)


@memoized(witness=_compiler_witness)
def probe_builtin_abi(cc_bin: str, option_tokens: tuple[str, ...]) -> BuiltinAbi | None:
    """The builtin layout and plain-char signedness of *cc_bin* under *option_tokens*.

    For explicit MinGW or Linux AMD64 LP64 targets read the constants from compiler output.
    Otherwise compile and run the probe with the header parser's compiler
    and options. Return None if neither method can establish the layout.
    """
    plain_char = plain_char_is_unsigned(cc_bin, option_tokens)
    if plain_char is None:
        return None
    encoding = sysv_long_double_encoding(cc_bin, option_tokens)
    types = _PROBED if encoding is None else (*_PROBED, "__float128")
    body = "\n".join(_probe_line(name) for name in types)
    with tempfile.TemporaryDirectory(prefix="abicheck-builtin-abi-") as tmp:
        src = Path(tmp) / "probe.c"
        if any(
            t.startswith("--target=")
            and (
                "-mingw" in t
                or "-windows-gnu" in t
                or (encoding is not None and t.endswith("-linux-gnu"))
            )
            for t in option_tokens
        ):
            if target := _ir_builtin_layout(
                cc_bin, option_tokens, src, plain_char, types, encoding
            ):
                return target
        exe = Path(tmp) / "probe"
        src.write_text(_PROBE_SOURCE.replace("@BODY@", body), encoding="utf-8")
        built = _run([cc_bin, *option_tokens, "-x", "c", str(src), "-o", str(exe)])
        if built is None or built.returncode != 0:
            return None
        ran = _run([str(exe)])
        if ran is None or ran.returncode != 0:
            return None
    layout: dict[str, tuple[int, int]] = {}
    for line in ran.stdout.splitlines():
        parts = line.rsplit(" ", 2)
        if len(parts) != 3:
            return None
        name, size, align = parts
        if not (size.isdigit() and align.isdigit()):
            return None
        layout[name] = (int(size), int(align))
    return BuiltinAbi(plain_char, layout, encoding)


def _run(argv: list[str]) -> subprocess.CompletedProcess[str] | None:
    """*argv* run under the active deadline, or None when it cannot run."""
    try:
        return run_bounded(
            argv, timeout=PROBE_HANG_TIMEOUT_S, capture_output=True, text=True
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _encoding(name: str, abi: BuiltinAbi) -> FundamentalEncoding | None:
    return builtin_encoding(
        name, abi.plain_char_unsigned, abi.sysv_long_double_encoding
    )


_SYSV_COMPLEX_LONG_DOUBLE = {
    FundamentalEncoding.FLOAT: (FundamentalEncoding.COMPLEX_BINARY64, 8),
    FundamentalEncoding.X87_EXTENDED: (FundamentalEncoding.COMPLEX_X87, 16),
    FundamentalEncoding.IEEE_BINARY128: (FundamentalEncoding.COMPLEX_BINARY128, 16),
}


def sysv_complex_fact(
    spelling: str, long_double_mode: FundamentalEncoding | None
) -> AbiFundamental | None:
    """Record the two real components and their passing class on AMD64 LP64."""
    if long_double_mode is None:
        return None
    text = " ".join(spelling.replace("__complex__", "_Complex").split())
    component = text.removeprefix("_Complex ").removesuffix(" _Complex")
    if component == text:
        return None
    if component == "long double":
        layout = _SYSV_COMPLEX_LONG_DOUBLE.get(long_double_mode)
    else:
        layout = {
            "float": (FundamentalEncoding.COMPLEX_BINARY32, 4),
            "double": (FundamentalEncoding.COMPLEX_BINARY64, 8),
            "_Float128": (FundamentalEncoding.COMPLEX_BINARY128, 16),
            "__float128": (FundamentalEncoding.COMPLEX_BINARY128, 16),
        }.get(component)
    if layout is None:
        return None
    encoding, component_bytes = layout
    return AbiFundamental(encoding, 2 * component_bytes, component_bytes)


#: C++ character types by the C type they are laid out as and its size
#: ([basic.fundamental]/9 with uint_least16_t and uint_least32_t). The layout
#: probe is C, which has no such builtin types.
_CHARACTER_LAYOUT = {
    "char8_t": ("unsigned char", 1),
    "char16_t": ("unsigned short", 2),
    "char32_t": ("unsigned int", 4),
}


def _character_layout(name: str, abi: BuiltinAbi) -> tuple[int, int] | None:
    base, size = _CHARACTER_LAYOUT.get(name, ("", 0))
    layout = abi.layout.get(base)
    return layout if layout is not None and layout[0] == size else None


def _scalar(name: str, abi: BuiltinAbi) -> AbiFundamental | None:
    encoding = _encoding(name, abi)
    layout = abi.layout.get(name) or _character_layout(name, abi)
    if encoding is FundamentalEncoding.IEEE_BINARY128 and name in {
        "_Float128",
        "__float128",
    }:
        layout = abi.layout.get("__float128")
    if encoding is None or layout is None:
        return None
    size, align = layout
    if size <= 0 or align <= 0:
        return None
    return AbiFundamental(encoding, size, align)


def _split_clang_vector(text: str) -> tuple[str, str] | None:
    """``(byte expression, element)`` of a clang vector spelling, or None."""
    if not text.startswith("__attribute__"):
        return None
    depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                attribute, rest = text[: index + 1], text[index + 1 :].strip()
                match = _CLANG_VECTOR_ATTRIBUTE.fullmatch(attribute)
                if match is None or not rest:
                    return None
                return match.group("expr").strip(), rest
    return None


def _vector_bytes(expr: str, abi: BuiltinAbi) -> int | None:
    """The byte count of a vector: an integer, or ``+``/``*`` of integers and
    ``sizeof(builtin)`` (each replaced by the probed size before evaluating)."""

    def probed_size(match: re.Match[str]) -> str:
        layout = abi.layout.get(match.group("type").strip())
        return str(layout[0]) if layout is not None else "?"

    text = _SIZEOF_CALL.sub(probed_size, expr)
    if not re.fullmatch(r"[\d\s()*+]+", text):
        return None
    try:
        return _arithmetic(ast.parse(text, mode="eval").body)
    except (ValueError, SyntaxError):
        return None


def _arithmetic(node: ast.expr) -> int:
    """The value of a constant ``+``/``*`` tree; ValueError on anything else."""
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
        left, right = _arithmetic(node.left), _arithmetic(node.right)
        return left + right if isinstance(node.op, ast.Add) else left * right
    raise ValueError(type(node).__name__)


def _vector(spelling: str, abi: BuiltinAbi) -> AbiFundamental | None:
    clang = _split_clang_vector(spelling.strip())
    if clang is not None:
        total = _vector_bytes(clang[0], abi)
        element = clang[1]
    else:
        match = _VECTOR_SPELLING.match(spelling)
        if match is None:
            return None
        element = match.group("element").strip()
        total = int(match.group("bytes"))
    element_fact = _scalar(element, abi)
    if element_fact is None or total is None or total <= 0 or total % element_fact.size:
        return None
    # A GCC/Clang vector is aligned to its own size (as dwarf_abi_fact records).
    return AbiFundamental(
        element_fact.encoding, total, total, total // element_fact.size
    )


#: The qualifiers of the outermost type: before a plain spelling (there a
#: pointer's own spelling names its pointee, which its fact does not record),
#: at the end, or after the ``*`` of a pointer to a function or an array.
_LEADING_CV = re.compile(r"^(?:(?:const|volatile)\b\s*)+")
_TRAILING_CV = re.compile(
    r"(?:\s*\b(?:const|volatile|restrict|__restrict)\b)+(?=\s*$|\s*\)\s*[(\[])"
)
_POINTER_DECLARATOR = re.compile(r"^(?:[^()]*\*|[^()]*\(\*\)[(\[].*)$")


def builtin_type_fact(
    spelling: str, abi: BuiltinAbi | None
) -> Fact[AbiFundamental] | None:
    """The ABI fact of a clang-spelled type, or ``None`` (no fact).

    *spelling* is the desugared type (typedefs resolved). A builtin, a vector of
    one, a pointer, or an ``_Atomic`` of a builtin with a fact; anything else has
    none. A qualifier of the type itself changes neither its size, its alignment
    nor its encoding, so ``const long double`` has the fact of ``long double``.
    """
    if abi is None:
        return None
    text = _TRAILING_CV.sub("", _LEADING_CV.sub("", spelling.strip()))
    atomic = _ATOMIC_SPELLING.match(text)
    fact: AbiFundamental | None
    if atomic is not None:
        inner = (atomic.group("inner") or atomic.group("bare") or "").strip()
        inner_fact = _scalar(inner, abi) or _vector(inner, abi)
        if inner_fact is None or inner_fact.lanes:
            return None
        # An _Atomic scalar is naturally aligned: its alignment is its size.
        fact = AbiFundamental(inner_fact.encoding, inner_fact.size, inner_fact.size)
    elif "__attribute__" in text:
        fact = _vector(text, abi)
    elif _POINTER_DECLARATOR.match(text):
        # A data or function pointer is one unsigned word of the probed ``void *``
        # size.
        layout = abi.layout.get("void *")
        fact = (
            None
            if layout is None
            else AbiFundamental(
                FundamentalEncoding.UNSIGNED,
                *layout,
                indirection=Indirection.POINTER,
            )
        )
    else:
        fact = _scalar(text, abi) or sysv_complex_fact(
            text, abi.sysv_long_double_encoding
        )
    return None if fact is None else Fact.present(fact)


def natural_alignment_bits(spelling: str, abi: BuiltinAbi | None) -> int | None:
    """The compiler-probed natural alignment (bits) of an object whose
    desugared type is *spelling*, looking through a top-level cv-qualifier.

    What castxml's computed ``align`` records for a builtin-typed variable,
    for the clang backend, whose JSON AST has no computed alignment: without
    it ``extern int v`` -> ``extern long v`` (case11) and a ``const int``
    global (case39) had a declared alignment under castxml only.
    A compound spelling (pointer, reference, array, template) reads ``None``.
    """
    text = spelling.strip()
    if any(ch in text for ch in "*&[(<"):
        return None
    fact = builtin_type_fact(text, abi)
    if fact is None or fact.value is None:
        return None
    return fact.value.align * 8


def pointer_alignment_bits(abi: BuiltinAbi | None) -> int | None:
    """The probed alignment (bits) of an object or function pointer."""
    layout = abi.layout.get("void *") if abi is not None else None
    return layout[1] * 8 if layout else None
