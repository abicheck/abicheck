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
"""GCC's own ``-m`` switches: what a Clang-based header parse must not be given."""

from __future__ import annotations

__all__ = [
    "AARCH64_CODEGEN_SWITCHES",
    "GCC_CODEGEN_SWITCHES",
    "GCC_SHARED_SWITCHES",
    "machine_switch",
]

#: x86 ``-m`` switches that only GCC knows, without ``no-`` or a value. Every one
#: was tried with GCC 13 and Clang 18: Clang rejects it, and it leaves GCC's
#: predefined macros alone. Rejected ones that change how a value is passed or
#: laid out (``-mrtd``, ``-m128bit-long-double``) are not here: a parse without
#: them would be wrong, not just less detailed.
_X86_CODEGEN_SWITCHES: frozenset[str] = frozenset(
    "-m8bit-idiv -maccumulate-outgoing-args -malign-data -malign-functions "
    "-malign-jumps -malign-loops -malign-stringops -mavx256-split-unaligned-load "
    "-mavx256-split-unaligned-store -mbranch-cost -mcall-ms2sysv-xlogues "
    "-mcet-switch -mcld -mdaz-ftz -mdirect-extern-access -mdispatch-scheduler "
    "-mforce-drap -mforce-indirect-call -mfunction-return -mfused-madd -mgather "
    "-mindirect-branch -mindirect-branch-cs-prefix -mindirect-branch-register "
    "-minline-all-stringops -minline-stringops-dynamically -minstrument-return "
    "-mmanual-endbr -mmemcpy-strategy -mmemset-strategy -mmitigate-rop -mmove-max "
    "-mneeded -mprefer-avx128 -mpush-args -mrecord-mcount -mrecord-return "
    "-mrelax-cmpxchg-loop -mscatter -msse2avx -mstore-max -mstringop-strategy -mstv "
    "-mtune-ctrl -munroll-only-small-loops".split()
)
#: The same for AArch64, tried with the cross compiler.
AARCH64_CODEGEN_SWITCHES: frozenset[str] = frozenset(
    "-mfix-cortex-a53-843419 -mlow-precision-div -mlow-precision-recip-sqrt "
    "-mlow-precision-sqrt -moverride -mpc-relative-literal-loads "
    "-mtrack-speculation -mverbose-cost-dump".split()
)
#: Rejected by Clang as well, but callers and callees must agree on them.
GCC_SHARED_SWITCHES: frozenset[str] = frozenset(
    {"-mincoming-stack-boundary", "-mpreferred-stack-boundary", "-mtls-dialect"}
)
GCC_CODEGEN_SWITCHES = _X86_CODEGEN_SWITCHES | AARCH64_CODEGEN_SWITCHES


def machine_switch(flag: str) -> str:
    """The name of an ``-m`` switch: no value, no ``no-``."""
    name = flag.partition("=")[0]
    return f"-m{name.removeprefix('-mno-')}" if name.startswith("-mno-") else name
