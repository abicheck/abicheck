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

"""The language and ABI that select a header observation (ADR-097 D2)."""

from __future__ import annotations

from ..model.header_surface_inputs import (
    CxxAbiTarget,
    ExportTable,
    HeaderLanguage,
    ParseClass,
)


def parse_class_of(
    parser: object,
    producer: str,
    exports: ExportTable,
    *,
    abi: CxxAbiTarget | None = None,
) -> ParseClass:
    """The parse class the parser was built under.

    Step 1 records it from the parser. The language is the mode the parse
    resolved (``ast_toolchain["resolved_lang_mode"]``, stamped by both
    backends), else the clang parser's own flag; castxml without a record
    parses C++. The ABI follows ``clang/abi_target.py``: the full export
    table, and none when Itanium and MSVC names coexist (ADR-097 D2).
    """
    from ..model.header_lang_mode import recorded_lang_mode
    from .headers.clang.abi_target import exported_cxx_abi

    recorded = recorded_lang_mode(getattr(parser, "_abicheck_ast_toolchain", None))
    if recorded in (HeaderLanguage.C, HeaderLanguage.CXX):
        language = HeaderLanguage(recorded)
    elif getattr(parser, "_is_cxx", producer == "castxml"):
        language = HeaderLanguage.CXX
    else:
        language = HeaderLanguage.C
    if abi is None:
        candidate = exported_cxx_abi(exports.dynamic | exports.static)
        abi = CxxAbiTarget(candidate) if candidate else CxxAbiTarget.NONE
    return ParseClass(language, abi)
