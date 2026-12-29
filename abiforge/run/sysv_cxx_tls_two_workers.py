# SPDX-License-Identifier: Apache-2.0
"""Measure glibc retention against two independently registered TLS workers."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.sysv_cxx_tls_dlclose import Profile as Lifetime
from abiforge.model.sysv_cxx_tls_two_workers import (
    ARTIFACTS,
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
#include <thread>

constexpr const char* library = "./libpilot.so";
std::atomic<unsigned> events{0};

void notify_first(unsigned event) {
    events.store(events.load() * 10 + (event == 1 ? 1 : 3));
}

void notify_second(unsigned event) {
    events.store(events.load() * 10 + (event == 1 ? 2 : 3));
}

[[noreturn]] void fail(const char* operation) {
    const char* error = dlerror();
    std::fprintf(stderr, "%s: %s\n", operation, error ? error : "failed");
    std::exit(3);
}

void close_library(void* handle) {
    if (dlclose(handle)) fail("dlclose");
}

int probe() {
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL | RTLD_NOLOAD);
    if (!handle) return 0;
    close_library(handle);
    return 1;
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const bool second_first = !std::strcmp(argv[1], "second-first");
    if (!second_first && std::strcmp(argv[1], "first-first")) return 2;
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!handle) fail("dlopen");
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) fail("arm_tls");

    std::promise<void> armed[2];
    std::promise<void> finish[2];
    std::thread workers[2];
    Notify callbacks[] = {notify_first, notify_second};
    for (int i = 0; i < 2; ++i) {
        auto ready = armed[i].get_future();
        auto done = finish[i].get_future();
        workers[i] = std::thread([&, i, done = std::move(done)] {
            arm(callbacks[i]);
            armed[i].set_value();
            done.wait();
        });
        ready.wait();
    }

    close_library(handle);
    const unsigned closed = events.load();
    const int live = probe();
    const int first = second_first ? 1 : 0;
    const int last = 1 - first;
    finish[first].set_value();
    workers[first].join();
    const unsigned joined_first = events.load();
    const int before_first_probe = probe();
    const unsigned after_first_probe = events.load();
    const int remaining = probe();
    finish[last].set_value();
    workers[last].join();
    const unsigned joined_last = events.load();
    const int before_last_probe = probe();
    const unsigned after_last_probe = events.load();
    const int after_final_close = probe();

    void* reopened = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!reopened) fail("reopen");
    auto cookie = reinterpret_cast<decltype(&armed_cookie)>(dlsym(reopened, "armed_cookie"));
    if (!cookie) fail("armed_cookie");
    const unsigned armed_after_reopen = cookie();
    close_library(reopened);

    std::printf("%u %d %u %d %u %d %u %d %u %d %u\n", closed, live, joined_first,
        before_first_probe, after_first_probe, remaining, joined_last,
        before_last_probe, after_last_probe, after_final_close, armed_after_reopen);
}
"""
_LEVELS = ("L0", "L2", "L4+L5")


def _freeze(root: Path, old: Path) -> Path:
    unit, client = root / "frozen.cpp", root / "frozen"
    unit.write_text(_CLIENT, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-O2",
            "-std=c++17",
            "-I",
            str(old),
            str(unit),
            "-pthread",
            "-ldl",
            "-o",
            str(client),
        ],
        check=True,
        timeout=30,
    )
    if "libpilot.so" in _readelf(client, "--dynamic"):
        raise ValueError("the provider must enter through dlopen")
    return client


def _observe(client: Path, directory: Path, profile: Profile) -> tuple[int, ...]:
    result = subprocess.run(
        [client, "second-first" if profile.second_first else "first-first"],
        cwd=directory,
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    expected = " ".join(map(str, profile.trace)) + "\n"
    if result.returncode or result.stderr or result.stdout != expected:
        raise ValueError(f"{profile.name}: expected {expected.strip()}, got {result}")
    return tuple(map(int, result.stdout.split()))


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _build_provider(
        old,
        Lifetime(True, False),
        compiler,
        release=True,
        reload_probe=True,
        worker_mask=3,
    )
    client = _freeze(root, old)
    digest = sha256(client.read_bytes()).hexdigest()
    controls = {
        order: _observe(client, old, Profile(3, False, order))
        for order in (False, True)
    }
    artifacts: dict[str, dict[str, Any]] = {}
    for mask, nodelete in ARTIFACTS:
        p = Profile(mask, nodelete, False)
        candidate = root / p.artifact
        life = Lifetime(bool(mask), nodelete)
        elf = _build_provider(
            candidate, life, compiler, reload_probe=True, worker_mask=mask
        )
        if (
            elf["imports"] != release["imports"]
            or elf["elf_sha256"] == release["elf_sha256"]
            or elf["header_sha256"] != release["header_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected revised ELF with the same ABI surface"
            )
        findings = _levels(old, candidate, life)
        control = artifacts.get(Profile(0, nodelete, False).artifact)
        if control is not None and any(
            control[level] != findings[level] for level in _LEVELS
        ):
            raise ValueError("registration mask changed static diagnostics")
        artifacts[p.artifact] = {"elf": elf, **findings}

    rows: dict[str, dict[str, Any]] = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        measured = _observe(client, root / p.artifact, p)
        rows[p.name] = {
            "representative": p.representative.name,
            "trace": measured,
            "provider": p.artifact,
            "compatible": measured == controls[p.second_first],
        }
    for row in rows.values():
        if row != rows[row["representative"]]:
            raise ValueError(f"{row['representative']} lost measured evidence")
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "frozen_sha256": digest,
        "trace_columns": (
            "events_after_close",
            "mapped_with_both_workers",
            "events_after_first_join",
            "mapped_at_first_join_probe",
            "events_after_closing_first_join_probe",
            "mapped_after_first_join_probe",
            "events_after_last_join",
            "mapped_at_last_join_probe",
            "events_after_closing_last_join_probe",
            "mapped_after_final_close",
            "armed_cookie_after_reopen",
        ),
        "controls": {"first-first": controls[False], "second-first": controls[True]},
        "release": release,
        "providers": artifacts,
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
