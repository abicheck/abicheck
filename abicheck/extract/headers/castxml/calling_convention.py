"""Calling-convention attributes CastXML leaves out of its ``attributes``.

CastXML 0.7 reports only a few x86-32 conventions in a function's compound
``attributes`` string; a GNU x86-64 selection such as
``__attribute__((ms_abi))`` or ``__attribute__((sysv_abi))`` is dropped
entirely. Without it a header-only comparison of a function that switched to
``ms_abi`` read ``NO_CHANGE`` -- the GCC catalog lane of
``case64_calling_convention_changed`` -- because GCC does not emit
``DW_AT_calling_convention`` either, while the same artifacts compared through
the clang AST backend reported the break.

This module recovers the convention from the declaration CastXML itself
located (``file``/``line``), reading only that declaration's own text: the
specifiers before the function's name and the tail after its parameter list,
never the parameter list itself (a callback parameter's ``ms_abi`` belongs to
the parameter's type, not to the function). When the castxml run recorded the
preprocessed text (:mod:`.preprocessed_text`), that text is read instead of
the raw header, so ``CALL int f()`` reads as whatever ``CALL`` expanded to at
that declaration -- function-like macros, ``#undef`` and later redefinitions
included.
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree.ElementTree import Element

from ....model.cc_attributes import (
    CC_ATTRIBUTE_BASES,
    CLANG_X86_CALLING_CONVENTIONS,
    is_cc_attribute,
)
from ....model.execution_cache import request_key
from ....model.execution_cache_scoped import InstanceMemo
from ....model.special_member_identity import split_top_level
from .context import CastxmlParserContext
from .location import contract_attributes
from .preprocessed_text import (
    LOOKAHEAD_LINES as _LOOKAHEAD_LINES,
    LOOKBACK_LINES as _LOOKBACK_LINES,
)

#: ``source_lines_cache`` key prefix of a file's preprocessed lines.
_PREPROCESSED_KEY = "\0preprocessed:"

_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
#: Comments and string/character literals, in one pass so a quote inside a
#: comment (or ``//`` inside a string) is read the way the compiler reads it.
_NON_CODE_RE = re.compile(
    r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.DOTALL
)


def _blank_non_code(text: str) -> str:
    """*text* with comments and string/char literals replaced by spaces of the
    same length (newlines kept), so offsets and line numbers still line up
    and nothing inside them can be mistaken for the declaration."""
    return _NON_CODE_RE.sub(
        lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)), text
    )


_GNU_ATTRIBUTE_RE = re.compile(r"__attribute__\s*\(")
_STD_ATTRIBUTE_RE = re.compile(r"\[\[(?P<body>.*?)\]\]", re.DOTALL)
#: MSVC-style keywords (also accepted by GCC/Clang on x86).
_KEYWORD_RE = re.compile(r"\b__(cdecl|stdcall|fastcall|thiscall|vectorcall)\b")


def _attribute_bases(body: str) -> set[str]:
    found: set[str] = set()
    for raw in body.split(","):
        token = raw.strip()
        for prefix in ("gnu::", "gnu:"):
            if token.startswith(prefix):
                token = token[len(prefix) :]
        base = token.split("(", 1)[0].strip().strip("_")
        if base in CC_ATTRIBUTE_BASES:
            found.add(token.strip("_") if "(" not in token else token)
    return found


def calling_conventions_in(text: str) -> set[str]:
    """Calling-convention tokens spelled in *text* (comments ignored)."""
    text = _LINE_COMMENT_RE.sub(" ", _BLOCK_COMMENT_RE.sub(" ", text))
    found: set[str] = set()
    for m in _GNU_ATTRIBUTE_RE.finditer(text):
        close = _matching_paren(text, m.end() - 1)
        if close != -1:
            # ``__attribute__((a, b(1)))``: the outer pair wraps one more pair.
            inner = text[m.end() : close].strip()
            if inner.startswith("(") and inner.endswith(")"):
                inner = inner[1:-1]
            found |= _attribute_bases(inner)
    for m in _STD_ATTRIBUTE_RE.finditer(text):
        found |= _attribute_bases(m.group("body"))
    found |= {m.group(1) for m in _KEYWORD_RE.finditer(text)}
    return found


def _matching_paren(text: str, open_at: int) -> int:
    depth = 0
    for i in range(open_at, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _declaration_outside_params(window: str, name: str, name_at: int) -> str:
    """The declaration's text around its parameter list, without it."""
    prefix = window[:name_at]
    boundary = max(prefix.rfind(";"), prefix.rfind("{"), prefix.rfind("}"))
    head = prefix[boundary + 1 :]
    rest = window[name_at + len(name) :]
    open_at = rest.find("(")
    if open_at == -1:
        return head
    close_at = _matching_paren(rest, open_at)
    if close_at == -1:
        return head
    tail = rest[close_at + 1 :]
    stop = min((i for i in (tail.find(";"), tail.find("{")) if i != -1), default=-1)
    return head + " " + (tail[:stop] if stop != -1 else tail)


def _declaration_lines(
    ctx: CastxmlParserContext, el: Element
) -> tuple[list[str], int] | None:
    """The source lines of *el*'s file and its 1-based line, or ``None``.

    With recorded preprocessed text those lines are the preprocessed ones,
    and a file without any spells no convention (``None``).
    """
    file_el = ctx.id_map.get(el.get("file", ""))
    line_raw = el.get("line", "")
    fname = file_el.get("name", "") if file_el is not None else ""
    if not fname or not line_raw.isdigit():
        return None
    table = ctx.preprocessed
    if table is not None:
        lines = ctx.source_lines_cache.get(_PREPROCESSED_KEY + fname)
        if lines is None:
            lines = table.source_lines(fname)
            if lines is None:
                return None
            ctx.source_lines_cache[_PREPROCESSED_KEY + fname] = lines
        line_no = int(line_raw)
        return (lines, line_no) if 1 <= line_no <= len(lines) else None
    lines = ctx.source_lines_cache.get(fname)
    if lines is None:
        try:
            lines = Path(fname).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return None
        ctx.source_lines_cache[fname] = lines
    line_no = int(line_raw)
    return (lines, line_no) if 1 <= line_no <= len(lines) else None


def _blank_directives(window: str) -> str:
    """*window* with every preprocessor directive line (and its backslash
    continuations) emptied, line count kept: a ``#define`` above a
    declaration is not part of it, so a convention token it spells --
    literally or through an expanded macro -- must never read as the
    function's own (Codex security review, PR #1530)."""
    out: list[str] = []
    continued = False
    for line in window.split("\n"):
        directive = continued or line.lstrip().startswith("#")
        continued = directive and line.rstrip().endswith("\\")
        out.append("" if directive else line)
    return "\n".join(out)


#: `_code_window` per (id of a lines list, line), on the parse's context and
#: pinned to the list: the calling-convention and explicit-instantiation
#: readers ask about the same declaration line of the same cached lines.
_WINDOW_MEMO = InstanceMemo(
    "abicheck.extract.headers.castxml.code_window", "_abicheck_code_windows"
)


def _ctx_code_window(
    ctx: CastxmlParserContext, lines: list[str], line_no: int
) -> tuple[str, int, int]:
    """`_code_window`, memoized for one parse (off in reference mode)."""
    return _WINDOW_MEMO.get_or_compute(
        ctx,
        request_key(lines=id(lines), line=line_no),
        lambda: _code_window(lines, line_no),
        pin=lines,
    )


def _code_window(lines: list[str], line_no: int) -> tuple[str, int, int]:
    """The code around *line_no* (comments/literals and directives blanked)
    and the reported line's ``[start, end)`` offsets."""
    start = max(0, line_no - 1 - _LOOKBACK_LINES)
    before = "\n".join(lines[start : line_no - 1])
    here_and_after = "\n".join(lines[line_no - 1 : line_no - 1 + _LOOKAHEAD_LINES])
    window = _blank_directives(_blank_non_code(before + "\n" + here_and_after))
    # Located by line index, not by ``len(before)``: blanked directive lines
    # are emptied, which changes lengths.
    target = before.count("\n") + 1
    line_start = sum(len(ln) + 1 for ln in window.split("\n")[:target])
    line_end = window.find("\n", line_start)
    return window, line_start, len(window) if line_end == -1 else line_end


#: The text right before a function name when the name is declared through a
#: pointer declarator, ``(``[attributes] ``*`` -- a function returning a
#: function pointer, whose declarator opens before the name.
_ATTRIBUTE_KEYWORD = "__attribute__"


def _pointer_return_declarator_start(text: str) -> int | None:
    """Offset of the ``(`` opening a pointer declarator that ends *text*, or None.

    A right-to-left scan, linear in ``len(text)``: a regex with a lazy group
    under ``*`` backtracks exponentially on repeated attribute groups.
    """
    i = len(text.rstrip())
    if i == 0 or text[i - 1] != "*":
        return None
    i = len(text[: i - 1].rstrip())
    while i and text[i - 1] == ")":
        depth, j = 0, i
        while j:
            j -= 1
            if text[j] == ")":
                depth += 1
            elif text[j] == "(":
                depth -= 1
                if depth == 0:
                    break
        if depth != 0:
            return None
        head = text[:j].rstrip()
        if not head.endswith(_ATTRIBUTE_KEYWORD):
            break
        i = len(head[: -len(_ATTRIBUTE_KEYWORD)].rstrip())
    if i and text[i - 1] == "(":
        return i - 1
    return None


def _leading_conventions(text: str) -> set[str]:
    """Conventions in the declaration text before a name's declarator, from the
    last statement boundary on (an earlier declaration's attributes are not
    this one's)."""
    boundary = max(text.rfind(";"), text.rfind("{"), text.rfind("}"))
    return calling_conventions_in(text[boundary + 1 :])


def source_calling_conventions(
    ctx: CastxmlParserContext, el: Element, name: str
) -> set[str]:
    """Calling conventions the declaration *el* spells in its own text.

    Empty when the location is unknown, the file is unreadable or the name
    cannot be found at the reported line.
    """
    located = _declaration_lines(ctx, el) if name else None
    if located is None:
        return set()
    window, line_start, line_end = _ctx_code_window(ctx, *located)
    # Every spelling of ``name(`` on the reported line, not the first: the
    # line may also carry an expression or another declaration naming it,
    # and a first-match search would let that shadow the real declaration
    # (and its attribute). A tail stops at the next ``;``/``{``, so another
    # declaration's attributes are never read as this one's.
    found: set[str] = set()
    pattern = re.compile(rf"(?<![\w:]){re.escape(name)}\s*\(")
    for match in pattern.finditer(window, line_start, line_end):
        before = window[: match.start()]
        returned = _pointer_return_declarator_start(before)
        if returned is not None:
            # ``void (__attribute__((ms_abi)) *f(void))(int)``: the convention
            # inside the returned declarator's parentheses (and the tail after
            # its parameter list) is the *returned* function type's, which the
            # return:<f> join carries. Only what precedes that declarator is f's
            # own: ``__attribute__((ms_abi)) void (*f(void))(int)`` is f's.
            found |= _leading_conventions(before[:returned])
            continue
        found |= calling_conventions_in(
            _declaration_outside_params(window, name, match.start())
        )
    table = ctx.preprocessed
    if table is not None and table.default_cc:
        # Spelling the target's default convention changes nothing.
        found.discard(table.default_cc)
    return found


_NULL_CONTRACT = re.compile(
    r"(?:__)?(returns_nonnull|nonnull)(?:__)?(?:\s*\(\s*([0-9]+(?:\s*,\s*[0-9]+)*)?\s*\))?"
)


def source_null_contracts(
    ctx: CastxmlParserContext, el: Element, name: str
) -> set[str]:
    """Read direct GNU nullability attributes from an unambiguous preprocessed declaration."""
    if not name or ctx.preprocessed is None:
        return set()
    located = _declaration_lines(ctx, el)
    if located is None:
        return set()
    lines, line_no = located
    if not any(
        "nonnull" in line
        for line in lines[
            max(0, line_no - 1 - _LOOKBACK_LINES) : line_no - 1 + _LOOKAHEAD_LINES
        ]
    ):
        return set()
    window, start, end = _ctx_code_window(ctx, lines, line_no)
    matches = list(
        re.compile(rf"(?<![\w:]){re.escape(name)}\s*\(").finditer(window, start, end)
    )
    if len(matches) != 1:
        return set()
    pos = matches[0].start()
    if _pointer_return_declarator_start(window[:pos]) is not None:
        return set()
    outer = _declaration_outside_params(window, name, pos)
    # A shared declaration can give its individual declarators different attributes.
    if len(split_top_level(outer)) != 1:
        return set()
    found = set()
    for group in _GNU_ATTRIBUTE_RE.finditer(outer):
        before = outer[: group.start()]
        if before.count("(") != before.count(")"):
            continue
        end = _matching_paren(outer, group.end() - 1)
        if end < 0:
            continue
        body = outer[group.end() : end].strip()
        if not (body.startswith("(") and body.endswith(")")):
            continue
        for attr in split_top_level(body[1:-1]):
            m = _NULL_CONTRACT.fullmatch(attr.strip())
            if m:
                indices = (
                    ",".join(str(i) for i in sorted({int(n) for n in m[2].split(",")}))
                    if m[2]
                    else ""
                )
                found.add(f"{m[1]}({indices})" if indices else m[1])
    return found


def native_calling_convention(el: Element) -> str | None:
    """A non-default convention reported by the compiled function type."""
    convention = el.get("calling_convention", "")
    if convention != "cdecl" and is_cc_attribute(convention):
        return convention
    return None


def contract_attributes_with_source(
    ctx: CastxmlParserContext, el: Element, name: str
) -> list[str]:
    """CastXML's contract attributes, plus a calling convention it dropped.

    CastXML omits GNU x86-64 conventions (``ms_abi``/``sysv_abi``) from its
    ``attributes`` string; when it records no convention at all, the one the
    declaration spells in its own text is added (see
    :mod:`.calling_convention`). A convention CastXML did report is never
    second-guessed.
    """
    attrs = contract_attributes(el.get("attributes", ""))
    recorded = {a.partition("(")[0] for a in attrs}
    additional = {
        token
        for token in source_null_contracts(ctx, el, name)
        if token.partition("(")[0] not in recorded
    }
    if additional:
        attrs = sorted(set(attrs) | additional)
    if any(is_cc_attribute(a) for a in attrs):
        return attrs
    if convention := native_calling_convention(el):
        return sorted({*attrs, convention})
    extra = source_calling_conventions(ctx, el, name)
    target = (ctx.target_triple or "").split("-")
    if target[0] != "x86_64" or "linux" not in target or ctx.preprocessed is None:
        extra -= CLANG_X86_CALLING_CONVENTIONS
    return sorted(set(attrs) | extra) if extra else attrs
