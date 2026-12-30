# SPDX-License-Identifier: Apache-2.0
"""Fresh loader and guard controls for the contextual SysV inventory."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from subprocess import run

from abiforge.model import (
    sysv_cxx_guard_load_timing as load_timing,
    sysv_cxx_guard_mixed_scope as mixed_scope,
    sysv_cxx_guard_versioned_plt as versioned_plt,
    sysv_cxx_guard_weak_scope as weak_scope,
)
from abiforge.run import (
    sysv_cxx_guard_concurrent_plt as concurrent_plt,
    sysv_cxx_guard_contention as contention,
    sysv_cxx_guard_lazy_plt as lazy_plt,
    sysv_cxx_guard_needed_version as needed_version,
    sysv_cxx_guard_reentry as reentry,
    sysv_cxx_guard_retry as retry,
    sysv_cxx_guard_sharing as sharing,
    sysv_cxx_guard_third_scope as third_scope,
    sysv_cxx_guard_weak_need as weak_need,
    sysv_cxx_unique_retention as retention,
    sysv_cxx_unique_static as unique,
)
from tests._sysv_contextual_controls import Builds, Case, Control, native_case, profiled


def guards(builds: Builds, directory: Path) -> Iterator[Case]:
    def find(marker: str, subdir: str) -> Path:
        return builds.locate(f"guard-{marker}-clang++-summary.json", subdir)

    yield profiled(
        "template-static-namespace-sharing",
        builds.locate("unique-static-clang++-summary.json", "unique"),
        "released",
        "weak-unique",
        unique.PROFILES,
        unique._observe,
        ("weak-unique-same", "weak-unique-separate"),
        baseline={"left_unique": True},
    )
    yield profiled(
        "hidden-static-guard-exception-retry",
        find("retry", "guard"),
        "release",
        "seal",
        retry.PROFILES,
        retry._observe,
        ("seal-succeeds", "seal-throws"),
        baseline={"seals": False},
        probe="release/frozen",
    )
    for check, name, shape, contexts in (
        (
            "hidden-static-guard-concurrent-publication",
            "contention",
            "bypass",
            ("bypass-overlap", "bypass-serial"),
        ),
        (
            "hidden-static-guard-abort-with-waiter",
            "abort-waiter",
            "seal",
            ("seal-succeeds", "seal-throws"),
        ),
        (
            "hidden-static-guard-repeated-abort-with-waiters",
            "multiple-waiters",
            "seal",
            ("seal-0-failures", "seal-2-failures"),
        ),
    ):
        scenario = "abort-with-waiter" if name == "abort-waiter" else name
        profiles, _ = contention._SCENARIOS[scenario]
        yield profiled(
            check,
            find(name, name),
            "release",
            shape,
            profiles,
            contention._observe,
            contexts,
            baseline={"bypass" if name == "contention" else "seal": False},
            probe="release/frozen",
        )
    yield profiled(
        "hidden-static-guard-cross-slot-reentry",
        find("reentry", "reentry"),
        "release",
        "global",
        reentry.PROFILES,
        reentry._observe,
        ("global-peer-0", "global-same-0"),
        baseline={"global_barrier": False},
        probe="release/frozen",
    )
    scope_arguments = (
        ("global", "load-left", "left-first"),
        ("local", "load-left", "left-first"),
    )
    for prefix, model, old_binding, new_binding in (
        ("weak", weak_scope, "unique", "weak"),
        ("mixed", mixed_scope, "unique-unique", "unique-weak"),
    ):
        root = find(f"{prefix}-scope", f"{prefix}-scope")
        profiles = {(p.binding, p.arguments[:3]): p for p in model.PROFILES}
        yield native_case(
            f"{prefix}-static-guard-load-scope",
            root / "release",
            root / new_binding,
            lambda stage, profile, root=root: sharing._observe_weak_scope(
                root / "frozen", stage, profile
            ),
            [
                (
                    "/".join(args),
                    profiles[old_binding, args],
                    profiles[new_binding, args],
                )
                for args in scope_arguments
            ],
        )
    for check, marker, model, binding, suffixes in (
        (
            "static-guard-third-provider-preemption",
            "third-scope",
            third_scope,
            "guard-no-storage",
            ((),),
        ),
        (
            "static-guard-late-third-provider-preemption",
            "load-timing",
            load_timing,
            "exposed",
            (("late",), ("between",)),
        ),
    ):
        root = find(marker, marker)
        profiles = {(p.exports, p.arguments): p for p in model.PROFILES}
        old_binding = "hidden" if marker == "load-timing" else "no-guard-no-storage"
        arguments = (
            (
                ("global", "load-left", "left-first", "guards", "third", *suffix)
                for suffix in suffixes
            )
            if marker == "load-timing"
            else (
                (scope, "load-left", "left-first", "guards", "third")
                for scope in ("global", "local")
            )
        )
        yield native_case(
            check,
            root / "release",
            root / binding,
            lambda stage, profile, root=root: third_scope._observe(
                root / "frozen", stage, profile
            ),
            [
                ("/".join(args), profiles[old_binding, args], profiles[binding, args])
                for args in arguments
            ],
        )

    root = find("lazy-plt", "lazy-plt")
    profiles = {(p.exports, p.arguments): p for p in lazy_plt.PROFILES}
    yield native_case(
        "static-guard-late-plt-initializer-preemption",
        root / "release",
        root / "exposed",
        lambda stage, profile: lazy_plt._observe(root / "frozen", stage, profile),
        [
            ("/".join(args), profiles["hidden", args], profiles["exposed", args])
            for args in (("lazy-warm", "global"), ("lazy-cold", "global"))
        ],
    )
    yield profiled(
        "static-guard-versioned-late-plt-preemption",
        find("versioned-plt", "versioned-plt"),
        "release",
        "matching",
        versioned_plt.PROFILES,
        lazy_plt._observe,
        ("matching-global-lazy-cold", "matching-global-lazy-warm"),
        baseline={"exports": "hidden"},
        projection=lambda events: events[: len(lazy_plt._CALL_TRACE_COLUMNS)],
    )
    yield profiled(
        "static-guard-concurrent-versioned-plt-retry",
        find("concurrent-plt", "concurrent-plt"),
        "release",
        "dual",
        concurrent_plt.PROFILES,
        concurrent_plt._observe,
        ("dual-global-lazy-cold-throws", "dual-global-now-throws"),
        baseline={"exports": "hidden"},
        projection=lambda events: events[: len(concurrent_plt._CALL_TRACE)],
    )
    yield profiled(
        "static-guard-needed-version-symbol-resolution",
        find("needed-version", "needed-version"),
        "control",
        "hole",
        needed_version.PROFILES,
        needed_version._observe,
        ("hole-lazy-after", "hole-lazy-none"),
        baseline={"shape": "retained"},
        projection=lambda result: (result["process_status"], result["trace"]),
        load_root="libconsumer.so",
    )
    yield _unversioned(find("unversioned-need", "unversioned-need"), directory)
    yield _transitive(find("transitive-need", "transitive-need"))
    yield profiled(
        "static-guard-weak-import-with-version-need",
        find("weak-need", "weak-need"),
        "release/weak-need-weak-import",
        "removed/weak-need-weak-import",
        weak_need.PROFILES,
        weak_need._observe,
        ("removed/weak-need-weak-import/none", "removed/weak-need-weak-import/rescue"),
        baseline={"shape": "retained"},
        projection=lambda result: (result["process_status"], result["trace"]),
    )
    yield profiled(
        "static-guard-namespace-sharing",
        find("sharing", "guard-sharing"),
        "release",
        "local",
        sharing.PROFILES,
        sharing._observe,
        ("local-same-left-first", "local-separate-left-first"),
        baseline={"localized": False},
    )
    yield profiled(
        "template-static-gnu-unique-lookup-retention",
        builds.locate("unique-retention-clang++-summary.json", "retention"),
        "release",
        "weak",
        retention.PROFILES,
        retention._observe,
        ("weak-load-only", "weak-lookup"),
        baseline={"unique": True},
    )


def _unversioned(root: Path, directory: Path) -> Case:
    old, new = root / "provider-plain", root / "provider-empty-other"

    def controls() -> Iterator[Control]:
        stage = directory / "unversioned"
        stage.mkdir()
        unversioned = stage / "consumer"
        lazy_plt._consumer(unversioned, old)
        for label, consumer in (
            ("unversioned-consumer", unversioned),
            ("consumer-with-SEED_1-need", root / "consumer"),
        ):
            values = []
            for side, provider in (("old", old), ("new", new)):
                build = stage / f"{label}-{side}"
                lazy_plt._stage(build, consumer, provider, root / "rescue")
                result = needed_version.observe_needed_loader(
                    root / "frozen", build, "lazy", "none"
                )
                values.append((result["process_status"], result["trace"]))
            yield Control(label, *values)

    dependent = root / "consumer/libpilot.so"
    return Case(
        "static-guard-unversioned-needed-fallback",
        old,
        new,
        controls,
        load_root="consumer",
        load_inputs={"consumer": (dependent, dependent)},
    )


def _transitive(root: Path) -> Case:
    def observe(folder: Path, preload: bool) -> object:
        env = os.environ.copy()
        env.pop("LD_BIND_NOW", None)
        env.pop("LD_PRELOAD", None)
        if preload:
            env["LD_PRELOAD"] = str(root / "aux-retained/libpilot.so")
        result = run(
            [root / "frozen", "lazy", "none"],
            cwd=folder,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return (result.returncode, result.stdout)

    return native_case(
        "static-guard-transitive-version-needs-only-provider",
        root / "needs-only/retained",
        root / "needs-only/hole",
        observe,
        (
            ("global-AUX_1-definition-preloaded", True, True),
            ("no-global-definition", False, False),
        ),
        load_root="libconsumer.so",
    )
