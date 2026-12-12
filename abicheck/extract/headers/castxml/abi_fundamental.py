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

"""The ABI fact of a castxml type node (schema v69, ``model/abi_fundamental.py``).

castxml states a fundamental's size and alignment itself (``FundamentalType``,
``AtomicType`` and ``Enumeration`` carry ``size``/``align`` in bits, and an
enumeration its underlying ``type``). It never states a fundamental's
signedness or float class: its ``FundamentalType.name`` is the compiler's
canonical builtin name (``unsigned int``, ``long long int``, ``_Bool``), which
a user spelling cannot produce, so the encoding class is read off that closed
set of builtin names. The one name that depends on the target is a plain
``char`` (signed on x86-64, unsigned on AArch64); its signedness is probed from
the same compiler and options the header parse used (``__CHAR_UNSIGNED__``).

Native vector nodes carry element type, lane count, storage size and alignment.
Legacy XML uses the Clang-derived spelling where available. On Linux AMD64
LP64 the joined spelling also identifies complex long double.
"""

from __future__ import annotations

import re
import shutil
from typing import Any
from xml.etree.ElementTree import Element

from ....model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ....model.execution_cache import memoized
from ....model.fact import Fact
from ...builtin_abi import (
    builtin_encoding,
    plain_char_is_unsigned,
    sysv_complex_long_double_fact,
    sysv_long_double_encoding,
)
from ..ast_config import _resolve_compiler_binary
from .vector_spellings import _ELEMENT_BYTES

__all__ = [
    "castxml_abi_fundamental",
    "castxml_type_abi_fact",
    "plain_char_is_unsigned",
    "probe_plain_char_unsigned",
    "probe_target_triple",
]

_SIGNED = FundamentalEncoding.SIGNED
_UNSIGNED = FundamentalEncoding.UNSIGNED

_VECTOR_SPELLING = re.compile(
    r"^\s*(?P<element>.+?)\s*__attribute__\(\(vector_size\((?P<bytes>\d+)\)\)\)\s*$"
)

#: A type chain deeper than this is not a fundamental this module reads.
_MAX_DEPTH = 16


@memoized
def _builtin_encoding(
    name: str, plain_char_unsigned: bool | None
) -> FundamentalEncoding | None:
    return builtin_encoding(name, plain_char_unsigned, None)


def _bytes(bits: str | None) -> int | None:
    """A castxml bit count as bytes, or None when absent or not a whole byte."""
    if not bits:
        return None
    try:
        value = int(bits)
    except ValueError:
        return None
    return value // 8 if value > 0 and value % 8 == 0 else None


def _fact(
    el: Element,
    *,
    encoding: FundamentalEncoding | None,
    align_bits: str | None,
    indirection: Indirection = Indirection.NONE,
) -> AbiFundamental | None:
    size = _bytes(el.get("size"))
    align = _bytes(align_bits)
    if encoding is None or size is None or align is None:
        return None
    return AbiFundamental(encoding, size, align, 0, indirection)


def castxml_abi_fundamental(ctx: Any, type_id: str) -> AbiFundamental | None:
    """The ABI fact of the castxml type *type_id*, or None (no fact).

    *ctx* is the parser context: ``resolve`` finds a node, ``vector_spellings``
    carries the clang spelling of each vector node, and ``plain_char_unsigned``
    is the probed target signedness of a plain ``char`` (None when unprobed).
    """
    return _fact_of(ctx, type_id, 0)


def _fact_of(ctx: Any, type_id: str, depth: int) -> AbiFundamental | None:
    if depth > _MAX_DEPTH:
        return None
    el = ctx.resolve(type_id)
    if el is None:
        return None
    tag = el.tag
    plain_char = getattr(ctx, "plain_char_unsigned", None)
    if tag == "FundamentalType":
        return _fact(
            el,
            encoding=builtin_encoding(
                el.get("name", ""),
                plain_char,
                getattr(ctx, "sysv_long_double_encoding", None),
            ),
            align_bits=el.get("align"),
        )
    # ElaboratedType is the `enum E` / `struct S` keyword wrapper castxml puts
    # around a named enum reference; it changes no passing convention.
    if tag in ("CvQualifiedType", "Typedef", "ElaboratedType", "PackIndexingType"):
        return _fact_of(ctx, el.get("type", ""), depth + 1)
    if tag == "Enumeration":
        under = _fact_of(ctx, el.get("type", ""), depth + 1)
        if under is None or under.lanes or under.size != _bytes(el.get("size")):
            return None
        return under
    if tag == "AtomicType":
        inner = _fact_of(ctx, el.get("type", ""), depth + 1)
        if inner is None or inner.lanes:
            return None
        return _fact(el, encoding=inner.encoding, align_bits=el.get("align"))
    # A pointer is one unsigned word of the target's size (castxml states it in
    # bits); a member of pointer type carries this fact, so a pointer-bearing
    # record is classified by its layout rather than left undecided.
    if tag == "PointerType":
        return _fact(
            el,
            encoding=_UNSIGNED,
            align_bits=el.get("align"),
            indirection=Indirection.POINTER,
        )
    if tag == "VectorType":
        element = _fact_of(ctx, el.get("type", ""), depth + 1)
        lanes = el.get("count", "")
        size, align = _bytes(el.get("size")), _bytes(el.get("align"))
        if (
            element is not None
            and not element.lanes
            and element.encoding is not FundamentalEncoding.BOOLEAN
            and lanes.isdecimal()
            and len(lanes) <= 10
            and int(lanes) > 0
            and size is not None
            and align is not None
            and size >= element.size * int(lanes)
        ):
            return AbiFundamental(element.encoding, size, align, int(lanes))
        return None
    if tag == "Unimplemented" and el.get("type_class") == "Complex":
        return sysv_complex_long_double_fact(
            ctx.vector_spellings.get(type_id, ""),
            getattr(ctx, "sysv_long_double_encoding", None),
        )
    if tag == "Unimplemented" and el.get("type_class") in {"Vector", "ExtVector"}:
        return _vector_fact(ctx.vector_spellings.get(type_id), plain_char)
    return None


def _vector_fact(
    spelling: str | None, plain_char_unsigned: bool | None
) -> AbiFundamental | None:
    """The fact of a joined ``T __attribute__((vector_size(N)))`` spelling."""
    if spelling is None:
        return None
    match = _VECTOR_SPELLING.match(spelling)
    if match is None:
        return None
    element = match.group("element").strip()
    size = int(match.group("bytes"))
    encoding = _builtin_encoding(element, plain_char_unsigned)
    element_bytes = _ELEMENT_BYTES.get(element)
    if encoding is None or not element_bytes or size % element_bytes or size <= 0:
        return None
    # Legacy spelling cannot represent padding on a vector with three lanes.
    if size & (size - 1):
        return None
    # A GCC/Clang vector is aligned to its own size, as in extract/dwarf_abi_fact.
    return AbiFundamental(encoding, size, size, size // element_bytes)


def castxml_type_abi_fact(ctx: Any, type_id: str) -> Fact[AbiFundamental] | None:
    """:func:`castxml_abi_fundamental` as the ``Fact`` a declaration stores:
    ``None`` (not determined) for a type with no fact."""
    fact = castxml_abi_fundamental(ctx, type_id)
    return None if fact is None else Fact.present(fact)


def probe_plain_char_unsigned(
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    option_tokens: tuple[str, ...],
) -> bool | None:
    """:func:`plain_char_is_unsigned` for the compiler a header parse names."""
    cc_bin, _cc_id = _resolve_compiler_binary(compiler, gcc_path, gcc_prefix)
    return plain_char_is_unsigned(shutil.which(cc_bin) or cc_bin, tuple(option_tokens))


def probe_target_triple(
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    option_tokens: tuple[str, ...],
) -> str | None:
    """The target triple castxml parses for: an explicit ``--target`` among
    the options, else the named compiler's ``-dumpmachine``; ``None`` for an
    MSVC compiler (no such probe) or when the probe fails."""
    tokens = list(option_tokens)
    for i, tok in enumerate(tokens):
        if tok.startswith("--target="):
            return tok.split("=", 1)[1] or None
        if tok in ("-target", "--target") and i + 1 < len(tokens):
            return tokens[i + 1]
    cc_bin, cc_id = _resolve_compiler_binary(compiler, gcc_path, gcc_prefix)
    if cc_id == "msvc":
        return None
    from ..sysinc import _probe_compiler_triple

    return _probe_compiler_triple(shutil.which(cc_bin) or cc_bin)


def probe_sysv_long_double_encoding(
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    option_tokens: tuple[str, ...],
) -> FundamentalEncoding | None:
    """Read the floating-point mode of the compiler CastXML emulates."""
    cc_bin, _cc_id = _resolve_compiler_binary(compiler, gcc_path, gcc_prefix)
    return sysv_long_double_encoding(shutil.which(cc_bin) or cc_bin, option_tokens)
