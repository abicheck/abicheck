"""Account for every advertised spelling in the live native GCC inventory."""

from __future__ import annotations

import argparse
import csv
import json
import re
import tempfile
from collections import defaultdict
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from abiforge.model.compiler_array_warnings import (
    LEVEL_OPTIONS as ARRAY_LEVEL_OPTIONS,
    LEVELS as ARRAY_WARNING_LEVELS,
    SIZE_OPTIONS as ARRAY_SIZE_OPTIONS,
    warning_size_matches,
)
from abiforge.model.compiler_branch_hardening import (
    INDIRECT as HARDENED_INDIRECT,
    KINDS as BRANCH_HARDENING_KINDS,
    RETURN as HARDENED_RETURN,
)
from abiforge.model.compiler_canary_guards import (
    GUARD as CANARY_GUARD,
    GUARD_VALUES as CANARY_GUARD_VALUES,
    OFFSET as CANARY_GUARD_OFFSET,
    REGISTER as CANARY_GUARD_REGISTER,
    REGISTER_VALUES as CANARY_GUARD_REGISTERS,
    offset_value,
)
from abiforge.model.compiler_cet import UNSUPPORTED_NEGATIVE as NO_CF_PROTECTION
from abiforge.model.compiler_code_models import CODE_MODELS
from abiforge.model.compiler_flexible_arrays import (
    LEVELS as STRICT_FLEX_LEVELS,
    STRICT_FLEX,
)
from abiforge.model.compiler_format_warnings import (
    LEVEL_OPTIONS as FORMAT_LEVEL_OPTIONS,
    LEVELS as FORMAT_WARNING_LEVELS,
    OVERFLOW as FORMAT_OVERFLOW,
)
from abiforge.model.compiler_fp_evaluation import (
    MATH as FP_MATH,
    MATH_VALUES as FP_MATH_VALUES,
)
from abiforge.model.compiler_fp_startup import (
    UNSUPPORTED_NEGATIVES as UNSUPPORTED_PRECISION_NEGATIVES,
)
from abiforge.model.compiler_inventory import integer_level_matches, option_inventory
from abiforge.model.compiler_numeric_warnings import STRICT_LEVELS
from abiforge.model.compiler_packing import PACK, PACK_LEVELS
from abiforge.model.compiler_page_probes import (
    GUARD,
    GUARD_VALUES,
    INTERVAL,
    INTERVAL_VALUES,
)
from abiforge.model.compiler_stack_canaries import (
    REJECTED_NEGATIVES,
    THRESHOLD,
    VALID_THRESHOLDS,
)
from abiforge.model.compiler_stack_options import INCOMING, PREFERRED
from abiforge.model.compiler_stack_segments import (
    REGISTER as STACK_LIMIT_REGISTER,
    REGISTERS as STACK_LIMIT_REGISTERS,
)
from abiforge.model.compiler_switch_warnings import FALLTHROUGH, FALLTHROUGH_LEVELS
from abiforge.model.compiler_x86_addressing import ADDRESS_OPTIONS
from abiforge.run.compiler_allocation import replay as replay_allocation
from abiforge.run.compiler_allocation_diagnostics import (
    replay as replay_allocation_diagnostics,
)
from abiforge.run.compiler_array_warnings import replay as replay_array_warnings
from abiforge.run.compiler_assembler_locations import (
    replay as replay_assembler_locations,
)
from abiforge.run.compiler_branch_hardening import replay as replay_branch_hardening
from abiforge.run.compiler_c_dialects import replay as replay_c_dialects
from abiforge.run.compiler_call_frames import replay as replay_call_frames
from abiforge.run.compiler_canary_guards import replay as replay_canary_guards
from abiforge.run.compiler_cet import replay as replay_cet
from abiforge.run.compiler_code_models import replay as replay_code_models
from abiforge.run.compiler_cxx_dialects import replay as replay_cxx_dialects
from abiforge.run.compiler_cxx_features import replay_grammar, replay_permissive
from abiforge.run.compiler_data_storage import replay as replay_data_storage
from abiforge.run.compiler_debug_controls import replay as replay_debug_controls
from abiforge.run.compiler_debug_formats import replay as replay_debug_formats
from abiforge.run.compiler_debug_levels import replay as replay_debug_levels
from abiforge.run.compiler_debug_retention import replay as replay_debug_retention
from abiforge.run.compiler_dependency_options import replay as replay_dependencies
from abiforge.run.compiler_dependency_rules import replay as replay_dependency_rules
from abiforge.run.compiler_driver_queries import DriverQuery, measure_driver_queries
from abiforge.run.compiler_driver_stages import replay as replay_driver_stages
from abiforge.run.compiler_dwarf_indexes import replay as replay_dwarf_indexes
from abiforge.run.compiler_dwarf_type_units import replay as replay_dwarf_type_units
from abiforge.run.compiler_enum_widths import replay as replay_enum_widths
from abiforge.run.compiler_flexible_arrays import replay as replay_flexible_arrays
from abiforge.run.compiler_format_warnings import replay as replay_format_warnings
from abiforge.run.compiler_fp_contraction import replay as replay_fp_contraction
from abiforge.run.compiler_fp_evaluation import replay as replay_fp_evaluation
from abiforge.run.compiler_fp_startup import replay as replay_fp_startup
from abiforge.run.compiler_include_search import replay as replay_include_search
from abiforge.run.compiler_intermediate_files import replay as replay_intermediate_files
from abiforge.run.compiler_lifetime import replay as replay_lifetime
from abiforge.run.compiler_line_markers import replay as replay_line_markers
from abiforge.run.compiler_location_views import replay as replay_location_views
from abiforge.run.compiler_long_double import replay as replay_long_double
from abiforge.run.compiler_lto import replay as replay_lto
from abiforge.run.compiler_lto_diagnostics import replay as replay_lto_diagnostics
from abiforge.run.compiler_lto_parameters import replay as replay_lto_parameters
from abiforge.run.compiler_macro_options import replay as replay_macros
from abiforge.run.compiler_merge_constants import replay as replay_merge_constants
from abiforge.run.compiler_multilib import replay as replay_multilib
from abiforge.run.compiler_numeric_warnings import replay as replay_numeric_warnings
from abiforge.run.compiler_option_interactions import (
    native_gcc,
    replay as replay_aliases,
)
from abiforge.run.compiler_packing import replay as replay_packing
from abiforge.run.compiler_page_probes import replay as replay_page_probes
from abiforge.run.compiler_pic_pie import replay as replay_pic_pie
from abiforge.run.compiler_plt_binding import replay as replay_plt_binding
from abiforge.run.compiler_sections import replay as replay_sections
from abiforge.run.compiler_split_dwarf import replay as replay_split_dwarf
from abiforge.run.compiler_stack_canaries import replay as replay_stack_canaries
from abiforge.run.compiler_stack_options import replay as replay_stack_options
from abiforge.run.compiler_stack_segments import replay as replay_stack_segments
from abiforge.run.compiler_struct_debug import replay as replay_struct_debug
from abiforge.run.compiler_switch_warnings import replay as replay_switch_warnings
from abiforge.run.compiler_sysroot_options import replay as replay_sysroots
from abiforge.run.compiler_tls import replay as replay_tls
from abiforge.run.compiler_tls_init import replay as replay_tls_init
from abiforge.run.compiler_x86_addressing import replay as replay_x86_addressing
from abiforge.run.gcc_abi_version_values import replay as replay_abi_values
from abiforge.run.inline_storage_options import replay as replay_inline_storage
from abiforge.run.machine_abi_options import replay as replay_machine_abi
from abiforge.run.prefix_map_options import replay as replay_prefix_maps
from abiforge.run.rtti_exception_options import replay as replay_rtti
from abiforge.run.warning_option_interactions import replay as replay_warnings

_HISTORICAL = (
    Path(__file__).resolve().parents[2] / "research/standard-space/single-factors"
)
_ATTACHED_MACRO_SPELLINGS = (
    (re.compile(r"-D[A-Za-z_][A-Za-z_0-9]*(?:=.*)?"), "-D<macro>[=<val>]"),
    (re.compile(r"-U[A-Za-z_][A-Za-z_0-9]*"), "-U<macro>"),
)
_INTEGER_LEVELS = {
    "-Wstrict-overflow": STRICT_LEVELS,
    FALLTHROUGH: FALLTHROUGH_LEVELS,
    STRICT_FLEX: STRICT_FLEX_LEVELS,
    PACK: PACK_LEVELS,
    **dict.fromkeys(FORMAT_LEVEL_OPTIONS, FORMAT_WARNING_LEVELS),
    **dict.fromkeys(ARRAY_LEVEL_OPTIONS, ARRAY_WARNING_LEVELS),
}
_CAMPAIGNS: dict[str, Callable[[Path, str], dict[str, Any]]] = {
    "gcc-vector-aliases": replay_aliases,
    "gcc-rtti-exceptions": replay_rtti,
    "gcc-warning-precedence": replay_warnings,
    "gcc-machine-abi": replay_machine_abi,
    "gcc-inline-storage": replay_inline_storage,
    "gcc-driver-stages": replay_driver_stages,
    "gcc-dependency-modes": replay_dependencies,
}


def advertised_spelling(flag: str, options: Mapping[str, list[str]]) -> str | None:
    """Resolve an executed option to a compatible help spelling, when known."""
    if flag in options:
        return flag
    if "-Wl,<options>" in options and flag.startswith("-Wl,") and len(flag) > 4:
        return "-Wl,<options>"
    if "-x" in options and re.fullmatch(r"-x [A-Za-z0-9+_-]+", flag):
        return "-x"
    if "-Xlinker" in options and re.fullmatch(
        r"-Xlinker --undefined=[A-Za-z_][A-Za-z0-9_]*", flag
    ):
        return "-Xlinker"
    for spelling in ("-MF", "-I"):
        if (
            spelling in options
            and flag.startswith(spelling)
            and len(flag) > len(spelling)
        ):
            return spelling
    for pattern, spelling in _ATTACHED_MACRO_SPELLINGS:
        if spelling in options and pattern.fullmatch(flag):
            return spelling
    if flag in (
        *REJECTED_NEGATIVES,
        *UNSUPPORTED_PRECISION_NEGATIVES,
        NO_CF_PROTECTION,
    ):
        return None
    if flag.startswith(("-fno-", "-mno-", "-Wno-")):
        positive = flag[:2] + flag[5:]
        name, equals, _ = positive.partition("=")
        if equals and name in _INTEGER_LEVELS:
            return None
        if not equals and positive in ARRAY_SIZE_OPTIONS:
            spelling = f"{positive}=<number>"
            return spelling if spelling in options else None
        flag = positive
        if flag in options:
            return flag
    if flag == FORMAT_OVERFLOW and FORMAT_OVERFLOW + "<0,2>" in options:
        return FORMAT_OVERFLOW + "<0,2>"
    dwarf_inverse = {
        "-gno-strict-dwarf": "-gstrict-dwarf",
        "-gno-describe-dies": "-gdescribe-dies",
        "-gno-variable-location-views": "-gvariable-location-views",
        "-gno-statement-frontiers": "-gstatement-frontiers",
        "-gno-inline-points": "-ginline-points",
        "-gno-internal-reset-location-views": "-ginternal-reset-location-views",
        "-gno-as-loc-support": "-gas-loc-support",
        "-gno-as-locview-support": "-gas-locview-support",
        "-gno-toggle": "-gtoggle",
        "-gno-column-info": "-gcolumn-info",
    }
    if flag in dwarf_inverse and dwarf_inverse[flag] in options:
        return dwarf_inverse[flag]
    if "-g" in options and re.fullmatch(r"-g[0-3]", flag):
        return "-g"
    if "-gdwarf-" in options and re.fullmatch(r"-gdwarf-[2-5]", flag):
        return "-gdwarf-"
    if "-gctf" in options and re.fullmatch(r"-gctf[0-3]", flag):
        return "-gctf"
    if "-ggdb" in options and re.fullmatch(r"-ggdb[0-3]", flag):
        return "-ggdb"
    if "-grecord-gcc-switches" in options and flag == "-gno-record-gcc-switches":
        return "-grecord-gcc-switches"
    if "-gsplit-dwarf" in options and flag == "-gno-split-dwarf":
        return "-gsplit-dwarf"
    if "-gz" in options and flag == "-gno-z":
        return "-gz"
    if "-O<number>" in options and re.fullmatch(r"-O[0-9]+", flag):
        return "-O<number>"
    name, equals, value = (
        flag.rpartition("=") if flag.startswith("--param=") else flag.partition("=")
    )
    if not (equals and value):
        return None
    if name == "-maddress-mode" and flag not in ADDRESS_OPTIONS:
        return None
    if name == "-mcmodel" and value not in CODE_MODELS:
        return None
    if name == "-mlarge-data-threshold" and not re.fullmatch(r"[0-9]+", value):
        return None
    prefix = name + equals
    if prefix in (INCOMING, PREFERRED) and not re.fullmatch(r"[0-9]+", value):
        return None
    if prefix in (INTERVAL, GUARD):
        allowed = INTERVAL_VALUES if prefix == INTERVAL else GUARD_VALUES
        if not re.fullmatch(r"[0-9]{1,2}", value) or int(value) not in allowed:
            return None
    if prefix == THRESHOLD and (
        not re.fullmatch(r"[0-9]{1,5}", value) or int(value) not in VALID_THRESHOLDS
    ):
        return None
    if prefix == CANARY_GUARD and value not in CANARY_GUARD_VALUES:
        return None
    if prefix == CANARY_GUARD_REGISTER and value not in CANARY_GUARD_REGISTERS:
        return None
    if prefix == CANARY_GUARD_OFFSET and offset_value(value) is None:
        return None
    if prefix == STACK_LIMIT_REGISTER and value not in STACK_LIMIT_REGISTERS:
        return None
    if (
        prefix in (HARDENED_INDIRECT, HARDENED_RETURN)
        and value not in BRANCH_HARDENING_KINDS
    ):
        return None
    if prefix == FP_MATH and value not in FP_MATH_VALUES:
        return None
    levels = _INTEGER_LEVELS.get(name)
    if levels is not None and not integer_level_matches(value, levels):
        return None
    if name in ARRAY_SIZE_OPTIONS and not warning_size_matches(value):
        return None
    matches = []
    for spelling in options:
        if not spelling.startswith(prefix):
            continue
        domain = spelling[len(prefix) :]
        if not domain or (domain.startswith("<") and domain.endswith(">")):
            matches.append(spelling)
        elif (
            domain.startswith("[")
            and domain.endswith("]")
            and value in domain[1:-1].split("|")
        ):
            matches.append(spelling)
    return matches[0] if len(matches) == 1 else None


def _historical_observations(
    directory: Path, compiler: str, target: str
) -> dict[str, list[str]]:
    with (directory / "profiles.csv").open(newline="") as stream:
        targets = {
            row["target"]
            for row in csv.DictReader(stream)
            if row["compiler"] == compiler
        }
    # options.csv groups trials by compiler banner. A unique matching archive
    # target is required before applying these historical observations.
    if targets != {target}:
        return {}
    with (directory / "options.csv").open(newline="") as stream:
        return {
            row["advertised_spelling"]: row["observed_variants"].split("|")
            for row in csv.DictReader(stream)
            if row["compiler"] == compiler and row["observed_variants"]
        }


def account_for_options(
    options: Mapping[str, list[str]],
    historical: Mapping[str, list[str]],
    references: Mapping[str, Mapping[str, tuple[str, ...]]],
    terminal_queries: Mapping[str, DriverQuery] | None = None,
) -> dict[str, Any]:
    """Attach evidence from measured profiles and retain the entire denominator."""
    interactions: dict[str, dict[str, dict[str, list[str]]]] = defaultdict(dict)
    unadvertised: dict[str, dict[str, list[str]]] = {}
    for campaign, profiles in references.items():
        for profile, flags in profiles.items():
            for flag in flags:
                spelling = advertised_spelling(flag, options)
                if spelling is None:
                    unadvertised.setdefault(campaign, {}).setdefault(flag, []).append(
                        profile
                    )
                    continue
                interactions[spelling].setdefault(campaign, {}).setdefault(
                    flag, []
                ).append(profile)

    terminal_queries = terminal_queries or {}
    rows = {
        spelling: {
            "help_groups": groups,
            "archived_single_factor_variants": historical.get(spelling, []),
            "interaction_profiles": interactions.get(spelling, {}),
            "terminal_driver_query": terminal_queries.get(spelling),
        }
        for spelling, groups in sorted(options.items())
    }
    single = {spelling for spelling in options if historical.get(spelling)}
    joint = interactions.keys()
    measured = single | joint
    terminal = options.keys() & terminal_queries.keys()
    accounted_for = measured | terminal
    by_group: dict[str, set[str]] = defaultdict(set)
    for spelling, groups in options.items():
        for group in groups:
            by_group[group].add(spelling)
    return {
        "counts": {
            "advertised_spellings": len(rows),
            "archived_single_factor_spellings": len(single),
            "interaction_spellings": len(joint),
            "spellings_with_evidence": len(measured),
            "spellings_without_evidence": len(rows) - len(measured),
            "terminal_driver_queries": len(terminal),
            "unresolved_spellings": len(rows) - len(accounted_for),
        },
        "help_groups": {
            group: {
                "advertised_spellings": len(spellings),
                "spellings_with_evidence": len(spellings & measured),
                "spellings_without_evidence": len(spellings - measured),
                "terminal_driver_queries": len(spellings & terminal),
                "unresolved_spellings": len(spellings - accounted_for),
            }
            for group, spellings in sorted(by_group.items())
        },
        "options": rows,
        "unadvertised_interaction_flags": unadvertised,
        "archived_spellings_missing_from_live_help": sorted(
            historical.keys() - options.keys()
        ),
    }


def run_inventory(
    work: Path,
    cc: str,
    archive: Path = _HISTORICAL,
    *,
    abi_values: bool = False,
    prefix_maps: bool = False,
    dependency_rules: bool = False,
    intermediate_files: bool = False,
    macros: bool = False,
    include_search: bool = False,
    sysroots: bool = False,
    c_dialects: bool = False,
    cxx_dialects: bool = False,
    cxx_features: bool = False,
    long_double: bool = False,
    pic_pie: bool = False,
    plt_binding: bool = False,
    data_storage: bool = False,
    sections: bool = False,
    lto: bool = False,
    lto_parameters: bool = False,
    lto_diagnostics: bool = False,
    tls: bool = False,
    tls_init: bool = False,
    allocation: bool = False,
    allocation_diagnostics: bool = False,
    lifetime: bool = False,
    merge_constants: bool = False,
    dwarf_type_units: bool = False,
    split_dwarf: bool = False,
    debug_levels: bool = False,
    dwarf_indexes: bool = False,
    struct_debug: bool = False,
    debug_retention: bool = False,
    location_views: bool = False,
    line_markers: bool = False,
    assembler_locations: bool = False,
    debug_formats: bool = False,
    debug_controls: bool = False,
    legacy_debug_formats: bool = False,
    multilib: bool = False,
    x86_addressing: bool = False,
    code_models: bool = False,
    stack_options: bool = False,
    call_frames: bool = False,
    page_probes: bool = False,
    stack_canaries: bool = False,
    canary_guards: bool = False,
    stack_segments: bool = False,
    cet: bool = False,
    branch_hardening: bool = False,
    fp_evaluation: bool = False,
    fp_startup: bool = False,
    fp_contraction: bool = False,
    numeric_warnings: bool = False,
    format_warnings: bool = False,
    switch_warnings: bool = False,
    array_warnings: bool = False,
    flexible_arrays: bool = False,
    packing: bool = False,
    enum_widths: bool = False,
) -> dict[str, Any]:
    driver, compiler, target = native_gcc(cc)
    inventory = option_inventory(driver, include_c=True)
    terminal_queries = measure_driver_queries(
        work / "driver-queries", driver, inventory["options"]
    )
    historical = _historical_observations(archive, compiler, target)
    campaign_summary = {}
    references = {}
    campaigns = _CAMPAIGNS.copy()
    if abi_values:
        campaigns["gcc-abi-version-values"] = replay_abi_values
    if dependency_rules:
        campaigns["gcc-dependency-rules"] = replay_dependency_rules
    if intermediate_files:
        campaigns["gcc-intermediate-files"] = replay_intermediate_files
    if macros:
        campaigns["gcc-preprocessor-macros"] = replay_macros
    if include_search:
        campaigns["gcc-include-search"] = replay_include_search
    if sysroots:
        campaigns["gcc-sysroot-routing"] = replay_sysroots
    if c_dialects:
        campaigns["gcc-c-dialects"] = replay_c_dialects
    if cxx_dialects:
        campaigns["gcc-cxx-dialects"] = replay_cxx_dialects
    if cxx_features:
        campaigns["gcc-cxx-feature-overrides"] = replay_grammar
        campaigns["gcc-cxx-permissive-conversion"] = replay_permissive
    if long_double:
        campaigns["gcc-x86-long-double"] = replay_long_double
    if pic_pie:
        campaigns["gcc-x86-pic-pie"] = replay_pic_pie
    if plt_binding:
        campaigns["gcc-x86-plt-binding"] = replay_plt_binding
    if data_storage:
        campaigns["gcc-data-storage"] = replay_data_storage
    if sections:
        campaigns["gcc-sections-and-gc"] = replay_sections
    if lto:
        campaigns["gcc-lto"] = replay_lto
    if lto_parameters:
        campaigns["gcc-lto-parameters"] = replay_lto_parameters
    if lto_diagnostics:
        campaigns["gcc-lto-diagnostics"] = replay_lto_diagnostics
    if tls:
        campaigns["gcc-tls"] = replay_tls
    if tls_init:
        campaigns["gcc-tls-init"] = replay_tls_init
    if allocation:
        campaigns["gcc-allocation"] = replay_allocation
    if allocation_diagnostics:
        campaigns["gcc-allocation-diagnostics"] = replay_allocation_diagnostics
    if lifetime:
        campaigns["gcc-lifetime"] = replay_lifetime
    if merge_constants:
        campaigns["gcc-merge-constants"] = replay_merge_constants
    if dwarf_type_units:
        campaigns["gcc-dwarf-type-units"] = replay_dwarf_type_units
    if split_dwarf:
        campaigns["gcc-split-dwarf"] = replay_split_dwarf
    if debug_levels:
        campaigns["gcc-debug-levels"] = replay_debug_levels
    if dwarf_indexes:
        campaigns["gcc-dwarf-indexes"] = replay_dwarf_indexes
    if struct_debug:
        campaigns["gcc-struct-debug"] = replay_struct_debug
    if debug_retention:
        campaigns["gcc-debug-retention"] = replay_debug_retention
    if location_views:
        campaigns["gcc-location-views"] = replay_location_views
    if line_markers:
        campaigns["gcc-line-markers"] = replay_line_markers
    if assembler_locations:
        campaigns["gcc-assembler-locations"] = replay_assembler_locations
    if debug_formats:
        campaigns["gcc-debug-formats"] = replay_debug_formats
    if debug_controls:
        campaigns["gcc-debug-controls"] = replay_debug_controls
    if legacy_debug_formats:
        campaigns["gcc-legacy-debug-formats"] = partial(
            replay_debug_controls, legacy=True
        )
    if multilib:
        campaigns["gcc-x86-multilib"] = replay_multilib
    if x86_addressing:
        campaigns["gcc-x86-addressing"] = replay_x86_addressing
    if code_models:
        campaigns["gcc-x86-code-models"] = replay_code_models
    if stack_options:
        campaigns["gcc-x86-stack-options"] = replay_stack_options
    if call_frames:
        campaigns["gcc-x86-call-frames"] = replay_call_frames
    if page_probes:
        campaigns["gcc-x86-page-probes"] = replay_page_probes
    if stack_canaries:
        campaigns["gcc-x86-stack-canaries"] = replay_stack_canaries
    if canary_guards:
        campaigns["gcc-x86-canary-guards"] = replay_canary_guards
    if stack_segments:
        campaigns["gcc-x86-stack-segments"] = replay_stack_segments
    if cet:
        campaigns["gcc-x86-cet-native"] = replay_cet
        campaigns["gcc-x86-cet-lto"] = partial(replay_cet, lto=True)
    if branch_hardening:
        campaigns["gcc-x86-branch-hardening"] = replay_branch_hardening
    if fp_evaluation:
        campaigns["gcc-x86-fp-evaluation"] = replay_fp_evaluation
    if fp_startup:
        campaigns["gcc-x86-fp-startup"] = replay_fp_startup
    if fp_contraction:
        campaigns["gcc-x86-fp-contraction"] = replay_fp_contraction
    if numeric_warnings:
        campaigns["gcc-numeric-warnings"] = replay_numeric_warnings
    if format_warnings:
        campaigns["gcc-format-warnings"] = replay_format_warnings
    if switch_warnings:
        campaigns["gcc-switch-warnings"] = replay_switch_warnings
    if array_warnings:
        campaigns["gcc-array-warnings"] = replay_array_warnings
    if flexible_arrays:
        campaigns["gcc-flexible-arrays"] = replay_flexible_arrays
    if packing:
        campaigns["gcc-packing"] = replay_packing
    if enum_widths:
        campaigns["gcc-enum-widths"] = replay_enum_widths
    if prefix_maps:
        campaigns["gcc-prefix-maps"] = replay_prefix_maps
        campaigns["gcc-canonical-prefix-maps"] = partial(
            replay_prefix_maps, canonical=True
        )
    for name, replay in campaigns.items():
        receipt = replay(work / name, driver)
        rows = receipt["rows"]
        if (receipt["compiler"], receipt["target"], receipt["mode"]) != (
            compiler,
            target,
            "reference",
        ):
            raise ValueError(f"{name}: expected a full run on {compiler} ({target})")
        references[name] = {profile: row["flags"] for profile, row in rows.items()}
        campaign_summary[name] = {
            "reference_builds": len(rows),
            **receipt["certificate"],
        }
    return {
        "compiler": compiler,
        "target": target,
        "interaction_campaigns": campaign_summary,
        **account_for_options(
            inventory["options"], historical, references, terminal_queries
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument(
        "--abi-values",
        action="store_true",
        help="include the 1,260-build GCC 14.2.0 ABI-selector reference",
    )
    parser.add_argument(
        "--prefix-maps",
        action="store_true",
        help="include GCC 14.2.0 path-mapping precedence",
    )
    parser.add_argument(
        "--dependency-rules",
        action="store_true",
        help="include dependency rule generation verified by GNU Make",
    )
    parser.add_argument(
        "--intermediate-files",
        action="store_true",
        help="include GCC intermediate-file retention and assembler transport",
    )
    parser.add_argument(
        "--macros",
        action="store_true",
        help="include GCC macro definition, forced headers and redefinition diagnostics",
    )
    parser.add_argument(
        "--include-search",
        action="store_true",
        help="include GCC header search precedence and system dependency filtering",
    )
    parser.add_argument(
        "--sysroots",
        action="store_true",
        help="include GCC header sysroots and linker archive selection",
    )
    parser.add_argument(
        "--c-dialects",
        action="store_true",
        help="include GCC 14.2.0 C dialects, inline linkage and compatibility warnings",
    )
    parser.add_argument(
        "--cxx-dialects",
        action="store_true",
        help="include GCC 14.2.0 concrete C++ dialect selectors and -ansi",
    )
    parser.add_argument(
        "--cxx-features",
        action="store_true",
        help="include GCC 14.2.0 explicit C++ feature and permissive overrides",
    )
    parser.add_argument(
        "--long-double",
        action="store_true",
        help="include native x86-64 GCC long-double format and calling convention checks",
    )
    parser.add_argument(
        "--pic-pie",
        action="store_true",
        help="include native x86-64 GCC PIC/PIE code generation and dynamic link modes",
    )
    parser.add_argument(
        "--plt-binding",
        action="store_true",
        help="include native x86-64 GCC call relocation and linker binding checks",
    )
    parser.add_argument(
        "--data-storage",
        action="store_true",
        help="include GCC C and C++ tentative definitions and zero-initialized storage",
    )
    parser.add_argument(
        "--sections",
        action="store_true",
        help="include GCC per-symbol sections and GNU ld garbage collection with roots",
    )
    parser.add_argument(
        "--lto",
        action="store_true",
        help="include native, slim and fat GCC objects with link-time optimization",
    )
    parser.add_argument(
        "--lto-parameters",
        action="store_true",
        help="include GCC LTO compression levels and ordered partition modes",
    )
    parser.add_argument(
        "--lto-diagnostics",
        action="store_true",
        help="include GCC LTO phase reports and ordered type mismatch diagnostics",
    )
    parser.add_argument(
        "--tls",
        action="store_true",
        help="include GCC x86-64 thread-local storage models and loader behavior",
    )
    parser.add_argument(
        "--tls-init",
        action="store_true",
        help="include the GCC C++ external TLS initialization switch",
    )
    parser.add_argument(
        "--allocation",
        action="store_true",
        help="include GCC aligned allocation and sized deallocation across dialects",
    )
    parser.add_argument(
        "--allocation-diagnostics",
        action="store_true",
        help="include GCC aligned-new and sized-deallocation warning and promotion orders",
    )
    parser.add_argument(
        "--lifetime",
        action="store_true",
        help="include GCC local static guards, destructor registration, and exception pointer handling",
    )
    parser.add_argument(
        "--merge-constants",
        action="store_true",
        help="include GCC constant merging and per-object data sections",
    )
    parser.add_argument(
        "--dwarf-type-units",
        action="store_true",
        help="include GCC type-unit packaging, debug string merging, and producer recording",
    )
    parser.add_argument(
        "--split-dwarf",
        action="store_true",
        help="include GCC split debug info and assembler and linker compression choices",
    )
    parser.add_argument(
        "--debug-levels",
        action="store_true",
        help="include ordered GCC debug levels, DWARF selectors, and offset widths",
    )
    parser.add_argument(
        "--dwarf-indexes",
        action="store_true",
        help="include GCC public-name indexes, strict DWARF, and DIE descriptions",
    )
    parser.add_argument(
        "--struct-debug",
        action="store_true",
        help="include GCC aggregate debug policies and ordered detailed overrides",
    )
    parser.add_argument(
        "--debug-retention",
        action="store_true",
        help="include GCC unused-type, unused-symbol, and polymorphic class debug options",
    )
    parser.add_argument(
        "--location-views",
        action="store_true",
        help="include GCC variable tracking, assignment tracking and DWARF location views",
    )
    parser.add_argument(
        "--line-markers",
        action="store_true",
        help="include GCC statement frontiers, inline points and location-view resets",
    )
    parser.add_argument(
        "--assembler-locations",
        action="store_true",
        help="include GCC assembler directives, location-view support and assembly rejections",
    )
    parser.add_argument(
        "--debug-formats",
        action="store_true",
        help="include GCC CTF, BTF, CodeView and ordered DWARF interactions",
    )
    parser.add_argument(
        "--debug-controls",
        action="store_true",
        help="include GCC GDB debug levels, the debug toggle and DWARF columns",
    )
    parser.add_argument(
        "--legacy-debug-formats",
        action="store_true",
        help="include GCC legacy COFF, STABS, XCOFF and VMS format outcomes",
    )
    parser.add_argument(
        "--multilib",
        action="store_true",
        help="include ordered GCC x86 multilib compilation and link modes",
    )
    parser.add_argument(
        "--x86-addressing",
        action="store_true",
        help="include GCC x86 code width and ordered address-size modes",
    )
    parser.add_argument(
        "--code-models",
        action="store_true",
        help="include GCC x86 code models, PIC and large-data placement",
    )
    parser.add_argument(
        "--stack-options",
        action="store_true",
        help="include GCC x86-64 red zone, stack realignment and alignment boundaries",
    )
    parser.add_argument(
        "--call-frames",
        action="store_true",
        help="include GCC x86-64 argument placement, frame pointers and call helpers",
    )
    parser.add_argument(
        "--page-probes",
        action="store_true",
        help="include GCC x86-64 stack checks and stack-clash probe parameters",
    )
    parser.add_argument(
        "--stack-canaries",
        action="store_true",
        help="include GCC x86-64 stack protector selection and diagnostic precedence",
    )
    parser.add_argument(
        "--canary-guards",
        action="store_true",
        help="include GCC x86-64 canary guard addressing and link dependencies",
    )
    parser.add_argument(
        "--stack-segments",
        action="store_true",
        help="include GCC x86-64 split stack, stack limits and segment transitions",
    )
    parser.add_argument(
        "--cet",
        action="store_true",
        help="include GCC x86-64 CET modes, ELF properties and LTO agreement checks",
    )
    parser.add_argument(
        "--branch-hardening",
        action="store_true",
        help="include GCC x86-64 hardening modes for indirect calls and returns",
    )
    parser.add_argument(
        "--fp-evaluation",
        action="store_true",
        help="include GCC x86-64 floating evaluation and x87 return checks",
    )
    parser.add_argument(
        "--fp-startup",
        action="store_true",
        help="include GCC x86-64 floating startup objects and rounding state",
    )
    parser.add_argument(
        "--fp-contraction",
        action="store_true",
        help="include GCC x86-64 scalar floating contraction and FMA3",
    )
    parser.add_argument(
        "--numeric-warnings",
        action="store_true",
        help="include GCC numeric warning precedence and signed overflow policies",
    )
    parser.add_argument(
        "--format-warnings",
        action="store_true",
        help="include GCC format levels, separate diagnostic controls and bounded-format client checks",
    )
    parser.add_argument(
        "--switch-warnings",
        action="store_true",
        help="include GCC switch warnings, fallthrough levels and frozen dispatch results",
    )
    parser.add_argument(
        "--array-warnings",
        action="store_true",
        help="include GCC array bounds, VLA and stack allocation warning thresholds",
    )
    parser.add_argument(
        "--flexible-arrays",
        action="store_true",
        help="include GCC strict flexible array levels, field overrides and native object-size results",
    )
    parser.add_argument(
        "--packing",
        action="store_true",
        help="include GCC packing options, pragma scope, native layouts and packed-member diagnostics",
    )
    parser.add_argument(
        "--enum-widths",
        action="store_true",
        help="include GCC enum and wchar width, layout, and front-end diagnostic interactions",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = run_inventory(
            Path(tmp),
            args.cc,
            abi_values=args.abi_values,
            prefix_maps=args.prefix_maps,
            dependency_rules=args.dependency_rules,
            intermediate_files=args.intermediate_files,
            macros=args.macros,
            include_search=args.include_search,
            sysroots=args.sysroots,
            c_dialects=args.c_dialects,
            cxx_dialects=args.cxx_dialects,
            cxx_features=args.cxx_features,
            long_double=args.long_double,
            pic_pie=args.pic_pie,
            plt_binding=args.plt_binding,
            data_storage=args.data_storage,
            sections=args.sections,
            lto=args.lto,
            lto_parameters=args.lto_parameters,
            lto_diagnostics=args.lto_diagnostics,
            tls=args.tls,
            tls_init=args.tls_init,
            allocation=args.allocation,
            allocation_diagnostics=args.allocation_diagnostics,
            lifetime=args.lifetime,
            merge_constants=args.merge_constants,
            dwarf_type_units=args.dwarf_type_units,
            split_dwarf=args.split_dwarf,
            debug_levels=args.debug_levels,
            dwarf_indexes=args.dwarf_indexes,
            struct_debug=args.struct_debug,
            debug_retention=args.debug_retention,
            location_views=args.location_views,
            line_markers=args.line_markers,
            assembler_locations=args.assembler_locations,
            debug_formats=args.debug_formats,
            debug_controls=args.debug_controls,
            legacy_debug_formats=args.legacy_debug_formats,
            multilib=args.multilib,
            x86_addressing=args.x86_addressing,
            code_models=args.code_models,
            stack_options=args.stack_options,
            call_frames=args.call_frames,
            page_probes=args.page_probes,
            stack_canaries=args.stack_canaries,
            canary_guards=args.canary_guards,
            stack_segments=args.stack_segments,
            cet=args.cet,
            branch_hardening=args.branch_hardening,
            fp_evaluation=args.fp_evaluation,
            fp_startup=args.fp_startup,
            fp_contraction=args.fp_contraction,
            numeric_warnings=args.numeric_warnings,
            format_warnings=args.format_warnings,
            switch_warnings=args.switch_warnings,
            array_warnings=args.array_warnings,
            flexible_arrays=args.flexible_arrays,
            packing=args.packing,
            enum_widths=args.enum_widths,
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
