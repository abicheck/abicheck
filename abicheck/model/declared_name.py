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

"""The readable name of a graph node that is labelled with a mangled symbol.

A call-graph node for a function no header declares carries its mangled symbol
as its only name. That symbol also encodes the parameter types, so comparing two
of them answers "did the name *or* the signature change", while a rename is a
statement about the name alone.
"""

from __future__ import annotations

from .mangled_name import itanium_scope_components, msvc_scope_components
from .mangled_name_template_args import read_length_prefixed_name, skip_template_args
from .mangling_scheme import is_msvc_decorated, itanium_encoding


def _name_only(encoding: str) -> str:
    """*encoding* without its internal-linkage markers (``_ZL1hi`` is a static
    ``h``) and template arguments, neither of which is part of a name."""
    i = 2
    out = encoding[:2]
    if encoding[i : i + 1] == "N":
        i += 1
        out += "N"
    while i < len(encoding):
        if encoding[i] == "L" and (i == 2 or encoding[i + 1 : i + 2].isdigit()):
            i += 1
        name, end = read_length_prefixed_name(encoding, i)
        if name is None:
            break
        out += encoding[i:end]
        i = end
        if encoding[i : i + 1] == "I":
            after = skip_template_args(encoding, i)
            if after is None:
                break
            i = after
        if not out.startswith("_ZN"):
            break
    return out + encoding[i:]


def declared_name(name: str) -> str | None:
    """The qualified source name *name* stands for: *name* itself when it is not
    mangled, the decoded one when it is, or ``None`` when it is a mangled form
    that cannot be decoded without a demangler (a local entity, a thunk)."""
    encoding = itanium_encoding(name)
    if encoding is not None:
        parts = itanium_scope_components(_name_only(encoding))
    elif is_msvc_decorated(name):
        parts = msvc_scope_components(name)
    else:
        return name
    return "::".join(parts) if parts else None
