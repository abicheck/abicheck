"""SYCL edits built by the real DPC++ compiler (``icpx -fsycl``).

The edits, their ground truth and the execution oracle live in abiforge
(``abiforge/run/sycl_dpcpp.py``): each edit is built with icpx, judged by the
checker, and, where it declares one, a consumer built against the old library
is run with the new one on the OpenCL CPU device. Skipped when ``icpx`` is not
on PATH; CI's ``sycl-dpcpp`` job installs it.
"""

from __future__ import annotations

import shutil

import pytest

from abiforge.run.sycl_dpcpp import EDIT_BY_NAME, EDITS, judge

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("icpx") is None, reason="needs icpx (DPC++)"),
]


@pytest.mark.parametrize("name", [e.name for e in EDITS])
def test_edit_is_judged_and_executed_as_declared(tmp_path, name):
    outcome = judge(EDIT_BY_NAME[name], tmp_path)
    assert outcome.problems == []


def test_execution_oracle_sees_a_device_link_failure(tmp_path):
    """The oracle is not vacuous: the export removal really fails at run time."""
    outcome = judge(EDIT_BY_NAME["device_export_removed"], tmp_path)
    assert outcome.consumer == "fails"
