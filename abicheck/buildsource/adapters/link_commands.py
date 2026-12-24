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

"""Compiler, archiver and linker commands as a shell recipe line spells them.

A Make transcript and ``ninja -t compdb`` both show the shell command each step
runs. This module splits such a line into its commands and normalizes the ones
that produce a library or executable into :class:`LinkUnit`.
"""

from __future__ import annotations

import re
import stat as stat_module
from pathlib import Path

from ..._compiler_options import split_command_line
from ...model.link_facts import export_policy_from_argv
from ..build_evidence import LinkUnit
from ..redaction import RedactionPolicy
from ..source_extractors.compile_invocation import strip_launchers
from .link_flags import is_shared_link

#: Object/archive extensions a link/archive line's inputs are expected to
#: carry — the presence of at least one is what tells a plain "-o X ..." line
#: (which could just as easily be a compile, a codegen step, or an unrelated
#: recipe command) apart from a genuine link/archive invocation (ADR-053 D2).
#: ``.lo``/``.la`` are libtool's own object and library names.
_LINK_INPUT_EXTENSIONS = (".o", ".obj", ".a", ".lib", ".lo", ".la")

#: A GNU-style compiler driver, optionally cross-prefixed and versioned. Only a
#: command that names one can be a compile-and-link in one step: without ``-c``
#: nothing else tells ``g++ foo.cpp -o foo`` from ``cp foo.cpp bar.cpp``.
_COMPILER_RE = re.compile(
    r"^(?:[\w.+-]+-)?(?:gcc|g\+\+|cc|c\+\+|cxx|clang|clang\+\+|icx|icpx|icc|icpc"
    r"|dpcpp|nvc|nvc\+\+|armclang|armclang\+\+|mpicc|mpicxx|mpic\+\+)"
    r"(?:-?\d[\d.]*)?(?:\.exe)?$"
)
#: Options that make a compiler command produce no object code.
NON_CODEGEN_OPTIONS = frozenset({"-M", "-MM", "-fsyntax-only", "-###", "--version"})

#: Matches ``ar`` / a cross-toolchain-prefixed ``ar`` (e.g. ``x86_64-linux-
#: gnu-ar``), optionally with a path prefix and/or ``.exe`` suffix.
_AR_PROG_RE = re.compile(r"^(?:[\w.+-]*-)?ar(?:\.exe)?$", re.IGNORECASE)


def link_unit(
    argv: list[str],
    directory: Path,
    redaction: RedactionPolicy,
    output: str,
    kind: str,
    inputs: list[str],
) -> LinkUnit:
    # No directory-joining on output/inputs: link_attribution.py matches
    # LinkUnit.inputs against CompileUnit.output verbatim, and both keep
    # the recipe's own spelling.
    red_output = redaction.path(output)
    export_map, soname = export_policy_from_argv(argv)
    return LinkUnit(
        id=f"link://{red_output}",
        output=red_output,
        kind=kind,
        inputs=[redaction.path(i) for i in inputs],
        linker_argv=redaction.argv(argv),
        version_script=redaction.path(export_map) if export_map else "",
        soname=soname,
        directory=redaction.path(str(directory)),
    )


def link_unit_from_argv(
    argv: list[str], directory: Path, redaction: RedactionPolicy
) -> LinkUnit | None:
    """Recognize an ``ar`` archive-creation or compiler-frontend link line.

    ADR-053 D2: Make has no semantic target graph to lean on the way
    CMake/Bazel do, so this is the one build system where TU->DSO
    attribution genuinely needs real linker/archiver argv recognition,
    not just a target-source-list join. Same reduced-confidence,
    heuristic-scraping posture as the Make adapter's compile lines — a dry-run
    transcript is not an authoritative target graph, and a line this
    doesn't recognize is simply skipped, never an error.
    """
    if not argv:
        return None
    if is_archiver(argv):
        return _archive_link_unit(argv, directory, redaction)
    # A compile line was already ruled out by the caller (it tried
    # _compile_unit first); anything left with an -o/-shared-shaped
    # output and at least one object/archive input is treated as a
    # link line.
    return _compiler_link_unit(argv, directory, redaction)


def _archive_link_unit(
    argv: list[str], directory: Path, redaction: RedactionPolicy
) -> LinkUnit | None:
    # `ar <flags> output.a input1.o input2.o ...` -- ar's traditional
    # (BSD-style) flag syntax has no leading '-' at all ("ar rcs a.a
    # b.o"), unlike every other tool this module recognizes, so a plain
    # "no leading '-'" filter would wrongly keep the flags token itself
    # as an operand. Drop argv[1] too when it looks like a flag-letters
    # token (all-alpha, no '.'/'/': a real archive/object path always
    # has one of those) rather than a real path.
    rest = argv[1:]
    if rest and rest[0].isalpha() and "." not in rest[0] and "/" not in rest[0]:
        rest = rest[1:]
    operands = [a for a in rest if not a.startswith("-")]
    if len(operands) < 2:
        return None
    output, inputs = operands[0], operands[1:]
    if not output.lower().endswith((".a", ".lib")):
        return None
    inputs = [i for i in inputs if is_link_input(i)]
    if not inputs:
        return None
    return link_unit(argv, directory, redaction, output, "static_library", inputs)


def _compiler_link_unit(
    argv: list[str], directory: Path, redaction: RedactionPolicy
) -> LinkUnit | None:
    output = _link_output(argv)
    if not output:
        return None
    inputs = [
        a
        for a in argv[1:]
        if not a.startswith("-") and not _is_msvc_flag(a) and is_link_input(a)
    ]
    if not inputs:
        return None
    if output.lower().endswith((".o", ".obj", ".lo")):
        # A multi-object partial/incremental link ("ld -r"), not a real
        # DSO/executable output -- not a link_attribution terminal kind.
        return None
    return link_unit(
        argv, directory, redaction, output, link_output_kind(argv, output), inputs
    )


def is_link_input(token: str) -> bool:
    return token.lower().endswith(_LINK_INPUT_EXTENSIONS)


def link_output_kind(argv: list[str], output: str) -> str:
    """The kind of artifact a compiler/libtool link command writes to *output*."""
    if output.lower().endswith(".la"):
        # libtool builds a shared library when told where it will be installed;
        # without -rpath the .la is a convenience archive.
        return "shared_library" if "-rpath" in argv else "static_library"
    return "shared_library" if is_shared_link(argv, output) else "executable"


def _program_name(argv: list[str]) -> str:
    """The basename of the program a command runs, past ``VAR=value`` and launchers."""
    rest = argv
    while rest and re.match(r"^[A-Za-z_]\w*=", rest[0]):
        rest = rest[1:]
    stripped = strip_launchers(list(rest)) if rest else []
    return Path(stripped[0]).name if stripped else ""


def is_compiler(argv: list[str]) -> bool:
    return bool(_COMPILER_RE.match(_program_name(argv)))


def is_archiver(argv: list[str]) -> bool:
    return bool(argv) and bool(_AR_PROG_RE.match(Path(argv[0]).name))


def is_msvc_linker(argv: list[str]) -> bool:
    """``link.exe``/``lld-link``/``lib.exe``, never the POSIX ``link`` utility."""
    name = _program_name(argv).lower()
    return name in ("link.exe", "lld-link", "lld-link.exe", "lib.exe")


_SHELL_OPERATORS = frozenset({"&&", ";", "||", "|"})


def recipe_commands(line: str, directory: Path) -> list[tuple[bool, list[str], Path]]:
    """Split a recipe line into ``(is_first, argv, directory)`` commands.

    ``mkdir -p obj && g++ -c foo.cpp`` compiles in its second command, and a
    ``cd sub &&`` moves every command after it. "First" ignores leading ``cd``s.
    """
    argv, directory = _consume_cd_prefix(_split_recipe(line), directory)
    commands: list[tuple[bool, list[str], Path]] = []
    current: list[str] = []
    for token in [*argv, ";"]:
        if token not in _SHELL_OPERATORS:
            current.append(token)
            continue
        if len(current) == 2 and current[0] == "cd":
            sub = Path(current[1])
            directory = sub if sub.is_absolute() else directory / sub
        elif current:
            commands.append((not commands, current, directory))
        current = []
    return commands


def _consume_cd_prefix(argv: list[str], directory: Path) -> tuple[list[str], Path]:
    """Strip leading ``cd <dir> &&|;`` segments, advancing *directory* into them.

    Handles chained forms like ``cd a && cd b && cc …``. An absolute ``cd``
    target resets the directory; a relative one is joined onto it.
    """
    while len(argv) >= 3 and argv[0] == "cd" and argv[2] in ("&&", ";"):
        sub = Path(argv[1])
        directory = sub if sub.is_absolute() else directory / sub
        argv = argv[3:]
    return argv, directory


def _split_recipe(line: str) -> list[str]:
    """Tokenize one make recipe line, tolerating the usual ``@``/trace noise."""
    stripped = line.strip().lstrip(
        "@+-"
    )  # make recipe prefixes: @ (silent), + (force), - (ignore)
    if not stripped:
        return []
    try:
        tokens = split_command_line(stripped)
    except ValueError:
        return []  # unbalanced quotes / non-command line — skip
    out: list[str] = []
    for token in tokens:
        # The shell ends a command at `;` with or without a space before it.
        if len(token) > 1 and token.endswith(";"):
            out.extend([token[:-1], ";"])
        else:
            out.append(token)
    return out


def _is_msvc_flag(token: str) -> bool:
    """Whether *token* looks like an MSVC/clang-cl ``/``-flag (``/c``,
    ``/Foapp.obj``, ``/EHsc``) rather than a POSIX absolute path operand
    (``/work/build/main.o``).

    A real absolute path always has a directory separator beyond the leading
    ``/``; an MSVC flag never does (CodeRabbit review, PR #632 -- the prior
    blanket ``startswith("/")`` rejection dropped every absolute-path link
    input on POSIX, not just MSVC flags). Reduced-confidence heuristic,
    matching this module's existing dry-run-transcript-scraping posture.
    """
    return token.startswith("/") and "/" not in token[1:]


def _link_output(argv: list[str]) -> str:
    """The file a link command writes: ``-o``, or ``/OUT:`` for the MSVC linker."""
    for arg in reversed(argv):
        if arg.upper().startswith(("/OUT:", "-OUT:")):
            return arg[len("/OUT:") :]
    return output_from_argv(argv)


def output_from_argv(argv: list[str]) -> str:
    """Extract the object output path from GNU/MSVC compile argv."""
    out = ""
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-o", "/Fo") and i + 1 < len(argv):
            out = argv[i + 1]
            i += 2
            continue
        if arg.startswith("-o") and len(arg) > 2:
            out = arg[2:]
        elif arg.startswith("/Fo") and len(arg) > 3:
            out = arg[3:]
        i += 1
    return out


_MAX_RESPONSE_FILE_BYTES = 1024 * 1024


def expand_response_files(
    argv: list[str],
    directory: Path,
    response_root: Path | None,
) -> tuple[list[str], bool]:
    """Inline bounded compiler response files from the trusted build tree."""
    expanded: list[str] = []
    changed = False
    root = _safe_resolve(response_root) if response_root is not None else None
    for arg in argv:
        if not arg.startswith("@") or len(arg) == 1:
            expanded.append(arg)
            continue
        text = _read_response_file(Path(arg[1:]), directory, root)
        if text is None:
            expanded.append(arg)
            continue
        try:
            expanded.extend(split_command_line(text))
            changed = True
        except ValueError:
            expanded.append(arg)
    return expanded, changed


def _read_response_file(path: Path, directory: Path, root: Path | None) -> str | None:
    if root is None:
        return None
    candidate = path if path.is_absolute() else directory / path
    resolved = _safe_resolve(candidate)
    if resolved is None or not _is_relative_to(resolved, root):
        return None
    try:
        st = resolved.stat()
    except OSError:
        return None
    if not stat_module.S_ISREG(st.st_mode) or st.st_size > _MAX_RESPONSE_FILE_BYTES:
        return None
    try:
        data = resolved.read_bytes()
    except OSError:
        return None
    if len(data) > _MAX_RESPONSE_FILE_BYTES:
        return None
    return data.decode("utf-8", errors="replace")


def _safe_resolve(path: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        return path.resolve()
    except OSError:
        return None


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
