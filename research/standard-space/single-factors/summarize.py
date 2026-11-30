"""Export compact, comparable observations from single-factor campaign receipts."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from literal_reduction import DRAFT as LITERAL_DRAFT, SPELLINGS


def grammar_counts(draft, grammar):
    witnessed = {head for head, examples in grammar.items() if examples}
    scoped = set(SPELLINGS) if draft == LITERAL_DRAFT else set()
    if missing := scoped.difference(grammar):
        raise ValueError(f"{draft}: rule cites absent productions {sorted(missing)}")
    classified = witnessed | scoped
    return (
        len(grammar),
        len(witnessed),
        len(scoped),
        len(classified),
        len(grammar) - len(classified),
    )


def write_csv(path, header, rows):
    with path.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def summarize(receipts, out):
    profiles = []
    cases = defaultdict(set)
    options = defaultdict(set)
    trials = defaultdict(set)
    for r in receipts:
        compiler, std = r["compiler"], r["standard"]
        backend, target = r["backend"], r["target"]
        if any(p[:4] == (compiler, std, backend, target) for p in profiles):
            raise ValueError(f"duplicate profile: {compiler} {std} {backend} {target}")
        for flag, groups in r["options"].items():
            options[compiler, flag].update(groups)
        measured = [
            row
            for row in r["option_trials"]
            if row["flag"] and "unavailable" not in row
        ]
        for row in measured:
            flag = row["flag"]
            spellings = r.get("optimizer_toggles", {}).get(flag, [])
            if flag in r["options"]:
                spellings = [*spellings, flag]
            elif flag.startswith("-fno-") and "-f" + flag[5:] in r["options"]:
                spellings = [*spellings, "-f" + flag[5:]]
            elif flag.startswith("-fpack-struct="):
                spellings = [k for k in r["options"] if k.startswith("-fpack-struct=<")]
            elif (
                len(flag) == 3
                and flag.startswith("-O")
                and flag[2].isdigit()
                and "-O<number>" in r["options"]
            ):
                spellings = ["-O<number>"]
            for spelling in spellings:
                trials[compiler, spelling].add(flag)
        profiles.append(
            (
                compiler,
                std,
                r["backend"],
                r["target"],
                r["draft"],
                *grammar_counts(r["draft"], r["grammar"]),
                len(r["parameters"]),
                len(r["header_edits"]),
                len(r["options"]),
                len(measured),
                sum(
                    row["checker"]["verdict"] not in ("UNAVAILABLE", "REFUSED")
                    for row in measured
                ),
                sum(
                    bool(row.get("dwarf_fallback"))
                    and row["dwarf_fallback"]["verdict"]
                    not in ("UNAVAILABLE", "REFUSED")
                    for row in measured
                ),
            )
        )
        for kind in ("parameters", "header_edits", "option_trials"):
            for row in r[kind]:
                if kind == "option_trials":
                    name = row["flag"] or "(baseline)"
                    observation = (
                        "unsupported"
                        if "unavailable" in row
                        else ",".join(
                            r["option_observations"][i] for i in row["changed_indices"]
                        )
                        or "unchanged"
                    )
                else:
                    name = row["name"]
                    accepted = (
                        row["frozen_object_links"]
                        if kind == "parameters"
                        else row["old_client_compiles"]
                    )
                    observation = "accepted" if accepted else "rejected"
                result = row.get("checker", {})
                key = (
                    compiler,
                    backend,
                    target,
                    kind,
                    name,
                    row.get("grammar", ""),
                    observation,
                    row.get("imported_symbol", ""),
                    row.get("attributed_break", ""),
                    result.get("verdict", ""),
                    (row.get("dwarf_fallback") or {}).get("verdict", ""),
                    "|".join(sorted({k for k, _ in result.get("findings", [])})),
                )
                cases[key].add(std)
    write_csv(
        out / "profiles.csv",
        (
            "compiler",
            "standard",
            "backend",
            "target",
            "draft",
            "production_heads",
            "heads_with_direct_witness",
            "heads_with_scoped_reduction",
            "heads_with_witness_or_scoped_reduction",
            "heads_without_either",
            "parameter_edits",
            "header_edits",
            "advertised_spellings",
            "flag_variants_observed",
            "flag_variants_with_header_verdict",
            "additional_dwarf_verdicts",
        ),
        sorted(profiles),
    )
    write_csv(
        out / "observations.csv",
        (
            "compiler",
            "backend",
            "target",
            "campaign",
            "case",
            "production",
            "client_observation",
            "imported_symbol",
            "attributed_break",
            "checker_verdict",
            "dwarf_fallback_verdict",
            "finding_kinds",
            "standards",
        ),
        [(*k, "|".join(sorted(v))) for k, v in sorted(cases.items())],
    )
    write_csv(
        out / "options.csv",
        ("compiler", "advertised_spelling", "help_groups", "observed_variants"),
        [
            (*k, "|".join(sorted(v)), "|".join(sorted(trials[k])))
            for k, v in sorted(options.items())
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    summarize([json.loads(p.read_text()) for p in args.receipts], args.out)
