# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Generate Linux PI/UR plugin inventory edits and check the exact SYCL rows.

python -m abiforge.run.sycl_plugins OUT
The CLI builds synthetic plugin exports with a C compiler. The SYCL lane
also uses the runtime switch oracle with real DPC++ and AdaptiveCpp libraries.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from abiforge.checkers import abicheck_cli
from abiforge.run.sycl_toolchains import ACPP, ICPX

_PI = ("piPluginInit", "piextDeviceSelect")
_UR = ("urGetAdapterProcAddrTable", "urGetDeviceProcAddrTable")
_LOOKUP = """import ctypes, sys
so = ctypes.CDLL(sys.argv[1])
for name in sys.argv[2:]:
    assert getattr(so, name)() == 7
"""


def build(library: Path, exports: tuple[str, ...]) -> None:
    source = "\n".join(f"int {name}(void) {{ return 7; }}" for name in exports)
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(library)],
        input=source,
        text=True,
        check=True,
    )
    # Resolve names in a fresh process (dlopen caches handles by path).
    subprocess.run([sys.executable, "-c", _LOOKUP, str(library), *exports], check=True)


def dump(binary: Path, target: Path) -> None:
    # Ambient plugin directories can add unrelated adapters to this fixture.
    env = os.environ.copy()
    env.pop("SYCL_PI_PLUGINS_DIR", None)
    env.pop("SYCL_UR_ADAPTERS_DIR", None)
    env["ABICHECK_PERSISTENT_CACHE"] = "1"  # a hit must refresh the inventory
    subprocess.run(
        [*abicheck_cli.ABICHECK, "dump", str(binary), "-o", str(target)],
        env=env,
        check=True,
    )


def compare(
    out: Path, stem: str, before: Path, after: Path, expected: list[str]
) -> dict:
    target = out / f"{stem}.json"
    target.unlink(missing_ok=True)
    check = abicheck_cli.run(before, after, out, headers=None, stem=stem)
    if check.steps[-1].exit not in abicheck_cli.ANSWER_EXITS:
        raise RuntimeError(check.steps[-1].stderr_tail)
    report = abicheck_cli.parse(target.read_text())
    actual = sorted(
        c["kind"] for c in report["changes"] if c["kind"].startswith("sycl_")
    )
    return {
        "expected": sorted(expected),
        "actual": actual,
        "matches": actual == sorted(expected),
    }


RUNTIME_SWITCH_KINDS = frozenset(
    {"sycl_implementation_changed", "sycl_image_target_removed"}
)
UR_ADAPTER_LIBRARIES = (
    "libur_adapter_level_zero.so.0",
    "libur_adapter_level_zero_v2.so.0",
)
_UR_ADAPTER_LOOKUP = """import ctypes, sys
for name in sys.argv[1:]:
    assert ctypes.CDLL(name).urGetAdapterProcAddrTable
"""
# UR 0.12 defines seven entries in ur_adapter_dditable_t. The first entry is
# urAdapterGet, which triggers the backend driver's dlopen.
_LEVEL_ZERO_DRIVER_LOOKUP = """import ctypes as c
import sys

adapter = c.CDLL(sys.argv[1])
entries = (c.c_void_p * 7)()
get_table = adapter.urGetAdapterProcAddrTable
get_table.argtypes = (c.c_uint32, c.c_void_p)
get_table.restype = c.c_int
assert get_table(12, entries) == 0
get_adapter = c.CFUNCTYPE(c.c_int, c.c_uint32, c.POINTER(c.c_void_p), c.POINTER(c.c_uint32))(entries[0])
get_adapter(1, c.byref(c.c_void_p()), c.byref(c.c_uint32()))
"""
_RUNTIME_SWITCH_PRODUCER = """#include <sycl/sycl.hpp>

extern "C" int runtime_sample(int input) {
    sycl::queue q;
    int *result = sycl::malloc_shared<int>(1, q);
    q.single_task([=] { *result = input + 7; }).wait_and_throw();
    int value = *result;
    sycl::free(result, q);
    return value;
}
"""
_RUNTIME_SWITCH_CONSUMER = r"""#include <stdio.h>

extern int runtime_sample(int);
int main(void) {
    int result = runtime_sample(4);
    printf("%d\n", result);
    return result != 11;
}
"""


def compare_runtime_switch(out: Path) -> dict:
    """Run one frozen C client with DPC++ and AdaptiveCpp provider libraries."""
    out = out.resolve()
    producer = out / "provider.cpp"
    producer.write_text(_RUNTIME_SWITCH_PRODUCER)
    client = out / "client.c"
    client.write_text(_RUNTIME_SWITCH_CONSUMER)
    executable = out / "client"
    before, after = out / "before.abi.json", out / "after.abi.json"
    variants = (
        (ICPX, "old", "libsycl.so", ("-fsycl-targets=spir64",), before),
        (ACPP, "new", "libacpp-rt.so", (), after),
    )
    for toolchain, side, marker, flags, saved in variants:
        directory = out / side
        directory.mkdir()
        runtime = toolchain.runtime_libdir()
        library = directory / "libprobe.so"
        subprocess.run(
            toolchain.command(
                *flags, "-fPIC", "-shared", str(producer), "-o", str(library)
            ),
            check=True,
            timeout=120,
        )
        (directory / marker).symlink_to((runtime / marker).resolve(strict=True))
        if side == "old":
            subprocess.run(
                [
                    "cc",
                    str(client),
                    "-L",
                    str(directory),
                    "-lprobe",
                    "-Wl,--allow-shlib-undefined",
                    "-o",
                    str(executable),
                ],
                check=True,
                timeout=120,
            )
        env = {
            **os.environ,
            "ONEAPI_DEVICE_SELECTOR": "opencl:cpu",
            "ACPP_VISIBILITY_MASK": "omp",
        }
        env["LD_LIBRARY_PATH"] = os.pathsep.join(
            path
            for path in (str(directory), str(runtime), env.get("LD_LIBRARY_PATH", ""))
            if path
        )
        result = subprocess.run(
            [str(executable)],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode or result.stdout.strip() != "11":
            raise RuntimeError(
                f"{toolchain.name} frozen client returned {result.returncode} "
                f"with stdout {result.stdout!r} and stderr {result.stderr!r}"
            )
        dump(library, saved)
    control = compare(out, "runtime-control", before, before, [])
    if not control["matches"]:
        raise RuntimeError(f"Unchanged runtime comparison produced {control['actual']}")
    outcome = compare(
        out, "runtime-switch", before, after, sorted(RUNTIME_SWITCH_KINDS)
    )
    report = abicheck_cli.parse((out / "runtime-switch.json").read_text())
    implementations = [
        (change["old_value"], change["new_value"])
        for change in report["changes"]
        if change["kind"] == "sycl_implementation_changed"
    ]
    if implementations != [("dpcpp", "adaptivecpp")]:
        raise RuntimeError(f"Unexpected runtime migration evidence: {implementations}")
    return outcome


def compare_runtime_adapter_inventory(out: Path) -> dict[str, dict]:
    """Compare distribution layouts using the DPC++ SDK's genuine UR adapters."""
    out = out.resolve()
    runtime = ICPX.runtime_libdir()
    runtime_library = (runtime / "libsycl.so").resolve(strict=True)
    provider = out / "libprobe.so"
    build(provider, ("campaign_anchor",))
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": os.pathsep.join(
            part
            for part in (str(runtime), os.environ.get("LD_LIBRARY_PATH", ""))
            if part
        ),
    }
    saved = {}
    for variant, names in (
        ("all", UR_ADAPTER_LIBRARIES),
        ("one", UR_ADAPTER_LIBRARIES[:1]),
        ("relocated", UR_ADAPTER_LIBRARIES),
        ("unchanged", UR_ADAPTER_LIBRARIES),
    ):
        directory = out / variant
        directory.mkdir()
        (directory / "libsycl.so").symlink_to(runtime_library)
        library = directory / provider.name
        shutil.copyfile(provider, library)
        search = directory
        if variant == "relocated":
            search = directory / "sycl"
            search.mkdir()
        staged = []
        for name in names:
            destination = search / name
            destination.symlink_to((runtime / name).resolve(strict=True))
            staged.append(str(destination))
        subprocess.run(
            [sys.executable, "-c", _UR_ADAPTER_LOOKUP, *staged],
            check=True,
            env=env,
            timeout=60,
        )
        saved[variant] = out / f"{variant}.abi.json"
        dump(library, saved[variant])

    return {
        name: compare(out, name, saved[before], saved[after], expected)
        for name, before, after, expected in (
            ("adapter_removed", "all", "one", ["sycl_plugin_removed"]),
            ("adapter_added", "one", "all", ["sycl_plugin_added"]),
            (
                "adapter_relocated",
                "all",
                "relocated",
                ["sycl_plugin_search_path_changed"],
            ),
            ("adapter_inventory_unchanged", "all", "unchanged", []),
        )
    }


def compare_runtime_adapter_driver(out: Path, runtime: Path) -> dict:
    """Verify the driver lookup of an installed Level Zero UR adapter and its edit."""
    runtime_library = (runtime / "libsycl.so").resolve(strict=True)
    adapter = (runtime / UR_ADAPTER_LIBRARIES[0]).read_bytes()
    old = b"\0libze_loader.so.1\0"
    new = b"\0libze_loader.so.2\0"
    if adapter.count(old) != 1 or new in adapter:
        raise RuntimeError("Expected a single versioned Level Zero driver lookup")
    provider = out / "libprobe.so"
    build(provider, ("campaign_anchor",))
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": os.pathsep.join(
            path
            for path in (str(runtime), os.environ.get("LD_LIBRARY_PATH", ""))
            if path
        ),
        "LD_DEBUG": "libs",
    }
    env.pop("LD_DEBUG_OUTPUT", None)
    saved = {}
    for side, image, soname in (
        ("old", adapter, "libze_loader.so.1"),
        ("new", adapter.replace(old, new), "libze_loader.so.2"),
    ):
        directory = out / side
        directory.mkdir()
        (directory / "libsycl.so").symlink_to(runtime_library)
        staged = directory / UR_ADAPTER_LIBRARIES[0]
        staged.write_bytes(image)
        probe = subprocess.run(
            [sys.executable, "-c", _LEVEL_ZERO_DRIVER_LOOKUP, str(staged)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        lookups = {
            line.partition("find library=")[2].split()[0]
            for line in probe.stderr.splitlines()
            if "find library=libze_loader.so." in line
        }
        if lookups != {soname}:
            raise RuntimeError(
                f"{side} adapter requested {sorted(lookups)}, expected {soname}"
            )
        library = directory / provider.name
        shutil.copyfile(provider, library)
        saved[side] = out / f"{side}.abi.json"
        dump(library, saved[side])

    stem = "adapter-driver-change"
    kind = "sycl_backend_driver_req_changed"
    outcome = compare(out, stem, saved["old"], saved["new"], [kind])
    report = abicheck_cli.parse((out / f"{stem}.json").read_text())
    requirements = [
        (change["old_value"], change["new_value"])
        for change in report["changes"]
        if change["kind"] == kind
    ]
    return {
        **outcome,
        "matches": outcome["matches"]
        and requirements == [("libze_loader.so.1", "libze_loader.so.2")],
        "requirements": requirements,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = {}
    with TemporaryDirectory(dir=out) as path:
        root = Path(path)
        runtime = root / "libsycl.so"
        build(runtime, ("runtimeAnchor",))
        for iface, filename, entries in (
            ("pi", "libpi_opencl.so", _PI),
            ("ur", "libur_adapter_opencl.so", _UR),
            (
                "ur-global",
                "libur_adapter_opencl.so",
                ("urGetGlobalProcAddrTable", "urGetDeviceProcAddrTable"),
            ),
        ):
            plugin = root / filename
            snaps = {}
            for state, names in (
                ("absent", ()),
                ("base", entries[:1]),
                ("extended", entries),
            ):
                if names:
                    build(plugin, names)
                else:
                    plugin.unlink(missing_ok=True)
                snap = out / f"{iface}-{state}.json"
                dump(runtime, snap)
                snaps[state] = snap
            for before, after, kind in (
                ("absent", "base", "plugin_added"),
                ("base", "absent", "plugin_removed"),
                ("base", "extended", "pi_entrypoint_added"),
                ("extended", "base", "pi_entrypoint_removed"),
                ("extended", "extended", ""),
            ):
                stem = f"{iface}-{before}-{after}"
                expected = [f"sycl_{kind}"] if kind else []
                if iface == "pi" and "entrypoint" in kind:
                    expected.append("sycl_pi_version_changed")
                rows[stem] = compare(out, stem, snaps[before], snaps[after], expected)
            if iface == "ur-global":
                plugin.write_bytes(b"invalid ELF")
                incomplete = out / "unreadable.json"
                dump(runtime, incomplete)
                rows["unreadable"] = compare(
                    out, "extended-unreadable", snaps["extended"], incomplete, []
                )
            plugin.unlink()
        # Same consumer and exports, first with an additional search directory,
        # then with the implementation marker changed at that same location.
        consumer = root / "libconsumer.so"
        build(consumer, ("consumerAnchor",))
        original = out / "runtime-original.json"
        nested = out / "runtime-extra-dir.json"
        alternative = out / "runtime-alternative.json"
        dump(consumer, original)
        (root / "sycl").mkdir()
        dump(consumer, nested)
        rows["search-dir"] = compare(
            out, "search-dir", original, nested, ["sycl_plugin_search_path_changed"]
        )
        runtime.rename(root / "libacpp-rt.so")
        dump(consumer, alternative)
        rows["implementation"] = compare(
            out, "implementation", nested, alternative, ["sycl_implementation_changed"]
        )
    (out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
