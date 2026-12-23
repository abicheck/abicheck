# SPDX-License-Identifier: Apache-2.0
"""Context keys and non-integer values of a public macro inventory."""

from __future__ import annotations

#: A replacement the header pass does not evaluate: an expression, a suffixed
#: or large literal, text, or a function-like macro. A header guard in a
#: snapshot written before :data:`GUARD_VALUE` existed also reads this way.
UNMODELLED_VALUE = "?"
#: The name guards the header; its replacement is not part of the contract.
GUARD_VALUE = "?guard"
#: ``#define NAME NAME``: the name keeps the meaning it has without the macro.
#: An older snapshot records it as :data:`UNMODELLED_VALUE`.
SELF_VALUE = "?self"
NON_INTEGER_VALUES = frozenset({UNMODELLED_VALUE, GUARD_VALUE, SELF_VALUE})

#: The frontend that made the inventory, the one header it covers, and a
#: digest of the macros defined outside that header.
PRODUCER_KEY = "@producer"
HEADER_KEY = "@header"
ENVIRONMENT_KEY = "@environment"
CONTEXT_KEYS = (PRODUCER_KEY, HEADER_KEY, ENVIRONMENT_KEY)
