# SPDX-License-Identifier: Apache-2.0
"""Validate and index the C ABI L2 receipts produced by the CI matrix."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from abiforge.model.c_abi_l2_inventory import OBLIGATIONS
from abiforge.run.c_abi_l2 import FAMILIES, frontend_families


def summarize_receipts(root: Path) -> dict[str, object]:
    expected = {
        (frontend, family)
        for frontend in ("clang", "castxml", "gcc")
        for family in frontend_families(frontend)
    }
    seen: dict[tuple[str, str], dict[str, object]] = {}
    for path in sorted(root.rglob("receipt.json")):
        raw = path.read_bytes()
        receipt = json.loads(raw)
        frontend = receipt["frontend"]
        families = receipt["inventory"]["tested_families"]
        if (
            receipt["target"] != "linux-x86_64"
            or receipt.get("abi") != "sysv-amd64-lp64"
            or not receipt.get("libc", "").startswith("glibc ")
            or len(families) != 1
        ):
            raise ValueError(
                f"{path}: a CI receipt must cover one native Linux x86-64 family"
            )
        (family,) = families
        pair = (frontend, family)
        if pair not in expected or pair in seen:
            raise ValueError(
                f"{path}: unexpected or duplicate receipt for {frontend}/{family}"
            )
        variants = ("old", *FAMILIES[family])
        cases = receipt["cases"]
        if set(cases) != {f"{family}/{variant}" for variant in variants}:
            raise ValueError(f"{path}: incomplete {frontend}/{family} comparisons")
        seen[pair] = {
            "frontend": frontend,
            "family": family,
            "comparisons": len(variants) - 1,
            "libc": receipt["libc"],
            "receipt": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    if missing := expected - seen.keys():
        names = ", ".join(
            f"{frontend}/{family}" for frontend, family in sorted(missing)
        )
        raise ValueError(f"missing C ABI receipts: {names}")
    open_obligations = {
        name: list(obligation.pending)
        for name, obligation in OBLIGATIONS.items()
        if obligation.pending
    }
    return {
        "target": "linux-x86_64",
        "implemented_matrix_complete": True,
        "target_profile_complete": not open_obligations,
        "open_obligations": open_obligations,
        "family_receipts": [seen[pair] for pair in sorted(seen)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    args.summary.unlink(missing_ok=True)
    args.summary.write_text(
        json.dumps(summarize_receipts(args.receipts), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
