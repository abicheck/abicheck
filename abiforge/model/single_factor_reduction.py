"""Reviewed reductions for the closed single-factor fixtures on Linux x86-64."""

from collections import Counter
from dataclasses import asdict, dataclass, replace

from abiforge.model.single_factors import HEADERS

GCC_DIAGNOSTICS = "https://gcc.gnu.org/onlinedocs/gcc-14.2.0/gcc/Diagnostic-Message-Formatting-Options.html"
FUNCTION_TYPES = "https://eel.is/c++draft/dcl.fct"
RENAME = "rename-parameter-control"


@dataclass(frozen=True)
class Decision:
    factor: str
    status: str
    representative: str | None
    reason: str


# argv has one changed producer switch. Forge never consumes stderr as build
# input. A None representative is the unchanged producer for this campaign.
COLOR_ALIASES = {
    "-fdiagnostics-color": "-fdiagnostics-color=always",
    "-fno-diagnostics-color": "-fdiagnostics-color=never",
}
FORMATTING = (
    "-fdiagnostics-color=always",
    "-fdiagnostics-color=never",
    "-fdiagnostics-color=auto",
    "-fmessage-length=72",
    "-fno-diagnostics-show-caret",
    "-fno-diagnostics-show-option",
)


def option_decisions(gcc_version):
    if gcc_version != "14.2.0":
        return ()
    return (
        *(
            Decision(f, "equivalent", rep, "GCC documents these spellings as aliases.")
            for f, rep in COLOR_ALIASES.items()
        ),
        *(
            Decision(
                f,
                "irrelevant_for_contract",
                None,
                "Only diagnostic presentation changes in this direct-driver fixture.",
            )
            for f in FORMATTING
        ),
    )


def header_candidates():
    original = next(e for e in HEADERS if e.name == RENAME)
    # Construct the entire declaration here. This rule never rewrites arbitrary
    # user headers, macros, defaults, dependent names or expressions.
    return tuple(
        replace(original, name=f"{RENAME}-{name}", after=f"void f(int {name});")
        for name in ("first_argument", "unused_name")
    )


def reduction_receipt(decisions, headers, options, *, reduced):
    observations = {
        "option": {r["flag"]: r["observed"] for r in options if "observed" in r},
        "header": {r["name"]: r["old_client_compiles"] for r in headers},
    }
    rows = []
    for kind, rules, measured in (
        ("option", decisions, {r["flag"] for r in options if "unavailable" not in r}),
        (
            "header",
            tuple(
                Decision(
                    e.name,
                    "equivalent",
                    RENAME,
                    "A fresh parameter name occurs only in its declaration.",
                )
                for e in header_candidates()
            ),
            {r["name"] for r in headers},
        ),
    ):
        by_name = {rule.factor: rule for rule in rules}
        for rule in rules:
            rep = rule.factor
            seen = set()
            while rep in by_name:
                if rep in seen:
                    raise ValueError(f"cyclic reduction for {rep}")
                seen.add(rep)
                rep = by_name[rep].representative
            if rep not in measured:
                raise ValueError(f"missing representative for {rule.factor}: {rep}")
            if not reduced and rule.factor not in measured:
                raise ValueError(f"unmeasured reference case: {rule.factor}")
            if (
                rule.factor in measured
                and observations[kind][rule.factor] != observations[kind][rep]
            ):
                raise ValueError(f"representative disagrees for {rule.factor}: {rep}")
            rows.append(
                dict(
                    asdict(rule),
                    kind=kind,
                    executed=rule.factor in measured,
                    final_representative=rep,
                    api=rule.status,
                    abi=rule.status,
                    source=GCC_DIAGNOSTICS if kind == "option" else FUNCTION_TYPES,
                )
            )
    option_labels = {r["factor"]: r["status"] for r in rows if r["kind"] == "option"}
    for trial in options:
        flag = trial["flag"]
        if flag is None or flag in option_labels:
            continue
        if "unavailable" in trial:
            option_labels[flag] = "unknown"
        elif trial["changed_indices"]:
            option_labels[flag] = "effect_observed"
        else:
            option_labels[flag] = "no_effect_observed"
    return dict(
        option_layout_status=option_labels,
        mode="reduced" if reduced else "reference",
        decisions=rows,
        skipped=sum(not r["executed"] for r in rows),
        counts=dict(Counter(r["status"] for r in rows)),
        scope="Direct-driver single-factor fixtures; source acceptance, typed calls, linkage and layout. Diagnostic text, debug names and checker finding equality are outside the projection.",
    )
