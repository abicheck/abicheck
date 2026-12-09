"""Replay GCC packing, pragma and warning choices through native ABI evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_packing import (
    NO_PACK,
    PACK,
    PACK_FLAGS,
    PROFILES,
    RECORDS,
    Profile,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import LIBRARY, shared_flags
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_warning_fixtures import compile_warning_source
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_HEADER = """\
#include <stddef.h>

struct Ordinary { unsigned char tag; unsigned int value; unsigned char tail; };
struct Wide { unsigned char tag; long double value; unsigned char tail; };
#pragma pack(push, 2)
struct LocalTwo { unsigned char tag; unsigned int value; unsigned char tail; };
#pragma pack(push, 1)
struct LocalOne { unsigned char tag; unsigned int value; unsigned char tail; };
#pragma pack(pop)
struct RestoredTwo { unsigned char tag; unsigned int value; unsigned char tail; };
#pragma pack(pop)
struct RestoredGlobal { unsigned char tag; unsigned int value; unsigned char tail; };
struct __attribute__((packed)) ExplicitPacked { unsigned char tag; unsigned int value; unsigned char tail; };
"""
_PROBE = """\
#include "packing.h"
#pragma abiforge_unknown
struct __attribute__((packed)) Redundant { int value; };
struct __attribute__((aligned(8))) AlignedInner { int value; };
struct __attribute__((packed)) PackedOuter { char tag; struct AlignedInner inner; };
struct __attribute__((packed)) HistoricalBits {
    unsigned char head:4;
    unsigned char payload:8;
};

extern void inspect(unsigned int *);
void expose(struct ExplicitPacked *record) {
    inspect(&record->value);
}
struct Redundant redundant_witness;
struct PackedOuter outer_witness;
struct HistoricalBits bitfield_witness;
"""
_CLIENT_BYTES = (23, 41, 59, 71, 89)
_EXPORTS = {
    "pack_metric",
    "pack_value_at",
    *(f"pack_anchor_{name}" for name in RECORDS),
}
_EXTERN_C = '#ifdef __cplusplus\nextern "C" {\n#endif\n'
_END_EXTERN_C = "#ifdef __cplusplus\n}\n#endif\n"


def _sources(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    header = _HEADER + _EXTERN_C
    definitions: list[str] = []
    branches: list[str] = []
    for index, name in enumerate(RECORDS):
        header += f"unsigned char pack_anchor_{name}(const struct {name} *value);\n"
        definitions.append(
            f"unsigned char pack_anchor_{name}(const struct {name} *value) {{ return value->tag; }}\n"
        )
        branches.append(
            f"    case {index}: {{\n"
            f"        static const size_t shape[] = {{sizeof(struct {name}), "
            f"__alignof__(struct {name}), offsetof(struct {name}, value), "
            f"offsetof(struct {name}, tail)}};\n"
            "        return shape[metric];\n"
            "    }\n"
        )
    header += (
        "size_t pack_metric(unsigned record, unsigned metric);\n"
        "unsigned char pack_value_at(const unsigned char *bytes);\n" + _END_EXTERN_C
    )
    (work / "packing.h").write_text(header)
    (work / "provider.c").write_text(
        '#include "packing.h"\n'
        + "".join(definitions)
        + "size_t pack_metric(unsigned record, unsigned metric) {\n"
        + "    if (metric >= 4) return 0;\n    switch (record) {\n"
        + "".join(branches)
        + "    default: return 0;\n    }\n}\n"
        + "unsigned char pack_value_at(const unsigned char *bytes) {\n"
        + "    return bytes[offsetof(struct Ordinary, value)];\n"
        + "}\n"
    )
    (work / "probe.c").write_text(_PROBE)
    client_bytes = ", ".join(map(str, _CLIENT_BYTES))
    (work / "client.c").write_text(
        "#include <stdio.h>\n#include <stddef.h>\n"
        "size_t pack_metric(unsigned, unsigned);\n"
        "unsigned char pack_value_at(const unsigned char *);\n"
        "int main(void) {\n"
        f"    static const unsigned char data[] = {{{client_bytes}}};\n"
        f"    for (unsigned record = 0; record < {len(RECORDS)}; ++record)\n"
        "        for (unsigned metric = 0; metric < 4; ++metric)\n"
        '            printf("%zu ", pack_metric(record, metric));\n'
        '    printf("%u\\n", (unsigned)pack_value_at(data));\n'
        "    return 0;\n}\n"
    )


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _compile(
    work: Path, cc: str, profile: Profile, obj: Path, source: str
) -> dict[str, Any]:
    return compile_warning_source(
        work, cc, profile, obj, fixture="packing", source=source, swapped=False
    )


def _elf_layout(path: Path, profile: Profile, kind: str) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if (elf.elfclass, elf["e_machine"], elf["e_type"]) != (64, "EM_X86_64", kind):
            raise ValueError(f"{path}: unexpected packing artifact identity")
        records: dict[str, Any] = {}
        for unit in elf.get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                if die.tag != "DW_TAG_structure_type":
                    continue
                attr = die.attributes.get("DW_AT_name")
                if attr is None or (name := attr.value.decode()) not in RECORDS:
                    continue
                if "DW_AT_byte_size" not in die.attributes:
                    continue
                members = {
                    member.attributes["DW_AT_name"].value.decode(): member.attributes[
                        "DW_AT_data_member_location"
                    ].value
                    for member in die.iter_children()
                    if member.tag == "DW_TAG_member"
                }
                records[name] = {
                    "size": die.attributes["DW_AT_byte_size"].value,
                    "offsets": members,
                }
    expected = {
        name: {"size": size, "offsets": {"tag": 0, "value": value, "tail": tail}}
        for name, (size, _, value, tail) in profile.layouts().items()
    }
    if records != expected:
        raise ValueError(
            f"{profile.name}: incomplete or unexpected DWARF layouts {records}"
        )
    return {"sha256": _digest(path), "records": records}


def _link(cc: str, profile: Profile, obj: Path) -> tuple[Path, dict[str, Any]]:
    lib = obj.with_name(LIBRARY)
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-o", lib],
        obj.parent,
    )
    exports = dynamic_symbols(lib, "--defined-only")
    if (
        linked.stdout
        or linked.stderr
        or set(exports) != _EXPORTS
        or dynamic_symbols(lib, "--undefined-only")
    ):
        raise ValueError(
            f"{profile.name}: unexpected packing provider {linked}, {exports}"
        )
    return lib, {
        "object": _elf_layout(obj, profile, "ET_REL"),
        "library": _elf_layout(lib, profile, "ET_DYN"),
    }


def _control_provider(work: Path, cc: str, profile: Profile, directory: Path) -> Path:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiler = _compile(work, cc, profile, obj, "provider.c")
    if compiler["compile_exit"]:
        raise ValueError(f"{profile.name}: unexpected control refusal {compiler}")
    return _link(cc, profile, obj)[0]


def _client(client: Path, library: Path, profile: Profile) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    expected = [value for row in profile.layouts().values() for value in row]
    expected.append(_CLIENT_BYTES[profile.layouts()["Ordinary"][2]])
    if (
        result.returncode
        or result.stderr
        or result.stdout != " ".join(map(str, expected)) + "\n"
    ):
        raise ValueError(f"{profile.name}: unexpected packing client layout {result}")
    return [int(value) for value in result.stdout.split()]


def _compare(baseline: AbiSnapshot, library: Path, profile: Profile) -> dict[str, Any]:
    checked = CHECKER.judge(baseline, binary_snapshot(library, "new"))
    findings = sorted(
        (item.kind, item.symbol, item.impact or "") for item in checked.findings
    )
    layout_changed = (
        profile.layouts()
        != Profile(profile.language, profile.optimization, ()).layouts()
    )
    expected = "BREAKING" if layout_changed else "NO_CHANGE"
    if checked.verdict != expected or (
        layout_changed
        and not any(kind == "TYPE_FIELD_OFFSET_CHANGED" for kind, _, _ in findings)
    ):
        raise ValueError(
            f"{profile.name}: unexpected packing verdict {checked.verdict}, {findings}"
        )
    return {"verdict": checked.verdict, "findings": findings}


def _observe(
    work: Path,
    cc: str,
    client: Path,
    profile: Profile,
    baseline: AbiSnapshot,
    comparisons: dict[tuple[str, str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    directory.mkdir(parents=True)
    probe_obj = directory / "probe.o"
    provider_obj = directory / "provider.o"
    probe = _compile(work, cc, profile, probe_obj, "probe.c")
    provider = _compile(work, cc, profile, provider_obj, "provider.c")
    artifact: dict[str, Any] = {
        "compile_exits": {
            "probe": probe["compile_exit"],
            "provider": provider["compile_exit"],
        },
        "probe_object_sha256": _digest(probe_obj),
        "provider": None,
        "client": None,
        "checker": None,
    }
    if provider["compile_exit"] == 0:
        library, evidence = _link(cc, profile, provider_obj)
        key = (profile.language, profile.optimization, evidence["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = _compare(baseline, library, profile)
        artifact.update(
            provider=evidence,
            client=_client(client, library, profile),
            checker=comparisons[key],
        )
    return {
        "flags": list(profile.flags),
        "observation": {"probe": probe, "provider_diagnostics": provider, **artifact},
        "artifact_observation": artifact,
    }


def _controls(work: Path, cc: str, baseline: Path) -> tuple[Path, dict[str, Any]]:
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
    imports = dynamic_symbols(client, "--undefined-only")
    if (
        frozen.stdout
        or frozen.stderr
        or not {"pack_metric", "pack_value_at"} <= imports.keys()
    ):
        raise ValueError(f"unexpected frozen client build {frozen}")

    accepted = {}
    for language in ("c", "c++"):
        for options in (
            (),
            *((flag,) for flag in PACK_FLAGS),
            (PACK, f"{PACK}=2", NO_PACK),
        ):
            profile = Profile(language, "-O2", options)
            query = run(
                [
                    cc,
                    "-x",
                    language,
                    *profile.flags,
                    "-Q",
                    "--help=common",
                    "-c",
                    "-",
                    "-o",
                    "/dev/null",
                ],
                work,
                "int witness;\n",
            )
            observed = [
                line.split()[1]
                for line in query.stdout.splitlines()
                if line.strip().startswith(PACK + " ") and len(line.split()) == 2
            ]
            if query.stderr or observed != [
                "[enabled]" if profile.forced else "[disabled]"
            ]:
                raise ValueError(
                    f"{profile.name}: unexpected GCC packing switch {query.stderr}, {observed}"
                )
            accepted[profile.name] = observed[0]

    rejected = {}
    for language in ("c", "c++"):
        for level in (0, 3, 32):
            option = f"{PACK}={level}"
            result = run(
                [cc, "-x", language, option, "-c", "-", "-o", "invalid.o"],
                work,
                "int witness;\n",
                check=False,
            )
            if (
                result.stdout
                or result.returncode != 1
                or (work / "invalid.o").exists()
                or f"structure alignment must be a small power of two, not {level}"
                not in result.stderr
            ):
                raise ValueError(
                    f"{language}, {option}: unexpected packing rejection {result}"
                )
            rejected[f"{language}:{option}"] = {
                "exit": result.returncode,
                "stderr": result.stderr,
            }

    numeric_one = Profile("c", "-O2", (f"{PACK}=1",))
    bare = Profile("c", "-O2", (PACK,))
    numeric_eight = Profile("c", "-O2", (f"{PACK}=8",))
    numeric_sixteen = Profile("c", "-O2", (f"{PACK}=16",))
    numeric_one_lib = _control_provider(work, cc, numeric_one, work / "limit-one")
    bare_lib = _control_provider(work, cc, bare, work / "forced")
    numeric_eight_lib = _control_provider(work, cc, numeric_eight, work / "limit-eight")
    numeric_sixteen_lib = _control_provider(
        work, cc, numeric_sixteen, work / "limit-sixteen"
    )
    return client, {
        "frozen_client_sha256": _digest(client),
        "reported_forced_packing": accepted,
        "out_of_range": rejected,
        "public_comparisons": public_controls(
            work,
            (
                ("pragma_under_bare_and_numeric_one", bare_lib, numeric_one_lib),
                ("wide_alignment_at_eight", baseline, numeric_eight_lib),
                ("natural_layout_at_sixteen", baseline, numeric_sixteen_lib),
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
    baseline_dir = work / "baselines"
    baseline_dir.mkdir()
    baselines = {
        (language, optimization): _control_provider(
            work,
            cc,
            Profile(language, optimization, ()),
            baseline_dir / f"{language}{optimization}",
        )
        for language in ("c", "c++")
        for optimization in ("-O0", "-O2")
    }
    client, controls = _controls(work, cc, baselines["c", "-O2"])
    snapshots = {key: binary_snapshot(path, "old") for key, path in baselines.items()}
    comparisons: dict[tuple[str, str, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda profile: _observe(
            work,
            cc,
            client,
            profile,
            snapshots[profile.language, profile.optimization],
            comparisons,
        ),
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
