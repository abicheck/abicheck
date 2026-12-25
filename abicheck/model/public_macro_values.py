# SPDX-License-Identifier: Apache-2.0
"""Context keys and markers of a public macro inventory.

An inventory maps each macro name to its definition: a plain decimal integer up
to 32767 as such, every other one in the form of ``macro_definitions.encode``.
"""

from __future__ import annotations

#: A definition the header pass did not record. Without :data:`NAMES_KEY` that
#: is every one that is no plain integer, and possibly a header guard.
UNMODELLED_VALUE = "?"
#: The name guards the header; its replacement is not part of the contract.
GUARD_VALUE = "?guard"
#: ``#define NAME NAME``: the name keeps the meaning it has without the macro.
#: An older snapshot records it as :data:`UNMODELLED_VALUE`.
SELF_VALUE = "?self"
NON_INTEGER_VALUES = frozenset({UNMODELLED_VALUE, GUARD_VALUE, SELF_VALUE})

#: The frontend that made the inventory, the header it covers (:data:`HEADER_SET`
#: when it covers several), and a digest of the macros defined before the first
#: header: the target's, the compiler's and the command line's. An older snapshot
#: has the macros of system headers in that digest too.
PRODUCER_KEY = "@producer"
HEADER_KEY = "@header"
ENVIRONMENT_KEY = "@environment"
HEADER_SET = "(several)"
CONTEXT_KEYS = (PRODUCER_KEY, HEADER_KEY, ENVIRONMENT_KEY)
#: A digest of the macros other headers define, present when there were too many
#: to record each.
UNRECORDED_KEY = "@unrecorded"
#: Present when the inventory has every public name and definition. An older
#: one has names in capitals only, so a name it lacks may still be defined.
NAMES_KEY = "@names"
ALL_NAMES = "all"
#: Before the name of a macro that is no part of the header's own contract: one
#: that starts with an underscore, and any other of a header this one includes.
#: A public macro can expand through it, so its definition is recorded.
RESERVED_MACRO_PREFIX = "@macro "
INCLUDED_MACRO_PREFIX = "@included "
#: Before the name a client includes a public header by: one the run was given,
#: and one it only reached through those. The value lists what the header
#: includes, one name per line; ``?`` precedes one under a condition.
HEADER_FILE_PREFIX = "@file "
REACHED_FILE_PREFIX = "@reached "
#: Before the name of a macro that a system header defines. One that a client may
#: not name is there when another recorded macro reads it.
SYSTEM_MACRO_PREFIX = "@system "
