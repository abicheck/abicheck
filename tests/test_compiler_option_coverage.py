"""Keep unmeasured spellings visible when accounting for compiler observations."""

from collections import Counter

import pytest

from abiforge.run.compiler_option_coverage import (
    account_for_options,
    advertised_spelling,
)

_OPTIONS = {
    "-fabi-version=": ["common"],
    "-frtti": ["c++", "optimizers"],
    "-fvisibility=[default|internal|hidden|protected]": ["common"],
    "-fpack-struct": ["common"],
    "-fpack-struct=<number>": ["common"],
    "-O<number>": ["optimizers"],
    "-fvisibility-inlines-hidden": ["c++"],
}


@pytest.mark.parametrize(
    ("flag", "spelling"),
    [
        ("-frtti", "-frtti"),
        ("-fno-rtti", "-frtti"),
        ("-fabi-version=4", "-fabi-version="),
        ("-fvisibility=hidden", "-fvisibility=[default|internal|hidden|protected]"),
        ("-fvisibility=invalid", None),
        ("-fvisibility", None),
        ("-fpack-struct", "-fpack-struct"),
        ("-fpack-struct=4", "-fpack-struct=<number>"),
        ("-O2", "-O<number>"),
        ("-Oz", None),
        ("-fno-exceptions", None),
    ],
)
def test_reports_only_compatible_advertised_spellings(flag, spelling):
    assert advertised_spelling(flag, _OPTIONS) == spelling


def test_warning_specific_demotion_maps_to_its_own_help_family():
    options = {
        "-Werror": ["c++"],
        "-Werror=": ["common"],
        "-Wunused-parameter": ["warnings"],
    }
    assert advertised_spelling("-Wno-error=unused-parameter", options) == "-Werror="
    assert advertised_spelling("-Wno-error", options) == "-Werror"
    assert advertised_spelling("-Wno-unused-parameter", options) == "-Wunused-parameter"


def test_report_counts_overlap_and_preserves_evidence_gaps():
    result = account_for_options(
        _OPTIONS,
        {
            "-frtti": ["-fno-rtti"],
            "-fpack-struct": ["-fpack-struct"],
            "-fold": ["-fold"],
        },
        {
            "runtime": {"a": ("-fno-rtti", "-O0"), "b": ("-frtti", "-O0")},
            "mangling": {
                "c": ("-fabi-version=3", "-O0"),
                "d": ("-fabi-version=4", "-O2", "-funadvertised"),
            },
        },
    )
    assert set(result["options"]) == set(_OPTIONS)
    assert result["counts"] == {
        "advertised_spellings": 7,
        "archived_single_factor_spellings": 2,
        "interaction_spellings": 3,
        "spellings_with_evidence": 4,
        "spellings_without_evidence": 3,
    }
    assert result["options"]["-frtti"] == {
        "help_groups": ["c++", "optimizers"],
        "archived_single_factor_variants": ["-fno-rtti"],
        "interaction_profiles": {"runtime": {"-fno-rtti": ["a"], "-frtti": ["b"]}},
    }
    assert result["help_groups"]["c++"] == {
        "advertised_spellings": 2,
        "spellings_with_evidence": 1,
        "spellings_without_evidence": 1,
    }
    gaps = set(_OPTIONS) - {"-frtti", "-fpack-struct", "-O<number>", "-fabi-version="}
    assert Counter(
        spelling
        for spelling, row in result["options"].items()
        if not (row["archived_single_factor_variants"] or row["interaction_profiles"])
    ) == Counter(gaps)
    assert result["unadvertised_interaction_flags"] == {
        "mangling": {"-funadvertised": ["d"]}
    }
    assert result["archived_spellings_missing_from_live_help"] == ["-fold"]
