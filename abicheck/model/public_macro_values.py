# SPDX-License-Identifier: Apache-2.0
"""Values of a public macro inventory that are not integer constants."""

from __future__ import annotations

#: A replacement the header pass does not evaluate: an expression, a suffixed
#: or large literal, text, or a function-like macro. A header guard in a
#: snapshot written before :data:`GUARD_VALUE` existed also reads this way.
UNMODELLED_VALUE = "?"
#: The name guards the header; its replacement is not part of the contract.
GUARD_VALUE = "?guard"
