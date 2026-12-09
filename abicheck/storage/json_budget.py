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

"""Shared JSON container-node budget check (G40).

``json.loads()`` has no cap on the number of container nodes it
materializes, and that risk isn't specific to JSON *objects*: a payload of
millions of empty ``[]`` nodes allocates just as much as millions of empty
``{}`` nodes for the same reason, regardless of which shape the ignored
field uses (Codex review, fresh evidence -- a 100,000-array payload still
loads under an object-only budget sized just above a real snapshot's own
mapping count). ``object_pairs_hook`` is JSON's only public per-node
extension point and only ever fires for object nodes -- there is no
public ``parse_array`` hook, and reaching the pure-Python scanner that
*does* expose one (by overriding ``JSONDecoder.parse_array``) means losing
the C-accelerated scanner for every legitimate payload too (measured:
~3.7x slower on an ordinary 2 MB snapshot blob), which is a real cost paid
on every load, not just an adversarial one.

Instead, one linear pre-scan over the raw bytes counts every ``{``/``[``
that starts a container -- skipping whole string literals as a single
token so a string *value* containing a literal bracket is never
miscounted -- and raises as soon as the combined budget is exceeded,
before ``json.loads()`` ever runs. Measured to add no meaningful overhead
on a real payload (comparable to the JSON decode itself) while aborting a
container-bomb payload well before it would have been fully parsed.

The same pre-scan also tracks nesting *depth*, independent of node count:
this module's callers used to rely on ``json.loads()`` itself raising
``RecursionError`` for a pathologically deep ``[[[...]]]`` payload, but
that assumption is not portable across Python versions -- confirmed
empirically that CPython 3.14 parses 10,000 levels of array nesting with
no ``RecursionError`` at all (a real, reproduced regression, not a stale
test: the same payload silently decodes to a deeply nested ``list``
instead, which then fails a *later*, untranslated type check). Depth is
now bounded explicitly and deterministically here, before ``json.loads()``
ever gets a chance to (not) raise on its own.
"""

from __future__ import annotations

import itertools
import operator
import re
from collections import Counter
from itertools import accumulate

#: Matches one JSON *token* that costs `json.loads()` its own Python-object
#: allocation: a string (consumed as a whole token, so a bracket inside a
#: string value is never separately counted), a container-boundary
#: character (open or close), a number, or a `true`/`false`/`null`
#: literal. Every one of these -- not just containers -- is a real
#: allocation cost (Codex review, sixth-order follow-up: a payload of
#: millions of scalar strings/numbers under an ignored field previously
#: contributed nothing here, since only container starts were counted).
#: The number pattern is deliberately loose (not a strict JSON-number
#: grammar) -- validating syntax is `json.loads()`'s job, not this scan's;
#: it only needs to consume one token per number without desyncing the
#: boundary for what follows. `re.DOTALL` so a literal newline inside a
#: string (invalid JSON, but likewise not this scan's job to reject)
#: can't desync the token boundary and leak the rest of the payload as
#: unmatched text.
_CONTAINER_TOKEN_RE = re.compile(
    rb'"[^"\\]*(?:\\.[^"\\]*)*"|[{}\[\]]|-?\d[\d.eE+-]*|true|false|null', re.DOTALL
)

#: The non-string, non-bracket tokens of :data:`_CONTAINER_TOKEN_RE`.
_NUMBER_OR_LITERAL_RE = re.compile(rb"-?\d[\d.eE+-]*|true|false|null")
_ESCAPED_PAIR = re.compile(rb"\\(?:.|$)", re.DOTALL)
_WORD_CHARS = b"0123456789.eE+-truefalsn"
#: Keeps the bytes a number or literal can contain; every other byte
#: becomes a space, so ``split()`` yields the candidate tokens.
_WORD_BYTES = bytes(b if b in _WORD_CHARS else 0x20 for b in range(256))
_NON_BRACKET_BYTES = bytes(b for b in range(256) if b not in b"{}[]")
#: Maps an open bracket to 2 and a close to 0: running sum minus position
#: is the nesting depth after each bracket.
#: Bytes of *raw* :func:`_within_budget` examines at a time.
_FAST_PATH_CHUNK = 1 << 22
#: Dense escapes are cheaper in the C regex token scanner than in the
#: per-escape masking loop, especially for a single large quoted string.
_FAST_PATH_BACKSLASH_LIMIT = 4096
_DEPTH_STEP = bytes.maketrans(b"{[}]", b"\x02\x02\x00\x00")

_OPEN_TOKENS = (b"{", b"[")
_CLOSE_TOKENS = (b"}", b"]")

#: Default combined object+array container-node budget for one
#: `check_json_container_budget()` call. Callers may pass a different
#: value; this is only the shared default used when neither caller
#: overrides it.
DEFAULT_MAX_JSON_CONTAINER_NODES = 1_000_000

#: Default nesting-depth budget. Deliberately far above any realistic
#: legitimate payload this codebase persists (a `BundleFacts`/`AbiSnapshot`
#: blob nests at most a few dozen levels deep -- with one deliberate
#: exception: `tests/test_bundle_facts_archive.py`'s own recursion-on-
#: clone regression test nests to 900 specifically so `json.loads()`
#: still succeeds and a *later* `copy.deepcopy()` is what raises, so this
#: budget stays comfortably above that) and comfortably below the
#: pathological depths (10,000+) a hostile payload would use, so this
#: check is the one that fires deterministically regardless of whichever
#: (version-dependent) point `json.loads()` itself would or wouldn't have
#: raised `RecursionError` at.
DEFAULT_MAX_JSON_NESTING_DEPTH = 2_000


class JsonContainerBudgetExceeded(Exception):
    """Raised by :func:`check_json_container_budget` once *raw* would
    decode to more than the given budget of container nodes.

    Not a ``ValueError`` -- a caller's own ``except (UnicodeDecodeError,
    ValueError)`` JSON-syntax-error handling must never swallow this."""


class JsonNestingTooDeepError(Exception):
    """Raised by :func:`check_json_container_budget` once *raw* nests
    containers deeper than the given depth budget.

    A separate exception from :class:`JsonContainerBudgetExceeded` --
    depth and node count are independent dimensions (a payload can have
    very few containers that nest very deeply, or very many containers
    that never nest at all), and a caller's existing ``except
    RecursionError`` translation is exactly the message this should also
    map to, not the container-count one."""


def check_json_container_budget(
    raw: bytes,
    max_container_nodes: int,
) -> None:
    """Raise :class:`JsonContainerBudgetExceeded` once *raw* would cost
    `json.loads()` more than *max_container_nodes* Python-object
    allocations -- every container start (object/array) *and* every
    scalar leaf (string, number, ``true``/``false``/``null``) outside a
    string literal counts, since each is its own allocation regardless of
    shape -- or :class:`JsonNestingTooDeepError` once *raw* nests
    containers deeper than :data:`DEFAULT_MAX_JSON_NESTING_DEPTH` (a
    container-only measure; a scalar leaf never nests).

    A pure pre-check: never decodes *raw*, never allocates a container of
    its own, and stops scanning the instant either budget is exceeded
    rather than walking the whole payload first."""
    if _within_budget(raw, max_container_nodes):
        return
    _check_token_by_token(raw, max_container_nodes)


def _mask_string_escapes(chunk: bytes) -> bytes | None:
    """Hide escaped quotes from split(), without moving any chunk offsets.

    The token scanner treats any backslash pair inside a string as part of
    that string. An escape outside a string needs the original scanner.
    """
    if chunk.count(b"\\") > _FAST_PATH_BACKSLASH_LIMIT:
        return None
    masked = bytearray(chunk)
    inside = False
    previous = 0
    for match in _ESCAPED_PAIR.finditer(chunk):
        start, end = match.span()
        inside ^= bool(chunk.count(b'"', previous, start) % 2)
        if not inside:
            return None
        masked[start:end] = b"__"[: end - start]
        previous = end
    return bytes(masked)


def _within_budget(raw: bytes, max_container_nodes: int) -> bool:
    """Whether *raw* is inside both budgets, decided without a per-byte
    Python or regex step.

    After masking escape pairs inside strings, every string runs from one
    quote to the next, so ``split(b'"')`` finds them all. The text
    between strings is split into words on every byte a number or literal
    cannot contain; each distinct word must be exactly one number or
    literal, which is then one token of :data:`_CONTAINER_TOKEN_RE`'s scan.

    False whenever that does not hold, whenever a budget is exceeded, and
    when a close bracket comes before its open (the token loop clamps depth
    at zero there; a prefix sum does not). Every False goes to
    :func:`_check_token_by_token`, which then raises the same exception for
    the same token it always did, or returns.
    """
    tokens = 0
    depth = 0
    deepest = 0
    pos = 0
    size = len(raw)
    # Chunked so the work and memory before a budget is known exceeded stay
    # bounded by the chunk, not by *raw*. Leave an unfinished string or
    # word for the next chunk. If a whole chunk cannot advance, the token
    # scan can read the long token without copying it into the fast path.
    while pos < size:
        end = min(pos + _FAST_PATH_CHUNK, size)
        chunk = raw[pos:end]
        if b"\\" in chunk:
            masked = _mask_string_escapes(chunk)
            if masked is None:
                return False
            chunk = masked
        if chunk.count(b'"') % 2:
            if end == size:
                return False
            chunk = chunk[: chunk.rfind(b'"')]
        elif end < size and raw[end] in _WORD_CHARS:
            chunk = chunk.rstrip(_WORD_CHARS)
        if not chunk:
            return False
        pos += len(chunk)
        parts = chunk.split(b'"')
        del chunk
        tokens += len(parts) // 2
        # Joined with a separator so the tokens on either side of a
        # string stay apart.
        between = b" ".join(parts[::2])
        del parts
        brackets = between.translate(None, _NON_BRACKET_BYTES)
        # Only an open bracket is an allocation; a close is not counted.
        tokens += brackets.count(b"{") + brackets.count(b"[")
        words = Counter(between.translate(_WORD_BYTES).split())
        del between
        for word, occurrences in words.items():
            if not _NUMBER_OR_LITERAL_RE.fullmatch(word):
                return False
            tokens += occurrences
        if tokens > max_container_nodes:
            return False
        if brackets:
            steps = brackets.translate(_DEPTH_STEP)
            lowest = min(map(operator.sub, accumulate(steps), itertools.count(1)))
            if depth + lowest < 0:
                return False
            highest = max(map(operator.sub, accumulate(steps), itertools.count(1)))
            deepest = max(deepest, depth + highest)
            if deepest > DEFAULT_MAX_JSON_NESTING_DEPTH:
                return False
            depth += sum(steps) - len(steps)
    return deepest <= DEFAULT_MAX_JSON_NESTING_DEPTH


def _check_token_by_token(raw: bytes, max_container_nodes: int) -> None:
    count = 0
    depth = 0
    for match in _CONTAINER_TOKEN_RE.finditer(raw):
        token = match.group()
        if token in _OPEN_TOKENS:
            count += 1
            if count > max_container_nodes:
                raise JsonContainerBudgetExceeded(count)
            depth += 1
            if depth > DEFAULT_MAX_JSON_NESTING_DEPTH:
                raise JsonNestingTooDeepError(depth)
        elif token in _CLOSE_TOKENS:
            # A close with no matching open (malformed JSON) is not this
            # pre-check's job to reject -- json.loads() reports that on
            # its own, with its own precise error. `depth > 0` just keeps
            # this loop from ever going negative on such input.
            if depth > 0:
                depth -= 1
        else:
            # A scalar leaf (string, number, true/false/null) -- each is
            # its own Python object json.loads() allocates, so it counts
            # toward the same budget a container node does. Never nests,
            # so `depth` is untouched.
            count += 1
            if count > max_container_nodes:
                raise JsonContainerBudgetExceeded(count)
