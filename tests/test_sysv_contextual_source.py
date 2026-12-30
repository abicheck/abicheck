# SPDX-License-Identifier: Apache-2.0
"""Exercise contextual source checks on provider builds without a consumer."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from shutil import which

import pytest

from abiforge.checkers.sysv_contextual import compare_builds, decide_builds
from abiforge.model import (
    sysv_cxx_exceptions as exception_models,
    sysv_cxx_tls_dlclose as close_models,
    sysv_cxx_tls_lifecycle as lifecycle_models,
    sysv_cxx_tls_teardown_order as order_models,
)
from abiforge.model.calibration import Source
from abiforge.model.sysv_contextual_scenarios import artifact_witnesses
from abiforge.model.sysv_cxx_casts import HIDDEN
from abiforge.model.sysv_cxx_tls_hook_versions import RELEASED as RELEASED_HOOKS
from abiforge.run import (
    sysv_cxx_casts as casts,
    sysv_cxx_destructors as destructors,
    sysv_cxx_exception_unload as unload,
    sysv_cxx_exceptions as exceptions,
    sysv_cxx_guard_contention as contention,
    sysv_cxx_guard_reentry as reentry,
    sysv_cxx_guard_retry as retry,
    sysv_cxx_tls_dlclose as close,
    sysv_cxx_tls_hook_versions as hooks,
    sysv_cxx_tls_lifecycle as lifecycle,
    sysv_cxx_tls_teardown_order as teardown,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compile_database

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not native_glibc_version()
        or not all(which(tool) for tool in ("clang++", "g++", "readelf", "nm")),
        reason="requires glibc x86-64, GCC, Clang and binutils",
    ),
]


def _build(path: Path, source: Source) -> None:
    exceptions._build_source_provider(path, source)


def _automatic_proofs(left: Path, right: Path) -> set[str]:
    _, verdicts = decide_builds(
        {"provider": (left / "libpilot.so", right / "libpilot.so")},
        [],
        source_pairs={
            "provider": (
                left / "compile_commands.json",
                right / "compile_commands.json",
            )
        },
        public_headers={"provider": (left / "api.h", right / "api.h")},
    )
    return {
        route.target[0]
        for route in artifact_witnesses(verdicts)
        if route.target is not None
    }


def _findings(left: Path, right: Path, *, l4: bool = True) -> dict[str, str]:
    source = (
        {"provider": (left / "compile_commands.json", right / "compile_commands.json")}
        if l4
        else {}
    )
    findings = compare_builds(
        {"provider": (left / "libpilot.so", right / "libpilot.so")},
        source_pairs=source,
    )
    assert all(
        row.old != row.new and row.break_condition and row.required_fact
        for row in findings
    )
    assert all(row.outcome == "conditional" for row in findings)
    return {row.check: row.level for row in findings}


@pytest.mark.parametrize(
    ("key", "before", "after", "control"),
    [
        (
            "hidden-dynamic-cast",
            casts._provider(3, HIDDEN),
            casts._provider(1, HIDDEN),
            casts._provider(3, HIDDEN, control=True),
        ),
        (
            "hidden-exception-selection",
            exceptions._provider(exception_models.RELEASED, control=False),
            exceptions._provider(
                exception_models.Variant(False, exception_models.Cleanup.DURING_UNWIND),
                control=False,
            ),
            exceptions._provider(exception_models.RELEASED, control=True),
        ),
        (
            "hidden-unwind-cleanup",
            exceptions._provider(exception_models.RELEASED, control=False),
            exceptions._provider(
                exception_models.Variant(True, exception_models.Cleanup.BEFORE_THROW),
                control=False,
            ),
            exceptions._provider(exception_models.RELEASED, control=True),
        ),
        (
            "hidden-exception-retention",
            exceptions._retention_provider(
                exception_models.RELEASED_RETENTION, control=False
            ),
            exceptions._retention_provider(
                exception_models.Retention(True, False), control=False
            ),
            exceptions._retention_provider(
                exception_models.RELEASED_RETENTION, control=True
            ),
        ),
        (
            "hidden-exception-destruction-thread",
            exceptions._destruction_provider(
                exception_models.Destruction.WORKER_DROP, control=False
            ),
            exceptions._destruction_provider(
                exception_models.Destruction.MAIN_DRAIN, control=False
            ),
            exceptions._destruction_provider(
                exception_models.Destruction.WORKER_DROP, control=True
            ),
        ),
        (
            "hidden-exception-provider-unload",
            unload._provider(exception_models.ExceptionPin.NODELETE, control=False),
            unload._provider(exception_models.ExceptionPin.UNLOAD, control=False),
            unload._provider(exception_models.ExceptionPin.KEEP_HANDLE, control=False),
        ),
        (
            "hidden-placement-cleanup",
            destructors._provider(False, False),
            destructors._provider(True, False),
            destructors._provider(False, False, control=True),
        ),
        (
            "hidden-virtual-deallocation",
            destructors._provider(False, False),
            destructors._provider(False, True),
            destructors._provider(False, False, control=True),
        ),
    ],
    ids=lambda row: row if isinstance(row, str) else None,
)
def test_source_contracts(
    tmp_path: Path,
    key: str,
    before: Source,
    after: Source,
    control: Source,
) -> None:
    left, right, compatible = (
        tmp_path / name for name in ("left", "right", "compatible")
    )
    _build(left, before)
    _build(right, after)
    _build(compatible, control)
    assert _findings(left, right).get(key) == "L4"
    assert key not in _findings(left, right, l4=False)
    assert key not in _findings(left, compatible)
    if key in {"hidden-exception-selection", "hidden-unwind-cleanup"}:
        assert _automatic_proofs(left, right) == {key}
        assert not _automatic_proofs(left, compatible)


def _guard_builder(case: str) -> Callable[[Path, bool, bool], object]:
    if case == "retry":
        return lambda path, after, released: retry._provider(
            path, "g++", seals=after, release=released
        )
    if case == "reentry":
        return lambda path, after, released: reentry._provider(
            path, "g++", global_barrier=after, release=released
        )
    body = contention._PROVIDER if case == "contention" else contention._ABORT_PROVIDER
    return lambda path, after, released: contention._provider(
        path, "g++", body, altered=after, release=released
    )


@pytest.mark.parametrize(
    ("case", "checks"),
    [
        ("retry", {"hidden-static-guard-exception-retry"}),
        ("contention", {"hidden-static-guard-concurrent-publication"}),
        (
            "abort",
            {
                "hidden-static-guard-abort-with-waiter",
                "hidden-static-guard-repeated-abort-with-waiters",
            },
        ),
        ("reentry", {"hidden-static-guard-cross-slot-reentry"}),
    ],
)
def test_static_guard_conditions(tmp_path: Path, case: str, checks: set[str]) -> None:
    build = _guard_builder(case)
    left, right, compatible = (
        tmp_path / name for name in ("left", "right", "compatible")
    )
    build(left, False, True)
    build(right, True, False)
    build(compatible, False, False)
    assert checks <= _findings(left, right).keys()
    assert not checks & _findings(left, compatible).keys()

    assert _automatic_proofs(left, right) == (
        {"hidden-static-guard-exception-retry"} if case in {"retry", "abort"} else set()
    )
    assert not _automatic_proofs(left, compatible)
    if case == "retry":
        warmed = tmp_path / "warmed"
        _build(
            warmed,
            Source(
                retry._HEADER,
                (right / "pilot.cpp").read_text()
                + """
static int ready() { return 73; }
static int warmed = cached(ready);
""",
                is_cxx=True,
            ),
        )
        assert "hidden-static-guard-exception-retry" in _findings(left, warmed)
        assert not _automatic_proofs(left, warmed)


def test_tls_lifecycle_conditions(tmp_path: Path) -> None:
    release, omitted, control = (
        tmp_path / name for name in ("release", "omitted", "control")
    )
    for directory, profile, variant in (
        (release, lifecycle_models.RELEASED, False),
        (omitted, lifecycle_models.Profile(17, False), False),
        (control, lifecycle_models.RELEASED, True),
    ):
        artifact = lifecycle._build_provider(directory, "g++", profile, control=variant)
        _compile_database(
            directory,
            "pilot.cpp",
            ["g++", *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
        )
    assert _findings(release, omitted) == {"hidden-tls-thread-exit-callback": "L4"}
    assert _findings(release, control) == {}


def test_tls_loader_lifetime_conditions(tmp_path: Path) -> None:
    release, omitted, control = (
        tmp_path / name for name in ("release", "omitted", "control")
    )
    close._build_provider(release, close_models.RELEASED, "g++", release=True)
    close._build_provider(omitted, close_models.Profile(False, False), "g++")
    close._build_provider(control, close_models.RELEASED, "g++")
    keys = {"hidden-tls-pending-dlclose", "hidden-tls-dlmopen-close-and-reload"}
    assert keys <= _findings(release, omitted).keys()
    assert not keys & _findings(release, control).keys()


def test_tls_two_worker_context(tmp_path: Path) -> None:
    release, omitted, control = (
        tmp_path / name for name in ("release", "omitted", "control")
    )
    for directory, mask, original in (
        (release, 3, True),
        (omitted, 1, False),
        (control, 3, False),
    ):
        close._build_provider(
            directory,
            close_models.RELEASED,
            "g++",
            release=original,
            reload_probe=True,
            worker_mask=mask,
        )
    assert _findings(release, omitted) == {
        "hidden-tls-two-worker-close-and-reload": "L4"
    }
    assert _findings(release, control) == {}


def test_cross_dso_teardown_conditions(tmp_path: Path) -> None:
    release, omitted, order, control = (
        tmp_path / name for name in ("release", "omitted", "order", "control")
    )
    teardown._provider(release, "g++", order_models.RELEASED, release=True)
    teardown._provider(omitted, "g++", order_models.Profile(False, True))
    teardown._provider(order, "g++", order_models.Profile(True, False))
    teardown._provider(control, "g++", order_models.RELEASED)
    assert _findings(release, omitted) == {
        "hidden-cross-dso-tls-destructor-membership": "L4+L5"
    }
    assert _findings(release, order) == {
        "hidden-cross-dso-tls-destructor-order": "L4+L5"
    }
    assert _findings(release, control) == {}


def test_alias_only_disables_one_version_of_tls_registration(tmp_path: Path) -> None:
    release, omitted, control = (
        tmp_path / name for name in ("release", "omitted", "control")
    )
    for directory, register, variant in (
        (release, True, False),
        (omitted, False, False),
        (control, True, True),
    ):
        hooks._build_provider(
            directory,
            "g++",
            RELEASED_HOOKS,
            lifecycle=True,
            register_legacy=register,
            control=variant,
        )
    assert _findings(release, omitted) == {"elf-tls-weak-version-need-lifecycle": "L4"}
    assert _findings(release, control) == {}


def test_cli_decides_two_scenarios_for_the_same_cast(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    left, right = tmp_path / "left", tmp_path / "right"
    _build(left, casts._provider(3, HIDDEN))
    _build(right, casts._provider(1, HIDDEN))
    path = tmp_path / "contract.json"
    target = {
        "check": "hidden-dynamic-cast",
        "component": "provider",
        "subject": "entry",
    }
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "scenarios": [
                    target
                    | {
                        "name": "requires-right",
                        "facts": {"requires_cast_to_affected_target": True},
                    },
                    target
                    | {
                        "name": "left-only",
                        "facts": {"requires_cast_to_affected_target": False},
                    },
                    target | {"name": "unknown-usage", "facts": {}},
                    target
                    | {"name": "unobserved", "subject": "unseen_factory", "facts": {}},
                ],
            }
        )
    )
    report = subprocess.run(
        [
            sys.executable,
            "-m",
            "abiforge.run.sysv_contextual_checks",
            "--component",
            "provider",
            str(left / "libpilot.so"),
            str(right / "libpilot.so"),
            "--compile-db",
            "provider",
            str(left / "compile_commands.json"),
            str(right / "compile_commands.json"),
            "--contract",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    rows = json.loads(report.stdout)["scenario_verdicts"]
    assert {row["scenario"]: row["outcome"] for row in rows} == {
        "requires-right": "breaking",
        "left-only": "compatible",
        "unknown-usage": "unknown",
        "unobserved": "unknown",
    }
    assert {row["finding"]["level"] for row in rows if row["finding"] is not None} == {
        "L4"
    }
    assert rows[-2]["missing_facts"] == ["requires_cast_to_affected_target"]
    assert rows[-1]["unknown_reason"] == "finding_not_observed"


@pytest.mark.parametrize("protected", (True, False))
@pytest.mark.parametrize("cross_tu", (True, False))
def test_automatic_verdict_for_a_closed_public_cast_path(
    tmp_path: Path,
    protected: bool,
    cross_tu: bool,
) -> None:
    from subprocess import run

    from abiforge.checkers.sysv_contextual import decide_builds

    before, after = tmp_path / "before", tmp_path / "after"
    for directory, mask in ((before, 3), (after, 1)):
        fixture = casts._provider(mask, HIDDEN)
        header = fixture.header
        if protected:
            header = header.replace(
                'extern "C" Root* entry();',
                'extern "C" __attribute__((visibility("protected"))) Root* entry();',
            )
        wrapper = """
extern "C" Right* as_right() { return dynamic_cast<Right*>(entry()); }
"""
        if cross_tu:
            directory.mkdir()
            (directory / "api.h").write_text(header)
            (directory / "pilot.cpp").write_text(fixture.implementation)
            (directory / "wrapper.cpp").write_text('#include "api.h"\n' + wrapper)
            flags = ["g++", "-std=c++17", "-shared", "-fPIC"]
            run(
                [*flags, "pilot.cpp", "wrapper.cpp", "-o", "libpilot.so"],
                cwd=directory,
                check=True,
                timeout=30,
            )
            _compile_database(
                directory,
                "pilot.cpp",
                [*flags, "pilot.cpp"],
                extra_sources=("wrapper.cpp",),
            )
        else:
            _build(
                directory, Source(header, fixture.implementation + wrapper, is_cxx=True)
            )
    _, rows = decide_builds(
        {"library": (before / "libpilot.so", after / "libpilot.so")},
        [],
        source_pairs={
            "library": (
                before / "compile_commands.json",
                after / "compile_commands.json",
            )
        },
    )
    cast = {row.scenario: row for row in rows if row.target[0] == "hidden-dynamic-cast"}
    assert cast["unspecified"].outcome == "unknown"
    if protected:
        public = cast["public return path: as_right"]
        assert public.outcome == "breaking"
        assert public.reachable_from_builds
        assert "L5" in public.facts["requires_cast_to_affected_target"].source
    else:
        assert set(cast) == {"unspecified"}


def test_public_cross_cast_witness_from_paired_builds(tmp_path: Path) -> None:
    import json
    import sys
    from subprocess import run

    old, new, control, initialized = (
        tmp_path / label for label in ("old", "new", "control", "initialized")
    )
    for root, mask in ((old, 3), (new, 1), (control, 3)):
        _build(root, casts._provider(mask, HIDDEN))
    source = casts._provider(1, HIDDEN)
    _build(
        initialized,
        Source(
            source.header,
            source.implementation.replace(
                "static Channel1 object;",
                "static Channel1 make() { return {}; }\nstatic Channel1 object = make();",
            ),
            is_cxx=True,
        ),
    )

    def compare(right: Path, header: Path | None) -> dict:
        command = [
            sys.executable,
            "-m",
            "abiforge.run.sysv_contextual_checks",
            "--auto",
        ]
        command += [
            "--component",
            "library",
            str(old / "libpilot.so"),
            str(right / "libpilot.so"),
        ]
        command += [
            "--compile-db",
            "library",
            str(old / "compile_commands.json"),
            str(right / "compile_commands.json"),
        ]
        if header is not None:
            command += ["--public-header", "library", str(old / "api.h"), str(header)]
        result = run(command, check=True, capture_output=True, text=True, timeout=60)
        return json.loads(result.stdout)

    report = compare(new, new / "api.h")
    assert report["existential_verdict"] == "BREAKING"
    routes = report["breaking_routes"]
    assert len(routes) == 1
    assert routes[0]["scenario"] == "dynamic_cast<Right*>(entry())"
    assert routes[0]["evidence"] == "paired_artifacts"
    assert compare(new, None)["existential_verdict"] == "UNKNOWN"
    assert compare(control, control / "api.h")["existential_verdict"] == "UNKNOWN"
    assert (
        compare(initialized, initialized / "api.h")["existential_verdict"] == "UNKNOWN"
    )
    unrelated = new / "copy.h"
    unrelated.write_bytes((new / "api.h").read_bytes())
    assert compare(new, unrelated)["existential_verdict"] == "UNKNOWN"
