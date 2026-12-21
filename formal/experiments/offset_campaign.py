# SPDX-License-Identifier: Apache-2.0
"""Native collection and offline verification for E10 and E16."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from abiforge.checkers.offset_certificate import certify
from formal.experiments import (
    layout_fragment as insert,
    offset_insert_client as client_probe,
    record_edit_fragment as edit,
)


def save(path: Path, data: object) -> None:
    path.write_text(
        json.dumps(data, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


def collect(root: Path, fragment: str, cc: str) -> None:
    from formal.experiments.provenance import capture

    with capture(root / fragment, fragment, cc):
        _collect(root, fragment, cc)


def _collect(root: Path, fragment: str, cc: str) -> None:
    out = root / fragment
    out.mkdir(parents=True)
    target = subprocess.check_output([cc, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(target)
    save(
        out / "profile.json",
        {
            "cc": cc,
            "target": target,
            "version": subprocess.check_output(
                [cc, "--version"], text=True
            ).splitlines()[0],
        },
    )
    print(fragment, "building", flush=True)
    if fragment == "E10":
        rows = insert.load_export()["rows"]
        insert._write_sources(out, rows)
        save(out / "layout.json", insert._build(out, cc))
        save(out / "clients.json", client_probe.observe(out, cc, len(rows)))
        print(fragment, "comparing", flush=True)
        code, _ = insert._compare(out, cc)
        save(out / "exits.json", {"both": code})
    else:
        edit._write_sources(
            out,
            edit.load_export()["rows"],
            edit.controls(),
            client_batch=128 if cc == "clang" else 0,
        )
        built = edit._build(out, cc)
        save(out / "layout.json", built["layout"])
        finish_edit(out, cc, built["consumer"])
    print(fragment, "collected", flush=True)


def finish_edit(out: Path, cc: str, clients: dict[str, Any]) -> None:
    save_clients(out, clients)
    exits = {}
    for lane in edit.LANES:
        print("E16 comparing", cc, lane, flush=True)
        exits[lane] = edit._compare(out, cc, lane)[0]
    save(out / "exits.json", exits)


def save_clients(out: Path, clients: dict[str, Any]) -> None:
    # Float reinterpretations include NaN. Keep them out of JSON number tokens.
    save(
        out / "clients.json",
        {
            side: [
                [
                    list(key),
                    {str(k): repr(v) for k, v in value.items()}
                    if key[0] == "W"
                    else value,
                ]
                for key, value in reads.items()
            ]
            for side, reads in clients.items()
        },
    )


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition: bool, context: str) -> None:
    if not condition:
        raise ValueError(context)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_sources(
    out: Path,
    fragment: str,
    rows: list[dict[str, Any]],
    checksum: str,
    *,
    client_batch: int = 0,
) -> None:
    """Bind the generated sources to the ordered Lean export and independent enumeration."""
    mod = insert if fragment == "E10" else edit
    ordered = [mod.Program(row["old_body"], row["new_body"]) for row in rows]
    generated = mod.generate()
    size = 6368 if fragment == "E10" else 9252
    require(
        len(ordered) == len(set(ordered)) == len(generated) == size
        and set(ordered) == set(generated),
        f"{fragment}: coverage or multiplicity",
    )
    require(
        str(mod.fnv1a64(ordered)) == checksum, f"{fragment}: Lean generation checksum"
    )
    with TemporaryDirectory() as directory:
        ref = Path(directory)
        if fragment == "E10":
            insert._write_sources(ref, rows)
        else:
            edit._write_sources(ref, rows, edit.controls(), client_batch=client_batch)
        for path in ref.iterdir():
            require(
                digest(path) == digest(out / path.name),
                f"{fragment}: {path.name} differs",
            )


def layouts(
    row: dict[str, Any], probes: dict[str, Any]
) -> tuple[list[dict[str, int]], list[dict[str, int]]]:
    """Resolve field identity from each declaration, never from its ordinal on the other side."""
    expected: list[dict[str, int]] = []
    observed: list[dict[str, int]] = []
    for side in ("old", "new"):
        names = [
            decl.split()[-1] for decl in row[side + "_body"].split(";") if decl.strip()
        ]
        actual = probes[side][str(row["id"])]
        require(
            actual == row[side]
            and all(type(n) is int for n in [*actual[0], *actual[1:]]),
            f"s{row['id']} {side}: measured layout differs",
        )
        require(len(names) == len(set(names)), "duplicate field identity")
        for dest, data in ((expected, row[side]), (observed, actual)):
            dest.append(
                {name: offset * 8 for name, offset in zip(names, data[0], strict=True)}
            )
    return expected, observed


def client_observations(data: dict[str, Any], count: int) -> dict[str, Any]:
    reads = {}
    for side in ("old", "new"):
        entries = data[side]
        fields = {
            tuple(key): (
                {int(k): float(v) for k, v in value.items()} if key[0] == "W" else value
            )
            for key, value in entries
        }
        require(
            len(fields) == len(entries) == count * edit.ROUNDS * 2,
            f"{side}: client multiplicity",
        )
        reads[side] = fields
    return reads


def verify_case(
    row: dict[str, Any],
    cls: dict[str, Any],
    pair: tuple[list[dict[str, int]], list[dict[str, int]]],
    changes: list[dict[str, Any]],
    target: str,
    lane: str,
) -> dict[str, Any]:
    name = f"s{row['id']}"
    result = certify({"changes": changes}, name, target, True, *pair)
    require(result["status"] in ("verified", "no_offset_change"), result["reason"])
    expected = sorted(
        f.split(":")[1]
        for f in cls["findings"]
        if f.startswith("type_field_offset_changed:")
    )
    require(
        sorted(c["field"] for c in result["claims"]) == expected,
        "Lean offset projection",
    )
    if "edit" in row:
        judgement = edit.judge(row, cls, lane, changes, True)
        require(judgement["outcome"] == "agree", str(judgement))
    else:
        require(
            insert.observed(changes) == (sorted(cls["findings"]), cls["verdict"]),
            "E10 report mismatch",
        )
    return result


def verify_fragment(root: Path, fragment: str, cc: str) -> dict[str, Any]:
    out = root / fragment
    profile = read(out / "profile.json")
    target = profile["target"]
    require(
        profile["cc"] == cc and target.startswith("x86_64-") and "linux" in target,
        "target",
    )
    mod = insert if fragment == "E10" else edit
    data = mod.load_export()
    rows = data["rows"]
    check_sources(
        out,
        fragment,
        rows,
        data["gen_fnv1a64"],
        client_batch=128 if cc == "clang" else 0,
    )
    probes = read(out / "layout.json")
    ids = {str(row["id"]) for row in rows}
    require(
        set(probes) == {"old", "new"}
        and all(set(side) == ids for side in probes.values()),
        "probe IDs",
    )
    pairs = [layouts(row, probes) for row in rows]
    lanes = ("both",) if fragment == "E10" else edit.LANES
    exits = read(out / "exits.json")
    require(exits == dict.fromkeys(lanes, 4), f"{fragment}: batch CLI exits {exits}")
    clients = (
        client_observations(read(out / "clients.json"), len(rows))
        if fragment == "E16"
        else {}
    )
    summary: dict[str, Any] = {
        "profile": profile,
        "cases": len(rows),
        "layout_checks": len(rows) * 2,
        "export_sha256": digest(mod.EXPORT),
        "lanes": {},
        "controls": len(edit.controls()) if clients else 0,
    }
    for lane in lanes:
        suffix = "" if fragment == "E10" else "_" + lane
        report = read(out / f"compare_{cc}{suffix}.json")
        require(report["verdict"] == "BREAKING", "batch verdict")
        groups = edit._by_record(report)
        unexpected = set(groups) - {"s" + key for key in ids}
        require(not unexpected, f"control or stray groups: {sorted(unexpected)[:5]}")
        counts: Counter[str] = Counter()
        if fragment == "E10":
            require(
                (out / "consumer.c").read_text(encoding="utf-8")
                == client_probe.source(len(rows)),
                "E10 client source",
            )
            counts["clients_changed"] = client_probe.check(
                rows, read(out / "clients.json")
            )
            counts["clients_checked"] = len(rows)
        claims_digest = hashlib.sha256()
        for row, pair in zip(rows, pairs, strict=True):
            name = f"s{row['id']}"
            changes = groups.get(name, [])
            try:
                result = verify_case(
                    row, data["classes"][row["class"]], pair, changes, target, lane
                )
                if clients and lane == "both":
                    client = edit.consumer_judge(
                        row, clients, edit.observed(changes)[0]
                    )
                    require(
                        client["model_ok"] and not client["unexplained"], str(client)
                    )
                    counts["clients_checked"] += 1
                    counts["clients_changed"] += bool(client["changed_fields"])
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{cc}/{fragment}/{lane}/{name}: {exc}") from exc
            counts[result["status"]] += 1
            counts["offset_claims"] += len(result["claims"])
            claims_digest.update(
                json.dumps([name, result], sort_keys=True).encode() + b"\n"
            )
        summary["lanes"][lane] = {
            **counts,
            "projection_sha256": claims_digest.hexdigest(),
        }
        del groups, report
    return summary


def receipt(root: Path, cc: str) -> dict[str, Any]:
    fragments = {name: verify_fragment(root, name, cc) for name in ("E10", "E16")}
    require(
        fragments["E10"]["profile"] == fragments["E16"]["profile"],
        "mixed producer profiles",
    )
    return {
        "schema": 1,
        "fragments": fragments,
        "rule": "type_field_offset_changed",
        "unit": "bits",
        "assumptions": [
            "LP64 SysV x86-64, byte size 8",
            "stable field names, public pointer API",
            "trusted Lean exports, compiler, fixtures and report collection",
            "E10 observes f0 only; E16 has two read/write rounds per provider",
        ],
        "files": {
            str(p.relative_to(root)): digest(p)
            for f in fragments
            for p in sorted((root / f).rglob("*"))
            if p.is_file()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    root = args.out.resolve()
    path = root / "receipt.json"
    if not args.replay:
        root.mkdir(parents=True)
        for fragment in ("E10", "E16"):
            collect(root, fragment, args.cc)
    result = receipt(root, args.cc)
    if args.replay:
        require(read(path) == result, "receipt or evidence changed")
    else:
        save(path, result)
    print(json.dumps(result["fragments"], indent=2))


if __name__ == "__main__":
    main()
