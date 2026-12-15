"""Edit-corpus cells whose seed or ground truth depended on a build flag.

* ``c_elf``'s SYCL property sets are pi.h tables the offload wrapper emits at
  natural layout; compiled with the cell's ``-fpack-struct=1`` they were
  repacked and no SYCL fact could be read (every ``sycl_*`` op on ``+p1``).
* ``cxx_tmpl`` exported nothing under ``-fvisibility=hidden`` (no visibility
  pragma), so its consumers could not link against the OLD library.
* ``enum_became_scoped`` owed the ``-fshort-enums`` size break even where the
  flag is unrecorded (stripped ``{B,H}``): the header shows the source break.

Each case runs both values of the flag axis; the oracle is the cell's
execution-backed reconciliation.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abiforge.model.config import STANDARD_BY_NAME, Config, Flags
from abiforge.model.expect import PASSING_CLASSES
from abiforge.model.seeds import SEED_BY_NAME
from abiforge.operators import OP_BY_NAME
from abiforge.run.cells import CellContext, run_cell
from abiforge.run.toolchains import newest

pytestmark = pytest.mark.integration

_SYCL_OPS = sorted(
    name
    for name, op in OP_BY_NAME.items()
    if name.startswith("sycl_") and set(op.roles) <= set(SEED_BY_NAME["c_elf"].roles)
)
_CASES = [
    *[(op, "c_elf", "c17", "headers", False, "pack", 1) for op in _SYCL_OPS],
    ("undeclared_template_instantiation_added", "cxx_tmpl", "c++14", "headers", True,
     "visibility", "hidden"),
    ("public_template_member_retyped", "cxx_tmpl", "c++17", "headers", True,
     "visibility", "hidden"),
    ("enum_became_scoped", "cxx_more", "c++14", "headers", True, "short_enums", True),
    ("enum_became_scoped", "cxx_more", "c++14", "headers", False, "short_enums", True),
]  # fmt: skip


@pytest.mark.parametrize(
    ("op", "seed", "std", "evidence", "stripped", "axis", "value"), _CASES
)
@pytest.mark.parametrize("flagged", [False, True])
def test_flag_axis_cell_reconciles(
    tmp_path: Path, op: str, seed: str, std: str, evidence: str, stripped: bool,
    axis: str, value: object, flagged: bool,
) -> None:  # fmt: skip
    producer = newest("gcc")
    if producer is None:
        pytest.skip("no gcc")
    flags = Flags(**{axis: value}) if flagged else Flags()
    config = Config(
        std=STANDARD_BY_NAME[std], producer=producer, flags=flags,
        evidence=evidence, stripped=stripped,
    )  # fmt: skip
    cell = run_cell(
        OP_BY_NAME[op], SEED_BY_NAME[seed], config, CellContext.at(tmp_path)
    )
    if cell.status in ("unavailable", "infeasible", "not-applicable"):
        pytest.skip(cell.reason)
    assert cell.cls in PASSING_CLASSES, cell.describe()
