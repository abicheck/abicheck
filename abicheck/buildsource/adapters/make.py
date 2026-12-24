# Copyright 2026 Nikolay Petrov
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

"""Make adapter (ADR-029 D7).

Make is too flexible to parse semantically with confidence, so it is supported
as a *reduced-confidence* fallback tier:

1. The preferred Make input is an existing ``compile_commands.json`` (produced
   by Bear / compiledb / intercept-build) — fed through
   :class:`CompileDbAdapter` with ``--build-system make``; this module is not
   needed for that path.
2. This adapter is the next tier: it scrapes a **pre-captured** ``make -n`` /
   ``make --trace`` transcript for compiler invocations.

The adapter never *runs* Make. That is deliberate: ``make -n`` is not actually
side-effect free — GNU Make still executes recipe lines prefixed with ``+`` and
evaluates ``$(shell …)`` at makefile-parse time — so running it would violate
the post-build, non-executing contract (ADR-028 D6). The caller runs the dry
run themselves (an explicit, auditable step) and feeds the transcript via
``--make-dry-run``. Compiler wrapper / interception (Bear-style) is a separate
explicit opt-in (ADR-032 D5) and is not implemented here.

The recovered compile units are always **reduced confidence** (a Make dry run
is not an authoritative target graph), recorded via a diagnostic.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..build_evidence import BuildEvidence, CompileUnit, Generator
from ..redaction import DEFAULT_REDACTION, RedactionPolicy
from ..source_extractors.compile_action import CompileAction, parse_gnu_operands
from ..source_extractors.compile_invocation import strip_launchers
from .adapter_shared import derive_build_options, source_from_argv
from .link_commands import (
    NON_CODEGEN_OPTIONS,
    expand_response_files,
    is_archiver,
    is_compiler,
    is_link_input,
    link_output_kind,
    link_unit,
    link_unit_from_argv,
    output_from_argv,
    recipe_commands,
)
from .link_flags import stamp_export_map_digests
from .unit_from_argv import compile_unit_from_argv


class MakeAdapter:
    """Scrape a pre-captured ``make -n``/``--trace`` transcript into units."""

    name = "make"

    def __init__(
        self,
        build_dir: Path | str | None = None,
        *,
        dry_run: str | Path | None = None,
        redaction: RedactionPolicy | None = None,
    ) -> None:
        # ``build_dir`` is only a passive directory hint for resolving relative
        # include paths; it is never used to execute Make.
        self.build_dir = Path(build_dir) if build_dir is not None else None
        self._dry_run = dry_run
        self.redaction = redaction or DEFAULT_REDACTION

    def collect(self) -> BuildEvidence:
        ev = BuildEvidence()
        ev.generators.append(Generator(kind="make"))

        text = self._resolve(ev)
        if text is None:
            return ev

        directory = self.build_dir or Path(".")
        directory_stack: list[Path] = []
        for line in text.splitlines():
            event, event_dir = _directory_event(line)
            if event == "enter" and event_dir is not None:
                directory_stack.append(directory)
                directory = event_dir
                continue
            if event == "leave":
                directory = (
                    directory_stack.pop()
                    if directory_stack
                    else (self.build_dir or Path("."))
                )
                continue
            self._collect_recipe(line, directory, ev)
        stamp_export_map_digests(ev.link_units, [self.build_dir or Path(".")])

        if ev.compile_units:
            ev.build_options = derive_build_options(ev.compile_units)
            existing_sources = _count_existing_sources(ev.compile_units)
            ev.diagnostics.append(
                f"make: {len(ev.compile_units)} compile units derived from a make "
                "dry-run transcript — reduced confidence (not an authoritative "
                "target graph); prefer a generated compile_commands.json"
            )
            ev.diagnostics.append(
                f"make: {existing_sources}/{len(ev.compile_units)} compile-unit "
                "source paths exist relative to their recorded directories"
            )
        if ev.link_units:
            ev.diagnostics.append(
                f"make: {len(ev.link_units)} link/archive units derived from a "
                "make dry-run transcript — reduced confidence (heuristic argv "
                "recognition, not an authoritative target graph); feeds "
                "abicheck.buildsource.link_attribution's TU-to-output "
                "attribution, not build_diff directly."
            )
        return ev

    # -- input resolution ---------------------------------------------------

    def _resolve(self, ev: BuildEvidence) -> str | None:
        text = _as_text(self._dry_run)
        if text is not None:
            return text
        if self._dry_run is not None:
            ev.diagnostics.append(
                f"make: dry-run input not found or unreadable: "
                f"{self.redaction.path(str(self._dry_run))}"
            )
            return None
        ev.diagnostics.append(
            "make: no dry-run transcript provided (the adapter never runs make; "
            "capture `make -n`/`--trace` output and pass it via --make-dry-run)"
        )
        return None

    # -- normalization ------------------------------------------------------

    def _collect_recipe(self, line: str, directory: Path, ev: BuildEvidence) -> None:
        """Record what each command of one recipe line compiles and links."""
        for first, argv, where in recipe_commands(line, directory):
            # `cp a.cpp b -c` after `&&` is not a compile: only the first
            # command of a line keeps the looser "-c plus a source" rule.
            if not first and not (is_compiler(argv) or is_archiver(argv)):
                continue
            cu = self._compile_unit(argv, where)
            if cu is not None:
                ev.compile_units.append(cu)
                continue
            argv, _expanded = expand_response_files(argv, where, self.build_dir)
            if self._collect_compile_and_link(argv, where, ev):
                continue
            lu = link_unit_from_argv(argv, where, self.redaction)
            if lu is not None:
                ev.link_units.append(lu)

    def _compile_unit(self, argv: list[str], directory: Path) -> CompileUnit | None:
        # A translation-unit compile is a `-c` (GNU) / `/c` (MSVC, clang-cl)
        # invocation that names a source; link/info/`Entering directory` lines
        # lack one of those and are skipped.
        if "-c" not in argv and "/c" not in argv:
            return None
        source = source_from_argv(argv)
        if not source:
            return None
        argv, _expanded_rsp = expand_response_files(argv, directory, self.build_dir)
        return compile_unit_from_argv(
            argv, source, directory, self.redaction, output=output_from_argv(argv)
        )

    def _collect_compile_and_link(
        self, argv: list[str], directory: Path, ev: BuildEvidence
    ) -> bool:
        """Record ``g++ -shared -o libfoo.so foo.cpp``: one unit per source, one link.

        The object files are temporary, so the link unit's inputs name the
        sources themselves.
        """
        if not is_compiler(argv) or NON_CODEGEN_OPTIONS & set(argv):
            return False
        driver = strip_launchers(argv, directory=str(directory))
        gnu = parse_gnu_operands(driver[1:])
        sources = [
            o.source
            for o in gnu.operands
            if o.language not in ("c-header", "c++-header")
        ]
        if gnu.action is not CompileAction.LINK or not sources:
            return False
        for source in sources:
            ev.compile_units.append(
                compile_unit_from_argv(argv, source, directory, self.redaction)
            )
        inputs = [*sources, *(i for i in gnu.link_inputs if is_link_input(i))]
        ev.link_units.append(
            link_unit(
                argv,
                directory,
                self.redaction,
                gnu.link_output,
                link_output_kind(argv, gnu.link_output),
                inputs,
            )
        )
        return True


_MAKE_PROG_RE = r"(?:[^:\s]*[\\/])?(?:g?make|gnumake|mingw32-make)(?:\.exe)?"
_ENTER_RE = re.compile(
    rf"^{_MAKE_PROG_RE}(?:\[\d+\])?: Entering directory ['`](.+)['`]$"
)
_LEAVE_RE = re.compile(
    rf"^{_MAKE_PROG_RE}(?:\[\d+\])?: Leaving directory ['`](.+)['`]$"
)


def _directory_event(line: str) -> tuple[str, Path | None]:
    """Return make directory transitions from ``make -C`` / recursive logs."""
    stripped = line.strip()
    m = _ENTER_RE.match(stripped)
    if m:
        return "enter", Path(m.group(1))
    if _LEAVE_RE.match(stripped):
        return "leave", None
    return "", None


def _count_existing_sources(units: list[CompileUnit]) -> int:
    count = 0
    for cu in units:
        source = Path(os.path.expanduser(cu.source))
        if not source.is_absolute() and cu.directory:
            source = Path(os.path.expanduser(cu.directory)) / source
        if source.is_file():
            count += 1
    return count


def _as_text(value: str | Path | None) -> str | None:
    """Return text content for a value that may be inline text or a file path."""
    if value is None:
        return None
    candidate = value if isinstance(value, Path) else Path(value)
    try:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return None if isinstance(value, Path) else value
