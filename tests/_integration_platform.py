# SPDX-License-Identifier: Apache-2.0
"""Shared platform marks for integration modules with no native cases."""

import sys

import pytest

LINUX_ONLY = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="requires the Linux ELF toolchain"
)
