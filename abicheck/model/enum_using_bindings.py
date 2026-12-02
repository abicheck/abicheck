# SPDX-License-Identifier: Apache-2.0
"""Record access evidence carried by the enum-using scope table."""

from __future__ import annotations

# An empty identifier cannot name a C++ declaration. Only a positively
# observed record definition gets this entry, including when it has no imports.
RECORD_KEY = ""
RECORD_VALUE = "record"
MEMBER_ACCESS = {"private": 0, "protected": 1, "public": 2}
