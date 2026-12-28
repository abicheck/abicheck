# SPDX-License-Identifier: Apache-2.0
"""Coverage categories carried separately from rendered comparison diagnostics."""

from enum import StrEnum


class DeclineCategory(StrEnum):
    SECONDARY_DESTRUCTOR = "secondary-destructor"
    SECONDARY_METHOD = "secondary-method"
    COVARIANT_RESULT = "covariant-result"
    COVARIANT_RECEIVER = "covariant-receiver"
