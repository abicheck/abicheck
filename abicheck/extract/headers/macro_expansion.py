# SPDX-License-Identifier: Apache-2.0
"""Expand a macro as a client's use of it would be, after the headers.

The definitions come from the frontend's own ``-E -dD`` stream, so which
branch defined a macro is not decided here. Expansion follows the hide-set
algorithm of the C standard's rescanning rule. A construct it does not cover
raises :class:`NotExpanded`; the caller then records no value.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .c_constant_expression import TOKEN

#: Bound on the tokens one expansion may handle.
_BUDGET = 4000
_PARAMETERS = re.compile(r"\(([^()]*)\)")


class NotExpanded(Exception):
    """The expansion is too large or uses an unsupported construct."""


@dataclass(frozen=True)
class MacroDefinition:
    """One ``#define``: ``parameters`` is ``None`` for an object-like macro."""

    parameters: tuple[str, ...] | None
    body: str
    file: str


@dataclass(frozen=True)
class _Token:
    text: str
    space: bool = False
    hidden: frozenset[str] = frozenset()

    @property
    def is_name(self) -> bool:
        return self.text.isidentifier()


def parse_definition(tail: str, file: str) -> MacroDefinition | None:
    """The text after ``#define NAME``, or ``None`` when it is malformed."""
    if not tail.startswith("("):
        return MacroDefinition(None, tail.strip(), file)
    match = _PARAMETERS.match(tail)
    if match is None:
        return None
    parameters = (
        tuple(p.strip() for p in match[1].split(",")) if match[1].strip() else ()
    )
    return MacroDefinition(parameters, tail[match.end() :].strip(), file)


def _tokens(text: str) -> list[_Token]:
    out: list[_Token] = []
    space = False
    for match in TOKEN.finditer(text):
        if match.lastgroup == "space":
            space = True
            continue
        out.append(_Token(match[0], space))
        space = False
    return out


def _stringify(argument: list[_Token]) -> _Token:
    text = "".join(
        (" " if t.space and at else "")
        + (re.sub(r'(["\\])', r"\\\1", t.text) if t.text[-1] in "\"'" else t.text)
        for at, t in enumerate(argument)
    )
    return _Token(f'"{text}"')


class _Expander:
    def __init__(self, macros: Mapping[str, MacroDefinition]) -> None:
        self.macros = macros
        self.reached: set[str] = set()
        self.steps = 0

    def spend(self, count: int = 1) -> None:
        self.steps += count
        if self.steps > _BUDGET:
            raise NotExpanded

    def expand(self, tokens: list[_Token]) -> list[_Token]:
        out: list[_Token] = []
        pending = tokens[::-1]
        while pending:
            self.spend()
            token = pending.pop()
            macro = self.macros.get(token.text) if token.is_name else None
            if macro is None or token.text in token.hidden:
                out.append(token)
                continue
            if macro.parameters is None:
                hidden = token.hidden | {token.text}
                body = self.substitute(macro, [], hidden)
            else:
                if not pending or pending[-1].text != "(":
                    out.append(token)
                    continue
                arguments, close = self.arguments(pending)
                hidden = (token.hidden & close.hidden) | {token.text}
                body = self.substitute(macro, arguments, hidden)
            self.reached.add(token.text)
            self.spend(len(body))
            pending.extend(reversed(body))
        return out

    def arguments(self, pending: list[_Token]) -> tuple[list[list[_Token]], _Token]:
        pending.pop()
        found: list[list[_Token]] = [[]]
        depth = 0
        while pending:
            token = pending.pop()
            if token.text == ")" and depth == 0:
                return found, token
            depth += (token.text == "(") - (token.text == ")")
            if token.text == "," and depth == 0:
                found.append([])
            else:
                found[-1].append(token)
        raise NotExpanded

    def bind(
        self, macro: MacroDefinition, arguments: list[list[_Token]]
    ) -> dict[str, list[_Token]]:
        parameters = list(macro.parameters or ())
        if not parameters:
            if arguments not in ([], [[]]):
                raise NotExpanded
            return {}
        if parameters[-1].endswith("..."):
            fixed = len(parameters) - 1
            rest: list[_Token] = []
            for at, argument in enumerate(arguments[fixed:]):
                rest += ([_Token(",")] if at else []) + argument
            arguments = [*arguments[:fixed], rest]
            parameters[-1] = parameters[-1][:-3].strip() or "__VA_ARGS__"
        if len(arguments) != len(parameters):
            raise NotExpanded
        return dict(zip(parameters, arguments))

    def substitute(
        self,
        macro: MacroDefinition,
        arguments: list[list[_Token]],
        hidden: frozenset[str],
    ) -> list[_Token]:
        bound = self.bind(macro, arguments) if macro.parameters is not None else {}
        body = _tokens(macro.body)
        out: list[_Token] = []
        at = 0
        while at < len(body):
            token = body[at]
            if token.text == "__VA_OPT__":
                raise NotExpanded
            if token.text == "#" and macro.parameters is not None:
                at += 1
                if at >= len(body) or body[at].text not in bound:
                    raise NotExpanded
                out.append(_stringify(bound[body[at].text]))
            elif token.text == "##" and out and at + 1 < len(body):
                at += 1
                right = bound.get(body[at].text, [body[at]])
                if body[at].text == "#" or out[-1].text == ",":
                    raise NotExpanded
                if right:
                    joined = _tokens(out[-1].text + right[0].text)
                    if len(joined) != 1:
                        raise NotExpanded
                    out[-1] = _Token(joined[0].text, out[-1].space, out[-1].hidden)
                    out += right[1:]
            elif token.text in bound:
                argument = bound[token.text]
                if at + 1 < len(body) and body[at + 1].text == "##":
                    if not argument:
                        raise NotExpanded  # A placemarker.
                    out += argument
                else:
                    out += self.expand(argument)
            else:
                out.append(token)
            at += 1
        return [_Token(t.text, t.space, t.hidden | hidden) for t in out]


def expand_macro(
    name: str, macros: Mapping[str, MacroDefinition]
) -> tuple[list[str], set[str]]:
    """The tokens object-like macro *name* expands to, and the macros reached."""
    expander = _Expander(macros)
    try:
        tokens = expander.expand([_Token(name)])
    except RecursionError:
        raise NotExpanded from None
    return [t.text for t in tokens], expander.reached - {name}
