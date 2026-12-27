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

"""Build options that change generated code and not the ABI contract.

The optimization level and the ``-f`` switches outside the ABI-relevant set
explain why two builds of one source differ (inlining, folding, emitted
helpers) without changing layout, mangling or calling convention. The build
diff reports a change as ``build_context_changed``, which is compatible.

``-fopenmp`` is here because a library built with it stays compatible; a public
header that tests ``_OPENMP`` is parsed with the macro, so a layout behind it is
reported as the layout change it is.

They are derived from the recorded commands when two builds are compared, not
stored, so a baseline of any age compares on the same terms.

Options that say nothing about the generated code stay out: warnings, debug
info, diagnostics, dependency output, include paths and anything naming a file.
A plain ``-D`` stays out too: a macro that reaches a public header shows in the
declarations, and one that does not (a version string) changes every release.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..model.gcc_switches import GCC_CODEGEN_SWITCHES, machine_switch
from ..model.intel_options import compiler_name, is_llvm_driver, openmp_option
from .abi_flags import is_abi_relevant_flag
from .adapters.adapter_shared import _is_msvc_command
from .build_evidence import BuildOption, CompileUnit

__all__ = ["codegen_build_options", "is_codegen_only_key"]

OPTIMIZATION = "optimization"
OPENMP = "-fopenmp"

#: Recorded options that reach a header parse with the rest of the ``-m`` family
#: but change only scheduling, prologues and instruction choice. ``-mtune=`` keeps
#: every ``-march=`` type and calling convention as it was.
_CODEGEN_ONLY_KEYS = frozenset(
    {
        "-mtune",
        "-fomit-frame-pointer",
        "-fno-omit-frame-pointer",
        "-momit-leaf-frame-pointer",
        "-mno-omit-leaf-frame-pointer",
        "-mprefer-vector-width",
        "-mred-zone",
        "-mno-red-zone",
        "-mvzeroupper",
        "-mno-vzeroupper",
        "-mrecip",
        "-mno-recip",
        # AArch64: atomic helpers of libgcc, signed return addresses and landing
        # pads, and how unaligned data is read; barriers and workarounds for one processor.
        "-moutline-atomics",
        "-mno-outline-atomics",
        "-mbranch-protection",
        "-mfix-cortex-a53-835769",
        "-mno-fix-cortex-a53-835769",
        "-mharden-sls",
        "-mstrict-align",
        "-mno-strict-align",
    }
)


def is_codegen_only_key(key: str) -> bool:
    """True when build option *key* cannot change the ABI, whatever recorded it."""
    return key in _CODEGEN_ONLY_KEYS or machine_switch(key) in GCC_CODEGEN_SWITCHES


#: ``-ObjC`` and other words that start alike are not levels.
_GNU_OPTIMIZATION = re.compile(r"-O(\d|s|g|z|fast)?$")
_MSVC_OPTIMIZATION = frozenset({"/O1", "/O2", "/Od", "/Ox", "/Os", "/Ot"})

#: ``-f`` switches that steer the compiler's own output or speed.
_NOT_CODEGEN_PREFIXES = (
    "-fansi-",
    "-fcaret-",
    "-fcolor-",
    "-fconstexpr-",
    "-fdebug-",
    "-fdiagnostics-",
    "-fdump-",
    "-ferror-limit",
    "-ffile-",
    "-ffixit-",
    "-flto",
    "-fmacro-",
    "-fmax-errors",
    "-fmessage-length",
    "-fmodule",
    "-fdeps-",
    "-fno-ansi-",
    "-fno-caret-",
    "-fno-color-",
    "-fno-diagnostics-",
    "-fno-record-",
    "-fno-show-",
    "-fno-working-directory",
    "-fopt-info",
    "-fpermissive",
    "-frandom-seed",
    "-frecord-",
    "-freport-",
    "-fshow-",
    "-fstack-usage",
    "-fsyntax-only",
    "-ftabstop",
    "-ftemplate-",
    "-ftime-",
    "-fuse-ld",
    "-fverbose-asm",
    "-fworking-directory",
)


#: The switch itself is read by ``openmp_option``. ``-fopenmp-simd`` and
#: ``-fopenmp-targets=`` are options of their own.
_OPENMP_SWITCH = re.compile(r"-f(?:no-)?i?openmp(?:=.*)?")

#: Intel's code-generation options with the value in the next argument or after ``=``.
_FP_MODEL = "-fp-model"

#: ``cl`` options that change generated code; a trailing ``-`` turns one off.
#: Clang reads the ``/Q`` and ``/guard`` ones too.
_MSVC_VALUED = re.compile(r"[/-](fp|volatile|guard|Qax)(?::|(?<=Qax))(.+)")
_MSVC_SWITCH = re.compile(
    r"[/-](Qspectre(?:-load(?:-cf)?)?|GS|Gy|Gw|Oi|Qpar|Qopt-[a-z0-9-]*[a-z0-9])"
    r"(?:(-)|[:=](.+))?"
)
_INTEL_SWITCHES = {
    "-qopenmp-simd": ("-fopenmp-simd", "on"),
    "-qno-openmp-simd": ("-fopenmp-simd", "off"),
    "-ansi-alias": ("-ansi-alias", "on"),
    "-no-ansi-alias": ("-ansi-alias", "off"),
}


_CANARY = frozenset(
    f"-fstack-protector{s}" for s in ("", "-strong", "-all", "-explicit")
)
#: What to do on signed overflow: the setting of each switch that decides it.
_OVERFLOW = {"-fwrapv": "on", "-ftrapv": "on", "-fstrict-overflow": "off"}


def _replaced_by(key: str, value: str) -> frozenset[str]:
    """Other switches that this one, later on a command line, takes out of effect."""
    if key in _CANARY:
        return _CANARY - {key}
    if _OVERFLOW.get(key) == value:
        return frozenset(_OVERFLOW) - {key}
    return frozenset()


def _in_effect(
    last: dict[str, tuple[str, str]], *, llvm: bool
) -> dict[str, tuple[str, str]]:
    """*last*, each switch's final setting in order, less those another replaces.

    A driver first drops what the same switch cancels: ``-ftrapv -fwrapv
    -fno-wrapv`` still traps. Clang's ``-ftrapv`` wins wherever it stands.
    """
    found: dict[str, tuple[str, str]] = {}
    for key in sorted(last, key=lambda k: llvm and k == "-ftrapv"):
        for other in _replaced_by(key, last[key][0]):
            found.pop(other, None)
        found[key] = last[key]
    return found


def codegen_build_options(compile_units: Iterable[CompileUnit]) -> list[BuildOption]:
    """One option per distinct ``(key, value)`` across *compile_units*."""
    seen: dict[tuple[str, str], str] = {}
    # A build repeats a few flags in every command.
    read: dict[tuple[bool, str], tuple[str, str] | None] = {}
    for unit in compile_units:
        # The last spelling wins on one command line.
        effective: dict[str, tuple[str, str]] = {}
        msvc = _is_msvc_command(unit.argv)
        for flag in _joined_values(unit.argv):
            if (msvc, flag) not in read:
                read[msvc, flag] = (
                    _msvc_option(flag) if msvc else None
                ) or _codegen_option(flag)
            option = read[msvc, flag]
            if option is not None:
                effective.pop(option[0], None)
                effective[option[0]] = (option[1], flag)
        effective = _in_effect(effective, llvm=is_llvm_driver(compiler_name(unit.argv)))
        openmp = openmp_option(unit.argv, msvc=msvc)
        if openmp is not None:
            effective[OPENMP] = ("on", openmp)
        for key, (value, raw) in effective.items():
            seen.setdefault((key, value), raw)
    return [
        BuildOption(key=key, value=value, abi_relevant=False, raw=raw)
        for (key, value), raw in seen.items()
    ]


def _joined_values(argv: list[str]) -> list[str]:
    """*argv* with a separate ``-fp-model fast`` in its joined spelling."""
    out: list[str] = []
    for arg in argv:
        if out and out[-1] == _FP_MODEL:
            out[-1] = f"{_FP_MODEL}={arg}"
        else:
            out.append(arg)
    return out


def _msvc_option(flag: str) -> tuple[str, str] | None:
    if (valued := _MSVC_VALUED.fullmatch(flag)) is not None:
        name, value = valued.groups()
        # The floating-point model is one choice; except and contract are switches
        # beside it, as /guard:cf and /guard:ehcont are.
        switch_like = name == "guard" or value.rstrip("-") in ("except", "contract")
        if not switch_like:
            return f"/{name}", value
        return (
            f"/{name}:{value.removesuffix('-')}",
            "off" if value.endswith("-") else "on",
        )
    switch = _MSVC_SWITCH.fullmatch(flag)
    if switch is None or "-report" in flag:
        return None
    name, off, value = switch.groups()
    return f"/{name}", "off" if off else value or "on"


def _intel_option(flag: str) -> tuple[str, str] | None:
    """An ``icx`` option that leaves every declaration alone."""
    if flag in _INTEL_SWITCHES:
        return _INTEL_SWITCHES[flag]
    if flag.startswith("-ax") and len(flag) > 3:
        # Extra code paths picked at run time; the baseline target stays.
        return "-ax", flag[3:].upper()
    if flag.startswith(f"{_FP_MODEL}="):
        return _FP_MODEL, flag.partition("=")[2]
    if not flag.startswith(("-qopt-", "-qno-opt-")) or "-report" in flag:
        return None
    name, _, value = flag.partition("=")
    if name.startswith("-qno-"):
        return f"-q{name.removeprefix('-qno-')}", "off"
    return name, value or "on"


def _codegen_option(flag: str) -> tuple[str, str] | None:
    """``(key, value)`` when *flag* only changes generated code."""
    if _GNU_OPTIMIZATION.match(flag) or flag in _MSVC_OPTIMIZATION:
        # A bare -O is -O1.
        return OPTIMIZATION, flag if flag != "-O" else "-O1"
    if (intel := _intel_option(flag)) is not None:
        return intel
    if (
        _OPENMP_SWITCH.fullmatch(flag)
        or not flag.startswith("-f")
        or len(flag) < 4
        or "/" in flag
        or is_abi_relevant_flag(flag)
        or flag.startswith(_NOT_CODEGEN_PREFIXES)
    ):
        return None
    name, _, value = flag.partition("=")
    if name.startswith("-fno-"):
        return f"-f{name.removeprefix('-fno-')}", "off"
    return name, value or "on"
