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
"""Build options read again from the commands a stored snapshot recorded.

An abicheck release that learns to read an option compares against baselines an
older one captured without it, or with a part of it. Their recorded commands
still hold the option, so the evidence is brought up to date before it is compared:
an upgrade then does not look like a changed build, and a real change of the option
is seen. Only the header facts cannot be repaired: they were parsed without the
option, so :func:`check_unread_processor` asks for a new dump.
"""

from __future__ import annotations

from dataclasses import replace

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .adapters.adapter_shared import derive_build_options, extract_abi_relevant_flags
from .build_evidence import OTHER_TARGETS_SCOPE, BuildEvidence, CompileUnit
from .effective_flags import without_overridden
from .target_members import split_library_units

__all__ = ["check_unread_processor", "recaptured"]

#: Options an earlier release dropped or took for something else. Only a command
#: with one of them is read again: the others were captured in full.
_RELEARNED = frozenset({"-ipo", "-no-ipo", "/Qipo", "/Qipo-", "/GL", "-GL", "/GL-"})
_RELEARNED |= {"-fast", "/fast", "-GL-"}
_RELEARNED_PREFIXES = ("-x", "/Qx", "-Qx", "/arch:", "-arch:")


def _read_again(unit: CompileUnit) -> CompileUnit:
    if _RELEARNED.isdisjoint(unit.argv) and not any(
        arg.startswith(_RELEARNED_PREFIXES) for arg in unit.argv
    ):
        return unit
    flags = extract_abi_relevant_flags(unit.argv)
    if flags == unit.abi_relevant_flags:
        return unit
    return replace(unit, abi_relevant_flags=flags)


def _older_options(units: list[CompileUnit]) -> set[tuple[str, str]]:
    """What an earlier release stored for *units* and this one resolves.

    It kept every ``-march=`` of a command where only the last one counts, and
    the names of ``-fsanitize=`` as they were written.
    """
    found: set[tuple[str, str]] = set()
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    for unit in units:
        flags = unit.abi_relevant_flags
        sanitizers = [f for f in flags if f.startswith("-fsanitize=")]
        if len(without_overridden(flags)) == len(flags):
            continue  # Nothing was replaced, and nothing is a sanitizer.
        command = (unit.language, unit.standard, tuple(flags))
        if command in seen:
            continue
        seen.add(command)
        alone = [replace(unit, abi_relevant_flags=[flag]) for flag in flags]
        found |= {(o.key, o.value) for o in derive_build_options(alone)}
        found |= {("sanitizer", f.partition("=")[2]) for f in sanitizers}
    return found


def recaptured(ev: BuildEvidence) -> BuildEvidence:
    """*ev* as this release would have captured it from the same commands."""
    units = [_read_again(unit) for unit in ev.compile_units]
    older = _older_options(ev.compile_units)
    unchanged = all(fresh is unit for fresh, unit in zip(units, ev.compile_units))
    if unchanged and not older:
        return ev
    from_units = {(o.key, o.value) for o in derive_build_options(ev.compile_units)}
    stored = {(o.key, o.value) for o in ev.build_options}
    if unchanged and from_units <= stored and not stored & (older - from_units):
        return ev
    from_units |= older
    fresh_ev = replace(ev, compile_units=units)
    library, others = split_library_units(fresh_ev)
    options = [o for o in ev.build_options if (o.key, o.value) not in from_units]
    known = {(o.key, o.value) for o in options}
    for group, scope in ((library, ""), (others, OTHER_TARGETS_SCOPE)):
        for option in derive_build_options(group):
            if (option.key, option.value) not in known:
                known.add((option.key, option.value))
                options.append(replace(option, scope=scope) if scope else option)
    fresh_ev.build_options = options
    return fresh_ev


def check_unread_processor(ev: BuildEvidence, *, side: str) -> list[Change]:
    """Flag headers that were parsed without the processor the build asked for.

    A type aligned under ``__AVX512F__`` then differs from a new dump of the very
    same build, and nothing else would say why. Sources built for different
    processors are parsed for none of them in a new dump too.
    """
    chosen: set[tuple[str, ...]] = set()
    missed = False
    for unit in split_library_units(ev)[0]:
        fresh = _read_again(unit)
        cpu = tuple(f for f in fresh.abi_relevant_flags if f.startswith("-march="))
        chosen.add(cpu)
        missed = missed or not set(cpu) <= set(unit.abi_relevant_flags)
    if not missed or len(chosen) != 1:
        return []
    unread = chosen.pop()
    named = ", ".join(sorted(unread))
    return [
        Change(
            kind=ChangeKind.HEADER_PARSE_CONTEXT_DRIFT,
            symbol=f"header-parse:context@{side}",
            description=(
                f"The {side} snapshot was made by an abicheck release that did not "
                f"read the build's processor option ({named}). Its headers were "
                "parsed for the default processor, so a type that depends on the "
                "processor can differ for that reason alone. Dump that side again."
            ),
            new_value=named,
        )
    ]
