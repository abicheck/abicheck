# SPDX-License-Identifier: Apache-2.0
"""Selector classes against oracles that do not use the generator.

The oracles know the dependencies as plain sets and simulate every change.
They never look for irreducible classes or solve a cover.
"""

from __future__ import annotations

import csv
import random
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import replace
from itertools import chain, combinations
from pathlib import Path

import pytest

from abiforge.model import c_protocol_classes as generator
from abiforge.model.c_protocols import (
    PROTOCOLS,
    Argument,
    Protocol,
    Record,
    Selector,
    Site,
    Unknown,
)

Sets = dict[str, frozenset[str]]
Profiles = dict[str, tuple[bool, ...]]

FLOCK_INPUT = {
    "fetch",
    "flock.l_type",
    "flock.l_whence",
    "flock.l_start",
    "flock.l_len",
}
FLOCK = FLOCK_INPUT | {"flock.l_pid"}
OWNER = {"fetch", "f_owner_ex.type", "f_owner_ex.pid"}

# Transcribed by hand from the manual pages and the cited sources, in the
# order of the first member of each class.
EXPECTED: dict[str, list[tuple[str, set[str]]]] = {
    "fcntl": [
        (
            "F_GETFD F_GETFL F_GETOWN F_GETSIG F_GETLEASE F_GETPIPE_SZ F_GET_SEALS",
            set(),
        ),
        (
            "F_DUPFD F_DUPFD_CLOEXEC F_SETFD F_SETFL F_SETOWN F_SETSIG F_SETLEASE "
            "F_NOTIFY F_SETPIPE_SZ F_ADD_SEALS",
            {"fetch"},
        ),
        ("F_SETLK F_SETLKW", FLOCK_INPUT),
        ("F_GETLK F_OFD_GETLK F_OFD_SETLK F_OFD_SETLKW", FLOCK),
        ("F_SETOWN_EX F_GETOWN_EX", OWNER),
        ("F_GET_RW_HINT", {"fetch", "pointee@F_GET_RW_HINT"}),
        ("F_SET_RW_HINT", {"fetch", "pointee@F_SET_RW_HINT"}),
    ],
    "setsockopt": [
        (
            "SO_REUSEADDR SO_KEEPALIVE SO_BROADCAST SO_RCVBUF SO_SNDBUF SO_PRIORITY "
            "SO_OOBINLINE SO_DONTROUTE SO_REUSEPORT SO_RCVLOWAT SO_TIMESTAMP",
            {"pointee@SOL_SOCKET"},
        ),
        ("SO_LINGER", {"linger.l_onoff", "linger.l_linger"}),
        ("SO_RCVTIMEO SO_SNDTIMEO", {"timeval.tv_sec", "timeval.tv_usec"}),
        (
            "TCP_NODELAY TCP_KEEPIDLE TCP_KEEPINTVL TCP_KEEPCNT TCP_SYNCNT "
            "TCP_USER_TIMEOUT TCP_LINGER2 TCP_DEFER_ACCEPT",
            {"pointee@IPPROTO_TCP"},
        ),
        ("TCP_CONGESTION", {"tcp_congestion.name"}),
        (
            "IP_TTL IP_TOS IP_MTU_DISCOVER IP_RECVTTL IP_PKTINFO IP_RECVERR "
            "IP_MULTICAST_TTL IP_MULTICAST_LOOP IP_FREEBIND IP_RECVTOS",
            {"pointee@IPPROTO_IP"},
        ),
    ],
    "prctl": [
        ("PR_GET_DUMPABLE PR_GET_KEEPCAPS PR_GET_TIMERSLACK", set()),
        (
            "PR_SET_PDEATHSIG PR_SET_DUMPABLE PR_SET_KEEPCAPS PR_SET_TIMERSLACK "
            "PR_SET_CHILD_SUBREAPER PR_SET_NO_NEW_PRIVS PR_GET_NO_NEW_PRIVS",
            {"fetch"},
        ),
        ("PR_SET_NAME PR_GET_NAME", {"fetch", "comm.name"}),
        ("PR_GET_PDEATHSIG", {"fetch", "pointee@PR_GET_PDEATHSIG"}),
        ("PR_GET_CHILD_SUBREAPER", {"fetch", "pointee@PR_GET_CHILD_SUBREAPER"}),
        ("PR_GET_TSC", {"fetch", "pointee@PR_GET_TSC"}),
    ],
}
MINIMA = {
    ("fcntl", "observations"): 6,
    ("fcntl", "detection"): 4,
    ("fcntl", "builds"): 10,
    ("setsockopt", "observations"): 6,
    ("setsockopt", "detection"): 6,
    ("setsockopt", "builds"): 8,
    ("prctl", "observations"): 5,
    ("prctl", "detection"): 4,
    ("prctl", "builds"): 5,
}
UNKNOWN = {
    "fcntl": {"F_GET_FILE_RW_HINT", "F_SET_FILE_RW_HINT"},
    "setsockopt": {
        "IP_ADD_MEMBERSHIP",
        "IP_DROP_MEMBERSHIP",
        "IP_MULTICAST_IF",
        "SO_ATTACH_FILTER",
    },
    "prctl": {"PR_SET_MM", "PR_SET_SECCOMP"},
}


# --- oracle ----------------------------------------------------------------


def _powerset(items: Iterable[str]) -> list[frozenset[str]]:
    pool = sorted(items)
    sizes = (combinations(pool, size) for size in range(len(pool) + 1))
    return [frozenset(chosen) for chosen in chain.from_iterable(sizes)]


def _profiles(sets: Sets) -> Profiles:
    """The outcome of every selector under every possible change."""
    changes = _powerset(frozenset().union(*sets.values()))
    return {
        name: tuple(not needed.isdisjoint(change) for change in changes)
        for name, needed in sets.items()
    }


def _determines(profiles: Profiles, chosen: Iterable[str]) -> bool:
    """Changes that look the same through ``chosen`` have the same outcomes."""
    worlds = list(zip(*profiles.values(), strict=True))
    views = list(zip(*(profiles[name] for name in chosen), strict=True))
    seen: dict[tuple[bool, ...], tuple[bool, ...]] = {}
    return all(
        seen.setdefault(view, full) == full
        for view, full in zip(views or [()] * len(worlds), worlds, strict=True)
    )


def _notices(profiles: Profiles, chosen: Iterable[str]) -> bool:
    """Every change that breaks some call breaks a chosen call."""
    worlds = zip(*profiles.values(), strict=True)
    chosen = list(chosen)
    return all(
        any(profiles[name][index] for name in chosen) == any(world)
        for index, world in enumerate(worlds)
    )


ORACLES: dict[str, Callable[[Profiles, Iterable[str]], bool]] = {
    "observations": _determines,
    "detection": _notices,
}


def _first_minimum(
    profiles: Profiles,
    sufficient: Callable[[Profiles, Iterable[str]], bool],
    candidates: list[str],
) -> tuple[str, ...]:
    for size in range(len(candidates) + 1):
        for chosen in combinations(candidates, size):
            if sufficient(profiles, chosen):
                return chosen
    raise AssertionError("the full schedule is sufficient")


def _expected(name: str) -> Sets:
    return {
        selector: frozenset(needed)
        for members, needed in EXPECTED[name]
        for selector in members.split()
    }


def _synthetic(sets: Sets) -> Protocol:
    """One record can express any family of dependency sets."""
    names = tuple(sorted(frozenset().union(*sets.values())))
    return Protocol(
        name="synthetic",
        symbol="f",
        prototype="int f(int, const void *)",
        headers=(),
        selectors=tuple(
            Selector(
                name,
                (name,),
                Argument("record", "struct t *", "t") if needed else Argument("none"),
                tuple(sorted(needed)),
                (),
                "",
                "test",
            )
            for name, needed in sets.items()
        ),
        unknown=(),
        atoms=tuple(f"t.{name}" for name in names),
        sources=("test",),
        records=(Record("t", names, "test"),),
        passing="test",
        admissible="test",
        observable="test",
    )


# --- real protocols --------------------------------------------------------


@pytest.mark.parametrize("name", PROTOCOLS)
def test_derived_classes_match_transcription(name):
    protocol = PROTOCOLS[name]
    assert generator.dependencies(protocol) == _expected(name)
    actual = [
        (c.id, c.members, c.atoms, c.representative)
        for c in generator.partition(protocol).classes
    ]
    assert actual == [
        (index, tuple(members.split()), needed, members.split()[0])
        for index, (members, needed) in enumerate(EXPECTED[name])
    ]


@pytest.mark.parametrize("name", PROTOCOLS)
def test_classes_are_exactly_equal_outcomes_over_all_changes(name):
    profiles = _profiles(_expected(name))
    of = {
        member: c.id
        for c in generator.partition(PROTOCOLS[name]).classes
        for member in c.members
    }
    for left, right in combinations(profiles, 2):
        assert (profiles[left] == profiles[right]) == (of[left] == of[right])


@pytest.mark.parametrize(("name", "objective"), MINIMA)
def test_real_minima(name, objective):
    plan = generator.schedule(PROTOCOLS[name], objective)
    size = MINIMA[name, objective]
    assert (plan.minimum, len(plan.selectors), plan.certified) == (size, size, True)
    if objective == "builds":
        assert plan.selectors == PROTOCOLS[name].atoms
        return
    # Smaller schedules are enumerated over one member of each distinct row of
    # the simulation; the other members have identical rows.
    profiles = _profiles(_expected(name))
    distinct: dict[tuple[bool, ...], str] = {}
    for selector, row in profiles.items():
        distinct.setdefault(row, selector)
    assert plan.selectors == _first_minimum(
        profiles, ORACLES[objective], list(distinct.values())
    )


@pytest.mark.parametrize("name", PROTOCOLS)
def test_any_class_member_can_represent_its_class(name):
    profiles = _profiles(_expected(name))
    classes = generator.partition(PROTOCOLS[name]).classes
    chosen = generator.schedule(PROTOCOLS[name], "observations").selectors
    last = [c.members[-1] for c in classes if c.representative in chosen]
    assert _determines(profiles, last)


@pytest.mark.parametrize("name", PROTOCOLS)
def test_predicted_matches_simulation(name):
    protocol, sets = PROTOCOLS[name], _expected(name)
    for change in _powerset(protocol.atoms):
        assert generator.predicted(protocol, change) == {
            selector: bool(needed & change) for selector, needed in sets.items()
        }
    with pytest.raises(ValueError, match="unknown atoms"):
        generator.predicted(protocol, frozenset({"absent"}))


@pytest.mark.parametrize("name", PROTOCOLS)
def test_unknown_selectors_get_no_class_and_no_prediction(name):
    protocol = PROTOCOLS[name]
    assert {u.name for u in protocol.unknown} == UNKNOWN[name]
    assert all(u.reason and u.source for u in protocol.unknown)
    for model in generator.CHANGE_MODELS:
        known = {
            member
            for c in generator.partition(protocol, model).classes
            for member in c.members
        }
        assert known == {s.name for s in protocol.selectors}
        assert not known & UNKNOWN[name]
        for objective in ("observations", "detection"):
            plan = generator.schedule(protocol, objective, model)
            assert not set(plan.selectors) & UNKNOWN[name]
    assert not generator.predicted(protocol, frozenset()).keys() & UNKNOWN[name]


@pytest.mark.parametrize("name", PROTOCOLS)
def test_per_selector_changes_allow_no_reduction(name):
    protocol = PROTOCOLS[name]
    names = tuple(s.name for s in protocol.selectors)
    classes = generator.partition(protocol, "per_selector").classes
    assert [c.members for c in classes] == [(n,) for n in names]
    for objective in generator.OBJECTIVES:
        plan = generator.schedule(protocol, objective, "per_selector")
        assert (plan.selectors, plan.certified) == (names, True)
    # If the handler of an omitted selector changes, no other call shows it.
    for omitted in names:
        outcome = generator.predicted(protocol, frozenset({omitted}), "per_selector")
        assert [n for n, broken in outcome.items() if broken] == [omitted]


@pytest.mark.parametrize("name", PROTOCOLS)
def test_every_claim_has_a_source(name):
    protocol = PROTOCOLS[name]
    for fact in (*protocol.selectors, *protocol.unknown, *protocol.records):
        assert fact.source.startswith(("man ", "Linux "))
    for site in protocol.sites:
        assert site.source.startswith(("glibc ", "Linux "))


# --- wrong merges ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "key", "pair"),
    [
        ("fcntl", "register_and_size", ("F_SETOWN_EX", "F_GET_RW_HINT")),
        ("setsockopt", "last_key_number", ("SO_LINGER", "TCP_CONGESTION")),
        ("setsockopt", "register_and_size", ("SO_REUSEADDR", "TCP_NODELAY")),
        ("prctl", "c_type", ("PR_GET_PDEATHSIG", "PR_GET_TSC")),
    ],
)
def test_wrong_merges_are_refuted(name, key, pair):
    protocol, sets = PROTOCOLS[name], _expected(name)
    found = {(s, t): change for s, t, change in generator.refutations(protocol, key)}
    assert pair in found
    first = generator.refute_merge(protocol, key)
    assert first is not None and first[:2] == next(iter(found))
    for (left, right), change in found.items():
        assert bool(sets[left] & change) != bool(sets[right] & change)


@pytest.mark.parametrize("name", PROTOCOLS)
def test_correct_key_is_not_refuted(name):
    sets = _expected(name)
    assert generator.refute_merge(PROTOCOLS[name], lambda s: sets[s.name]) is None


@pytest.mark.parametrize("name", PROTOCOLS)
def test_descriptive_facts_do_not_affect_classes(name):
    protocol = PROTOCOLS[name]
    blind = replace(
        protocol,
        selectors=tuple(
            replace(
                s,
                number=0,
                argument=replace(s.argument, ctype="x", size=1, register="y"),
            )
            for s in protocol.selectors
        ),
    )
    assert generator.partition(blind) == generator.partition(protocol)


# --- synthetic protocols ---------------------------------------------------


def _check_against_oracle(sets: Sets) -> None:
    protocol = _synthetic(sets)
    profiles = _profiles(sets)
    of = {
        member: c.id
        for c in generator.partition(protocol).classes
        for member in c.members
    }
    assert set(of) == set(sets)
    for left, right in combinations(sets, 2):
        assert (profiles[left] == profiles[right]) == (of[left] == of[right])
    for objective, sufficient in ORACLES.items():
        plan = generator.schedule(protocol, objective)
        assert plan.selectors == _first_minimum(profiles, sufficient, list(sets))
        assert plan.minimum == len(plan.selectors)
    detection = generator.schedule(protocol, "detection")
    packing = {atom.removeprefix("t.") for atom in detection.certificate}
    packings = [
        chosen
        for chosen in _powerset(frozenset().union(*sets.values()))
        if all(len(needed & chosen) <= 1 for needed in sets.values())
    ]
    assert packing in packings
    assert len(packing) == max(map(len, packings))
    assert detection.certified == (len(packing) == detection.minimum)


def test_random_protocols_match_exhaustive_search():
    rng = random.Random(20260)
    for _ in range(150):
        pool = "abcde"[: rng.randint(1, 5)]
        _check_against_oracle(
            {
                f"s{i}": frozenset(a for a in pool if rng.random() < 0.45)
                for i in range(rng.randint(1, 6))
            }
        )


def test_dependent_classes_need_fewer_observations_than_classes():
    sets = {"a": frozenset("x"), "b": frozenset("y"), "ab": frozenset("xy")}
    _check_against_oracle(sets)
    protocol = _synthetic(sets)
    assert len(generator.partition(protocol).classes) == 3
    assert generator.schedule(protocol, "observations").selectors == ("a", "b")
    assert generator.schedule(protocol, "detection").selectors == ("ab",)


def test_cover_without_matching_packing_is_not_certified():
    sets = {"p": frozenset("xy"), "q": frozenset("yz"), "r": frozenset("xz")}
    _check_against_oracle(sets)
    plan = generator.schedule(_synthetic(sets), "detection")
    assert (plan.selectors, plan.certified) == (("p", "q"), False)
    assert len(plan.certificate) == 1


def test_single_atom_builds_are_the_only_minimum_identifying_plan():
    protocol = _synthetic({"a": frozenset("xy"), "b": frozenset("yz")})
    worlds = _powerset(protocol.atoms)
    possible = [change for change in worlds if change]

    def identifies(plan: Iterable[frozenset[str]]) -> bool:
        plan = list(plan)
        views = {tuple(bool(d & change) for change in plan) for d in worlds}
        return len(views) == len(worlds)

    found = [
        set(plan)
        for size in range(4)
        for plan in combinations(possible, size)
        if identifies(plan)
    ]
    assert found == [set(generator.builds(protocol))]


def test_fetch_is_shared_only_with_a_documented_site():
    selectors = tuple(
        Selector(n, (n,), Argument("scalar", "int"), (), (), "", "test") for n in "ab"
    )
    base = Protocol(
        name="v",
        symbol="v",
        prototype="int v(int, ...)",
        headers=(),
        selectors=selectors,
        unknown=(),
        atoms=("fetch@a", "fetch@b"),
        sources=("test",),
        passing="test",
        admissible="test",
        observable="test",
    )
    assert len(generator.partition(base).classes) == 2
    shared = replace(base, atoms=("fetch",), sites=(Site("fetch", "test"),))
    assert len(generator.partition(shared).classes) == 1


# --- invalid contracts -----------------------------------------------------


def _edit_first(protocol: Protocol, **changes: object) -> Protocol:
    first, *rest = protocol.selectors
    return replace(protocol, selectors=(replace(first, **changes), *rest))


BASE = _synthetic({"a": frozenset("xy"), "b": frozenset("y")})
_POINTEE = Argument("pointee")
INVALID = {
    "field": (_edit_first(BASE, reads=("x", "missing")), "unknown field"),
    "pointee-field": (_edit_first(BASE, argument=_POINTEE), "unknown field"),
    "no-access": (_edit_first(BASE, reads=()), "no documented reads or writes"),
    "selector": (_edit_first(BASE, name="b"), "duplicate selector"),
    "key": (_edit_first(BASE, key=("b",)), "duplicate key"),
    "source": (_edit_first(BASE, source=""), "no source"),
    "record-site": (_edit_first(BASE, site="s"), "undocumented shared site"),
    "pointee-site": (
        _edit_first(BASE, argument=_POINTEE, reads=("value",), site="s"),
        "undocumented shared site",
    ),
    "no-pointer": (_edit_first(BASE, argument=Argument("none")), "without a pointer"),
    "kind": (_edit_first(BASE, argument=Argument("other")), "unknown argument kind"),
    "record": (
        _edit_first(BASE, argument=Argument("record", record="u")),
        "unknown record",
    ),
    "unused-atom": (replace(BASE, atoms=(*BASE.atoms, "t.z")), "disagree"),
    "undeclared-atom": (replace(BASE, atoms=BASE.atoms[:1]), "disagree"),
    "atom": (replace(BASE, atoms=(*BASE.atoms, "t.x")), "duplicate atom"),
    "records": (replace(BASE, records=BASE.records * 2), "duplicate record"),
    "sites": (replace(BASE, sites=(Site("s", "test"),) * 2), "duplicate site"),
    "site-source": (replace(BASE, sites=(Site("s", ""),)), "no source"),
    "known-unknown": (
        replace(BASE, unknown=(Unknown("a", "r", "test"),)),
        "duplicate selector",
    ),
    "unknown-source": (replace(BASE, unknown=(Unknown("c", "r", ""),)), "no source"),
    "empty": (replace(BASE, selectors=()), "no selectors"),
    "passing": (replace(BASE, passing=""), "no passing statement"),
    "admissible": (replace(BASE, admissible=" "), "no admissible statement"),
    "observable": (replace(BASE, observable=""), "no observable statement"),
}


@pytest.mark.parametrize("case", INVALID)
def test_invalid_contracts_raise(case):
    protocol, message = INVALID[case]
    generator.partition(BASE)
    for model in generator.CHANGE_MODELS:
        with pytest.raises(ValueError, match=message):
            generator.partition(protocol, model)


def test_unknown_model_and_objective_raise():
    with pytest.raises(ValueError, match="change model"):
        generator.partition(BASE, "other")
    with pytest.raises(ValueError, match="objective"):
        generator.schedule(BASE, "other")


# --- Lean interchange ------------------------------------------------------


def test_generated_lean_tables_are_current():
    text = generator.TABLES_LEAN.read_text(encoding="utf-8")
    assert text == generator.lean_tables()


def test_committed_lean_exports_match():
    generator.verify_lean()


def _write(path: Path, header: tuple[str, ...], rows: list[tuple[str, ...]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows([header, *rows])
    return path


@pytest.mark.parametrize("table", ["classes", "minima"])
def test_verify_lean_rejects_every_kind_of_difference(tmp_path, table):
    tables = {
        "classes": (generator.CLASSES_HEADER, generator.class_rows()),
        "minima": (generator.MINIMA_HEADER, generator.minima_rows()),
    }
    paths = {
        name: _write(tmp_path / f"{name}.csv", header, rows)
        for name, (header, rows) in tables.items()
    }
    generator.verify_lean(paths["classes"], paths["minima"])

    header, rows = tables[table]
    cases = [
        (header[:-1], rows, "unexpected header"),
        (header, [*rows, rows[-1]], "duplicate row"),
        (header, rows[:-1], "missing rows"),
        (header, [], "missing rows"),
        (header, [*rows, ("other", *rows[0][1:])], "unexpected row"),
        (header, [rows[1], rows[0], *rows[2:]], "out of order"),
    ]
    for column in range(len(header)):
        altered = (*rows[0][:column], rows[0][column] + "9", *rows[0][column + 1 :])
        message = "unexpected row" if column < 3 else "is not Python"
        cases.append((header, [altered, *rows[1:]], message))
    for changed_header, changed_rows, message in cases:
        _write(paths[table], changed_header, changed_rows)
        with pytest.raises(ValueError, match=message):
            generator.verify_lean(paths["classes"], paths["minima"])


def test_output_is_deterministic_and_needs_no_compiler_or_checker():
    code = (
        "import sys; from abiforge.model import c_protocol_classes as g; "
        "sys.stdout.write(g.lean_tables() + repr(g.class_rows() + g.minima_rows())); "
        "assert not [m for m in sys.modules if m.split('.')[0] == 'abicheck' "
        "or m.startswith(('abiforge.run', 'abiforge.checkers'))]"
    )
    root = Path(__file__).resolve().parents[1]
    outputs = {
        subprocess.run(
            [sys.executable, "-c", code],
            env={"PYTHONHASHSEED": seed, "PYTHONPATH": str(root), "PATH": ""},
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for seed in ("0", "1", "2")
    }
    assert len(outputs) == 1


def test_command_line(capsys):
    assert generator.main(["--lean"]) == 0
    assert capsys.readouterr().out == generator.lean_tables()
    assert generator.main([]) == 0
    assert capsys.readouterr().out.startswith(",".join(generator.MINIMA_HEADER))
    assert generator.main(["--other"]) == 2
