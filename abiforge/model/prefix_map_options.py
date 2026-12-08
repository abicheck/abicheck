"""GCC 14.2 path mapping for one absolute source path and one matching prefix."""

from __future__ import annotations

from itertools import permutations

_KINDS = ("file", "debug", "macro")
PROFILES = tuple(order for size in range(4) for order in permutations(_KINDS, size))
CANONICAL_PROFILES = tuple(
    order for kind in _KINDS for order in ((kind,), ("canon", kind), (kind, "canon"))
)


def projection(order: tuple[str, ...], *, canonical: bool = False) -> tuple[str, str]:
    if canonical:
        # For a source path through a symlink, a matching real prefix is
        # consulted only if canonicalization is enabled when the map is added.
        order = order[1:] if order[:1] == ("canon",) else ()
    # The C family processes explicit macro mappings during option handling.
    # GCC defers file/debug mappings. A deferred file mapping takes precedence
    # over the earlier macro mapping. Debug uses the last applicable mapping.
    macro = "file" if "file" in order else "macro" if "macro" in order else "original"
    debug = next(
        (kind for kind in reversed(order) if kind in ("file", "debug")), "original"
    )
    return macro, debug


def minimum_cover(*, canonical: bool = False) -> dict[tuple[str, ...], tuple[str, ...]]:
    representatives: dict[tuple[str, str], tuple[str, ...]] = {}
    profiles = CANONICAL_PROFILES if canonical else PROFILES
    for profile in profiles:
        representatives.setdefault(projection(profile, canonical=canonical), profile)
    return {
        profile: representatives[projection(profile, canonical=canonical)]
        for profile in profiles
    }
