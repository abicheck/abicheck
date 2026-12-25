"""The preprocessed text of declarations that spell a calling convention.

CastXML drops GNU x86-64 conventions (``ms_abi``/``sysv_abi``) from its
``attributes`` string, so :mod:`.calling_convention` recovers them from the
declaration's own text. Real APIs rarely spell the attribute literally; they
write ``CALL int f(void)`` or ``int CALL(ms_abi) f(void)`` with ``CALL``
defined in some configuration header, often under ``#ifdef``.

What a macro meant *for that declaration* is the preprocessor state at the
declaration, not at the end of the translation unit: an ``#undef CALL`` after
the declaration, or a later ``#define CALL`` with another convention, leaves
the declaration's convention unchanged (2026-10-11 re-audit; a final ``-dM``
macro table read both wrong and skipped function-like macros entirely). So
the declaration text is taken from the compiler's own preprocessed output:
the same castxml command is re-run with ``-E -dD`` (preprocess only, keep
``#define``/``#undef`` lines in place), whose line markers map every output
line back to its source ``file:line``. Each macro -- object-like or
function-like -- is then already expanded exactly as the real parse expanded
it at that point.

Only files whose preprocessed code spells a convention matter, and in them
only the lines around a declaration CastXML located; those lines are stored
in the CastXML document itself (one ``<AbicheckPreprocessedLine>`` each) so a
cached AST carries them too. A file without stored lines spells no
convention anywhere. When the preprocess run fails, the document carries no
table and :mod:`.calling_convention` keeps its literal-text behaviour.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

from ..macro_constants import MACRO_TABLE, observe
from .typedef_attributes import read_marks

log = logging.getLogger(__name__)

#: Marks a document whose preprocessed text was recorded (possibly with no
#: lines), so "no convention anywhere" is distinguishable from "no table".
PREPROCESSED_TAG = "AbicheckPreprocessed"
#: Tag of the element carrying one preprocessed source line.
LINE_TAG = "AbicheckPreprocessedLine"
#: Tag of the element naming one file whose preprocessed code spells an
#: alignment specifier (:data:`ALIGNMENT_SPELLING`).
ALIGNMENT_FILE_TAG = "AbicheckAlignmentFile"

#: An alignment specifier in preprocessed code: a GNU ``aligned`` attribute
#: (either spelling), C++ ``alignas``, C11 ``_Alignas``, MSVC
#: ``__declspec(align(N))``. CastXML records a record's computed alignment
#: but writes nothing for one of these on a variable or a typedef, so a
#: variable whose own file, or the file of a typedef its type names, spells
#: one may be more aligned than CastXML's natural value says
#: (``castxml/dumper`` records that value as a lower bound only).
ALIGNMENT_SPELLING = re.compile(
    r"\b(?:__aligned__|aligned|alignas|_Alignas)\b|__declspec\s*\(\s*align\b"
)

#: Tag of the element naming one file whose preprocessed code spells a linker
#: label or a contract attribute (:data:`DECLARATION_FACT_SPELLING`).
DECLARATION_FACT_FILE_TAG = "AbicheckDeclarationFactFile"

#: An ``asm("...")`` label, ``_Noreturn``, or a contract attribute that the
#: clang join reads (``castxml/declaration_links``).
DECLARATION_FACT_SPELLING = re.compile(
    r"\b(?:__)?asm(?:__)?\s*\(|\b_Noreturn\b"
    r"|(?:__attribute(?:__)?\s*\(\(|\[\[)(?:[^;{}]*?[(,:\s\[])?_*"
    r"(?:noreturn|Noreturn|pure|const|malloc|format|format_arg|alloc_size"
    r"|alloc_align|warn_unused_result|nodiscard|sentinel|unavailable|error)_*"
    r"\s*(?:\(|,|\)\s*\)|\]\s*\])"
)

#: How far above the reported line a declaration's specifiers may start.
LOOKBACK_LINES = 8
#: How far below it the parameter list and trailing attributes may run.
LOOKAHEAD_LINES = 12

_LINEMARKER_RE = re.compile(
    r'^#\s*(?:line\s+)?(?P<line>\d+)\s+"(?P<file>(?:\\.|[^"\\])*)"'
)
_DEFINE_RE = re.compile(r"^#define\s+(?P<name>[A-Za-z_]\w*)")
_XML_UNSAFE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def preprocess_command(castxml_cmd: list[str], out_path: Path) -> list[str] | None:
    """*castxml_cmd* turned into a ``-E -dD`` run writing *out_path*.

    ``None`` when the command does not have the shape
    ``dumper_ast_config._build_castxml_command`` produces.
    """
    if "--castxml-output=1" not in castxml_cmd or "-o" not in castxml_cmd:
        return None
    cmd = [
        tok
        for tok in castxml_cmd
        if tok
        not in {
            "--castxml-output=1",
            "--castxml-templates=1",
            "--castxml-interface=1",
            "--castxml-source-contracts=1",
            "--castxml-header-graph=1",
        }
    ]
    o_at = len(cmd) - 1 - cmd[::-1].index("-o")
    if o_at + 1 >= len(cmd):
        return None
    cmd[o_at + 1] = str(out_path)
    # Before the trailing input file, so the tool reads the flags first.
    return [*cmd[:-1], "-E", "-dD", cmd[-1]]


def file_key(name: str) -> str:
    """The key a source file is stored under (CastXML ``File/@name`` and a
    line marker's spelling of the same path compare equal)."""
    return os.path.normpath(name)


def parse_preprocessed(text: str) -> tuple[dict[str, dict[int, str]], set[str]]:
    """``({file: {line: text}}, defined macro names)`` of ``-E -dD`` output.

    Line markers (``# 12 "a.h" 2``) set the file and line of the next output
    line; every other line -- code, or a ``#define``/``#undef``/``#pragma``
    that stands where its directive did -- is the next source line. Pseudo
    files (``<built-in>``, ``<command line>``) carry no declarations.
    """
    files: dict[str, dict[int, str]] = {}
    defined: set[str] = set()
    current: dict[int, str] | None = None
    line_no = 0
    for raw in text.splitlines():
        marker = _LINEMARKER_RE.match(raw)
        if marker:
            name = re.sub(r"\\(.)", r"\1", marker.group("file"))
            line_no = int(marker.group("line"))
            current = (
                None if name.startswith("<") else files.setdefault(file_key(name), {})
            )
            continue
        define = _DEFINE_RE.match(raw)
        if define:
            defined.add(define.group("name"))
        if current is not None and raw.strip():
            current[line_no] = raw
        line_no += 1
    return files, defined


def target_default_convention(defined: set[str] | Mapping[str, str]) -> str:
    """The convention a plain declaration already has on the target the
    predefined macros describe: on x86-64 an explicit ``sysv_abi`` (SysV
    targets) or ``ms_abi`` (Windows) is the default and changes nothing,
    which is how the clang backend reads it too. Empty elsewhere."""
    if "__x86_64__" not in defined:
        return ""
    return "ms_abi" if "_WIN32" in defined else "sysv_abi"


class PreprocessedText:
    """Preprocessed declaration lines plus the target's default convention.

    *lines* maps a :func:`file_key` to ``{line number: preprocessed text}``;
    only files spelling a convention appear.
    """

    def __init__(
        self,
        lines: Mapping[str, Mapping[int, str]],
        default_cc: str = "",
        alignment_files: frozenset[str] | None = None,
        has_constexpr: bool | None = None,
        macro_table: str | None = None,
        declaration_fact_files: frozenset[str] | None = None,
    ) -> None:
        # Every key goes through file_key here, once, so a lookup (which
        # keys its argument the same way) matches however the caller or a
        # stored document spelled the path. Keyed only on lookup, a table
        # built from POSIX names missed every file on Windows, where
        # file_key turns "/x/a.h" into "\\x\\a.h" -- and a missed file reads
        # as one that spells no alignment specifier.
        self.lines: dict[str, dict[int, str]] = {}
        for f, by_line in lines.items():
            self.lines.setdefault(file_key(f), {}).update(by_line)
        self.has_constexpr = has_constexpr
        self.macro_table = macro_table
        self.default_cc = default_cc
        #: :func:`file_key` of every file whose preprocessed code spells an
        #: alignment specifier. ``None``: not recorded (a document from
        #: before extractor generation 51), so no file is known not to.
        self.alignment_files = (
            None
            if alignment_files is None
            else frozenset(file_key(f) for f in alignment_files)
        )

        #: The same for :data:`DECLARATION_FACT_SPELLING`.
        self.declaration_fact_files = (
            None
            if declaration_fact_files is None
            else frozenset(file_key(f) for f in declaration_fact_files)
        )

    def spells_alignment(self, file_name: str) -> bool:
        """Whether *file_name*'s preprocessed code may spell an alignment
        specifier (``True`` when the table did not record it)."""
        if self.alignment_files is None:
            return True
        return file_key(file_name) in self.alignment_files

    def source_lines(self, file_name: str) -> list[str] | None:
        """*file_name*'s preprocessed lines (unrecorded lines empty), or
        ``None`` when the file spells no convention."""
        by_line = self.lines.get(file_key(file_name))
        if not by_line:
            return None
        return [by_line.get(i, "") for i in range(1, max(by_line) + 1)]


def _is_code(line: str) -> bool:
    return not line.lstrip().startswith("#")


def declaration_windows(
    root: Element,
    files: Mapping[str, Mapping[int, str]],
    has_cc: Callable[[str], bool],
) -> dict[str, dict[int, str]]:
    """The lines of *files* :mod:`.calling_convention` may read for a
    declaration located in *root*, kept only for files whose preprocessed
    code spells a convention."""
    cc_files = {
        key
        for key, by_line in files.items()
        if has_cc("\n".join(t for t in by_line.values() if _is_code(t)))
    }
    # A file can spell a GNU nullability contract without any calling
    # convention. Retain just the declaration windows near those lines.
    contract_lines = {
        key: {i for i, line in by_line.items() if "nonnull" in line and _is_code(line)}
        for key, by_line in files.items()
        if key not in cc_files
    }
    names = {
        el.get("id", ""): file_key(el.get("name", ""))
        for el in root.iter("File")
        if el.get("name")
    }
    out: dict[str, dict[int, str]] = {}
    for el in root:
        key = names.get(el.get("file", ""))
        line_raw = el.get("line", "")
        if key is None or not line_raw.isdigit():
            continue
        line = int(line_raw)
        if key not in cc_files and not any(
            i in contract_lines.get(key, ())
            for i in range(line - LOOKBACK_LINES, line + LOOKAHEAD_LINES)
        ):
            continue
        src, dst = files[key], out.setdefault(key, {})
        for i in range(line - LOOKBACK_LINES, line + LOOKAHEAD_LINES):
            if i in src:
                dst[i] = src[i]
    return out


def files_spelling(
    files: Mapping[str, Mapping[int, str]], spelling: re.Pattern[str]
) -> frozenset[str]:
    """The files of a ``-E -dD`` run whose preprocessed code has *spelling*
    (macros already expanded, directives skipped)."""
    return frozenset(
        key
        for key, by_line in files.items()
        if spelling.search("\n".join(t for t in by_line.values() if _is_code(t)))
    )


def alignment_files(files: Mapping[str, Mapping[int, str]]) -> frozenset[str]:
    """The files whose preprocessed code spells an alignment specifier."""
    return files_spelling(files, ALIGNMENT_SPELLING)


def spelled_locally(
    root: Element,
    files: tuple[str, ...],
    dirs: tuple[str, ...],
    spelling: frozenset[str] | None,
) -> bool:
    """Whether a CastXML file in *files* or under *dirs* is one of *spelling*.

    A system header that a dependency pulls in is not the library's surface.
    The table keys a path as the preprocessing run named it, while CastXML
    reports the resolved path (macOS /var -> /private/var, any symlinked
    directory), so an entry matches by either. ``None`` was not recorded: no
    local file is known not to have the spelling.
    """
    resolved = (
        None
        if spelling is None
        else {*spelling, *(file_key(os.path.realpath(f)) for f in spelling)}
    )
    for el in root.iter("File"):
        name = el.get("name") or ""
        if not name or name.startswith("<"):
            continue
        real = os.path.realpath(name)
        if real not in files and not any(real.startswith(d) for d in dirs):
            continue
        if resolved is None or {file_key(name), file_key(real)} & resolved:
            return True
    return False


def attach_preprocessed_text(root: Element, table: PreprocessedText) -> None:
    """Record *table* in the CastXML *root* (see the module docstring)."""
    marker = SubElement(
        root,
        PREPROCESSED_TAG,
        default_cc=table.default_cc,
        alignment_recorded="1" if table.alignment_files is not None else "0",
    )
    if table.macro_table is not None:
        marker.set(MACRO_TABLE, table.macro_table)
    if table.has_constexpr is not None:
        marker.set("has_constexpr", str(int(table.has_constexpr)))
    for key in sorted(table.alignment_files or ()):
        SubElement(root, ALIGNMENT_FILE_TAG, file=key)
    if table.declaration_fact_files is not None:
        marker.set("declaration_facts_recorded", "1")
        for key in sorted(table.declaration_fact_files):
            SubElement(root, DECLARATION_FACT_FILE_TAG, file=key)
    for key in sorted(table.lines):
        for line, text in sorted(table.lines[key].items()):
            SubElement(
                root,
                LINE_TAG,
                file=key,
                line=str(line),
                text=_XML_UNSAFE_RE.sub(" ", text),
            )


def read_preprocessed_text(root: Element) -> PreprocessedText | None:
    """The table :func:`attach_preprocessed_text` stored in *root*, or
    ``None`` when the document has none."""
    marker = root.find(PREPROCESSED_TAG)
    if marker is None:
        return None
    lines: dict[str, dict[int, str]] = {}
    for el in root.iter(LINE_TAG):
        line_raw = el.get("line", "")
        if el.get("file") and line_raw.isdigit():
            lines.setdefault(el.get("file", ""), {})[int(line_raw)] = el.get("text", "")
    aligned = (
        frozenset(el.get("file", "") for el in root.iter(ALIGNMENT_FILE_TAG))
        if marker.get("alignment_recorded") == "1"
        else None
    )
    return PreprocessedText(
        lines,
        marker.get("default_cc", ""),
        aligned,
        {"0": False, "1": True}.get(marker.get("has_constexpr", "")),
        marker.get(MACRO_TABLE),
        frozenset(el.get("file", "") for el in root.iter(DECLARATION_FACT_FILE_TAG))
        if marker.get("declaration_facts_recorded") == "1"
        else None,
    )


def resolve_preprocessed_text(
    castxml_cmd: list[str],
    root: Element,
    work_dir: Path,
    run: Callable[..., subprocess.CompletedProcess[str]],
    has_cc: Callable[[str], bool],
    files_out: dict[str, set[int]] | None = None,
    defined_out: set[str] | None = None,
    macro_headers: Sequence[Path] = (),
    typedef_marks_out: dict[str, str] | None = None,
) -> PreprocessedText | None:
    """Run the ``-E -dD`` sibling of *castxml_cmd* and keep the declaration
    windows of *root* that matter; ``None`` on any failure.

    *files_out*, when given, receives every file's surviving line numbers
    (``{file_key: lines}``) and *defined_out* every macro the run defined --
    the evidence :mod:`abicheck.extract.headers.preprocessor_branches`
    reads. *typedef_marks_out* receives the attributes written on typedefs
    (:mod:`.typedef_attributes`)."""
    out_path = work_dir / "preprocessed.txt"
    cmd = preprocess_command(castxml_cmd, out_path)
    if cmd is None:
        return None
    try:
        result = run(cmd, timeout=120)
        if result.returncode != 0 or not out_path.exists():
            return None
        text = out_path.read_text(encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("castxml preprocess run failed: %s", exc)
        return None
    files, defined = parse_preprocessed(text)
    if files_out is not None:
        files_out.update({key: set(by_line) for key, by_line in files.items()})
    if defined_out is not None:
        defined_out.update(defined)
    if typedef_marks_out is not None:
        typedef_marks_out.update(read_marks(root, files, file_key))
    return PreprocessedText(
        declaration_windows(root, files, has_cc),
        target_default_convention(defined),
        alignment_files(files),
        bool(re.search(r"\b(?:constexpr|consteval)\b", text)),
        observe(text, macro_headers) if macro_headers else None,
        files_spelling(files, DECLARATION_FACT_SPELLING),
    )
