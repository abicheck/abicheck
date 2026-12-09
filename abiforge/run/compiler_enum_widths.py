"""Replay GCC enum and wchar choices through compiled ABI surfaces."""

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
from abiforge.model.compiler_enum_widths import ENUM, PROFILES, RETIRED, WCHAR, Profile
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

enum ByteRange { ByteZero, ByteTop = 255 };
enum AboveByte { AboveByteZero, FirstWideByte = 256 };
enum ShortRange { ShortZero, ShortTop = 65535 };
enum AboveShort { AboveShortZero, FirstWideShort = 65536 };
enum SignedByte { SignedBottom = -128, SignedTop = 127 };
enum BelowSignedByte { FirstWideSigned = -129, WideSignedTop = 127 };
#if defined(__cplusplus) || __STDC_VERSION__ > 201710L
# define HAS_FIXED_ENUM 1
enum FixedEnum : unsigned int { FixedZero, FixedOne };
#endif

struct WidthTypes {
    enum ByteRange b;
    enum AboveByte bwide;
    enum ShortRange s;
    enum AboveShort swide;
    enum SignedByte i;
    enum BelowSignedByte iwide;
#ifdef HAS_FIXED_ENUM
    enum FixedEnum fixed;
#endif
};
struct WidthPacket { char tag; enum ByteRange kind; wchar_t letter; char tail; };
"""
_PROVIDER = """\
#include "widths.h"

#ifdef __cplusplus
extern "C" {
#endif
unsigned int width_anchor_types(const struct WidthTypes *types) { return types->b; }
unsigned int width_anchor_packet(const struct WidthPacket *packet) { return packet->kind; }
unsigned long width_metric(unsigned int index) {
    static const unsigned long values[] = {
        sizeof(enum ByteRange), sizeof(enum AboveByte), sizeof(enum ShortRange),
        sizeof(enum AboveShort), sizeof(enum SignedByte), sizeof(enum BelowSignedByte),
#ifdef HAS_FIXED_ENUM
        sizeof(enum FixedEnum),
#else
        0,
#endif
        sizeof(wchar_t), __WCHAR_MAX__,
        sizeof(struct WidthPacket), __alignof__(struct WidthPacket),
        offsetof(struct WidthPacket, kind), offsetof(struct WidthPacket, letter),
        offsetof(struct WidthPacket, tail),
    };
    return index < sizeof(values) / sizeof(values[0]) ? values[index] : 0;
}
unsigned int width_convert(unsigned int input) { return (unsigned int)(wchar_t)input; }
unsigned int width_read(const unsigned char *data) {
    return data[offsetof(struct WidthPacket, letter)];
}
#ifdef __cplusplus
}
#endif
"""
_PROBE = """\
enum First { FirstZero, FirstTop = 127 };
enum Second { SecondZero, SecondTop = 127 };
int compare(enum First a, enum Second b) { return a == b; }
int order(int value, unsigned int count) { return value < count; }
#ifdef __cplusplus
int combine(enum First a, enum Second b) { return a + b; }
double add_float(enum First a, double b) { return a + b; }
enum Declaration : int;
enum Declaration : int elaborated;
#else
enum First convert(enum Second item) { return item; }
extern void report(enum First);
extern void report(unsigned int);
#endif
"""
_CLIENT = """\
#include <stdio.h>
unsigned long width_metric(unsigned int);
unsigned int width_convert(unsigned int);
unsigned int width_read(const unsigned char *);
int main(void) {
    static const unsigned char old_packet[] = {23, 41, 59, 71, 89, 97, 103, 107, 109};
    for (unsigned int i = 0; i < 14; ++i)
        printf("%lu ", width_metric(i));
    printf("%u %u\\n", width_convert(0x12345u), width_read(old_packet));
    return 0;
}
"""
_CLIENT_BYTES = (23, 41, 59, 71, 89, 97, 103, 107, 109)
_CLIENT_IMPORTS = {"width_metric", "width_convert", "width_read"}
_EXPORTS = {"width_anchor_types", "width_anchor_packet", *_CLIENT_IMPORTS}


def _digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _compile(
    work: Path, cc: str, profile: Profile, directory: Path, source: str
) -> dict[str, Any]:
    return compile_warning_source(
        work,
        cc,
        profile,
        directory / f"{source}.o",
        fixture="enum-widths",
        source=f"{source}.c",
        swapped=False,
    )


def _elf_layout(path: Path, profile: Profile, kind: str) -> dict[str, Any]:
    expected_enums = profile.enum_shapes
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if (elf.elfclass, elf["e_machine"], elf["e_type"]) != (64, "EM_X86_64", kind):
            raise ValueError(f"{path}: unexpected enum artifact identity")
        enums: dict[str, tuple[int, int]] = {}
        packet: dict[str, Any] = {}
        wchar: tuple[int, int] | None = None
        for unit in elf.get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                attr = die.attributes.get("DW_AT_name")
                if attr is None:
                    continue
                name = attr.value.decode()
                if die.tag == "DW_TAG_enumeration_type" and name in expected_enums:
                    underlying = die.get_DIE_from_attribute("DW_AT_type").attributes
                    size = die.attributes["DW_AT_byte_size"].value
                    encoding = underlying["DW_AT_encoding"].value
                    if size != underlying["DW_AT_byte_size"].value:
                        raise ValueError(f"{path}: inconsistent enum width for {name}")
                    enums[name] = (size, encoding)
                if die.tag == "DW_TAG_structure_type" and name == "WidthPacket":
                    members = {
                        member.attributes["DW_AT_name"].value.decode(): member
                        for member in die.iter_children()
                        if member.tag == "DW_TAG_member"
                    }
                    packet = {
                        "size": die.attributes["DW_AT_byte_size"].value,
                        "offsets": {
                            field: member.attributes["DW_AT_data_member_location"].value
                            for field, member in members.items()
                        },
                    }
                    base = members["letter"].get_DIE_from_attribute("DW_AT_type")
                    while base.tag == "DW_TAG_typedef":
                        base = base.get_DIE_from_attribute("DW_AT_type")
                    wchar = (
                        base.attributes["DW_AT_byte_size"].value,
                        base.attributes["DW_AT_encoding"].value,
                    )
    size, _, enum_field, letter, tail = profile.packet
    expected_packet = {
        "size": size,
        "offsets": {"tag": 0, "kind": enum_field, "letter": letter, "tail": tail},
    }
    expected_wchar = (2, 7) if profile.enabled(WCHAR) else (4, 5)
    if (enums, packet, wchar) != (expected_enums, expected_packet, expected_wchar):
        raise ValueError(
            f"{profile.name}: unexpected DWARF enum, packet or wchar data {enums}, {packet}, {wchar}"
        )
    return {"sha256": _digest(path), "enums": enums, "packet": packet, "wchar": wchar}


def _link(cc: str, profile: Profile, directory: Path) -> tuple[Path, dict[str, Any]]:
    obj = directory / "provider.o"
    library = directory / LIBRARY
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj, "-o", library],
        directory,
    )
    if (
        linked.stdout
        or linked.stderr
        or set(dynamic_symbols(library, "--defined-only")) != _EXPORTS
        or dynamic_symbols(library, "--undefined-only")
    ):
        raise ValueError(f"{profile.name}: unexpected enum provider link {linked}")
    return library, {
        "object": _elf_layout(obj, profile, "ET_REL"),
        "library": _elf_layout(library, profile, "ET_DYN"),
    }


def _control_provider(work: Path, cc: str, profile: Profile, directory: Path) -> Path:
    directory.mkdir(parents=True)
    compiler = _compile(work, cc, profile, directory, "provider")
    if compiler["compile_exit"]:
        raise ValueError(f"{profile.name}: unexpected control refusal {compiler}")
    return _link(cc, profile, directory)[0]


def _run_client(client: Path, library: Path, profile: Profile) -> list[int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
    )
    width = profile.enabled(WCHAR)
    expected = [size for size, _ in profile.enum_shapes.values()]
    if not profile.has_fixed_enum:
        expected.append(0)
    expected.extend((2, 65535) if width else (4, 2147483647))
    expected.extend(profile.packet)
    expected.extend((0x2345 if width else 0x12345, _CLIENT_BYTES[profile.packet[3]]))
    if (
        result.returncode
        or result.stderr
        or result.stdout != " ".join(map(str, expected)) + "\n"
    ):
        raise ValueError(f"{profile.name}: unexpected frozen width results {result}")
    return [int(value) for value in result.stdout.split()]


def _compare(baseline: AbiSnapshot, library: Path, profile: Profile) -> dict[str, Any]:
    checked = CHECKER.judge(baseline, binary_snapshot(library, "new"))
    findings = sorted(
        (item.kind, item.symbol, item.impact or "") for item in checked.findings
    )
    expected = (
        "BREAKING" if profile.enabled(ENUM) or profile.enabled(WCHAR) else "NO_CHANGE"
    )
    enum_changes = {
        (name, impact)
        for kind, name, impact in findings
        if kind == "ENUM_UNDERLYING_SIZE_CHANGED"
    }
    expected_enum_changes = {
        (name, "BREAKING")
        for name, (size, _) in profile.enum_shapes.items()
        if size != 4
    }
    if (
        checked.verdict != expected
        or enum_changes != expected_enum_changes
        or (
            expected == "BREAKING"
            and ("TYPE_FIELD_OFFSET_CHANGED", "WidthPacket", "BREAKING") not in findings
        )
    ):
        raise ValueError(
            f"{profile.name}: unexpected enum or wchar verdict {checked.verdict}, {findings}"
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
    probe = _compile(work, cc, profile, directory, "probe")
    provider = _compile(work, cc, profile, directory, "provider")
    artifact: dict[str, Any] = {
        "compile_exits": {
            "probe": probe["compile_exit"],
            "provider": provider["compile_exit"],
        },
        "probe_object_sha256": _digest(directory / "probe.o"),
        "provider": None,
        "client": None,
        "checker": None,
    }
    if provider["compile_exit"] == 0:
        library, evidence = _link(cc, profile, directory)
        key = (profile.standard, profile.optimization, evidence["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = _compare(baseline, library, profile)
        artifact.update(
            provider=evidence,
            client=_run_client(client, library, profile),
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
    if (
        frozen.stdout
        or frozen.stderr
        or not _CLIENT_IMPORTS <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError(f"unexpected width client build {frozen}")
    providers = {
        name: _control_provider(work, cc, Profile("c11", "-O2", flags), work / name)
        for name, flags in (
            ("enum_only", (ENUM,)),
            ("wchar_only", (WCHAR,)),
            ("both_widths", (ENUM, WCHAR)),
            ("retired_switch", (RETIRED,)),
        )
    }
    return client, {
        "frozen_client_sha256": _digest(client),
        "public_comparisons": public_controls(
            work,
            tuple((name, baseline, library) for name, library in providers.items()),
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
    work.mkdir(parents=True, exist_ok=True)
    for name, source in (
        ("widths.h", _HEADER),
        ("provider.c", _PROVIDER),
        ("probe.c", _PROBE),
        ("client.c", _CLIENT),
    ):
        (work / name).write_text(source)
    baseline_keys = dict.fromkeys((p.standard, p.optimization) for p in PROFILES)
    baselines = {
        (standard, opt): _control_provider(
            work,
            cc,
            Profile(standard, opt, ()),
            work / "baselines" / f"{standard}{opt}",
        )
        for standard, opt in baseline_keys
    }
    client, controls = _controls(work, cc, baselines["c11", "-O2"])
    snapshots = {key: binary_snapshot(path, "old") for key, path in baselines.items()}
    comparisons: dict[tuple[str, str, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda p: _observe(
            work,
            cc,
            client,
            p,
            snapshots[p.standard, p.optimization],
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
            Path(tmp),
            args.cc,
            reference=reference,
            artifacts_only=args.artifacts,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
