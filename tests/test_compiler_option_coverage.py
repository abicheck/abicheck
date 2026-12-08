"""Keep unmeasured spellings visible when accounting for compiler observations."""

import json
import os
import platform
import sys
from collections import Counter
from shutil import which

import pytest

from abiforge.model.compiler_inventory import option_inventory
from abiforge.run import compiler_option_coverage
from abiforge.run.compiler_driver_queries import measure_driver_queries
from abiforge.run.compiler_option_coverage import (
    account_for_options,
    advertised_spelling,
)
from abiforge.run.single_factors import run

_OPTIONS = {
    "-fabi-version=": ["common"],
    "-frtti": ["c++", "optimizers"],
    "-fvisibility=[default|internal|hidden|protected]": ["common"],
    "-fpack-struct": ["common"],
    "-fpack-struct=<number>": ["common"],
    "-O<number>": ["optimizers"],
    "-MF": ["c++"],
    "-fvisibility-inlines-hidden": ["c++"],
    "--version": ["driver"],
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
        ("-MFexplicit.d", "-MF"),
        ("-Oz", None),
        ("-gdwarf-4", "-gdwarf-"),
        ("-gdwarf-5", "-gdwarf-"),
        ("-gdwarf-15", None),
        ("-gctf0", "-gctf"),
        ("-gctf1", "-gctf"),
        ("-gctf2", "-gctf"),
        ("-gctf3", "-gctf"),
        ("-gctf4", None),
        ("-ggdb0", "-ggdb"),
        ("-ggdb1", "-ggdb"),
        ("-ggdb2", "-ggdb"),
        ("-ggdb3", "-ggdb"),
        ("-ggdb4", None),
        ("-maddress-mode=short", "-maddress-mode="),
        ("-maddress-mode=long", "-maddress-mode="),
        ("-maddress-mode=medium", None),
        ("-mcmodel=32", "-mcmodel="),
        ("-mcmodel=medium", "-mcmodel="),
        ("-mcmodel=unrecognized", None),
        ("-mlarge-data-threshold=31", "-mlarge-data-threshold=<number>"),
        ("-mlarge-data-threshold=-1", None),
        ("-mno-stackrealign", "-mstackrealign"),
        ("-mpreferred-stack-boundary=5", "-mpreferred-stack-boundary="),
        ("-mincoming-stack-boundary=3", "-mincoming-stack-boundary="),
        ("-mincoming-stack-boundary=unrecognized", None),
        ("-mno-push-args", "-mno-push-args"),
        ("-mno-call-ms2sysv-xlogues", "-mcall-ms2sysv-xlogues"),
        ("-mno-stack-arg-probe", "-mstack-arg-probe"),
        ("-mno-omit-leaf-frame-pointer", "-momit-leaf-frame-pointer"),
        ("-fno-stack-check", "-fstack-check"),
        ("-fstack-check=generic", "-fstack-check=[no|generic|specific]"),
        ("-fstack-check=specific", "-fstack-check=[no|generic|specific]"),
        ("-fstack-check=no", "-fstack-check=[no|generic|specific]"),
        ("-fstack-check=invalid", None),
        ("-fno-stack-clash-protection", "-fstack-clash-protection"),
        (
            "--param=stack-clash-protection-probe-interval=16",
            "--param=stack-clash-protection-probe-interval=<10,16>",
        ),
        (
            "--param=stack-clash-protection-guard-size=12",
            "--param=stack-clash-protection-guard-size=<12,30>",
        ),
        ("--param=stack-clash-protection-probe-interval=17", None),
        ("--param=stack-clash-protection-guard-size=11", None),
        ("-fno-stack-protector", "-fstack-protector"),
        ("-fno-stack-protector-strong", None),
        ("-fno-stack-protector-all", None),
        ("-fno-stack-protector-explicit", None),
        ("-Wno-stack-protector", "-Wstack-protector"),
        ("--param=ssp-buffer-size=65536", "--param=ssp-buffer-size=<1,65536>"),
        ("--param=ssp-buffer-size=0", None),
        ("--param=ssp-buffer-size=65537", None),
        ("-mstack-protector-guard=global", "-mstack-protector-guard="),
        ("-mstack-protector-guard=unknown_guard", None),
        ("-mstack-protector-guard-reg=%gs", "-mstack-protector-guard-reg="),
        ("-mstack-protector-guard-reg=rax", None),
        ("-mstack-protector-guard-offset=0x28", "-mstack-protector-guard-offset="),
        (
            "-mstack-protector-guard-offset=-2147483648",
            "-mstack-protector-guard-offset=",
        ),
        ("-mstack-protector-guard-offset=2147483648", None),
        (
            "-mstack-protector-guard-symbol=fixture_canary",
            "-mstack-protector-guard-symbol=",
        ),
        ("-fno-split-stack", "-fsplit-stack"),
        ("-fno-stack-limit", "-fstack-limit"),
        ("-fstack-limit-register=%r15", "-fstack-limit-register=<register>"),
        ("-fstack-limit-register=r14d", None),
        ("-fstack-limit-symbol=fixture_stack_floor", "-fstack-limit-symbol=<name>"),
        ("-fcf-protection", "-fcf-protection"),
        ("-fcf-protection=check", "-fcf-protection=[full|branch|return|none|check]"),
        ("-fcf-protection=invalid_mode", None),
        ("-fno-cf-protection", None),
        ("-mno-manual-endbr", "-mmanual-endbr"),
        ("-mno-shstk", "-mshstk"),
        ("-mindirect-branch=thunk-inline", "-mindirect-branch="),
        ("-mindirect-branch=invalid_mode", None),
        ("-mfunction-return=thunk-extern", "-mfunction-return="),
        ("-mfunction-return=invalid_mode", None),
        ("-mno-indirect-branch-register", "-mindirect-branch-register"),
        ("-mno-indirect-branch-cs-prefix", "-mindirect-branch-cs-prefix"),
        ("-mfpmath=sse,387", "-mfpmath="),
        ("-mfpmath=bogus", None),
        ("-fexcess-precision=16", "-fexcess-precision=[fast|standard|16]"),
        ("-fexcess-precision=bogus", None),
        ("-fno-float-store", "-ffloat-store"),
        ("-mno-80387", "-m80387"),
        ("-mno-fp-ret-in-387", "-mfp-ret-in-387"),
        ("-mpc32", "-mpc32"),
        ("-mno-pc32", None),
        ("-mno-pc64", None),
        ("-mno-pc80", None),
        ("-mno-daz-ftz", "-mdaz-ftz"),
        ("-ffp-contract=off", "-ffp-contract=[off|on|fast]"),
        ("-ffp-contract=on", "-ffp-contract=[off|on|fast]"),
        ("-ffp-contract=fast", "-ffp-contract=[off|on|fast]"),
        ("-ffp-contract=bogus", None),
        ("-mno-fma", "-mfma"),
        ("-mno-avx", "-mavx"),
        ("-Wno-strict-overflow", "-Wstrict-overflow"),
        ("-Wstrict-overflow=0", "-Wstrict-overflow=<0,5>"),
        ("-Wstrict-overflow=5", "-Wstrict-overflow=<0,5>"),
        ("-Wstrict-overflow=04", "-Wstrict-overflow=<0,5>"),
        ("-Wstrict-overflow=0x4", "-Wstrict-overflow=<0,5>"),
        ("-Wstrict-overflow=0b100", "-Wstrict-overflow=<0,5>"),
        ("-Wstrict-overflow=6", None),
        ("-Wstrict-overflow=-0", None),
        ("-Wstrict-overflow=0x", None),
        ("-Wformat-overflow", "-Wformat-overflow<0,2>"),
        ("-Wno-format-overflow", "-Wformat-overflow<0,2>"),
        ("-Wformat-overflow=2", "-Wformat-overflow=<0,2>"),
        ("-Wformat-overflow=3", None),
        ("-Wformat-truncation=0b10", "-Wformat-truncation=<0,2>"),
        ("-Wformat-truncation=0x", None),
        ("-Wformat=0x1", "-Wformat=<0,2>"),
        ("-Wformat=+1", None),
        ("-Wno-format=1", None),
        ("-Wno-format-overflow=1", None),
        ("-Wno-format-truncation=1", None),
        ("-Wno-strict-overflow=1", None),
        ("-Wimplicit-fallthrough", "-Wimplicit-fallthrough"),
        ("-Wno-implicit-fallthrough", "-Wimplicit-fallthrough"),
        ("-Wimplicit-fallthrough=0", "-Wimplicit-fallthrough=<0,5>"),
        ("-Wimplicit-fallthrough=0b101", "-Wimplicit-fallthrough=<0,5>"),
        ("-Wimplicit-fallthrough=6", None),
        ("-Wno-implicit-fallthrough=1", None),
        ("-Warray-bounds=2", "-Warray-bounds=<0,2>"),
        ("-Warray-bounds=3", None),
        ("-Warray-parameter=0b10", "-Warray-parameter=<0,2>"),
        ("-Warray-parameter=3", None),
        ("-Walloca-larger-than=1kB", "-Walloca-larger-than=<number>"),
        ("-Walloca-larger-than=1KiB", "-Walloca-larger-than=<number>"),
        ("-Walloca-larger-than=1k", None),
        ("-Wvla-larger-than=0x7f", None),
        ("-Wno-vla-larger-than", "-Wno-vla-larger-than"),
        ("-Wno-alloca-larger-than=127", "-Walloca-larger-than=<number>"),
        ("-fstrict-flex-arrays", "-fstrict-flex-arrays"),
        ("-fno-strict-flex-arrays", "-fstrict-flex-arrays"),
        ("-fstrict-flex-arrays=0b11", "-fstrict-flex-arrays=<0,3>"),
        ("-fstrict-flex-arrays=4", None),
        ("-fno-strict-flex-arrays=1", None),
        ("-fpack-struct", "-fpack-struct"),
        ("-fno-pack-struct", "-fpack-struct"),
        ("-fpack-struct=0b10", "-fpack-struct=<number>"),
        ("-fpack-struct=16", "-fpack-struct=<number>"),
        ("-fpack-struct=3", None),
        ("-fpack-struct=32", None),
        ("-fno-pack-struct=2", None),
        ("-gno-toggle", "-gtoggle"),
        ("-gno-column-info", "-gcolumn-info"),
        ("-gno-record-gcc-switches", "-grecord-gcc-switches"),
        ("-gno-record-compiler-options", None),
        ("-gno-split-dwarf", "-gsplit-dwarf"),
        ("-gno-z", "-gz"),
        ("-gz=zstd", "-gz=<format>"),
        ("-g0", "-g"),
        ("-g3", "-g"),
        ("-g4", None),
        ("-gno-pubnames", "-gno-pubnames"),
        ("-gno-describe-dies", "-gdescribe-dies"),
        ("-gno-strict-dwarf", "-gstrict-dwarf"),
        ("-fno-eliminate-unused-debug-types", "-feliminate-unused-debug-types"),
        ("-fno-eliminate-unused-debug-symbols", "-feliminate-unused-debug-symbols"),
        ("-fno-emit-class-debug-always", "-femit-class-debug-always"),
        ("-gno-variable-location-views", "-gvariable-location-views"),
        ("-gno-statement-frontiers", "-gstatement-frontiers"),
        ("-gno-inline-points", "-ginline-points"),
        ("-gno-internal-reset-location-views", "-ginternal-reset-location-views"),
        ("-gno-as-loc-support", "-gas-loc-support"),
        ("-gno-as-locview-support", "-gas-locview-support"),
        ("-gvariable-location-views=incompat5", "-gvariable-location-views=incompat5"),
        (
            "-femit-struct-debug-detailed=none,dir:ord:any",
            "-femit-struct-debug-detailed=<spec-list>",
        ),
        ("-fno-exceptions", None),
    ],
)
def test_reports_only_compatible_advertised_spellings(flag, spelling):
    options = {
        **_OPTIONS,
        "-gdwarf-": ["common"],
        "-gctf": ["common"],
        "-ggdb": ["common"],
        "-maddress-mode=": ["target"],
        "-mcmodel=": ["target"],
        "-mlarge-data-threshold=<number>": ["target"],
        "-mstackrealign": ["target"],
        "-mpreferred-stack-boundary=": ["target"],
        "-mincoming-stack-boundary=": ["target"],
        "-mpush-args": ["target"],
        "-mno-push-args": ["target"],
        "-mcall-ms2sysv-xlogues": ["target"],
        "-mstack-arg-probe": ["target"],
        "-momit-leaf-frame-pointer": ["target"],
        "-fstack-check": ["common"],
        "-fstack-check=[no|generic|specific]": ["common", "optimizers"],
        "-fstack-clash-protection": ["common", "optimizers"],
        "--param=stack-clash-protection-probe-interval=<10,16>": ["params"],
        "--param=stack-clash-protection-guard-size=<12,30>": ["params"],
        "--param=ssp-buffer-size=<1,65536>": ["params"],
        "-fstack-protector": ["common", "optimizers"],
        "-fstack-protector-strong": ["common", "optimizers"],
        "-fstack-protector-all": ["common", "optimizers"],
        "-fstack-protector-explicit": ["common", "optimizers"],
        "-Wstack-protector": ["common", "warnings"],
        "-mstack-protector-guard=": ["target"],
        "-mstack-protector-guard-reg=": ["target"],
        "-mstack-protector-guard-offset=": ["target"],
        "-mstack-protector-guard-symbol=": ["target"],
        "-fsplit-stack": ["common", "optimizers"],
        "-fstack-limit": ["common"],
        "-fstack-limit-register=<register>": ["common"],
        "-fstack-limit-symbol=<name>": ["common"],
        "-fcf-protection": ["common"],
        "-fcf-protection=[full|branch|return|none|check]": ["common"],
        "-mmanual-endbr": ["target"],
        "-mshstk": ["target"],
        "-mindirect-branch=": ["target"],
        "-mfunction-return=": ["target"],
        "-mindirect-branch-register": ["target"],
        "-mindirect-branch-cs-prefix": ["target"],
        "-mfpmath=": ["target"],
        "-fexcess-precision=[fast|standard|16]": ["common"],
        "-ffloat-store": ["common"],
        "-m80387": ["target"],
        "-mfp-ret-in-387": ["target"],
        "-mpc32": ["target"],
        "-mpc64": ["target"],
        "-mpc80": ["target"],
        "-mdaz-ftz": ["target"],
        "-ffp-contract=[off|on|fast]": ["common", "optimizers"],
        "-mfma": ["target"],
        "-mavx": ["target"],
        "-Wstrict-overflow": ["warnings"],
        "-Wstrict-overflow=<0,5>": ["warnings"],
        "-Wformat=<0,2>": ["warnings"],
        "-Wformat-overflow<0,2>": ["warnings"],
        "-Wformat-overflow=<0,2>": ["warnings"],
        "-Wformat-truncation=<0,2>": ["warnings"],
        "-Wimplicit-fallthrough": ["warnings"],
        "-Wimplicit-fallthrough=<0,5>": ["warnings"],
        "-Warray-bounds=<0,2>": ["warnings"],
        "-Warray-parameter=<0,2>": ["warnings"],
        "-Walloca-larger-than=<number>": ["warnings"],
        "-Wvla-larger-than=<number>": ["warnings"],
        "-Wno-vla-larger-than": ["warnings"],
        "-fstrict-flex-arrays": ["c++"],
        "-fstrict-flex-arrays=<0,3>": ["c++"],
        "-fpack-struct": ["common"],
        "-fpack-struct=<number>": ["common"],
        "-gtoggle": ["common"],
        "-gcolumn-info": ["common"],
        "-grecord-gcc-switches": ["common"],
        "-gsplit-dwarf": ["common"],
        "-gz": ["common"],
        "-gno-pubnames": ["common"],
        "-gdescribe-dies": ["common"],
        "-gstrict-dwarf": ["common"],
        "-feliminate-unused-debug-types": ["common"],
        "-feliminate-unused-debug-symbols": ["common"],
        "-femit-class-debug-always": ["common"],
        "-gvariable-location-views": ["common"],
        "-gstatement-frontiers": ["common"],
        "-ginline-points": ["common"],
        "-ginternal-reset-location-views": ["common"],
        "-gas-loc-support": ["common"],
        "-gas-locview-support": ["common"],
        "-gvariable-location-views=incompat5": ["common"],
        "-femit-struct-debug-detailed=<spec-list>": ["c++"],
        "-g": ["common"],
        "-gz=<format>": ["common"],
    }
    assert advertised_spelling(flag, options) == spelling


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
        terminal_queries={
            "--version": {
                "argument": "--version",
                "valid_input_exit": 0,
                "rejected_source_input_exit": 0,
            }
        },
    )
    assert set(result["options"]) == set(_OPTIONS)
    assert result["counts"] == {
        "advertised_spellings": 9,
        "archived_single_factor_spellings": 2,
        "interaction_spellings": 3,
        "spellings_with_evidence": 4,
        "spellings_without_evidence": 5,
        "terminal_driver_queries": 1,
        "unresolved_spellings": 4,
    }
    assert result["options"]["-frtti"] == {
        "help_groups": ["c++", "optimizers"],
        "archived_single_factor_variants": ["-fno-rtti"],
        "interaction_profiles": {"runtime": {"-fno-rtti": ["a"], "-frtti": ["b"]}},
        "terminal_driver_query": None,
    }
    assert result["help_groups"]["c++"] == {
        "advertised_spellings": 3,
        "spellings_with_evidence": 1,
        "spellings_without_evidence": 2,
        "terminal_driver_queries": 0,
        "unresolved_spellings": 2,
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
    assert (
        result["options"]["--version"]["terminal_driver_query"]["argument"]
        == "--version"
    )


@pytest.mark.integration
def test_gcc_inventory_accounts_for_c_and_cxx_help_groups(tmp_path, monkeypatch):
    cc = which("g++")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or cc is None:
        pytest.skip("requires Linux x86-64 GCC")
    archive = option_inventory(cc)
    if "clang" in archive["compiler"].lower():
        pytest.skip("requires GCC rather than a Clang driver alias")

    direct_help = run(
        [cc, "-Q", "--help=c", "-x", "c", "-c", os.devnull, "-o", os.devnull], None
    )
    c_spellings = {
        line.split()[0]
        for line in direct_help.stdout.splitlines()
        if line.lstrip().startswith("-")
    }
    output = tmp_path / "inventory.json"
    monkeypatch.setattr(compiler_option_coverage, "_CAMPAIGNS", {})
    monkeypatch.setattr(
        sys, "argv", ["compiler_option_coverage", str(output), "--cc", cc]
    )
    compiler_option_coverage.main()
    live = json.loads(output.read_text())
    options = {name: row["help_groups"] for name, row in live["options"].items()}
    assert (archive["compiler"], archive["target"]) == (
        live["compiler"],
        live["target"],
    )
    assert options.keys() == archive["options"].keys() | c_spellings
    assert {name for name, groups in options.items() if "c" in groups} == c_spellings
    assert live["counts"]["advertised_spellings"] == len(options)
    assert live["help_groups"]["c"]["advertised_spellings"] == len(c_spellings)
    assert {
        spelling: [group for group in groups if group != "c"]
        for spelling, groups in options.items()
        if spelling in archive["options"]
    } == archive["options"]
    assert "c" in options["-std=c11"]
    assert "c++" in options["-std=c++17"]
    scalar_order = "-fsso-struct=[big-endian|little-endian|native]"
    assert options[scalar_order] == ["c"]
    assert advertised_spelling("-fsso-struct=big-endian", options) == scalar_order
    assert advertised_spelling("-fsso-struct=middle-endian", options) is None
    assert advertised_spelling("-std=c11", options) == "-std=c11"


@pytest.mark.integration
def test_advertised_driver_queries_never_build_the_supplied_source(tmp_path):
    cc = which("g++")
    if platform.system() != "Linux" or cc is None:
        pytest.skip("requires Linux GCC")
    inventory = option_inventory(cc)
    if "clang" in inventory["compiler"].lower():
        pytest.skip("requires GCC rather than a Clang driver alias")
    work = tmp_path / "driver-queries"
    observed = measure_driver_queries(work, cc, inventory["options"])
    assert {
        "-###",
        "--help",
        "--version",
        "-print-file-name=<lib>",
        "-dumpmachine",
    } <= observed.keys()
    assert {"-v", "-time", "-save-temps"}.isdisjoint(observed)
    assert all(
        row["valid_input_exit"] == row["rejected_source_input_exit"]
        for row in observed.values()
    )
    assert list(work.iterdir()) == []
