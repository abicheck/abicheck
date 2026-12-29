# SPDX-License-Identifier: Apache-2.0
"""Freeze a C++ client across namespace-local TLS close and reload."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.sysv_cxx_tls_dlclose import (
    PROFILES as LIFETIMES,
    RELEASED,
    Profile as Lifetime,
)
from abiforge.model.sysv_cxx_tls_namespace_close import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_tls_dlclose import _build_provider, _levels

_CLIENT = r"""
#include "api.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <future>
#include <link.h>
#include <thread>

constexpr const char* provider = "./libpilot.so";
std::atomic<unsigned> events{0};

void notify(unsigned event) {
    events.store(events.load() * 10 + event);
}

[[noreturn]] void fail(const char* operation) {
    const char* error = dlerror();
    std::fprintf(stderr, "%s: %s\n", operation, error ? error : "failed");
    std::exit(3);
}

void close(void* handle) {
    if (dlclose(handle)) fail("dlclose");
}

Lmid_t namespace_of(void* handle) {
    Lmid_t result;
    if (dlinfo(handle, RTLD_DI_LMID, &result)) fail("dlinfo");
    return result;
}

void* open_provider(Lmid_t ns, int flags) {
    void* handle = dlmopen(ns, provider, RTLD_NOW | RTLD_LOCAL | flags);
    if (!handle) fail("dlmopen provider");
    if (namespace_of(handle) != ns) fail("provider namespace");
    return handle;
}

int probe(Lmid_t ns) {
    void* handle = dlmopen(ns, provider, RTLD_NOW | RTLD_LOCAL | RTLD_NOLOAD);
    if (!handle) return 0;
    if (namespace_of(handle) != ns) fail("probe namespace");
    close(handle);
    return 1;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const bool base = !std::strcmp(argv[1], "base");
    const bool nodelete = !std::strcmp(argv[2], "runtime-nodelete");
    if ((!base && std::strcmp(argv[1], "new")) ||
        (!nodelete && std::strcmp(argv[2], "ordinary-open"))) return 2;
    void* anchor = dlmopen(base ? LM_ID_BASE : LM_ID_NEWLM,
                           "./anchor.so", RTLD_NOW | RTLD_LOCAL);
    if (!anchor) fail("dlmopen anchor");
    const Lmid_t ns = namespace_of(anchor);
    if ((ns == LM_ID_BASE) != base) fail("anchor namespace");
    void* handle = open_provider(ns, nodelete ? RTLD_NODELETE : 0);
    void* base_register = dlsym(RTLD_DEFAULT, "__cxa_thread_atexit_impl");
    void* target_register = dlsym(handle, "__cxa_thread_atexit_impl");
    if (!base_register || !target_register) fail("TLS registration lookup");
    const int same_runtime = base_register == target_register;
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) fail("arm_tls");

    std::promise<void> armed;
    std::promise<void> finish;
    auto reached_arm = armed.get_future();
    auto reached_finish = finish.get_future();
    std::thread worker([&] {
        arm(notify);
        armed.set_value();
        reached_finish.wait();
    });

    reached_arm.wait();
    close(handle);
    const unsigned after_close = events.load();
    const int live = probe(ns);
    finish.set_value();
    worker.join();
    const unsigned after_join = events.load();
    const int retained = probe(ns);
    const unsigned after_probe = events.load();
    const int final = probe(ns);

    void* reopened = open_provider(ns, 0);
    auto cookie = reinterpret_cast<decltype(&armed_cookie)>(
        dlsym(reopened, "armed_cookie"));
    if (!cookie) fail("armed_cookie");
    const unsigned armed_on_reload = cookie();
    close(reopened);
    close(anchor);
    std::printf("%d %d %d %u %u %d %u %d %u %u\n", ns == LM_ID_BASE, same_runtime,
        live, after_close, after_join, retained, after_probe, final,
        armed_on_reload, events.load());
}
"""


def _freeze(root: Path, released: Path) -> tuple[Path, Path]:
    anchor_source = root / "anchor.c"
    anchor = root / "anchor.so"
    anchor_source.write_text("void anchor(void) {}\n", encoding="utf-8")
    subprocess.run(
        ["gcc", "-shared", "-nostdlib", "-fPIC", str(anchor_source), "-o", str(anchor)],
        check=True,
        timeout=30,
    )
    unit = root / "frozen.cpp"
    client = root / "frozen"
    unit.write_text(_CLIENT, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-O2",
            "-std=c++17",
            "-I",
            str(released),
            str(unit),
            "-pthread",
            "-ldl",
            "-o",
            str(client),
        ],
        check=True,
        timeout=30,
    )
    dynamic = _readelf(client, "--dynamic")
    if (
        "libpilot.so" in dynamic
        or "anchor.so" in dynamic
        or "(NEEDED)" in _readelf(anchor, "--dynamic")
    ):
        raise ValueError(
            "unexpected dependency on a fixture or in the namespace anchor"
        )
    return client, anchor


def _observe(client: Path, candidate: Path, profile: Profile) -> tuple[int, ...]:
    result = subprocess.run(
        [client, profile.scope, profile.name.rsplit("/", 1)[-1]],
        cwd=candidate,
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode or result.stderr:
        raise ValueError(f"{profile.name}: unexpected loader result {result}")
    values = tuple(map(int, result.stdout.split()))
    if values != profile.trace:
        raise ValueError(f"{profile.name}: observed {values}, expected {profile.trace}")
    return values


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _build_provider(old, RELEASED, compiler, release=True, reload_probe=True)
    client, anchor = _freeze(root, old)
    frozen = {p: sha256(p.read_bytes()).hexdigest() for p in (client, anchor)}
    (old / "anchor.so").hardlink_to(anchor)
    release = {
        (p.scope, p.runtime_nodelete): _observe(client, old, p)
        for p in PROFILES
        if p.registered and not p.linked_nodelete
    }

    artifacts = {}
    for life in LIFETIMES:
        candidate = root / life.name
        elf = _build_provider(candidate, life, compiler, reload_probe=True)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected symmetric imports and revised code"
            )
        (candidate / "anchor.so").hardlink_to(anchor)
        artifacts[life] = {"elf": elf, **_levels(old, candidate, life)}

    for linked_nodelete in (False, True):
        clean = artifacts[Lifetime(True, linked_nodelete)]
        hidden = artifacts[Lifetime(False, linked_nodelete)]
        if any(clean[level] != hidden[level] for level in ("L0", "L2", "L4+L5")):
            raise ValueError("static diagnostics changed with hidden TLS registration")

    rows: dict[str, dict[str, Any]] = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        life = Lifetime(p.registered, p.linked_nodelete)
        measured = _observe(client, root / life.name, p)
        rows[p.name] = {
            "representative": p.representative.name,
            "trace": measured,
            "provider": life.name,
            "compatible": measured == release[p.scope, p.runtime_nodelete],
        }
    provider_reports = {life.name: artifact for life, artifact in artifacts.items()}
    for row in rows.values():
        representative = rows[row["representative"]]
        if (
            row["trace"] != representative["trace"]
            or row["compatible"] != representative["compatible"]
            or any(
                provider_reports[row["provider"]][level]
                != provider_reports[representative["provider"]][level]
                for level in ("L0", "L2", "L4+L5")
            )
        ):
            raise ValueError(f"{row['representative']} lost runtime or binary evidence")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in frozen.items()
    ):
        raise ValueError("frozen launcher or anchor changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "frozen": {p.name: digest for p, digest in frozen.items()},
        "trace_columns": (
            "base_namespace",
            "same_libc_registration_address",
            "resident_with_live_worker",
            "events_after_initial_close",
            "events_after_join",
            "resident_at_post_join_probe",
            "events_after_closing_post_join_probe",
            "resident_at_final_probe",
            "armed_cookie_after_reload",
            "events_after_reload_close",
        ),
        "release": released,
        "release_traces": {
            f"{scope}/{int(flag)}": values for (scope, flag), values in release.items()
        },
        "providers": provider_reports,
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
