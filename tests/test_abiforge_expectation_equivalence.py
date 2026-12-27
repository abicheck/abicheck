"""The default-configuration expectations are unchanged by the observable_at floor (plan B1).

``tests/data/default_cell_expectations.json`` is the expectation of every default
(operator, seed) cell as ``main`` computed it before the floor became per-kind
(``abiforge.model.expect.observability_floor``). At the default headers
configuration every classified kind is observed, so the two must agree
cell for cell. A difference means a kind's ``observable_at`` now hides or
exposes an edit the default lane used to require: review it, then regenerate
the file from main with the same dump, never by editing it to match.
"""

from __future__ import annotations

import json
from pathlib import Path

from abiforge.model.common_seeds import COMMON_SEEDS
from abiforge.model.config import Toolchain, default_config
from abiforge.operators import matrix
from abiforge.operators.api_basis import API_BASIS_OPERATORS

DATA = Path(__file__).resolve().parent / "data" / "default_cell_expectations.json"
PRODUCER = Toolchain("gcc", 13, "gcc-13", "g++-13")
#: The recorded data is a gcc/ELF build; pin it so a Windows or macOS host
#: (PE / Mach-O, where other kinds are observable) computes the same cells.
ELF = ("linux", "elf")


def _current() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for op, seed in matrix():
        config = default_config(seed.lang, PRODUCER).with_(platform=ELF)
        if op.requires(config) is not None or not op.applies_to(seed):
            continue
        exp = op.expect(config)
        out[f"{op.name}|{seed.name}"] = {
            "expected": sorted(exp.expected),
            "any_of": sorted(sorted(g) for g in exp.any_of),
            "verdict_min": exp.verdict_min,
            "verdict_max": exp.verdict_max,
            "observable": exp.observable,
        }
    return out


def test_default_cell_expectations_match_main_before_the_floor_change() -> None:
    recorded = json.loads(DATA.read_text(encoding="utf-8"))
    # The API basis came later too: its expectations follow from the outcomes
    # Lean computes and the compilers measure (tests/test_api_goal.py).
    basis = {op.name for op in API_BASIS_OPERATORS}
    current = {k: v for k, v in _current().items() if k.split("|")[0] not in basis}
    # These operators were added after the historical floor comparison. Their
    # expectations are checked by the current compiler and consumer matrices.
    added = {
        "callback_field_signature_changed|cxx_more",
        "callback_overload_accepts_empty_initializer|cxx_callback",
        "constructor_defaulted_parameter_added|cxx_more",
        "constructor_existing_parameter_defaulted|cxx_more",
        "field_moved_to_new_polymorphic_base|cxx_more",
        "inline_base_destructor_export_removed|cxx_lifetime",
        "inline_complete_destructor_export_removed|cxx_lifetime",
        "inline_template_helper_retyped|cxx_tmpl",
        "partial_specialization_member_default_changed|cxx_more",
        "pure_virtual_appended_to_abstract_base|cxx_more",
        "template_primary_default_with_friend_changed|cxx_more",
        "typedef_unary_transform_retargeted|cxx_more",
        "unreached_template_helper_retyped|cxx_tmpl",
    }
    # The common library edits came later too; every one that runs by default,
    # so all but the C++20 ones.
    added |= {
        f"{op.name}|{seed.name}"
        for op, seed in matrix()
        if seed.name in {s.name for s in COMMON_SEEDS} and not op.standards
    }
    assert current.keys() == recorded.keys() | added
    # The ceiling was open. A client that uses the handle showed that an old
    # binary keeps working (receipt row ``handle_typedef_retargeted``), so a
    # BREAKING verdict there is wrong.
    handle = "handle_typedef_retargeted|cxx_more"
    recorded[handle]["verdict_max"] = "API_BREAK"
    differing = sorted(k for k in recorded if current[k] != recorded[k])
    assert not differing, f"default expectations changed: {differing[:10]}"
