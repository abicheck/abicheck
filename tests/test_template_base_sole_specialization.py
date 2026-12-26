"""A default-argument base printed as ``family<>`` resolves only when the
probe holds exactly one complete specialization of that family."""

from __future__ import annotations

import copy
import gzip
import itertools
import json
from pathlib import Path, PurePosixPath
from typing import Any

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


# Recorded clang probe ASTs (scoped by ``_scoped_probe_ast``) of the minimal
# oneDAL shape: ``descriptor<Task = clustering> : public detail::descriptor_base<Task>``,
# with and without ``using base_t = detail::descriptor_base<Task>;``.
_PROBES = Path(__file__).parent / "data" / "template_base_probe"


def _probe(name: str) -> dict[str, Any]:
    with gzip.open(_PROBES / f"{name}.json.gz", "rt") as fh:
        return json.load(fh)


def _members(recorded: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    from abicheck.extract.headers.clang.template_base_probe import (
        _observed_base_members,
    )

    return _observed_base_members(
        recorded["probe"],
        recorded["scope"],
        [tuple(sample) for sample in recorded["samples"]],
        # Recorded on POSIX: keep the separator so str() matches the AST on Windows.
        PurePosixPath(recorded["witness"]),  # type: ignore[arg-type]
    )


def _sibling(recorded: dict[str, Any]) -> dict[str, Any]:
    """*recorded* with a second complete ``descriptor_base`` specialization
    (over ``isolated``) next to the selected one."""
    recorded = copy.deepcopy(recorded)

    def walk(node: dict[str, Any]) -> bool:
        inner = node.get("inner", [])
        for i, child in enumerate(inner):
            if (
                child.get("kind") == "ClassTemplateSpecializationDecl"
                and child.get("name") == "descriptor_base"
            ):
                twin = copy.deepcopy(child)
                twin["id"] = "0xsibling"
                twin["inner"][0] = {
                    "kind": "TemplateArgument",
                    "type": {"qualType": "lib::algo::task::v1::isolated"},
                }
                inner.insert(i + 1, twin)
                return True
            if isinstance(child, dict) and walk(child):
                return True
        return False

    assert walk(recorded["probe"])
    return recorded


_SET_COUNT = "14set_count_impl"


@pytest.mark.parametrize("name", ["no_alias", "base_alias"])
def test_the_default_base_is_witnessed_with_or_without_an_alias(name: str) -> None:
    members = _members(_probe(name))
    assert list(members) == ["lib::algo::v1::descriptor"]
    assert any(_SET_COUNT in m for m in members["lib::algo::v1::descriptor"])


def _without_default_arguments(recorded: dict[str, Any]) -> dict[str, Any]:
    """Drop the type of every default argument, as an older clang omits it."""

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if str(node.get("kind", "")).startswith("Template") and (
                default := node.get("defaultArg")
            ):
                default.pop("type", None)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(recorded)
    return recorded


def test_only_the_sole_specialization_rule_resolves_an_unread_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from abicheck.extract.headers.clang import template_base_probe

    unread = _without_default_arguments(_probe("no_alias"))
    assert _members(unread) == _members(_probe("base_alias"))
    monkeypatch.setattr(template_base_probe, "_sole_specialization", lambda *_: None)
    assert _members(unread) == {}
    assert _members(_probe("base_alias")) != {}


def test_the_default_argument_selects_the_base_beside_a_sibling() -> None:
    # The sibling is over ``isolated``; the default is ``clustering``.
    assert _members(_sibling(_probe("no_alias"))) == _members(_probe("base_alias"))


def test_a_sibling_specialization_selects_no_base_for_an_unread_default() -> None:
    assert _members(_sibling(_without_default_arguments(_probe("no_alias")))) == {}


def _without_canonical_base_spelling(recorded: dict[str, Any]) -> dict[str, Any]:
    """Drop clang's canonical spelling of every base, as an older clang omits it."""

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for base in node.get("bases", ()) or ():
                if isinstance(base, dict):
                    base.get("type", {}).pop("desugaredQualType", None)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(recorded)
    return recorded


def test_an_unspelled_default_base_is_not_guessed() -> None:
    # Without a canonical spelling there is no family to look up, so the
    # sole-specialization rule must not fire and nothing is witnessed.
    assert _members(_without_canonical_base_spelling(_probe("no_alias"))) == {}
