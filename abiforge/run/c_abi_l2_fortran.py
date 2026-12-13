# SPDX-License-Identifier: Apache-2.0
"""Generate a C header for an actual Fortran BIND(C) provider."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .c_abi_l2_probe import frozen_register_client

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


_FORTRAN_DESCRIPTOR_HEADER = "ISO_Fortran_binding.h"

_DESCRIPTOR_SOURCE = """\
module l2_descriptor_provider
  use iso_c_binding, only: c_int
  implicit none
contains
  function entry(a) result(value) bind(C, name="entry")
    integer(c_int), intent(in) :: a({extent})
    integer(c_int) :: value
    value = a(2){expression}
  end function
end module
"""

_DESCRIPTOR_WRAPPER = """\
#include "api.h"
int witness(void) {
    int values[] = {11, 29, 17};
    CFI_CDESC_T(1) view = {
        .base_addr = values, .elem_len = sizeof(int), .version = CFI_VERSION,
        .rank = 1, .attribute = CFI_attribute_other, .type = CFI_type_int,
        .dim = {{.lower_bound = 0, .extent = 2, .sm = 2 * sizeof(int)}},
    };
    return entry((const CFI_cdesc_t *)&view);
}
"""

_RAW_WRAPPER = """\
#include "api.h"
int witness(void) {
    const int values[] = {11, 29, 17};
    return entry(values);
}
"""


def build_fortran_descriptor(
    folder: Path, variant: str, cc: str
) -> tuple[str, dict[str, str]]:
    """Obtain the C prototype and cross-check it against native Fortran lowering."""
    descriptor = variant != "break"
    (folder / "api.f90").write_text(
        _DESCRIPTOR_SOURCE.format(
            extent=":" if descriptor else "*",
            expression=" + 0_c_int" if variant == "control" else "",
        )
    )
    native_header = subprocess.check_output(
        ["gfortran", "-fc-prototypes", "-fsyntax-only", "api.f90"],
        cwd=folder,
        text=True,
    )
    (folder / "fortran-prototypes.h").write_text(native_header)
    subprocess.run(
        [
            "gfortran",
            "-fPIC",
            "-fdump-tree-original=fortran-lowering.txt",
            "-c",
            "api.f90",
            "-o",
            "api.o",
        ],
        cwd=folder,
        check=True,
    )
    lowering = (folder / "fortran-lowering.txt").read_text()
    declared = re.search(r"^.* entry \(.*\)$", lowering, re.M)
    if declared is None or ("struct CFI_cdesc_t" in declared[0]) != descriptor:
        raise ValueError(f"{folder}: unexpected native Fortran parameter lowering")
    prototype = re.search(
        r"^int entry \(const (int|CFI_cdesc_t) [*]a\);$", native_header, re.M
    )
    if prototype is None or (not descriptor and prototype[1] != "int"):
        raise ValueError(f"{folder}: unexpected gfortran C prototype")
    header = native_header
    if descriptor:
        include = (
            Path(
                subprocess.check_output(
                    ["gfortran", "-print-file-name=include"], text=True
                ).strip()
            ).resolve()
            / _FORTRAN_DESCRIPTOR_HEADER
        )
        if not include.is_file():
            raise ValueError(
                f"{folder}: missing native Fortran descriptor header {include}"
            )
        # GCC up to the tested version emits an int pointer for assumed shape.
        # The native lowering and the compiler's C descriptor header identify it.
        header = (
            f'#include "{include}"\n'
            + native_header[: prototype.start(1)]
            + "CFI_cdesc_t"
            + native_header[prototype.end(1) :]
        )
    (folder / "api.h").write_text(header + "\nint witness(void);\n")
    (folder / "wrapper.c").write_text(
        _DESCRIPTOR_WRAPPER if descriptor else _RAW_WRAPPER
    )
    (folder / "exports.map").write_text("{ global: entry; witness; local: *; };\n")
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            "api.o",
            "wrapper.c",
            "-Wl,--version-script=exports.map",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return "int main(void) { return witness(); }\n", {
        "fortran_lowering": declared[0],
        "fortran_emitted_prototype": prototype[0],
    }


_COMPLEX_SOURCE = """\
function entry(value) result(code) bind(C, name="entry")
  use iso_c_binding, only: c_int, c_int64_t, c_float, c_float_complex
  implicit none
  {declaration}, value :: value
  integer(c_int) :: code
  code = int({expression}, kind=c_int)
end function
"""


def build_fortran_complex_argument(
    folder: Path, variant: str
) -> tuple[str, dict[str, str]]:
    changed = variant == "break"
    declaration = "complex(c_float_complex)" if changed else "integer(c_int64_t)"
    expression = "real(value, kind=c_float)" if changed else "value"
    if variant == "control":
        expression += " + 0_c_int"
    (folder / "api.f90").write_text(
        _COMPLEX_SOURCE.format(declaration=declaration, expression=expression)
    )
    header = subprocess.check_output(
        ["gfortran", "-fc-prototypes", "-fsyntax-only", "api.f90"],
        cwd=folder,
        text=True,
    )
    expected_type = (
        r"(?:__GFORTRAN_FLOAT_COMPLEX|float _Complex|_Complex float)"
        if changed
        else r"(?:long(?: int)?|int64_t)"
    )
    prototype = re.search(rf"^int entry\s*\({expected_type} value\);$", header, re.M)
    if prototype is None:
        raise ValueError(f"{folder}: compiler generated an unexpected C prototype")
    (folder / "api.h").write_text(header)
    subprocess.run(
        ["gfortran", "-O1", "-fPIC", "-S", "api.f90", "-o", "provider.s"],
        cwd=folder,
        check=True,
    )
    assembly = (folder / "provider.s").read_text()
    entry = re.search(
        r"^entry:.*?(?=^[ \t]*[.]size[ \t]+entry,)", assembly, re.M | re.S
    )
    expected_register = r"%xmm0\b" if changed else r"%edi\b"
    if entry is None or not re.search(expected_register, entry[0]):
        raise ValueError(
            f"{folder}: compiler did not establish the C argument register"
        )
    subprocess.run(
        ["gfortran", "-shared", "-fPIC", "-s", "provider.s", "-o", "libbridge.so"],
        cwd=folder,
        check=True,
    )
    client = frozen_register_client(
        ("movl $17, %edi", "movl $0x41e80000, %eax", "movd %eax, %xmm0"),
        (),
    )
    return client, {
        "fortran_emitted_prototype": prototype[0],
        "fortran_argument_assembly": entry[0],
    }
