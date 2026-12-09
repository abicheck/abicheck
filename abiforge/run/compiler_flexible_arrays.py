"""Replay GCC trailing-array policies, compiler diagnostics and native ABI effects."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_flexible_arrays import (
    LEVELS,
    PROFILES,
    STRICT_FLEX,
    TAILS,
    Profile,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import SYMBOL, check_layout, prepare_fixture
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.compiler_warning_fixtures import (
    compile_warning_source,
    link_warning_provider,
)
from abiforge.run.single_factors import run

_NESTED_PROBE = """\
struct InnerTail { int tag; char bytes[]; };
struct NestedTail { struct InnerTail inner; int after; };
struct NestedTail example;
"""


def _tail_name(count: int | None, level: int | None) -> str:
    tail = "TailFlexible" if count is None else f"Tail{count}"
    return tail if level is None else f"{tail}Level{level}"


_NAMES = tuple(_tail_name(*tail) for tail in TAILS)
_EXPORTS = {SYMBOL, "tail_layout", *(f"bound_{name}" for name in _NAMES)}


def _sources(work: Path) -> None:
    prepare_fixture(work)
    declarations: list[str] = []
    bounds: list[str] = []
    layouts: list[str] = []
    clients: list[str] = []
    for index, ((count, level), name) in enumerate(zip(TAILS, _NAMES, strict=True)):
        extent = "" if count is None else str(count)
        attribute = (
            "" if level is None else f" __attribute__((strict_flex_array({level})))"
        )
        declarations.extend(
            (
                f"struct {name} {{ int tag; char bytes[{extent}]{attribute}; }};",
                f"size_t bound_{name}(struct {name} *value);",
            )
        )
        bounds.append(
            f"__attribute__((noipa)) size_t bound_{name}(struct {name} *value) {{\n"
            "    return __builtin_object_size(value->bytes, 1);\n"
            "}\n"
        )
        layouts.append(
            f"case {index}: return offset ? offsetof(struct {name}, bytes) : sizeof(struct {name});"
        )
        clients.extend(
            (
                f"struct {name} value_{index} = {{0}};",
                f'printf(" %zu %zu %zu", bound_{name}(&value_{index}), '
                f"tail_layout({index}, 0), tail_layout({index}, 1));",
            )
        )
    header = (
        '#include <stddef.h>\n#ifdef __cplusplus\nextern "C" {\n#endif\n'
        + "\n".join(declarations)
        + "\nsize_t tail_layout(unsigned kind, int offset);\n"
        "#ifdef __cplusplus\n}\n#endif\n"
    )
    (work / "tails.h").write_text(header)
    provider = work / "provider.c"
    provider.write_text(
        provider.read_text()
        + '\n#include "tails.h"\n'
        + "".join(bounds)
        + "size_t tail_layout(unsigned kind, int offset) {\n"
        + "    switch (kind) {\n        "
        + "\n        ".join(layouts)
        + "\n        default: return 0;\n    }\n}\n"
    )
    # These expressions isolate compiler diagnostics. They are never linked.
    array_probes = []
    for (count, _), name in zip(TAILS, _NAMES, strict=True):
        if count is not None:
            array_probes.append(
                f"int excess_{name}(struct {name} *value) {{ return value->bytes[{count + 3}]; }}"
            )
    (work / "bounds.c").write_text(
        '#include "tails.h"\n' + "\n".join(array_probes) + "\n"
    )
    (work / "nested.c").write_text(_NESTED_PROBE)
    (work / "client.c").write_text(
        '#include <stdio.h>\n#include "packet.h"\n#include "tails.h"\n'
        "int main(void) {\n"
        "    static const struct ModePacket packet = {2, 7, 11, 0};\n"
        '    printf("%d", mode_score(&packet));\n    '
        + "\n    ".join(clients)
        + "\n    putchar('\\n');\n    return 0;\n}\n"
    )


def _compile(
    work: Path,
    cc: str,
    profile: Profile,
    obj: Path,
    *,
    source: str,
    swapped: bool = False,
) -> dict[str, Any]:
    return compile_warning_source(
        work,
        cc,
        profile,
        obj,
        fixture="flexible-arrays",
        source=source,
        swapped=swapped,
    )


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _client(client: Path, library: Path, profile: Profile, layout: int) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    expected = " ".join(map(str, profile.client_values(layout))) + "\n"
    if result.returncode or result.stderr or result.stdout != expected:
        raise ValueError(
            f"{profile.name}: unexpected tail size or layout output {result}"
        )
    return [int(value) for value in result.stdout.split()]


def _observe(
    work: Path,
    cc: str,
    client: Path,
    profile: Profile,
    comparisons: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    directory.mkdir(parents=True)
    bound_obj = directory / "bounds.o"
    nested_obj = directory / "nested.o"
    bounds = _compile(work, cc, profile, bound_obj, source="bounds.c")
    nested = _compile(work, cc, profile, nested_obj, source="nested.c")
    left = directory / "original" / "provider.o"
    right = directory / "swapped" / "provider.o"
    left.parent.mkdir()
    right.parent.mkdir()
    original = _compile(work, cc, profile, left, source="provider.c")
    reordered = _compile(work, cc, profile, right, source="provider.c", swapped=True)
    if original != reordered:
        raise ValueError(f"{profile.name}: diagnostics differ between provider layouts")

    artifact: dict[str, Any] = {
        "compile_exits": {
            "bound_probe": bounds["compile_exit"],
            "nested_probe": nested["compile_exit"],
            "provider": original["compile_exit"],
        },
        "probe_objects": {"bound": _digest(bound_obj), "nested": _digest(nested_obj)},
        "providers": None,
        "client": None,
        "checker": None,
    }
    if original["compile_exit"] == 0:
        old, before = link_warning_provider(cc, profile, left, _EXPORTS, swapped=False)
        new, after = link_warning_provider(cc, profile, right, _EXPORTS, swapped=True)
        key = (before["library"]["sha256"], after["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(old, new)
        artifact.update(
            providers={"original": before, "swapped": after},
            client={
                "original": _client(client, old, profile, 24),
                "swapped": _client(client, new, profile, 34),
            },
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {
            "bound_probe": bounds,
            "nested_probe": nested,
            "provider": original,
            **artifact,
        },
        "artifact_observation": artifact,
    }


def _control_provider(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool = False
) -> Path:
    directory.mkdir()
    obj = directory / "provider.o"
    compiled = _compile(work, cc, profile, obj, source="provider.c", swapped=swapped)
    if (
        compiled["compile_exit"]
        or compiled["diagnostics"]
        or compiled["driver_diagnostics"]
    ):
        raise ValueError(f"unexpected control build {compiled}")
    library, _ = link_warning_provider(cc, profile, obj, _EXPORTS, swapped=swapped)
    return library


def _reported_levels(work: Path, cc: str) -> dict[str, int]:
    settings = {}
    for language in ("c", "c++"):
        for opts in (
            (),
            (STRICT_FLEX,),
            ("-fno-strict-flex-arrays",),
            *((f"{STRICT_FLEX}={n}",) for n in LEVELS),
            (f"{STRICT_FLEX}=0", f"{STRICT_FLEX}=3"),
            (f"{STRICT_FLEX}=3", f"{STRICT_FLEX}=0"),
        ):
            profile = Profile(language, "-O2", opts)
            report = run(
                [
                    cc,
                    "-x",
                    language,
                    f"--help={language}",
                    "-Q",
                    *profile.flags,
                    "-c",
                    "-",
                    "-o",
                    "/dev/null",
                ],
                work,
                "int witness;\n",
            )
            values = [
                line.split()[-1]
                for line in report.stdout.splitlines()
                if line.lstrip().startswith(f"{STRICT_FLEX}=<0,3>")
            ]
            if report.stderr or values != [str(profile.level)]:
                raise ValueError(
                    f"{profile.name}: unexpected strict-flex level {values}, {report.stderr}"
                )
            settings[profile.name] = int(values[0])
    return settings


def _controls(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    default = Profile("c", "-O2", ())
    strict = Profile("c", "-O2", (f"{STRICT_FLEX}=3",))
    baseline = _control_provider(work, cc, default, work / "baseline")
    same = _control_provider(work, cc, strict, work / "strict")
    reordered = _control_provider(work, cc, strict, work / "reordered", swapped=True)
    if baseline.read_bytes() == same.read_bytes():
        raise ValueError(
            "strict tail policy did not change the C provider's object-size code"
        )
    client = work / "client"
    frozen = run(
        [
            cc,
            "-m64",
            "-O2",
            "-x",
            "c",
            "-std=c11",
            "client.c",
            "-x",
            "none",
            baseline,
            "-Wl,-z,now",
            "-Wl,--build-id=none",
            "-o",
            client,
        ],
        work,
    )
    if (
        frozen.stdout
        or frozen.stderr
        or not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError(f"unexpected frozen client build {frozen}")
    invalid = run(
        [cc, "-x", "c", f"{STRICT_FLEX}=4", "-c", "-", "-o", "invalid.o"],
        work,
        "int witness;\n",
        check=False,
    )
    if (
        invalid.stdout
        or invalid.returncode != 1
        or (work / "invalid.o").exists()
        or "is not between 0 and 3" not in invalid.stderr
    ):
        raise ValueError(f"unexpected strict-flex out-of-range check {invalid}")
    return client, {
        "frozen_client_sha256": _digest(client),
        "reported_levels": _reported_levels(work, cc),
        "invalid_level": {"exit": invalid.returncode, "stderr": invalid.stderr},
        "default_client": _client(client, baseline, default, 24),
        "strict_client": _client(client, same, strict, 24),
        "public_comparisons": public_controls(
            work,
            (
                ("same_layout_changed_policy", baseline, same),
                ("reordered_layout", same, reordered),
            ),
        ),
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
    work = work.resolve()
    _sources(work)
    client, controls = _controls(work, cc)
    comparisons: dict[tuple[str, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda profile: _observe(work, cc, client, profile, comparisons),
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
