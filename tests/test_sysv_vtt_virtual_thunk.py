# SPDX-License-Identifier: Apache-2.0
"""Joint VTT, virtual base and receiver-adjustment replay."""

import shutil

import pytest

from tests.test_vtt_entry_targets_elf import (
    SRC,
    VTT,
    _compare,
    _retarget_asm,
    _run,
    _run_client,
    _vtt_findings,
    pytestmark as vtt_marks,
)

pytestmark = vtt_marks


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_vtt_virtual_thunk_receiver(tmp_path, compiler):
    """Measure the receiver itself, independent of the phase method's result."""
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} unavailable")
    provider = tmp_path / "provider.cc"
    provider.write_text(
        """
#include "api.hpp"
static Probe observer;
static void *seen;
extern "C" void *receiver() { return seen; }
int V::phase() { seen = this; return 0; }
int L::phase() { seen = this; return 0; }
int D::phase() { seen = this; return 0; }
int R::right() { return 0; }
L::L() { observer(this, static_cast<V*>(this)); }
extern "C" L* create(Probe callback) {
    observer = callback;
    static D d;
    return &d;
}
extern "C" V* as_v(L* p) { return static_cast<V*>(p); }
""",
        encoding="utf-8",
    )
    assembly = tmp_path / "provider.s"
    _run(
        [
            compiler,
            "-std=c++17",
            "-O0",
            "-fPIC",
            "-I",
            SRC,
            "-S",
            provider,
            "-o",
            assembly,
        ]
    )
    # V-in-L-in-D has a negative vcall offset at address point minus 24.
    table = assembly.read_text(encoding="utf-8").split("\n_ZTC1D0_1L:\n")[1]
    entries = [
        line.split()[1]
        for line in table.splitlines()
        if line.strip().startswith(".quad")
    ][:8]
    assert entries[4] == "-16" and entries[7] == "_ZTv0_n24_N1L5phaseEv"
    libraries = []
    for mode in ("old", "control", "new"):
        directory = tmp_path / mode
        directory.mkdir()
        lib = directory / "libp.so"
        if mode == "new":
            _retarget_asm(assembly)
        link = ["-Wl,-Bsymbolic"] if mode == "control" else []
        _run([compiler, "-shared", assembly, *link, "-o", lib])
        libraries.append(lib)
    old, control, new = libraries
    assert old.read_bytes() != control.read_bytes()
    caller = tmp_path / "caller.cc"
    caller.write_text(
        """
#include "api.hpp"
#include <cstdint>
#include <cstdio>
extern "C" void *receiver();
static void observe(L *left, V *root) {
    root->phase();
    std::printf("%ld,%ld,", (long)((uintptr_t)root - (uintptr_t)left),
                (long)((uintptr_t)receiver() - (uintptr_t)left));
}
int main() {
    L *left = create(observe);
    as_v(left)->phase();
    std::printf("%ld\\n",(long)((uintptr_t)receiver() - (uintptr_t)left));
}
""",
        encoding="utf-8",
    )
    client = tmp_path / "client"
    _run(
        [
            compiler,
            "-std=c++17",
            "-O0",
            "-I",
            SRC,
            caller,
            "-L",
            old.parent,
            "-lp",
            "-o",
            client,
        ]
    )
    assert [_run_client(client, lib) for lib in libraries] == [
        "16,0,0",
        "16,0,0",
        "16,16,0",
    ]
    targets = {
        old: ("_ZTC1D0_1L+56", "construction vtable for L-in-D (_ZTC1D0_1L) + 56"),
        new: ("_ZTV1V+16", "vtable for V (_ZTV1V) + 16"),
    }
    for left, right in ((old, control), (old, new), (new, old)):
        code, report = _compare(
            left, right, right.parent / "report.json", "--depth", "binary"
        )
        assert (code == 4) == (right != control)
        assert (report["verdict"] == "BREAKING") == (right != control)
        if right == control:
            assert not _vtt_findings(report)
            continue
        (finding,) = _vtt_findings(report)
        assert (finding["symbol"], finding["old_value"], finding["new_value"]) == (
            VTT,
            targets[left][0],
            targets[right][0],
        )
        assert finding["description"] == (
            "VTT entry changed for 'D': entry 2 (byte offset 16) now points to "
            f"{targets[right][1]} instead of {targets[left][1]}. The VTT size is unchanged. "
            "This entry supplies a vtable address point during construction or destruction"
        )
