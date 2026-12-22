# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil

import pytest

from abiforge.run.callback_boundary import run


@pytest.mark.integration
@pytest.mark.parametrize("driver", ["gcc", "clang"])
def test_old_registration_can_succeed_while_old_callback_breaks(tmp_path, driver):
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or not shutil.which("castxml")
        or not shutil.which(driver)
    ):
        pytest.skip("requires Linux AMD64 and native C compilation")
    row = run(tmp_path, driver)
    assert row["observations"] == [(73, 10203), (73, 90102)]
    assert row["forward_preserved"] and not row["callback_preserved"]
    assert (row["verdict"], row["exit"]) == ("BREAKING", 4)
    assert ("type_field_type_changed", "Hooks", "callback") in row["findings"]
    assert row["before"] == {"rdi": 1, "rsi": 2, "rdx": 3}
    assert row["after"] == {"rdi": 9, "rsi": 1, "rdx": 2}
