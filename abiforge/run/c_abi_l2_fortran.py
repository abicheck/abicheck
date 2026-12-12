# SPDX-License-Identifier: Apache-2.0
"""Generate a C header for an actual Fortran BIND(C) provider."""

from __future__ import annotations

import subprocess
from pathlib import Path

_SOURCE = """\
module l2_provider
  use iso_c_binding, only: c_int
  implicit none
  private
  public :: packet, read_left
  type, bind(C) :: packet
    integer(c_int) :: {order}
  end type
  type :: state
    integer(c_int) :: bias
    {extra}
  end type
contains
  function read_left(value) result(n) bind(C, name="read_left")
    type(packet), intent(in) :: value
    integer(c_int) :: n
    type(state) :: local
    local%bias = 0
    n = value%left + local%bias
  end function
end module
"""

_CLIENT = """\
int main(void) {
    packet value = {.left = 17, .right = 29};
    return read_left(&value);
}
"""


def build_fortran(folder: Path, variant: str, cc: str) -> str:
    """Compile the provider and obtain its public C declarations from gfortran."""
    order = "right, left" if variant == "field_order" else "left, right"
    extra = "integer(c_int) :: extra" if variant == "private_layout" else ""
    (folder / "api.f90").write_text(_SOURCE.format(order=order, extra=extra))
    (folder / "api.h").write_bytes(
        subprocess.check_output(
            ["gfortran", "-fc-prototypes", "-fsyntax-only", "api.f90"], cwd=folder
        )
    )
    (folder / "exports.map").write_text("{ global: read_left; local: *; };\n")
    subprocess.run(
        ["gfortran", "-fPIC", "-c", "api.f90", "-o", "api.o"], cwd=folder, check=True
    )
    subprocess.run(
        [
            cc,
            "-shared",
            "-s",
            "api.o",
            "-Wl,--version-script=exports.map",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return _CLIENT
