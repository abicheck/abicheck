# SPDX-License-Identifier: Apache-2.0
"""Which typedef statements of a CastXML document spell an attribute.

``typedef Rec Aligned __attribute__((aligned(16)))`` names a type that a
pointer to ``Rec`` cannot replace, yet CastXML writes the same ``Typedef``
node as for a plain alias. The preprocessed text of the same run (macros
already expanded) shows the attribute, so its presence is recorded on the
document. Only an alignment written as a number is parsed: any other attributed
alias is only known to be more than another name.

The same text shows whether an enum has a tag: CastXML gives ``typedef enum {..}
T;`` the name ``T``, as it does ``typedef enum T {..} T;``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from xml.etree.ElementTree import Element, SubElement

from ....model.cc_attributes import CC_ATTRIBUTE_BASES

__all__ = [
    "NO_TAG",
    "UNREAD",
    "attach_marks",
    "read_marks",
    "stated_alignment",
    "stated_vector_size",
    "typedef_attributes",
]

TYPEDEF_ATTRIBUTES = "AbicheckTypedefAttributes"
_LOOK = 60
_ATTRIBUTE = re.compile(r"__attribute__|__attribute\b|__declspec|\[\[")
#: ``aligned(64)``, ``__aligned__(0x40)`` or ``align(16)`` as the whole argument.
_ALIGNED = re.compile(
    r"\b(?:__aligned__|aligned|align)\s*\(\s*(0[xX][0-9a-fA-F]+|[1-9]\d*)[uUlL]*\s*\)"
)
_ALIGNED_WORDS = frozenset({"aligned", "align"})
_ALIGNED_MARK = "aligned:"
_VECTOR_MARK = "vector_size:"
_VECTOR = re.compile(
    r"__attribute(?:__)?\s*\(\s*\(\s*(?:vector_size|__vector_size__)\s*"
    r"\(\s*(0[xX][0-9a-fA-F]{1,8}|[1-9]\d{0,9})[uUlL]*\s*\)\s*\)\s*\)"
)
_NAME = re.compile(r"[A-Za-z_]\w*")
#: Marks: an enum its typedef names, and a statement that was not found.
NO_TAG = "no-tag"
UNREAD = "unread"
#: An enum's head, up to its tag or, its body cut, to the first declarator.
_ENUM_HEAD = re.compile(
    r"\benum\b(?:\s|__extension__|(?:__attribute__|__declspec)\s*"
    r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))*"
)
#: What follows a name that a typedef uses and does not declare: ``struct T T``.
_USED = re.compile(r"\s*(?!__attribute|__declspec)[A-Za-z_*&<:{]")
#: Words of an attribute that changes neither layout, access nor passing.
_INERT = frozenset(
    "__attribute__ __attribute __declspec deprecated unavailable unused "
    "maybe_unused gnu clang visibility default hidden protected nodebug "
    "warn_unused_result nodiscard nothrow noinline nonnull artificial".split()
)


def _statement(lines: Mapping[int, str], line: int, name: str) -> str | None:
    """The typedef statement naming *name* on *line*, bodies in braces cut."""

    def code(i: int) -> str:
        text = lines.get(i, "")
        return "" if text.lstrip().startswith("#") else text

    before = "\n".join(code(i) for i in range(max(1, line - _LOOK), line))
    here = code(line)
    found = list(re.finditer(rf"\b{re.escape(name)}\b", here))
    if not found:
        return None
    # One line can hold more than the typedef: ``typedef R t; int f(t *);``.
    for match in found:
        if _USED.match(here, match.end()) is None:
            statement = _statement_at(before, here, match.start())
            if statement is not None:
                break
    else:
        return None
    return (
        statement + "\n" + "\n".join(code(line + i) for i in range(1, 13))
    ).partition(";")[0]


def _statement_at(before: str, here: str, at: int) -> str | None:
    """The typedef statement from its keyword to the end of the line."""
    left, depth, start = before + "\n" + here[:at], 0, 0
    for i in range(len(left) - 1, -1, -1):
        ch = left[i]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                start = i + 1
                break
            depth -= 1
        elif ch == ";" and depth == 0:
            start = i + 1
            break
    head = _without_bodies(left[start:])
    keywords = [m.start() for m in re.finditer(r"\b(?:typedef|using)\b", head)]
    if not keywords:
        return None  # the statement started above the window
    if not head[: keywords[-1]].rstrip().endswith((")", "]")):
        head = head[keywords[-1] :]  # what precedes is another declaration
    return head + here[at:]


def _without_bodies(text: str) -> str:
    kept, depth = [], 0
    for ch in text:
        depth += ch == "{"
        if depth == 0:
            kept.append(ch)
        depth -= ch == "}"
    return "".join(kept)


def _mark(statement: str) -> str | None:
    """A convention, a sole alignment or vector size in bytes, an unknown
    attribute (``"other"``), or ``None`` for an inert statement."""
    if _ATTRIBUTE.search(statement) is None:
        return None
    # Only a single literal vector_size is independently verifiable in
    # the type graph. A second attribute might change alignment or aliasing.
    if (size := _VECTOR.search(statement)) and len(_ATTRIBUTE.findall(statement)) == 1:
        return f"{_VECTOR_MARK}{int(size[1], 0)}"
    marks = set()
    alignments: list[int] = []
    for match in _ATTRIBUTE.finditer(statement):
        depth, end = 0, match.end()
        for end in range(match.start(), len(statement)):
            if statement[end] in "([":
                depth += 1
            elif statement[end] in ")]":
                depth -= 1
                if depth == 0:
                    break
        text = re.sub(r'"[^"]*"', "", statement[match.start() : end])
        words = {w.strip("_") or w for w in _NAME.findall(text)}
        words -= {w.strip("_") for w in _INERT}
        sizes = [int(value, 0) for value in _ALIGNED.findall(text + ")")]
        plain = len(re.findall(r"\b(?:_*aligned_*|align)\b", text)) == len(sizes)
        words -= {w for w in words if re.fullmatch(r"[xX]?[0-9a-fA-F]*[uUlL]*", w)}
        if sizes and plain and words <= _ALIGNED_WORDS:
            alignments += sizes
            continue
        if words:
            marks.add("convention" if words <= CC_ATTRIBUTE_BASES else "other")
    if alignments:
        return "other" if marks else f"{_ALIGNED_MARK}{max(alignments)}"
    return "other" if "other" in marks else next(iter(marks), None)


def _lacks_tag(statement: str, name: str) -> bool:
    """Whether *statement*, the typedef *name*, defines an enum without a tag."""
    head = _ENUM_HEAD.search(statement)
    if head is None:
        return False  # it names an enum declared elsewhere
    own = re.match(rf"{re.escape(name)}\b", statement[head.end() :])
    if own is None:
        return True  # ``enum *P, T`` and ``enum : int T``
    return _USED.match(statement, head.end() + own.end()) is None


def stated_alignment(mark: str | None) -> int | None:
    """The bytes an alias's mark says its attribute aligns to."""
    if mark is None or not mark.startswith(_ALIGNED_MARK):
        return None
    return int(mark.removeprefix(_ALIGNED_MARK))


def stated_vector_size(mark: str | None) -> int | None:
    """The byte count of a sole vector_size attribute, if recorded."""
    if not mark or not mark.startswith(_VECTOR_MARK):
        return None
    size = mark.removeprefix(_VECTOR_MARK)
    return int(size) if size.isdecimal() and len(size) <= 10 else None


def read_marks(
    root: Element,
    files: Mapping[str, Mapping[int, str]],
    file_key: Callable[[str], str],
) -> dict[str, str]:
    """The marks of *root*'s typedefs, from the preprocessed *files*."""
    enums = {el.get("id", ""): el for el in root.iter("Enumeration")}
    wrapped = {
        el.get("id", ""): el.get("type", "") for el in root.iter("ElaboratedType")
    }
    names = {el.get("id", ""): file_key(el.get("name", "")) for el in root.iter("File")}
    marks: dict[str, str] = {}
    spelled: dict[str, bool] = {}
    for el in root:
        if el.tag != "Typedef":
            continue
        key = names.get(el.get("file", ""), "")
        lines = files.get(key)
        if lines is None:
            continue  # a compiler builtin, written in no file
        if key not in spelled:
            spelled[key] = any(_ATTRIBUTE.search(text) for text in lines.values())
        target = el.get("type", "")
        enum = enums.get(wrapped.get(target, target))
        own_enum = enum is not None and enum.get("name") == el.get("name")
        if not spelled[key] and not own_enum:
            continue
        line = el.get("line", "")
        statement = (
            _statement(lines, int(line), el.get("name", "")) if line.isdigit() else None
        )
        if enum is not None and own_enum:
            if statement is None:
                marks[enum.get("id", "")] = UNREAD
            elif _lacks_tag(statement, el.get("name", "")):
                marks[enum.get("id", "")] = NO_TAG
        if not spelled[key]:
            continue
        mark = UNREAD if statement is None else _mark(statement)
        if mark is not None:
            marks[el.get("id", "")] = mark
    return marks


def attach_marks(root: Element, marks: Mapping[str, str]) -> None:
    SubElement(root, TYPEDEF_ATTRIBUTES, marks=json.dumps(marks, sort_keys=True))


def typedef_attributes(root: Element) -> dict[str, str] | None:
    """The stored marks by typedef id; ``None`` when nothing was recorded."""
    el = root.find(TYPEDEF_ATTRIBUTES)
    if el is None:
        return None
    try:
        marks = json.loads(el.get("marks", ""))
    except ValueError:
        return None
    return marks if isinstance(marks, dict) else None
