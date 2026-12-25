# SPDX-License-Identifier: Apache-2.0
"""Which typedef statements of a CastXML document spell an attribute.

``typedef Rec Aligned __attribute__((aligned(16)))`` names a type that a
pointer to ``Rec`` cannot replace, yet CastXML writes the same ``Typedef``
node as for a plain alias. The preprocessed text of the same run (macros
already expanded) shows the attribute, so its presence is recorded on the
document. The value is not parsed: an attributed alias is only known to be
more than another name.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from xml.etree.ElementTree import Element, SubElement

from ....model.cc_attributes import CC_ATTRIBUTE_BASES

__all__ = ["attach_marks", "read_marks", "typedef_attributes"]

TYPEDEF_ATTRIBUTES = "AbicheckTypedefAttributes"
_LOOK = 60
_ATTRIBUTE = re.compile(r"__attribute__|__attribute\b|__declspec|\[\[")
_NAME = re.compile(r"[A-Za-z_]\w*")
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
    # ``typedef struct T T;`` names the alias last.
    at = found[-1].start()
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
    tail = here[at:] + "\n" + "\n".join(code(line + i) for i in range(1, 13))
    return head + tail.partition(";")[0]


def _without_bodies(text: str) -> str:
    kept, depth = [], 0
    for ch in text:
        depth += ch == "{"
        if depth == 0:
            kept.append(ch)
        depth -= ch == "}"
    return "".join(kept)


def _mark(statement: str) -> str | None:
    """``"convention"``, ``"other"`` or ``None`` for an inert statement."""
    if _ATTRIBUTE.search(statement) is None:
        return None
    marks = set()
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
        if words:
            marks.add("convention" if words <= CC_ATTRIBUTE_BASES else "other")
    return "other" if "other" in marks else next(iter(marks), None)


def read_marks(
    root: Element,
    files: Mapping[str, Mapping[int, str]],
    file_key: Callable[[str], str],
) -> dict[str, str]:
    """The marks of *root*'s typedefs, from the preprocessed *files*."""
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
        if not spelled[key]:
            continue
        line = el.get("line", "")
        statement = (
            _statement(lines, int(line), el.get("name", "")) if line.isdigit() else None
        )
        mark = "unread" if statement is None else _mark(statement)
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
