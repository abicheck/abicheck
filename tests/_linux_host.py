# SPDX-License-Identifier: Apache-2.0
"""Judge the edit generator for the Linux host its scheduled tiers run on.

``Config.platform`` defaults to the host. An edit of an ELF-only fact has no
cell for a Windows or macOS configuration, so a count of cells made on such a
host says nothing about the tiers.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abiforge.model import config


@pytest.fixture
def linux_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "sys", SimpleNamespace(platform="linux"))
