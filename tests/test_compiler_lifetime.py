"""Compare the full lifetime reference against independently built representatives."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_lifetime import (
    CXA_ATEXIT,
    DESTRUCTOR_EXPORTS,
    GUARD_IMPORTS,
    NO_CXA_ATEXIT,
    NO_EXCEPTION_PTR,
    NO_THREADSAFE,
    THREADSAFE,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lifetime import replay


def test_lifetime_model_preserves_guard_order_and_visibility_when_observable():
    cover = minimum_cover()
    assert len(cover) == 250 and len(set(cover.values())) == 12
    assert Profile(True, (NO_THREADSAFE, THREADSAFE), (), ()).uses_guards
    assert not Profile(True, (THREADSAFE, NO_THREADSAFE), (), ()).uses_guards
    public = Profile(True, (), (CXA_ATEXIT, NO_CXA_ATEXIT), ())
    hidden = Profile(False, (), (CXA_ATEXIT, NO_CXA_ATEXIT), ())
    assert cover[public] == cover[hidden]
    assert cover[Profile(True, (), (), ())] != cover[Profile(False, (), (), ())]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_lifetime_reference_matches_frozen_clients_and_compact_schedule(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact schedule", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"]
    assert full["controls"]["legacy_public"]["exit"] == 49
    assert full["controls"]["legacy_hidden"]["exit"] == 127
    assert (len(full["rows"]), len(compact["rows"])) == (250, 12)
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
    observations = [row["observation"] for row in full["rows"].values()]
    assert Counter(row["lifecycle_exit"] for row in observations) == {47: 100, 48: 150}
    assert Counter(row["legacy"]["exit"] for row in observations) == {49: 75, 127: 175}

    public = full["rows"]["public--default--default--default"]["observation"]
    assert set(DESTRUCTOR_EXPORTS) <= set(public["artifact"]["exports"])
    assert set(GUARD_IMPORTS) <= set(public["artifact"]["object_imports"])
    assert "__cxa_atexit" in public["artifact"]["object_imports"]
    assert public["checker"]["public"]["verdict"] == "NO_CHANGE"

    disabled = Profile(True, (NO_THREADSAFE,), (NO_CXA_ATEXIT,), (NO_EXCEPTION_PTR,))
    replacement = full["rows"][disabled.name]["observation"]
    assert replacement["artifact"]["object_imports"] == ["atexit"]
    assert replacement["artifact"]["runtime_imports"] == ["__cxa_atexit@GLIBC_2.2.5"]
    assert replacement["legacy"]["undefined_symbol"] in DESTRUCTOR_EXPORTS
    assert replacement["checker"]["public"]["verdict"] == "BREAKING"
    assert ("SYMBOL_VERSION_REQUIRED_REMOVED", "CXXABI_1.3.1") in replacement[
        "checker"
    ]["public"]["findings"]
    assert replacement["checker"]["hidden"]["verdict"] == "COMPATIBLE"
