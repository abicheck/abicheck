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
"""Record layouts measured again under other options than the header parse had.

A header can give a record one layout with ``-mavx512f`` and another without it.
The parse sees one of them. Here the compiler that read the headers is asked for
the other one: a generated source includes the headers and provokes one error for
each record, whose text has the size and the alignment in it. GCC, Clang and
CastXML all print them, and a record that does not compile costs only itself.
"""

from __future__ import annotations

import contextvars
import logging
import re
import subprocess
import tempfile
from collections.abc import Collection, Iterable, Sequence
from concurrent.futures import as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ...deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ...dumper_ast_config_cpp20 import _detect_cpp20_headers
from ...errors import SnapshotError, ValidationError
from ...header_utils import resolve_inferred_header_roots
from ...model.guarded_layout import MeasuredLayout, layout_keys
from ...model.header_lang_mode import recorded_lang_mode
from ...model.macro_options import own_macros, without_macros
from ...process_resources import BudgetedExecutor
from ..compiler_driver import resolve_clang_bin
from .ast_config import (
    _build_castxml_command,
    _build_clang_header_command,
    _resolve_compiler_binary,
)
from .castxml.backend import _resolve_gated_castxml_bin
from .clang.abi_target import binary_exported_names, compile_binary_abi_tokens
from .clang.record_layout_dump import probeable_record_name
from .sysinc import _resolve_clang_system_includes

if TYPE_CHECKING:
    from ...compile_context import CompileContext
    from ...model import AbiSnapshot, RecordType

__all__ = ["Containers", "Prober", "Replies"]

log = logging.getLogger(__name__)

_ANSWER = re.compile(
    r"probe\.\w+:(\d+):\d+: (?:error|warning): .*char \(\*\) ?\[(\d+)\] ?\[(\d+)\]"
)
#: The compiler indents the source it quotes.
_DIAGNOSTIC = re.compile(r"\S.*?:\d+:\d+: (error|warning|note): ")
_IN_THE_PROBE = re.compile(r"(?:.*[/\\])?probe\.\w+:(\d+):")
# Clang can print MSVC locations even when driven by another frontend.
_MSVC_LOCATION = re.compile(
    r"\((\d+),(\d+)\): (?=(?:fatal error|error|warning|note): )"
)
#: The driver refused an option, or a header is not there. ``unknown type name`` in
#: a line of the probe is about one record.
_STOPPED = re.compile(r"fatal error: |^(?!.*:\d+:\d+: ).*\berror: ", re.MULTILINE)
_WORD = re.compile(r"[A-Za-z_]\w*")
_MOST_RECORDS = 400
_IS_DEFINED = "<defined>"


@dataclass(frozen=True)
class _Reply:
    """What one compiler run said."""

    asked: frozenset[str]
    #: Question to the two numbers that answer it.
    answers: dict[str, tuple[int, int]]
    #: Complaints about the headers themselves.
    errors: frozenset[str]
    stopped: bool = False
    #: Whether a question made the compiler read what one of them is about.
    caused: bool = False

    def covers(self, questions: frozenset[str]) -> bool:
        """Whether a run with only *questions* would have said the same."""
        return not self.stopped and (
            self.asked == questions or (not self.caused and self.asked > questions)
        )


def _header_errors(text: str, first: int) -> tuple[frozenset[str], bool]:
    """The errors of *text* in the headers, and whether a question can have
    caused one.

    The compiler follows a complaint about a template with a note at the line that
    made it instantiate it; the questions start at line *first*. Only the first
    complaint of one instantiation has the note, and it can be a warning.
    """
    errors: set[str] = set()
    asked = in_header = False
    for line in text.splitlines():
        said = _DIAGNOSTIC.match(line)
        if said is None:
            continue  # A line of the source can hold any of these words.
        probe = _IN_THE_PROBE.match(line)
        if said.group(1) != "note":
            in_header = probe is None
            if in_header and said.group(1) == "error":
                errors.add(line)
        elif in_header and probe is not None:
            asked = asked or int(probe.group(1)) >= first
    return frozenset(errors), asked and bool(errors)


@dataclass
class Replies:
    """Compiler runs of one header set, for a prober that asks the same later.

    Keyed by everything a run reads: its command line and its includes."""

    runs: dict[tuple[str, ...], _Reply] = field(default_factory=dict)
    #: Records a prober may ask about.
    most: int = _MOST_RECORDS


class Containers:
    """Which records hold which, by value or not."""

    def __init__(self, records: dict[str, RecordType]) -> None:
        self._holders: dict[str, set[str]] = {}
        for key, record in records.items():
            for text in (
                *(f.type for f in record.fields),
                *record.resolved_bases(),
                *record.resolved_virtual_bases(),
            ):
                for word in _WORD.findall(text):
                    self._holders.setdefault(word, set()).add(key)

    def around(self, names: Iterable[str]) -> set[str]:
        """*names* and every record that holds one of them."""
        found = set(names)
        left = list(found)
        while left:
            more = self._holders.get(_short(left.pop()), set()) - found
            found |= more
            left += more
        return found


def _short(name: str) -> str:
    return name.partition("<")[0].rpartition("::")[2]


class Prober:
    """Asks the compiler of one snapshot's header parse for record layouts."""

    def __init__(
        self,
        snap: AbiSnapshot,
        headers: Sequence[Path],
        includes: Sequence[Path],
        compile_ctx: CompileContext | None,
        names: set[str],
        macros: Sequence[str] = (),
        *,
        first: Collection[str] = (),
        replies: Replies | None = None,
    ) -> None:
        self._snap = snap
        self._replies = Replies() if replies is None else replies
        self._headers = [header.resolve() for header in headers]
        self._includes = list(includes)
        self._ctx = compile_ctx
        self._cpp = recorded_lang_mode(snap.ast_toolchain) != "c"
        #: Macros that the variants of the running :meth:`measure` set.
        self._varied: set[str] = set()
        #: What each line after the includes asks for.
        self._lines: list[tuple[str, str | None] | None] = []
        #: The same line without its number, to find it in another source.
        self._questions: list[str] = []
        self._source = "".join(f'#include "{h.as_posix()}"\n' for h in self._headers)
        self._first = len(self._headers) + 1
        known = [
            (key, r)
            for key, r in layout_keys(snap).items()
            if key in names
            and not r.is_opaque
            and not r.is_template_pattern
            and probeable_record_name(r.qualified_name or r.name)
        ]
        known.sort(key=lambda found: (found[0] not in first, found[0]))
        #: Records beyond the limit, those of *first* last.
        self.left_out = len(known[self._replies.most :])
        for key, record in known[: self._replies.most]:
            self._ask_for(key, record)
        self.asks = bool(known)
        #: Macros the last :meth:`measure` found defined in the plain parse.
        self.defined: set[str] = set()
        #: The same for every variant, by its options.
        self.defined_with: dict[tuple[str, ...], set[str]] = {}
        #: What the plain parse complained about in the headers themselves.
        self._usual: frozenset[str] | None = None
        for macro in macros:
            self._line(f"#ifdef {macro}")
            self._ask(macro, _IS_DEFINED, "1", "1")
            self._line("#endif")

    def _ask_for(self, key: str, record: RecordType) -> None:
        name = record.qualified_name or record.name
        spelled = [name] if self._cpp else [name, f"{record.kind} {name}"]
        align = "alignof" if self._cpp else "_Alignof"
        for text in spelled:
            self._ask(key, None, f"sizeof({text})", f"{align}({text})")
            for f in record.fields:
                if f.name.isidentifier() and not f.is_bitfield:
                    offset = f"__builtin_offsetof({text}, {f.name}) + 1"
                    size = f"sizeof((({text} *)0)->{f.name})"
                    self._ask(key, f.name, offset, size)

    def _line(
        self,
        text: str,
        asks: tuple[str, str | None] | None = None,
        question: str = "",
    ) -> None:
        self._lines.append(asks)
        self._questions.append(question)
        self._source += text + "\n"

    def _ask(self, name: str, member: str | None, one: str, two: str) -> None:
        number = len(self._lines)
        text = f"int abicheck_layout_{number} = (char (*)[{one}][{two}])0;"
        question = f"#ifdef {name}" if member == _IS_DEFINED else f"{one}; {two}"
        self._line(text, (name, member), question)

    def measure(
        self, variants: Sequence[tuple[str, ...]], *, without: tuple[str, ...] = ()
    ) -> list[dict[str, MeasuredLayout]]:
        """The layouts under each variant's options, empty where the run failed.

        *without* are options of the parse that the variants replace. A macro
        that one variant sets is undefined in the others, whatever the parse had.
        """
        self._varied = own_macros([option for v in variants for option in v])
        if not self._lines or not self._headers:
            return [{} for _ in variants]
        found: list[dict[str, MeasuredLayout]] = [{} for _ in variants]
        with BudgetedExecutor(min(4, len(variants) or 1)) as pool:
            jobs = {
                pool.submit(contextvars.copy_context().run, self._run, v, without): i
                for i, v in enumerate(variants)
            }
            for job in as_completed(jobs):
                found[jobs[job]] = job.result()
        return found

    def _run(
        self, options: tuple[str, ...], without: tuple[str, ...]
    ) -> dict[str, MeasuredLayout]:
        try:
            reply = self._reply(options, without)
        except (
            *(OSError, ValueError, subprocess.SubprocessError),
            *(SnapshotError, ValidationError),
        ) as exc:
            log.debug("layout probe with %s failed: %s", options, exc)
            return {}
        if reply.stopped:
            return {}
        plain = not options and not without
        if plain:
            self._usual = reply.errors
        elif self._usual is not None and reply.errors - self._usual:
            # ``#error``: nobody can build with this setting.
            log.debug("the headers reject %s: %s", options, sorted(reply.errors)[:3])
            return {}
        return self._read(reply.answers, options, plain=plain)

    def _reply(self, options: tuple[str, ...], without: tuple[str, ...]) -> _Reply:
        """The compiler's answers, from an earlier run if one has them all."""
        asked = frozenset(filter(None, self._questions))
        with tempfile.TemporaryDirectory(prefix="abicheck-layouts-") as folder:
            probe = Path(folder) / ("probe.cpp" if self._cpp else "probe.c")
            command = self._command(probe, options, without)
            key = (
                *(part.replace(folder, "") for part in command),
                *map(str, self._headers),
            )
            known = self._replies.runs.get(key)
            if known is not None and known.covers(asked):
                return known
            probe.write_text(self._source, encoding="utf-8")
            done = run_bounded(
                command,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=PROBE_HANG_TIMEOUT_S,
            )
        text = _MSVC_LOCATION.sub(r":\1:\2: ", done.stderr or "")
        errors, caused = _header_errors(text, self._first)
        stopped = _STOPPED.search(text) is not None
        if stopped:
            log.debug("layout probe with %s stopped: %s", options, text[:2000])
        answers: dict[str, tuple[int, int]] = {}
        for match in _ANSWER.finditer(text):
            line, one, two = map(int, match.groups())
            at = line - self._first
            if 0 <= at < len(self._questions):
                answers[self._questions[at]] = (one, two)
        reply = self._replies.runs[key] = _Reply(
            asked, answers, errors, stopped, caused
        )
        return reply

    def _read(
        self,
        answers: dict[str, tuple[int, int]],
        options: tuple[str, ...],
        *,
        plain: bool,
    ) -> dict[str, MeasuredLayout]:
        found: dict[str, MeasuredLayout] = {}
        members: dict[str, dict[str, list[int]]] = {}
        defined: set[str] = set()
        for asked, question in zip(self._lines, self._questions, strict=True):
            if asked is None or question not in answers:
                continue
            one, two = answers[question]
            record, member = asked
            if member == _IS_DEFINED:
                defined.add(record)
            elif member is None:
                found[record] = {"size": one * 8, "align": two * 8, "fields": {}}
            else:
                members.setdefault(record, {})[member] = [(one - 1) * 8, two * 8]
        for record, layout in found.items():
            layout["fields"] = members.get(record, {})
        self.defined_with[options] = defined
        if plain:
            self.defined = defined
        return found

    def _command(
        self, probe: Path, options: tuple[str, ...], without: tuple[str, ...]
    ) -> list[str]:
        ctx = self._ctx
        tokens = list(ctx.gcc_option_tokens) if ctx else []
        for token in without:
            if token in tokens:
                tokens.remove(token)
        tokens = without_macros(tokens, self._varied)
        path = ctx.gcc_path if ctx else None
        prefix = ctx.gcc_prefix if ctx else None
        gcc_options = ctx.gcc_options if ctx else None
        sysroot = ctx.sysroot if ctx else None
        nostdinc = ctx.nostdinc if ctx else False
        more, deferred = resolve_inferred_header_roots(
            self._headers,
            self._includes,
            gcc_options=gcc_options,
            gcc_option_tokens=tuple(tokens),
        )
        includes = [*self._includes, *more]
        every = (*tokens, *deferred, *options)
        cpp20 = self._cpp and _detect_cpp20_headers(self._headers)
        compiler = "c++" if self._cpp else "cc"
        if self._snap.ast_producer != "clang":
            cc_bin, cc_id = _resolve_compiler_binary(compiler, path, prefix)
            command = _build_castxml_command(
                cc_bin,
                cc_id,
                includes,
                probe.with_suffix(".xml"),
                probe,
                sysroot=sysroot,
                nostdinc=nostdinc,
                gcc_options=gcc_options,
                gcc_option_tokens=every,
                force_cpp=self._cpp,
                force_cpp20=cpp20,
                castxml_bin=_resolve_gated_castxml_bin(None),
            )
            return [*command, "-fsyntax-only", "-ferror-limit=0"]
        every = compile_binary_abi_tokens(
            compiler,
            gcc_path=path,
            gcc_prefix=prefix,
            gcc_options=gcc_options,
            tokens=every,
            exported=binary_exported_names(self._snap),
        )
        system = _resolve_clang_system_includes(
            compiler,
            gcc_path=path,
            gcc_prefix=prefix,
            sysroot=sysroot,
            nostdinc=nostdinc,
            force_cpp=self._cpp,
            gcc_options=gcc_options,
            gcc_option_tokens=every,
        )
        command = _build_clang_header_command(
            resolve_clang_bin(compiler, path, prefix),
            "gnu",
            includes,
            probe,
            sysroot=sysroot,
            nostdinc=nostdinc,
            gcc_options=gcc_options,
            gcc_option_tokens=every,
            force_cpp=self._cpp,
            force_cpp20=cpp20,
            system_includes=system,
        )
        at = command.index("-ast-dump=json")
        return [*command[: at - 1], *command[at + 1 :]]
