# SPDX-License-Identifier: Apache-2.0
"""Run a header snapshot command with only constraint observations."""

from abicheck.cli import main
from abicheck.header_only_dump import header_constraints_only

if __name__ == "__main__":
    with header_constraints_only():
        main()
