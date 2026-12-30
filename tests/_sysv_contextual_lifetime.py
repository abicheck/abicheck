# SPDX-License-Identifier: Apache-2.0
"""Fresh lifetime, RTTI and TLS controls for the contextual SysV inventory."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from abiforge.checkers.sysv_contextual_probes import PROBE_SOURCES
from abiforge.run import sysv_elf_tls_namespaces as namespaces
from tests._sysv_contextual_controls import (
    Builds,
    Case,
    Control,
    native_case,
    run_probe,
    run_process,
    source_probe,
)
from tests.test_vtt_entry_targets_elf import _run_client

_DATA = Path(__file__).parent / "data/sysv_contextual"


def _probe_case(
    name: str,
    directory: Path,
    old: Path,
    new: Path,
    source: str,
    contexts: dict[str, tuple[str, ...]],
    *,
    linked: bool = True,
    flags: tuple[str, ...] = (),
    header_from: Path | None = None,
    compile_roots: tuple[Path, Path] | None = None,
) -> Case:
    def controls() -> Iterator[Control]:
        probe = source_probe(
            directory / name,
            header_from or old,
            (PROBE_SOURCES if (PROBE_SOURCES / f"{source}.cpp").is_file() else _DATA)
            .joinpath(f"{source}.cpp")
            .read_text(),
            linked=linked,
            flags=flags,
        )
        execute = run_probe if linked else run_process
        for label, args in contexts.items():
            yield Control(label, execute(probe, old, args), execute(probe, new, args))

    return Case(
        name,
        old,
        new,
        controls,
        compile_roots,
        "libleft.so" if compile_roots else "libpilot.so",
    )


def lifetime(builds: Builds, directory: Path) -> Iterator[Case]:
    def tls(marker: str, subdir: str) -> Path:
        return builds.locate(f"elf-{marker}-clang++.json", subdir)

    root = builds.locate("nested-summary.json")
    yield native_case(
        "cxx-local-nested-vtt-routes",
        root / "gcc/00-local",
        root / "gcc/10-local",
        lambda folder, args: _run_client(
            root / "released-client", folder / "libp.so", *args
        ),
        (
            ("construct-M-directly", ("0",), ("0",)),
            ("construct-M-as-base-of-D", ("1",), ("1",)),
        ),
    )
    cast = builds.locate("cast-hidden-dynamic-cast-summary.json", "hidden-dynamic-cast")
    yield native_case(
        "hidden-dynamic-cast",
        cast / "layout-3",
        cast / "layout-1",
        lambda folder, args: run_probe(cast / "layout-3/client", folder, args),
        (
            ("target-Left", ("left",), ("left",)),
            ("target-Right", ("right",), ("right",)),
        ),
    )
    exceptions = builds.locate("exception-cleanup-summary.json", "exceptions")
    destructors = builds.locate("primary-destructor-summary.json", "destructors")
    for label, source, root, new, contexts, flags in (
        (
            "hidden-exception-selection",
            "exception-selection",
            exceptions,
            "fallback-during-unwind",
            {"both-public-failures-accepted": (), "only-Failure-accepted": ("typed",)},
            (),
        ),
        (
            "hidden-unwind-cleanup",
            "unwind-cleanup",
            exceptions,
            "typed-before-throw",
            {"token-and-call-count": (), "unwinding-required": ("unwind",)},
            (),
        ),
        (
            "hidden-exception-retention",
            "exception-retention",
            builds.locate(
                "exception-retention-summary.json",
                "exception_retention",
                choose_first=True,
            ),
            "retain-10",
            {"selector-1": (), "selector-0": ("first",)},
            (),
        ),
        (
            "hidden-exception-destruction-thread",
            "exception-destruction-thread",
            builds.locate(
                "exception-destruction-thread-summary.json",
                "destruction-thread",
                choose_first=True,
            ),
            "main-drain",
            {
                "worker-performs-both-drains": ("worker",),
                "worker-and-main-drain-separately": (),
            },
            ("-pthread",),
        ),
        (
            "hidden-placement-cleanup",
            "destruction-route",
            destructors,
            "omitted-immediate",
            {"owned-object": (), "placement-object": ("placement",)},
            (),
        ),
        (
            "hidden-virtual-deallocation",
            "destruction-route",
            destructors,
            "cleanup-deferred",
            {"placement-object": ("placement",), "owned-object": ()},
            (),
        ),
        (
            "hidden-tls-thread-exit-callback",
            "tls-callback",
            tls("lifecycle", "tls-lifecycle"),
            "17-omit",
            {"null-callback": (), "callback-registered": ("callback",)},
            ("-pthread",),
        ),
    ):
        yield _probe_case(
            label,
            directory,
            root / "released",
            root / new,
            source,
            contexts,
            flags=flags,
        )

    unload = builds.locate(
        "exception-unload-summary.json", "exception-unload", choose_first=True
    )
    yield _probe_case(
        "hidden-exception-provider-unload",
        directory,
        unload / "released",
        unload / "unload",
        "exception-unload",
        {"loader-pins-provider": ("pin",), "ordinary-open": ()},
        linked=False,
        flags=("-ldl",),
    )

    hook = tls("hook", "tls-hook")
    yield _probe_case(
        "tls-initializer-weak-first-access",
        directory,
        hook / "released",
        hook / "dynamic-no-hook",
        "tls-first-access",
        {"provider-access-before-weak-read": ("early",), "weak-read-first": ()},
    )
    weak = tls("weak-need", "tls-weak-need")
    yield _probe_case(
        "elf-tls-weak-version-need-lifecycle",
        directory,
        weak / "release",
        weak / "legacy-without-registration",
        "tls-version-lifecycle",
        {
            "TLS_INIT_1-only": (),
            "initialize-with-TLS_INIT_2-before-TLS_INIT_1": ("modern",),
        },
        flags=("-pthread", "-ldl"),
    )
    dlopen = tls("dlopen", "tls-dlopen")
    yield native_case(
        "elf-tls-dlopen-scope-and-promotion",
        dlopen / "release",
        dlopen / "symbolic",
        lambda folder, args: run_probe(dlopen / "frozen", folder, args),
        (("early", ("early",), ("early",)), ("late", ("late",), ("late",))),
    )
    namespaces_root = tls("namespaces", "tls-namespaces")
    yield native_case(
        "elf-tls-dlmopen-namespace-isolation",
        namespaces_root / "baseline-left",
        namespaces_root / "new-shared/left/symbolic-symbolic",
        lambda stage, profile: namespaces._observe(
            namespaces_root / "frozen-client", stage, profile
        ),
        (
            (
                scope,
                namespaces.Profile(scope, "left", "default", "default"),
                namespaces.Profile(scope, "left", "symbolic", "symbolic"),
            )
            for scope in ("new-isolated", "new-shared")
        ),
    )
    pending = tls("dlclose", "tls-dlclose")
    yield _probe_case(
        "hidden-tls-pending-dlclose",
        directory,
        pending / "release",
        pending / "skipped-unloadable",
        "tls-pending-close",
        {
            "extra-reference-held-through-join": ("hold",),
            "last-reference-dropped-while-alive": (),
        },
        linked=False,
        flags=("-pthread", "-ldl"),
    )
    close = tls("namespace-close", "namespace-close")
    old, new = close / "release", close / "skipped-unloadable"
    yield native_case(
        "hidden-tls-dlmopen-close-and-reload",
        old,
        new,
        lambda stage, args: run_probe(close / "frozen", stage, args),
        (
            (label, ("new", flag), ("new", flag))
            for label, flag in (
                ("ordinary-open", "ordinary-open"),
                ("runtime-nodelete", "runtime-nodelete"),
            )
        ),
    )
    workers = tls("two-workers", "tls-two-workers")
    yield _probe_case(
        "hidden-tls-two-worker-close-and-reload",
        directory,
        workers / "release",
        workers / "mask-1-unloadable",
        "tls-two-workers",
        {
            "second-first-with-null-second-callback": ("second-first", "null"),
            "first-first-with-null-second-callback": ("first-first", "null"),
            "second-first-with-two-callbacks": ("second-first",),
        },
        linked=False,
        flags=("-pthread", "-ldl"),
    )
    cross = tls("teardown-order", "tls-order")
    for check, source, after, routes in (
        (
            "hidden-cross-dso-tls-destructor-membership",
            "tls-membership",
            "right-only-left-first",
            {
                "callback-on-both-dsos": (),
                "callback-on-right-dso-only": ("right-only",),
            },
        ),
        (
            "hidden-cross-dso-tls-destructor-order",
            "tls-order",
            "both-right-first",
            {"no-prior-initialization": (), "right-provider-primed": ("primed",)},
        ),
    ):
        yield _probe_case(
            check,
            directory,
            cross / "release",
            cross / after,
            source,
            routes,
            linked=False,
            flags=("-pthread", "-ldl"),
            header_from=cross,
            compile_roots=(cross / "left-release", cross / f"provider-{after}"),
        )
