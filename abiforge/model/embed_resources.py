"""Resource edits and equivalent #embed spellings for C++26."""

from __future__ import annotations

from .string_literal_arrays import State

HEADS = (
    "embed-parameter",
    "embed-parameter-seq",
    "embed-prefixed-parameter",
    "embed-standard-parameter",
    "has-embed-expression",
    "pp-balanced-token",
    "pp-balanced-token-seq",
)
MIN_EDITION = 2026
SUBJECT = "fixture::payload"
_PREFIX = bytes(range(1, 8))
_FALLBACK = 19
_EXTENT = 11


def resources(state: State) -> dict[str, bytes]:
    data, tail, _ = state
    return {
        "payload.bin": bytes((255, 0, 128 + data, 254)),
        "tail.bin": b"0" if tail else b"",
    }


def initialized_bytes(state: State) -> bytes:
    data, tail, _ = state
    body = bytes((0, 128 + data, 48 if tail else _FALLBACK))
    return (_PREFIX + body).ljust(_EXTENT, b"\0")


def header(state: State) -> str:
    _, _, form = state
    resource = "FIXTURE_RESOURCE" if form & 1 else '"payload.bin"'
    prefix = list(map(str, _PREFIX))
    if form & 2:
        length, fallback = "((1 + 1))", f"({_FALLBACK})"
        prefix[0] = f"""("x"[0] == 'x' ? char{{{prefix[0]}}} : char{{0}})"""
    else:
        length, fallback = "2", str(_FALLBACK)
    return f"""extern "C" int anchor();
#define FIXTURE_RESOURCE "payload.bin"
#ifdef __clang__
#  define FIXTURE_OFFSET clang::offset(1)
#else
#  define FIXTURE_OFFSET gnu::offset(1)
#endif
#if __has_embed({resource} FIXTURE_OFFSET limit({length})) != __STDC_EMBED_FOUND__
#  error expected a readable resource with a supported offset
#endif
namespace fixture {{
inline constexpr unsigned char payload[{_EXTENT}] = {{
#embed {resource} FIXTURE_OFFSET limit({length}) prefix({", ".join(prefix)},) suffix(,)
#embed "tail.bin" limit(1) if_empty({fallback})
}};
}}
#undef FIXTURE_RESOURCE
#undef FIXTURE_OFFSET
"""


def client(state: State) -> str:
    _, tail, _ = state
    status = "__STDC_EMBED_FOUND__" if tail else "__STDC_EMBED_EMPTY__"
    checks = "\n".join(
        f"static_assert({SUBJECT}[{index}] == {byte});"
        for index, byte in enumerate(initialized_bytes(state))
    )
    return f"""#include "api.hpp"
#if __has_embed("tail.bin" limit((1))) != {status}
#  error unexpected resource status
#endif
#if __has_embed("missing.bin") != __STDC_EMBED_NOT_FOUND__
#  error expected a missing resource
#endif
#if __has_embed("payload.bin" fixture::unknown((1))) != __STDC_EMBED_NOT_FOUND__
#  error expected an unrecognized prefixed parameter to make the resource unavailable
#endif
static_assert(sizeof({SUBJECT}) == {_EXTENT});
{checks}
"""
