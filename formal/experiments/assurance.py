# SPDX-License-Identifier: Apache-2.0
"""Issue and recheck an individual bounded ABI certificate without running a compiler."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

from formal.experiments import (
    certificates,
    enum_fragment as enums,
    func_fragment as funcs,
    layout_fragment as insert,
    member_fragment as members,
    native_evidence as native,
    offset_campaign as offsets,
    projection,
    provenance,
    record_edit_fragment as edit,
    ret_fragment as returns,
    struct_ret_fragment as structs,
)

Data = dict[str, Any]
LEAN = Path(__file__).resolve().parents[1] / "lean"
SIZES = {
    "E10": 6368,
    "E16": 9252,
    "E12": 11372,
    "E13": 2160,
    "E14": 1176,
    "E14b": 1190,
    "E15": 3506,
}


@lru_cache
def model(fragment: str) -> tuple[list[Data], str]:
    if fragment == "E15":
        cases = members.e13_cases() + members.e14_cases() + members.mixed_cases()
        source = LEAN / "member_fragment_cases.json"
        transitions = {
            (a, b, tuple(p)): v
            for a, b, p, v in json.loads(source.read_bytes())["rows"]
        }
        for c in cases:
            if c["lean_call"] is None:
                c["lean_call"] = transitions[
                    c["old_kind"], c["new_kind"], tuple(c["old"])
                ]
        sources = [source, funcs.EXPORT, returns.EXPORT]
    elif fragment == "E14b":
        source = LEAN / "struct_ret_fragment_cases.json"
        sources = [source]
        pairs = {(a, b): v for a, b, v in json.loads(source.read_bytes())["rows"]}
        cases = [{"pair": pair, "call": pairs[pair]} for pair in structs.space()]
    else:
        mod = {**native.TABLES, "E10": insert, "E16": edit}[fragment]
        export = mod.load_export()
        cases = [
            {**r, "expected": export["classes"][r["class"]]} for r in export["rows"]
        ]
        sources = [mod.EXPORT]
    if len(cases) != SIZES[fragment]:
        raise ValueError("model cardinality")
    return cases, hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()


def evaluate(fragment: str, idx: int, lane: str, target: str, evidence: Data) -> Data:
    rows, fingerprint = model(fragment)
    if type(idx) is not int or not 0 <= idx < len(rows):
        raise ValueError("invalid case number")
    row = rows[idx]
    probe, report = evidence["probe"], evidence["report"]
    result: Data = {"model_sha256": fingerprint}
    if fragment in ("E14", "E15"):
        r, a = probe
        offsets.require(
            a.split()[:2] == ["A", str(idx)] and a.split()[2] in ("0", "1"),
            "argument identity",
        )
        offsets.require(
            (r is None and a.split()[2] == "1")
            or (
                r is not None
                and r.split()[:2] == ["R", str(idx)]
                and r.split()[2] in ("0", "1")
            ),
            "return identity",
        )
    if fragment in ("E10", "E16"):
        pair = offsets.layouts(row, {s: {str(idx): probe[s]} for s in ("old", "new")})
        result["offset"] = offsets.verify_case(
            row, row["expected"], pair, report, target, lane
        )
        for change in report:
            offsets.require(
                change["symbol"].split("::")[0] == f"s{idx}", "foreign record"
            )
    elif fragment in native.TABLES:
        expected = row["expected"]
        if fragment == "E12":
            for side in ("old", "new"):
                offsets.require(
                    probe[side] == list(enums._expected(row, side)),
                    "enum values",
                )
            for c in report:
                m = enums._SUBJ.fullmatch(c["symbol"])
                offsets.require(m is not None and int(m[1]) == idx, "foreign enum")
            finding = enums.observed(report)
        else:
            offsets.require(
                all(c["symbol"] == f"f{idx}" for c in report), "foreign function"
            )
            if fragment == "E13":
                offsets.require(isinstance(probe, str), "argument observation")
                intact = funcs.observed_call(row, probe)
                finding = funcs.observed_report(report)
            else:
                args, intact = returns.observed(row, *probe)
                offsets.require(args == row["args"], "argument transport")
                finding = returns.observed_report(report)
            offsets.require(intact == row["call"], "call transport")
            result["call_intact"] = intact
        offsets.require(
            finding == (sorted(expected["findings"]), expected["verdict"]),
            "report differs from Lean",
        )
        result.update(findings=finding[0], verdict=finding[1])
    elif fragment == "E14b":
        clean, words = probe
        offsets.require(
            type(clean) is bool and (not clean or words is not None),
            "missing return probe",
        )
        intact = structs.oracle([row["pair"]], ({0: clean}, {0: words}))[0]
        offsets.require(
            intact == row["call"] and report == ("preserved" if intact else "broken"),
            "struct return",
        )
        result["call_intact"] = intact
    elif fragment == "E15":
        intact = members.observed(row, *probe)
        offsets.require(intact == row["lean_call"], "member call")
        status = "preserved" if intact else "broken"
        if lane == "execution":
            offsets.require(report is None, "unexpected legacy member report")
            status = "unassessed"
        else:
            offsets.require(
                report == {"symbol": f"mf{idx}", "status": status},
                "member detector disagreement",
            )
        result.update(call_intact=intact, detector=status)
    return result


def issue(
    fragment: str, idx: int, lane: str, profile: Data, probe: Any, report: Any
) -> Data:
    target = profile["target"]
    compiler = profile.get("compiler", profile.get("cc"))
    offsets.require(
        compiler in (("clang++", "g++") if fragment == "E15" else ("gcc", "clang")),
        "compiler",
    )
    digest = profile["artifacts_sha256"]
    offsets.require(
        len(digest) == 64 and len(bytes.fromhex(digest)) == 32, "artifact digest"
    )
    offsets.require(
        target.startswith("x86_64-") and "linux" in target and bool(profile["version"]),
        "profile",
    )
    lanes = (
        edit.LANES
        if fragment == "E16"
        else ("execution", "both")
        if fragment == "E15"
        else ("both",)
    )
    offsets.require(lane in lanes, "invalid lane")
    evidence = {"probe": probe, "report": report}
    result = evaluate(fragment, idx, lane, target, evidence)
    return {
        "schema": 1,
        "id": f"{fragment}/{idx}/{lane}",
        "profile": profile,
        "evidence": evidence,
        "result": result,
    }


def recheck(record: Data) -> Data:
    fragment, idx, lane = record["id"].split("/")
    if fragment in projection.TABLES:
        projection.verify(record)
    reconstructed = issue(
        fragment, int(idx), lane, record["profile"], **record["evidence"]
    )
    offsets.require(
        certificates.encode(record) == certificates.encode(reconstructed),
        "invalid certificate",
    )
    result: Data = reconstructed["result"]
    return result


def artifacts(path: Path) -> str:
    manifest = {
        p.name: offsets.digest(p) for p in sorted(path.iterdir()) if p.is_file()
    }
    return hashlib.sha256(certificates.encode(manifest)).hexdigest()


def native_cases(path: Path) -> Iterator[Data]:
    data = offsets.read(path / "evidence.json")
    fragment = data["fragment"]
    profile = {k: data[k] for k in ("compiler", "version", "target")}
    profile["artifacts_sha256"] = artifacts(path)
    limit = data["limit"]
    profile["collection_sha256"] = provenance.verify(
        path, fragment, data["compiler"], limit
    )
    n = SIZES[fragment] if limit is None else limit
    offsets.require(type(n) is int and 0 < n <= SIZES[fragment], "invalid sample size")
    ids = set(map(str, range(n)))
    observations = data["probe"]
    reports = data.get("reports", {})
    offsets.require(set(reports) <= ids, "stray report")
    if fragment == "E12":
        indices = [observations["old"], observations["new"]]
    elif fragment == "E13":
        indices = [observations]
    elif fragment == "E14":
        indices = [observations[1]]
    elif fragment == "E14b":
        indices = [observations[0], reports]
    else:
        indices = [observations["A"], reports]
    offsets.require(
        all(set(keys) == ids for keys in indices), "incomplete probe domain"
    )
    for idx in range(n):
        k = str(idx)
        probe: Any
        report = reports.get(k, [])
        if fragment == "E12":
            probe = {s: observations[s][k] for s in ("old", "new")}
        elif fragment == "E13":
            probe = observations[k]
        elif fragment == "E14":
            probe = [observations[0].get(k), observations[1][k]]
        elif fragment == "E14b":
            probe = [observations[0][k], observations[1].get(k)]
        else:
            probe = [observations["R"].get(k), observations["A"][k]]
        try:
            yield issue(
                fragment,
                idx,
                "both",
                profile,
                probe,
                report,
            )
        except ValueError as exc:
            raise ValueError(f"{fragment}/{idx}: {exc}") from exc


def offset_cases(root: Path, fragment: str, cc: str) -> Iterator[Data]:
    offsets.verify_fragment(root, fragment, cc)
    yield from _offset_records(root / fragment, fragment, cc)


def _offset_records(folder: Path, fragment: str, cc: str) -> Iterator[Data]:
    profile = offsets.read(folder / "profile.json")
    profile["artifacts_sha256"] = artifacts(folder)
    profile["collection_sha256"] = provenance.verify(folder, fragment, cc, None)
    probes = offsets.read(folder / "layout.json")
    for lane in edit.LANES if fragment == "E16" else ("both",):
        suffix = "" if fragment == "E10" else "_" + lane
        groups = edit._by_record(offsets.read(folder / f"compare_{cc}{suffix}.json"))
        for idx in range(SIZES[fragment]):
            yield issue(
                fragment,
                idx,
                lane,
                profile,
                {s: probes[s][str(idx)] for s in ("old", "new")},
                groups.get(f"s{idx}", []),
            )


def replay_campaign(
    bundle: Path,
    index: Path,
    fragment: str,
    cc: str,
    limit: int | None = None,
    collection: Path | None = None,
) -> int:
    """Require the domain requested by the caller, independent of the index."""
    size = SIZES[fragment]
    if limit is not None:
        if (
            fragment in ("E10", "E16")
            or type(limit) is not int
            or not 0 < limit <= size
        ):
            raise ValueError("invalid sample domain")
        size = limit
    lanes = ("hdr", "dwarf", "both") if fragment == "E16" else ("both",)
    expected = {f"{fragment}/{i}/{lane}" for i in range(size) for lane in lanes}
    compiler = {"gcc": "g++", "clang": "clang++"}[cc] if fragment == "E15" else cc
    identity = None
    # An index authenticates the issuer's bytes. It cannot tell whether
    # the issuer attached the right measurements to each case. Reconstruct
    # them from the named collection, keeping only digests to allow reordering.
    collected: dict[str, bytes] = {}
    if collection is not None:
        manifest = provenance.verify(collection, fragment, compiler, limit)
        raw = (
            _offset_records(collection, fragment, cc)
            if fragment in ("E10", "E16")
            else native_cases(collection)
        )
        for item in raw:
            if item["profile"]["collection_sha256"] != manifest:
                raise ValueError("unbound collection")
            collected[item["id"]] = hashlib.sha256(certificates.encode(item)).digest()
        if collected.keys() != expected:
            raise ValueError("collection domain mismatch")
    for record in certificates.replay(bundle, index):
        key = record["id"]
        if key not in expected:
            raise ValueError(f"unexpected case {key}")
        expected.remove(key)
        profile = record["profile"]
        if profile.get("compiler", profile.get("cc")) != compiler:
            raise ValueError("wrong compiler")
        if identity is None:
            identity = profile
        if identity != profile:
            raise ValueError("mixed profiles")
        if collection is not None and (
            hashlib.sha256(certificates.encode(record)).digest() != collected[key]
        ):
            raise ValueError(f"certificate differs from collection: {key}")
        recheck(record)
    if expected:
        raise ValueError(f"missing {len(expected)} cases including {min(expected)}")
    return size * len(lanes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--native", type=Path)
    group.add_argument("--offset", type=Path)
    group.add_argument("--case")
    group.add_argument("--replay", action="store_true")
    parser.add_argument("--fragment", choices=tuple(SIZES))
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--index", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--collection", type=Path)
    args = parser.parse_args()
    if args.collection is not None and not args.replay:
        parser.error("--collection requires --replay")
    if args.replay:
        if not args.index or not args.fragment:
            parser.error("supply a trusted --index and expected --fragment")
        print(
            replay_campaign(
                args.bundle,
                args.index,
                args.fragment,
                args.cc,
                args.limit,
                args.collection,
            )
        )
    elif args.case is not None:
        if not args.index:
            parser.error("supply a trusted --index")
        print(
            json.dumps(
                recheck(certificates.fetch(args.bundle, args.case, args.index)),
                indent=2,
            )
        )
    elif args.native:
        certificates.store(args.bundle, native_cases(args.native))
    else:
        if args.fragment not in ("E10", "E16"):
            parser.error("select --fragment E10 or E16")
        certificates.store(
            args.bundle, offset_cases(args.offset, args.fragment, args.cc)
        )


if __name__ == "__main__":
    main()
