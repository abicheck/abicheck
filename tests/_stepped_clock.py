# SPDX-License-Identifier: Apache-2.0
"""A scan-deadline clock that moves only when a test says so.

A test that sleeps past a short budget to expire it at one stage expires it at
an earlier stage on a slow host.
"""

from __future__ import annotations

import pytest


class SteppedClock:
    """Replaces the clock that ``abicheck.deadline`` reads."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 1000.0
        monkeypatch.setattr("abicheck.deadline._clock", lambda: self.now)

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SteppedClock:
    return SteppedClock(monkeypatch)
