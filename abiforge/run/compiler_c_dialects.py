"""Prove GCC C dialect and inline precedence through frozen ELF clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.model.compiler_c_dialects import DIALECTS, GNU_INLINE, PROFILES, Profile
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.compiler_cxx_dialects import GCC_VERSION
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import LIBRARY, shared_flags
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    check_symbol_linkage,
    dynamic_symbols,
    native_gcc,
    run_symbol_client,
)
from abiforge.run.compiler_warning_fixtures import compile_warning_source
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_SYMBOL = "dialect_inline"
_PROVIDER = """\
extern __inline__ int dialect_inline(int value) { return value + 7; }
int release_id(void) { return 91; }
"""
_TYPEOF_PROBE = "typedef typeof(3) DialectType;\nDialectType value;\n"
_WARN_PROBE = """\
void mixed_declarations(void) {
    (void)0;
    int value = 3;
    (void)value;
}
_Alignas(16) int aligned_value;
int binary_literal(void) { return 0b10; }
int variadic_without_named_argument(...) { return 1; }
"""
_CLIENT = """\
#include <stdio.h>
extern int release_id(void);
extern int dialect_inline(int);
int main(void) {
    printf("%d\\n", release_id());
    fflush(stdout);
    printf("%d\\n", dialect_inline(5));
    return 0;
}
"""
_MACROS = {
    "__STDC_VERSION__",
    "__STRICT_ANSI__",
    "__GNUC_STDC_INLINE__",
    "__GNUC_GNU_INLINE__",
}


def _check_inventory(cc: str) -> None:
    if run([cc, "-dumpfullversion"], None).stdout.strip() != GCC_VERSION:
        raise ValueError(f"the concrete C dialect grid requires GCC {GCC_VERSION}")
    advertised = {
        flag
        for flag, groups in option_inventory(cc, include_c=True)["options"].items()
        if "c" in groups and (flag.startswith("-std=") or flag in ("-ansi", "--ansi"))
    }
    expected = DIALECTS.keys()
    if advertised != expected:
        raise ValueError(
            f"unmodeled C dialect flags {sorted(advertised - expected)}, "
            f"missing flags {sorted(expected - advertised)}"
        )


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _macros(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    proc = run([cc, *profile.flags, "-x", "c", "-E", "-dM", "-"], work, "", check=False)
    found = {
        name: " ".join(values)
        for _, name, *values in map(str.split, proc.stdout.splitlines())
        if name in _MACROS
    }
    mode = profile.inline_mode
    refusal = profile.refusal
    predicted = {}
    if refusal is None:
        if profile.dialect.version is not None:
            predicted["__STDC_VERSION__"] = f"{profile.dialect.version}L"
        if profile.dialect.strict:
            predicted["__STRICT_ANSI__"] = "1"
        predicted[
            "__GNUC_STDC_INLINE__" if mode == "iso" else "__GNUC_GNU_INLINE__"
        ] = "1"
    if (
        found != predicted
        or proc.returncode != int(refusal is not None)
        or (refusal not in proc.stderr if refusal is not None else bool(proc.stderr))
    ):
        raise ValueError(
            f"{profile.name}: unexpected native C dialect {found}, {proc.stderr}"
        )
    return {"exit": proc.returncode, "stderr": proc.stderr, "values": found}


def _compile(
    work: Path, cc: str, profile: Profile, directory: Path, source: str
) -> dict[str, Any]:
    return compile_warning_source(
        work,
        cc,
        profile,
        directory / f"{source}.o",
        fixture="c-dialects",
        source=f"{source}.c",
        swapped=False,
    )


def _link(cc: str, profile: Profile, directory: Path) -> tuple[Path, dict[str, Any]]:
    obj = directory / "provider.o"
    library = directory / LIBRARY
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-o", library], directory
    )
    exports = dynamic_symbols(library, "--defined-only")
    expected = (
        {"release_id", _SYMBOL} if profile.inline_mode == "iso" else {"release_id"}
    )
    if (
        linked.stdout
        or linked.stderr
        or exports.keys() != expected
        or any(fields[0] != "T" for fields in exports.values())
        or dynamic_symbols(library, "--undefined-only")
    ):
        raise ValueError(
            f"{profile.name}: unexpected C provider link {linked}, {exports}"
        )
    return library, {
        "object_sha256": _digest(obj),
        "library_sha256": _digest(library),
        "exports": sorted(exports),
    }


def _provider(work: Path, cc: str, profile: Profile, dest: str) -> Path:
    directory = work / dest
    directory.mkdir(parents=True)
    diagnostics = _compile(work, cc, profile, directory, "provider")
    if any(diagnostics.values()):
        raise ValueError(
            f"{profile.name}: unexpected baseline diagnostics {diagnostics}"
        )
    return _link(cc, profile, directory)[0]


def _controls(work: Path, cc: str) -> tuple[Path, AbiSnapshot, dict[str, Any]]:
    baseline = _provider(work, cc, Profile(("-std=c17",)), "baseline-iso")
    gnu = _provider(work, cc, Profile(("-std=gnu17", GNU_INLINE)), "gnu-inline")
    newer = _provider(work, cc, Profile(("-std=c23",)), "newer-iso")
    client = work / "client"
    proc = run(
        [
            cc,
            "-m64",
            "-O2",
            "-std=c17",
            "-fplt",
            "-x",
            "c",
            "client.c",
            "-x",
            "none",
            baseline,
            "-Wl,-z,lazy",
            "-Wl,--build-id=none",
            "-o",
            client,
        ],
        work,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if proc.stderr or proc.stdout or not {_SYMBOL, "release_id"} <= imports.keys():
        raise ValueError(f"unexpected C dialect client build {proc}, {imports}")
    return (
        client,
        binary_snapshot(baseline, "old"),
        {
            "frozen_client_sha256": _digest(client),
            "initial_execution": run_symbol_client(
                client, baseline, _SYMBOL, binds=True, release_id=91, value=12
            ),
            "public_comparisons": public_controls(
                work,
                (("gnu_inline", baseline, gnu), ("c23_iso_inline", baseline, newer)),
            ),
        },
    )


def _observe(
    work: Path,
    cc: str,
    client: Path,
    baseline: AbiSnapshot,
    comparisons: dict[str, Any],
    profile: Profile,
) -> dict[str, Any]:
    # A colon is a path-list separator for the frozen client's loader.
    directory = work / "profiles" / profile.name.replace(":", "_")
    directory.mkdir(parents=True)
    macros = _macros(work, cc, profile)
    stages = {
        source: _compile(work, cc, profile, directory, source)
        for source in ("typeof", "compat", "provider")
    }
    exits = {source: row["compile_exit"] for source, row in stages.items()}
    if exits["provider"] != macros["exit"] or exits["typeof"] != int(
        macros["exit"] or not profile.dialect.has_typeof_keyword
    ):
        raise ValueError(
            f"{profile.name}: unexpected GCC parse or provider outcome {stages}"
        )
    artifacts: dict[str, Any] = {
        "compile_exits": exits,
        "typeof_sha256": _digest(directory / "typeof.o"),
        "compat_sha256": _digest(directory / "compat.o"),
        "provider": None,
        "execution": None,
        "checker": None,
    }
    if exits["provider"] == 0:
        library, evidence = _link(cc, profile, directory)
        key = evidence["library_sha256"]
        binds = _SYMBOL in evidence["exports"]
        if key not in comparisons:
            comparisons[key] = check_symbol_linkage(
                baseline,
                binary_snapshot(library, "new"),
                profile.name,
                _SYMBOL,
                binds=binds,
            )
        artifacts.update(
            provider=evidence,
            execution=run_symbol_client(
                client, library, _SYMBOL, binds=binds, release_id=91, value=12
            ),
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {"macros": macros, "diagnostics": stages, **artifacts},
        "artifact_observation": artifacts,
    }


def replay(
    work: Path,
    cc: str = "g++",
    *,
    reference: dict[str, Any] | None = None,
    artifacts_only: bool = False,
    sample: tuple[Profile, ...] | None = None,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    _check_inventory(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for name, source in (
        ("provider.c", _PROVIDER),
        ("typeof.c", _TYPEOF_PROBE),
        ("compat.c", _WARN_PROBE),
        ("client.c", _CLIENT),
    ):
        (work / name).write_text(source)
    client, baseline, controls = _controls(work, cc)
    comparisons: dict[str, Any] = {}
    return measure_schedule(
        PROFILES,
        lambda profile: _observe(work, cc, client, baseline, comparisons, profile),
        compiler=compiler,
        target=target,
        controls=controls,
        reference=reference,
        artifacts_only=artifacts_only,
        sample=sample,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument(
        "--reference",
        type=Path,
        help="rebuild representatives from this complete report",
    )
    parser.add_argument(
        "--artifacts",
        action="store_true",
        help="preserve artifact and outcome observations",
    )
    args = parser.parse_args()
    if args.artifacts and args.reference is None:
        parser.error("--artifacts requires --reference")
    reference = json.loads(args.reference.read_text()) if args.reference else None
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, reference=reference, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
