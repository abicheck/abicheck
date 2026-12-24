# SPDX-License-Identifier: Apache-2.0
"""Generate and compare a pair of Fortran compiler modules."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from abiforge.checkers import warm_cli

_SOURCE = """module provider
  integer(kind={alias_kind}), parameter :: original = 7
{provider_procedures}
end module
module witness
  use provider, only: alias => original
{provider_imports}
  implicit none
  private
  public :: alias, stable, stable_generic, enabled, unchanged, {entry}
{procedure_exports}
{callback_interfaces}
{operator_interfaces}
  integer, parameter :: stable = {stable_value}, hidden = 2, {entry} = 3
  logical(kind=4), parameter :: enabled = {enabled}, unchanged = .false.
  interface stable_generic
    module procedure implementation
{generic_member}
  end interface
contains
  integer function implementation()
    implementation = stable
  end function
{extra_procedures}
end module
"""
_INTEL_PROVIDER_PROCEDURES = """
  type :: provider_box
    integer :: value
  end type
contains
  subroutine provider_optional(box, text)
    type(provider_box), intent(in) :: box
    character(len=*), intent(in){optional} :: text
  end subroutine
"""
_OPERATOR_PROCEDURES = """
  logical function box_equal(left, right)
    type(box), intent(in) :: left, right
    box_equal = left%member == right%member
  end function
  logical function box_not_equal(left, right)
    type(box), intent(in) :: left, right
    box_not_equal = left%member /= right%member
  end function
  subroutine box_assign(left, right)
    type(box), intent(out) :: left
    integer, intent(in) :: right
    left%member = right
  end subroutine
"""
_GNU_PROCEDURES = (
    _OPERATOR_PROCEDURES
    + """
  subroutine scale({keyword})
    integer, intent(in) :: {keyword}
  end subroutine
  integer(kind={result_kind}) function measure()
    measure = 1
  end function
  integer function from_count(count)
    integer, intent(in) :: count
    from_count = count
  end function
  subroutine typed(x)
    integer(kind={arg_kind}) :: x
  end subroutine
  subroutine shaped(x)
    real :: x({dimensions})
  end subroutine
  subroutine omittable(x)
    integer{optional} :: x
  end subroutine
  subroutine passed(x)
    integer{value} :: x
  end subroutine
  subroutine pointed(x)
    integer{pointer} :: x
  end subroutine
  subroutine allocated(x)
    integer{allocatable} :: x
  end subroutine
  subroutine extend(x{extra_arg})
    integer :: x
{extra_required}
  end subroutine
  subroutine add_optional(x{extra_arg})
    integer :: x
{extra_optional}
  end subroutine
  subroutine invoke_abstract(action)
    procedure(abstract_callback) :: action
  end subroutine
  subroutine invoke_inline(action)
    interface
      subroutine action(x)
        integer{value} :: x
      end subroutine
    end interface
  end subroutine
  subroutine invoke_with_interface(action)
{explicit_callback}
  end subroutine
"""
)
_INTEL_PROCEDURES = (
    _OPERATOR_PROCEDURES
    + """
  integer function from_count(count)
    integer, intent(in) :: count
    from_count = count
  end function
  subroutine machine_argument(input)
    integer(kind={kind}), intent(in) :: input
  end subroutine
  integer(kind={kind}) function machine_result()
    machine_result = 7
  end function
  subroutine machine_stable(input)
    integer(kind=4), intent(in) :: input
  end subroutine
  subroutine machine_optional(input)
    integer(kind=4), intent(in){optional} :: input
  end subroutine
  subroutine machine_text(input)
    character(len=*), intent(in){optional} :: input
  end subroutine
  subroutine machine_array(input)
    integer(kind={kind}), intent(in) :: input(:)
  end subroutine
  subroutine machine_callback(input)
    interface
      subroutine input(value)
        integer(kind={kind}) :: value
      end subroutine
    end interface
  end subroutine
"""
)
_INTEL_EXPECTED = {
    ("fortran_module_generic_members_changed", "witness::stable_generic"),
    ("fortran_module_procedure_changed", "witness::machine_argument"),
    ("fortran_module_procedure_changed", "witness::machine_array"),
    ("fortran_module_procedure_changed", "witness::machine_callback"),
    ("fortran_module_procedure_changed", "witness::machine_optional"),
    ("fortran_module_procedure_changed", "witness::machine_text"),
    ("fortran_module_procedure_changed", "witness::reexported_optional"),
    ("fortran_module_procedure_changed", "witness::machine_result"),
    ("fortran_module_name_removed", "witness::operator(==)"),
    ("fortran_module_name_removed", "witness::operator(.match.)"),
    ("fortran_module_name_removed", "witness::assignment(=)"),
}
_GNU_OPERATOR_INTERFACES = """
  public :: box, operator({not_equal})
  type :: box
    integer :: member
  end type
  interface operator({not_equal})
    module procedure box_not_equal
  end interface
"""
_GNU_REMOVED_OPERATORS = """
  public :: operator(==), operator(.match.), assignment(=)
  interface operator(==)
    module procedure box_equal
  end interface
  interface operator(.match.)
    module procedure box_equal
  end interface
  interface assignment(=)
    module procedure box_assign
  end interface
"""
_GNU_OPERATOR_CALLER = (
    "use witness, only: box, operator({token})\n"
    "type(box) :: left, right\nlogical :: result\nresult = left {token} right\n"
)
_GNU_CALLBACK_INTERFACES = """
  abstract interface
    integer(kind={result_kind}) function abstract_callback(x)
      integer :: x
    end function
  end interface
"""
_OPERATOR_CALLERS = {
    "operator": _GNU_OPERATOR_CALLER.format(token="=="),
    "defined_operator": _GNU_OPERATOR_CALLER.format(token=".match."),
    "defined_assignment": "use witness, only: box, assignment(=)\ntype(box) :: item\nitem = 1\n",
}
_GNU_INTERFACE_CALLERS = {
    **_OPERATOR_CALLERS,
    "keyword": "use witness, only: scale\ncall scale(first=1)\n",
    "result": (
        "use witness, only: measure\ncall accept(measure())\n"
        "contains\nsubroutine accept(value)\ninteger(kind=4) :: value\nend subroutine\n"
    ),
    "generic": "use witness, only: stable_generic\nprint *, stable_generic(1)\n",
    "arg_kind": "use witness, only: typed\ninteger :: member\ncall typed(member)\n",
    "rank": "use witness, only: shaped\nreal :: member(2)\ncall shaped(member)\n",
    "required": "use witness, only: omittable\ncall omittable()\n",
    "value_attribute": (
        "use witness, only: passed\ninterface\nsubroutine expected(x)\ninteger, value :: x\n"
        "end subroutine\nend interface\nprocedure(expected), pointer :: client\nclient => passed\n"
    ),
    "added_required": "use witness, only: extend\ncall extend(1)\n",
    "pointer": "use witness, only: pointed\ninteger :: member\ncall pointed(member)\n",
    "allocatable": "use witness, only: allocated\ninteger :: member\ncall allocated(member)\n",
    "callback_result_kind": (
        "use witness, only: invoke_abstract\ncall invoke_abstract(client)\ncontains\n"
        "integer(kind=4) function client(x)\ninteger :: x\nclient = x\nend function\n"
    ),
    "callback_argument_value": (
        "use witness, only: invoke_inline\ncall invoke_inline(client)\ncontains\n"
        "subroutine client(x)\ninteger, value :: x\nend subroutine\n"
    ),
    "callback_explicit_empty": (
        "use witness, only: invoke_with_interface\ncall invoke_with_interface(client)\ncontains\n"
        "subroutine client(x)\ninteger :: x\nend subroutine\n"
    ),
}
_EXPECTED = {
    ("fortran_module_name_removed", "witness::retired"),
    ("fortran_module_name_added", "witness::replacement"),
    ("constant_changed", "witness::alias"),
    ("constant_changed", "witness::stable"),
    ("constant_changed", "witness::enabled"),
}
_GNU_EXPECTED = {
    ("fortran_module_procedure_changed", "witness::scale"),
    ("fortran_module_procedure_changed", "witness::measure"),
    ("fortran_module_generic_members_changed", "witness::stable_generic"),
    ("fortran_module_name_removed", "witness::operator(==)"),
    ("fortran_module_name_removed", "witness::operator(.match.)"),
    ("fortran_module_name_removed", "witness::assignment(=)"),
    ("fortran_module_procedure_changed", "witness::typed"),
    ("fortran_module_procedure_changed", "witness::shaped"),
    ("fortran_module_procedure_changed", "witness::omittable"),
    ("fortran_module_procedure_changed", "witness::passed"),
    ("fortran_module_procedure_changed", "witness::extend"),
    ("fortran_module_procedure_changed", "witness::pointed"),
    ("fortran_module_procedure_changed", "witness::allocated"),
    ("fortran_module_procedure_changed", "witness::invoke_abstract"),
    ("fortran_module_procedure_changed", "witness::invoke_inline"),
    ("fortran_module_procedure_changed", "witness::invoke_with_interface"),
}


def _check_caller(command: list[str], directory: Path, name: str, source: str) -> int:
    caller = directory / f"{name}.f90"
    caller.write_text(source)
    witness = subprocess.run(
        [*command, "-I", str(directory), str(caller)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    (directory / f"{name}.log").write_text(witness.stderr)
    return witness.returncode


def replay(out: Path, compiler: Path, *, gnu: bool = False) -> dict[str, object]:
    out, compiler = out.resolve(), compiler.resolve()
    command = warm_cli.command()
    env = dict(os.environ) if gnu else {**os.environ, "ABICHECK_IFX": str(compiler)}
    module_option = "-J" if gnu else "-module"
    syntax_option = "-fsyntax-only" if gnu else "-syntax-only"
    driver = [str(compiler), "-fno-use-linker-plugin"] if gnu else [str(compiler)]
    modules, snapshots, witnesses, variant_callers, optional_callers = (
        [],
        [],
        {},
        {},
        {},
    )
    operator_controls = {}
    intel_procedure_controls = {}
    for side, entry in (("old", "retired"), ("new", "replacement")):
        directory = out / side
        directory.mkdir(parents=True, exist_ok=True)
        source = directory / "source.f90"
        changed = side == "new"
        source.write_text(
            _SOURCE.format(
                entry=entry,
                alias_kind=8 if changed else 4,
                provider_procedures=(
                    ""
                    if gnu
                    else _INTEL_PROVIDER_PROCEDURES.format(
                        optional="" if changed else ", optional"
                    )
                ),
                provider_imports=(
                    ""
                    if gnu
                    else "  use provider, only: provider_box, reexported_optional => provider_optional"
                ),
                stable_value=19 if changed else -17,
                enabled=".false." if changed else ".true.",
                procedure_exports=(
                    "  public :: scale, measure, typed, shaped, omittable, passed, extend, add_optional\n"
                    "  public :: pointed, allocated, invoke_abstract, invoke_inline, invoke_with_interface"
                    if gnu
                    else (
                        "  public :: machine_argument, machine_result, machine_stable\n"
                        "  public :: machine_array, machine_callback, machine_optional, machine_text\n"
                        "  public :: provider_box, reexported_optional"
                    )
                ),
                callback_interfaces=_GNU_CALLBACK_INTERFACES.format(
                    result_kind=8 if changed else 4
                )
                if gnu
                else "",
                operator_interfaces=(
                    _GNU_OPERATOR_INTERFACES.format(
                        not_equal=".ne." if changed else "/="
                    )
                    + ("" if changed else _GNU_REMOVED_OPERATORS)
                ),
                generic_member="    module procedure from_count" if not changed else "",
                extra_procedures=_GNU_PROCEDURES.format(
                    keyword="renamed" if changed else "first",
                    result_kind=8 if changed else 4,
                    arg_kind=8 if changed else 4,
                    dimensions=":,:" if changed else ":",
                    optional="" if changed else ", optional",
                    value="" if changed else ", value",
                    pointer=", pointer" if changed else "",
                    allocatable=", allocatable" if changed else "",
                    extra_arg=", y" if changed else "",
                    extra_required="    integer :: y" if changed else "",
                    extra_optional="    integer, optional :: y" if changed else "",
                    explicit_callback=(
                        "    interface\n      subroutine action()\n      end subroutine\n    end interface"
                        if changed
                        else "    external :: action"
                    ),
                )
                if gnu
                else _INTEL_PROCEDURES.format(
                    kind=8 if changed else 4, optional="" if changed else ", optional"
                ),
            )
        )
        subprocess.run(
            [*driver, syntax_option, module_option, str(directory), str(source)],
            check=True,
        )
        compiler_command = [*driver, syntax_option]
        witnesses[side] = _check_caller(
            compiler_command,
            directory,
            "caller",
            "program caller\nuse witness, only: retired, alias, stable, stable_generic\nend program\n",
        )
        variant_callers[side] = {
            label: _check_caller(
                compiler_command,
                directory,
                f"caller_{label}",
                "program caller\nuse witness, only: alias, stable, enabled, unchanged\n"
                f"integer, parameter :: assertion = 1 / merge(1, 0, {condition})\n"
                "end program\n",
            )
            for label, condition in (
                ("value", "stable == -17"),
                ("kind", "kind(alias) == 4 .and. alias == 7"),
                ("logical", "enabled .and. .not. unchanged"),
            )
        }
        if gnu:
            variant_callers[side].update(
                {
                    label: _check_caller(
                        compiler_command,
                        directory,
                        f"caller_{label}",
                        f"program caller\n{body}end program\n",
                    )
                    for label, body in _GNU_INTERFACE_CALLERS.items()
                }
            )
            optional_callers[side] = _check_caller(
                compiler_command,
                directory,
                "caller_added_optional",
                "program caller\nuse witness, only: add_optional\ncall add_optional(1)\nend program\n",
            )
        else:
            variant_callers[side].update(
                {
                    label: _check_caller(
                        [*compiler_command, "-warn", "errors"],
                        directory,
                        f"caller_{label}",
                        f"program caller\nuse witness\n{body}\nend program\n",
                    )
                    for label, body in (
                        (
                            "machine_argument",
                            "integer(kind=4) :: input\ninput = 1\ncall machine_argument(input)",
                        ),
                        (
                            "machine_result",
                            "integer, parameter :: check = 1 / merge(1, 0, kind(machine_result()) == 4)",
                        ),
                        (
                            "machine_array",
                            "integer(kind=4) :: input(2)\ninput = 1\ncall machine_array(input)",
                        ),
                        (
                            "machine_callback",
                            "call machine_callback(frozen_callback)\ncontains\n"
                            "subroutine frozen_callback(value)\ninteger(kind=4) :: value\nend subroutine",
                        ),
                        ("machine_optional", "call machine_optional()"),
                        ("machine_text", "call machine_text()"),
                        (
                            "reexported_optional",
                            "type(provider_box) :: payload\ncall reexported_optional(payload)",
                        ),
                        (
                            "generic_membership",
                            "integer :: input\ninput = 1\nprint *, stable_generic(input)",
                        ),
                    )
                }
            )
            intel_procedure_controls[side] = _check_caller(
                compiler_command,
                directory,
                "caller_machine_stable",
                "program caller\nuse witness, only: machine_stable, machine_optional\n"
                "call machine_stable(1_4)\ncall machine_optional(1_4)\nend program\n",
            )
            variant_callers[side].update(
                {
                    label: _check_caller(
                        compiler_command,
                        directory,
                        f"caller_{label}",
                        f"program caller\n{body}end program\n",
                    )
                    for label, body in _OPERATOR_CALLERS.items()
                }
            )
        operator_controls[side] = _check_caller(
            compiler_command,
            directory,
            "caller_stable_operator",
            "program caller\n"
            + _GNU_OPERATOR_CALLER.format(token="/=")
            + "end program\n",
        )
        module, snapshot = directory / "witness.mod", directory / "witness.json"
        subprocess.run(
            [*command, "dump", str(module), "-o", str(snapshot)], check=True, env=env
        )
        modules.append(module)
        snapshots.append(snapshot)
    result: dict[str, object] = {
        "caller_exit": witnesses,
        "gnu_caller_exit" if gnu else "intel_parameter_caller_exit": variant_callers,
    }
    ok = witnesses["old"] == 0 and witnesses["new"] != 0
    ok &= all(code == 0 for code in variant_callers["old"].values()) and all(
        code != 0 for code in variant_callers["new"].values()
    )
    result["stable_operator_caller_exit"] = operator_controls
    ok &= all(code == 0 for code in operator_controls.values())
    if gnu:
        result["added_optional_caller_exit"] = optional_callers
        ok &= all(code == 0 for code in optional_callers.values())
    else:
        result["intel_stable_procedure_caller_exit"] = intel_procedure_controls
        ok &= all(code == 0 for code in intel_procedure_controls.values())
    for mode, inputs in (("live", modules), ("stored", snapshots)):
        output = out / f"{mode}.json"
        compared = subprocess.run(
            [*command, "compare", *map(str, inputs), "-o", f"json={output}"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        (out / f"{mode}.log").write_text(compared.stdout + compared.stderr)
        report = json.loads(output.read_text())
        findings = {(row["kind"], row["symbol"]) for row in report["changes"]}
        ok &= findings == (_EXPECTED | (_GNU_EXPECTED if gnu else _INTEL_EXPECTED))
        ok &= compared.returncode == 2 and report["verdict"] == "API_BREAK"
        result[mode] = {"exit": compared.returncode, "findings": sorted(findings)}
    result["matches"] = ok
    (out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    compilers = parser.add_mutually_exclusive_group(required=True)
    compilers.add_argument("--ifx", type=Path)
    compilers.add_argument("--gfortran", type=Path)
    args = parser.parse_args()
    return int(
        not replay(args.out, args.gfortran or args.ifx, gnu=args.gfortran is not None)[
            "matches"
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
