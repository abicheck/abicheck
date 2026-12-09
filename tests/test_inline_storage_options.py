"""Validate the distinct ELF and loader minima for GCC inline storage."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.inline_storage_options import INLINE, STATIC, minimum_cover
from abiforge.run.inline_storage_options import replay


def test_inline_storage_requires_nine_joint_and_three_loader_representatives():
    full, clients = minimum_cover(), minimum_cover(clients_only=True)
    assert len(full) == 32
    assert Counter(p.exports() for p in full) == {
        (False, "absent", "absent"): 16,
        (False, "weak", "default"): 2,
        (False, "unique", "default"): 2,
        (True, "weak", "default"): 2,
        (True, "unique", "default"): 2,
        (False, "weak", "protected"): 2,
        (False, "unique", "protected"): 2,
        (True, "weak", "protected"): 2,
        (True, "unique", "protected"): 2,
    }
    assert Counter(p.shares_storage() for p in clients) == {
        (True, True): 4,
        (False, True): 4,
        (False, False): 24,
    }
    assert len(set(full.values())) == 9
    assert len(set(clients.values())) == 3
    assert set(clients.values()) <= set(full.values())
    assert all(p.exports() == rep.exports() for p, rep in full.items())
    assert all(p.shares_storage() == rep.shares_storage() for p, rep in clients.items())


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_inline_storage_compact_matches_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != (
        "Linux",
        "x86_64",
    ) or platform.libc_ver()[0] != "glibc":
        pytest.skip("requires x86-64 Linux with glibc")
    if not which("g++") or not which("nm"):
        pytest.skip("requires GCC and GNU nm")
    ref_dir, compact_dir = tmp_path / "full", tmp_path / "compact"
    full, compact = replay(ref_dir), replay(compact_dir, compact=True)
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 32 and len(compact["rows"]) == 9
    assert len(list(ref_dir.glob("*/libinline_probe.so"))) == 33
    assert len(list(compact_dir.glob("*/libinline_probe.so"))) == 10
    certificate = full["certificate"]
    for name, rep in certificate["profile_to_representative"].items():
        row = full["rows"][name]
        assert {k: v for k, v in row.items() if k != "flags"} == {
            k: v for k, v in compact["rows"][rep].items() if k != "flags"
        }, name
        client_rep = certificate["profile_to_client_representative"][name]
        assert row["sharing"] == compact["rows"][client_rep]["sharing"], name

    inline_hidden = compact["rows"]["default-inlines1-unique1-O0"]
    assert INLINE not in inline_hidden["exports"]
    assert inline_hidden["exports"][STATIC] == ("u", "STV_DEFAULT")
    assert inline_hidden["sharing"] == {"local": True, "global": True}
    weak = compact["rows"]["default-inlines1-unique0-O0"]
    assert weak["exports"][STATIC] == ("V", "STV_DEFAULT")
    assert weak["sharing"] == {"local": False, "global": True}
    assert ("SYMBOL_BINDING_LOST_UNIQUE", STATIC, "COMPATIBLE_WITH_RISK") in weak[
        "findings"
    ]
    hidden = compact["rows"]["hidden-inlines0-unique0-O0"]
    assert STATIC not in hidden["exports"]
    assert hidden["sharing"] == {"local": False, "global": False}
    assert ("VAR_REMOVED_ELF_ONLY", STATIC, "BREAKING") in hidden["findings"]
    protected = compact["rows"]["protected-inlines0-unique1-O0"]
    assert protected["exports"][STATIC] == ("u", "STV_PROTECTED")
    assert protected["sharing"] == {"local": False, "global": False}
    assert (
        "PROTECTED_VISIBILITY_CHANGED",
        STATIC,
        "COMPATIBLE_WITH_RISK",
    ) in protected["findings"]
