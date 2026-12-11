"""A default-argument base printed as ``family<>`` resolves only when the
probe holds exactly one complete specialization of that family."""

from __future__ import annotations

import itertools

import pytest

from abicheck.extract.headers.clang.template_base_probe import _sole_specialization

_FAMILY = "ns::detail::base"
_NAMES = (
    "ns::detail::base<ns::a>",
    "ns::detail::base<ns::b>",
    "ns::detail::base<ns::a, int>",
    "ns::detail::other<ns::a>",
    "ns::public_t<ns::a>",
    "ns::detail::base_ex<ns::a>",
)


def _oracle(names: tuple[str, ...]) -> str | None:
    # Independent of the implementation's helper: family membership is the
    # text before the first '<' being exactly the family name.
    members = {n for n in names if n.split("<", 1)[0] == _FAMILY}
    return next(iter(members)) if len(members) == 1 else None


@pytest.mark.parametrize(
    "names",
    [c for r in range(len(_NAMES) + 1) for c in itertools.combinations(_NAMES, r)],
)
def test_resolves_exactly_one_specialization(names: tuple[str, ...]) -> None:
    instances = {f"0x{i}": {n} for i, n in enumerate(names)}
    assert _sole_specialization(_FAMILY, instances) == _oracle(names)


def test_one_id_with_two_spellings_of_siblings_is_ambiguous() -> None:
    instances = {"0x1": {"ns::detail::base<ns::a>", "ns::detail::base<ns::b>"}}
    assert _sole_specialization(_FAMILY, instances) is None


@pytest.mark.parametrize("family", [None, ""])
def test_no_family_selects_nothing(family: str | None) -> None:
    assert _sole_specialization(family, {"0x1": {"ns::detail::base<ns::a>"}}) is None
