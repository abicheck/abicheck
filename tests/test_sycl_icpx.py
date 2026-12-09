"""SYCL edits built by the real DPC++ compiler (``icpx -fsycl``).

The edits, their ground truth and the execution oracle live in abiforge
(``abiforge/run/sycl_dpcpp.py``): each edit is built with icpx, judged by the
checker, and, where it declares one, a consumer built against the old library
is run with the new one on the OpenCL CPU device. Skipped when ``icpx`` is not
on PATH; CI's ``sycl-dpcpp`` job installs it.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.run import (
    sycl_bundle_states,
    sycl_cuda,
    sycl_device_functions,
    sycl_error_delivery,
    sycl_hierarchical,
    sycl_kernel_naming,
    sycl_mixed_opencl,
    sycl_opencl_events,
    sycl_opencl_handles,
    sycl_opencl_usm,
    sycl_reference_semantics,
    sycl_static_constants,
    sycl_subgroups,
    sycl_usm_alignment,
)
from abiforge.run.sycl_dpcpp import EDIT_BY_NAME, EDITS, judge
from abiforge.run.sycl_headers import HEADER_EDITS, judge_header
from abiforge.run.sycl_plugins import (
    RUNTIME_SWITCH_KINDS,
    UR_ADAPTER_LIBRARIES,
    compare_runtime_adapter_driver,
    compare_runtime_adapter_inventory,
    compare_runtime_switch,
)
from abiforge.run.sycl_releases import (
    FIXTURE_ENV,
    compare_runtime_pi_version,
    compare_runtime_releases,
)
from abiforge.run.sycl_source import (
    SOURCE_REPLAY_EDITS,
    judge_device_source_removal,
    judge_feature_macro_withdrawal,
    judge_queue_alias_replay,
    judge_source_replay,
)
from abiforge.run.sycl_toolchains import ACPP, ICPX, record, selected

# The icpx-only tests follow ABICHECK_SYCL_TOOLCHAIN like the parametrized one.
_icpx = pytest.mark.skipif(
    shutil.which("icpx") is None or ICPX not in selected("dpcpp"),
    reason="needs icpx (DPC++), selected by ABICHECK_SYCL_TOOLCHAIN",
)
pytestmark = [pytest.mark.integration, pytest.mark.sycl]


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("name", [e.name for e in EDITS])
def test_edit_is_judged_and_executed_as_declared(tmp_path, toolchain, name):
    edit = EDIT_BY_NAME[name]
    if reason := edit.unavailable(toolchain):
        record(toolchain, name, expected=edit.expected | edit.also, unavailable=reason)
        pytest.skip(reason)
    outcome = judge(edit, tmp_path, toolchain=toolchain)
    assert outcome.problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_opencl_handles.EDITS, ids=lambda e: e.name)
def test_opencl_native_device_platform_abi(tmp_path, toolchain, edit):
    if reason := edit.unavailable(toolchain):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_opencl_events.EDITS, ids=lambda edit: edit.name)
def test_opencl_native_event_dependencies(tmp_path, toolchain, edit):
    if reason := edit.unavailable(toolchain):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_subgroups.EDITS, ids=lambda edit: edit.name)
def test_required_sub_group_width_is_observed_by_clients(tmp_path, toolchain, edit):
    if reason := sycl_subgroups.unavailable(toolchain, tmp_path):
        record(toolchain, edit.name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path / "case", toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_error_delivery.EDITS, ids=lambda edit: edit.name)
def test_sycl_error_delivery_is_observed_by_clients(tmp_path, toolchain, edit):
    if reason := edit.unavailable(toolchain):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_reference_semantics.EDITS, ids=lambda e: e.name)
def test_event_move_exception_contract(tmp_path, toolchain, edit):
    if reason := toolchain.available():
        record(toolchain, edit.name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize("equivalent", [False, True], ids=["relaxed", "equivalent"])
def test_evaluated_event_move_contract(tmp_path, toolchain, equivalent):
    edit = sycl_reference_semantics.evaluated_event_edit(
        toolchain.family, equivalent=equivalent
    )
    if reason := toolchain.available():
        record(toolchain, edit.name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("kind", sycl_opencl_usm.COPY_QUEUE_EDITS)
def test_opencl_portable_usm_copies_across_subdevices(tmp_path, toolchain, kind):
    edit = sycl_opencl_usm.COPY_QUEUE_EDITS[kind]
    if reason := sycl_opencl_usm.unavailable(tmp_path, toolchain, kind):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_bundle_states.EDITS, ids=lambda edit: edit.name)
def test_kernel_bundle_return_state_abi(tmp_path, toolchain, edit):
    if reason := edit.unavailable(toolchain):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", sycl_usm_alignment.EDITS, ids=lambda edit: edit.name)
def test_aligned_usm_edits_run_frozen_and_rebuilt_clients(tmp_path, toolchain, edit):
    if reason := sycl_usm_alignment.unavailable(edit, toolchain):
        record(toolchain, edit.name, expected=edit.also, unavailable=reason)
        pytest.skip(reason)
    assert judge(edit, tmp_path, toolchain=toolchain).problems == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_cuda_native_images_and_argument_layouts(tmp_path, toolchain):
    if reason := sycl_cuda.unavailable(toolchain):
        sycl_cuda.record_unavailable(toolchain, reason)
        pytest.skip(reason)
    assert sycl_cuda.judge(tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_offline_linked_opencl_c_kernel_argument_abi(tmp_path, toolchain):
    if reason := sycl_mixed_opencl.unavailable(toolchain):
        record(
            toolchain,
            sycl_mixed_opencl.EDIT,
            expected=(sycl_mixed_opencl.KIND,),
            unavailable=reason,
        )
        pytest.skip(reason)
    assert sycl_mixed_opencl.judge(tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
def test_offline_linked_opencl_c_device_definition_removed(tmp_path, toolchain):
    if reason := sycl_mixed_opencl.unavailable(toolchain):
        record(
            toolchain,
            sycl_mixed_opencl.LOST_HELPER_EDIT,
            expected=(sycl_mixed_opencl.LOST_HELPER_KIND,),
            unavailable=reason,
        )
        pytest.skip(reason)
    assert (
        sycl_mixed_opencl.judge(tmp_path, toolchain, case=sycl_mixed_opencl.MISSING)
        == []
    )


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    "case",
    [
        sycl_mixed_opencl.REGISTERED,
        sycl_mixed_opencl.INCOMPATIBLE_PROVIDER,
        sycl_mixed_opencl.IMPORT_SIGNATURE_CHANGED,
        sycl_mixed_opencl.UNREGISTERED,
        sycl_mixed_opencl.PROPERTY_ONLY,
        sycl_mixed_opencl.REGISTRATION_REMOVED,
        sycl_mixed_opencl.OTHER_REGISTERED_ENTRY,
        sycl_mixed_opencl.EXPORT_DECLARATION_OMITTED,
        sycl_mixed_opencl.FUNCTION_DEFINITION_OMITTED,
        sycl_mixed_opencl.IMPORT_DECLARATION_REMOVED,
    ],
    ids=[
        "registered",
        "incompatible_provider",
        "import_signature_changed",
        "unregistered",
        "property_only",
        "registration_removed",
        "other_registered_entry",
        "export_declaration_omitted",
        "function_definition_omitted",
        "import_declaration_removed",
    ],
)
def test_offline_linked_opencl_c_provider_registration(tmp_path, toolchain, case):
    if reason := sycl_mixed_opencl.unavailable(toolchain):
        record(toolchain, case.name, expected=case.kinds, unavailable=reason)
        pytest.skip(reason)
    assert sycl_mixed_opencl.judge(tmp_path, toolchain, case=case) == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize(
    "case", sycl_device_functions.CASES, ids=lambda case: case.name
)
def test_separately_linked_opencl_c_function_signature(tmp_path, toolchain, case):
    if reason := sycl_device_functions.unavailable(toolchain, case):
        sycl_device_functions.record_unavailable(toolchain, case, reason)
        pytest.skip(reason)
    problems, kinds = sycl_device_functions.judge(tmp_path, toolchain, case)
    assert not problems, problems
    assert ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED.name in kinds


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", HEADER_EDITS, ids=lambda edit: edit.name)
def test_header_only_sycl_clients(tmp_path, toolchain, edit):
    if reason := toolchain.available():
        record(
            toolchain,
            edit.name,
            expected=edit.expected,
            unavailable=reason,
        )
        pytest.skip(reason)
    assert judge_header(edit, tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected("dpcpp"), ids=lambda t: t.name)
@pytest.mark.parametrize("edit", SOURCE_REPLAY_EDITS, ids=lambda edit: edit.name)
def test_dpcpp_replays_contextual_source_facts(tmp_path, toolchain, edit):
    if reason := toolchain.available() or edit.unavailable():
        record(
            toolchain,
            edit.name,
            expected={kind for kind, _ in edit.expected},
            unavailable=reason,
        )
        pytest.skip(reason)
    assert judge_source_replay(edit, tmp_path, toolchain) == []


@_icpx
@pytest.mark.parametrize("backend", [False, True], ids=["language", "opencl"])
def test_dpcpp_replays_device_only_feature_macro_withdrawal(tmp_path, backend):
    assert judge_feature_macro_withdrawal(tmp_path, ICPX, backend=backend) == []


@_icpx
@pytest.mark.parametrize("recover", [False, True], ids=["complete", "recovered"])
def test_dpcpp_device_source_removal_requires_complete_evidence(tmp_path, recover):
    assert judge_device_source_removal(tmp_path, ICPX, recover=recover) == []


@_icpx
@pytest.mark.parametrize("require_name", [False, True], ids=["unchanged", "restricted"])
def test_dpcpp_kernel_lambda_naming(tmp_path, require_name):
    assert sycl_kernel_naming.judge(tmp_path, ICPX, require_name=require_name) == []


@_icpx
@pytest.mark.parametrize("change_values", [False, True], ids=["equivalent", "changed"])
def test_dpcpp_device_static_constant_values(tmp_path, change_values):
    assert (
        sycl_static_constants.judge(tmp_path, ICPX, change_values=change_values) == []
    )


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
def test_hierarchical_private_memory_element_type(tmp_path, toolchain):
    if reason := toolchain.available():
        pytest.skip(reason)
    assert sycl_hierarchical.judge_private_memory_type(tmp_path, toolchain) == []


@pytest.mark.parametrize("toolchain", selected(), ids=lambda t: t.name)
@pytest.mark.parametrize("retarget", [False, True])
def test_sycl_replays_legacy_queue_alias(tmp_path, toolchain, retarget):
    if reason := toolchain.available():
        pytest.skip(reason)
    assert judge_queue_alias_replay(tmp_path, toolchain, retarget=retarget) == []


@_icpx
def test_runtime_implementation_switch_preserves_a_frozen_c_client(tmp_path):
    name = "runtime_implementation_switch"
    reason = ACPP.available()
    if sys.platform != "linux" or shutil.which("cc") is None:
        reason = "requires Linux and a host C compiler"
    elif ACPP not in selected("acpp"):
        reason = "requires AdaptiveCpp selected by ABICHECK_SYCL_TOOLCHAIN"
    if reason:
        record(ICPX, name, expected=RUNTIME_SWITCH_KINDS, unavailable=reason)
        pytest.skip(reason)
    outcome = compare_runtime_switch(tmp_path)
    record(
        ICPX,
        name,
        expected=RUNTIME_SWITCH_KINDS,
        kinds=outcome["actual"],
        passed=outcome["matches"],
    )
    assert outcome["matches"], outcome


@_icpx
def test_real_ur_adapter_inventory_changes(tmp_path):
    runtime = ICPX.runtime_libdir()
    if shutil.which("cc") is None or not all(
        (runtime / name).is_file() for name in ("libsycl.so", *UR_ADAPTER_LIBRARIES)
    ):
        pytest.skip("requires a C compiler and the DPC++ Level Zero UR adapters")
    outcomes = compare_runtime_adapter_inventory(tmp_path)
    for name, outcome in outcomes.items():
        record(
            ICPX,
            name,
            expected=outcome["expected"],
            kinds=outcome["actual"],
            passed=outcome["matches"],
        )
    assert all(outcome["matches"] for outcome in outcomes.values()), outcomes


@_icpx
def test_released_ur_exports_and_runtime_version(tmp_path):
    historical = os.environ.get(FIXTURE_ENV)
    if not historical or shutil.which("cc") is None:
        pytest.skip(
            f"requires a C compiler and release binaries staged in {FIXTURE_ENV}"
        )
    outcome = compare_runtime_releases(
        tmp_path, Path(historical), ICPX.runtime_libdir()
    )
    record(
        ICPX,
        "released_ur_exports_and_runtime_version",
        expected=set(outcome["expected"]),
        kinds=set(outcome["actual"]),
        passed=outcome["matches"],
    )
    assert outcome["matches"], outcome


@_icpx
def test_real_ur_adapter_driver_requirement_changes(tmp_path):
    runtime = ICPX.runtime_libdir()
    adapter = runtime / UR_ADAPTER_LIBRARIES[0]
    if (
        shutil.which("cc") is None
        or not (runtime / "libsycl.so").is_file()
        or not adapter.is_file()
        or not adapter.resolve().name.endswith(".so.0.12.0")
    ):
        pytest.skip("requires a C compiler and the pinned UR 0.12 Level Zero adapter")
    outcome = compare_runtime_adapter_driver(tmp_path, runtime)
    record(
        ICPX,
        "real_ur_adapter_driver_requirement_changes",
        expected=outcome["expected"],
        kinds=outcome["actual"],
        passed=outcome["matches"],
    )
    assert outcome["matches"], outcome


@_icpx
def test_real_pi_plugin_version_changes(tmp_path):
    historical = os.environ.get(FIXTURE_ENV)
    if not historical or shutil.which("cc") is None:
        pytest.skip(
            f"requires a C compiler and release binaries staged in {FIXTURE_ENV}"
        )
    outcome = compare_runtime_pi_version(
        tmp_path, Path(historical), ICPX.runtime_libdir()
    )
    record(
        ICPX,
        "real_pi_plugin_version_changes",
        expected=outcome["expected"],
        kinds=outcome["actual"],
        passed=outcome["matches"],
    )
    assert outcome["matches"], outcome


@_icpx
@pytest.mark.parametrize(
    ("variant", "flags"),
    [
        ("new_driver", ("--offload-new-driver",)),
        ("packed_relocations", ("-Wl,-s,-z,pack-relative-relocs",)),
    ],
)
def test_registers_zero_argument_kernels_across_packaging(tmp_path, variant, flags):
    edit = replace(
        EDIT_BY_NAME["zero_argument_kernel_removed"],
        name=f"zero_argument_kernel_removed_{variant}",
        flags=flags,
    )
    assert judge(edit, tmp_path).problems == []
    with (tmp_path / "old" / "libsy.so").open("rb") as stream:
        section = ".relr.dyn" if variant == "packed_relocations" else "spir64"
        elf = ELFFile(stream)
        assert elf.get_section_by_name(section) is not None
        if variant == "packed_relocations":
            assert elf.get_section_by_name(".symtab") is None


@_icpx
@pytest.mark.parametrize("device", ["cpu", "gpu"])
def test_aot_kernel_arguments_in_compressed_images(tmp_path, device):
    edit = EDIT_BY_NAME[f"{device}_aot_kernel_scalar_width_changed"]
    name = f"{device}_aot_compressed_kernel_scalar_width_changed"
    if reason := edit.unavailable(ICPX):
        record(ICPX, name, expected=edit.expected, unavailable=reason)
        pytest.skip(reason)
    compressed = replace(
        edit,
        name=name,
        flags=(*edit.flags, "--offload-new-driver", "--offload-compress"),
    )
    outcome = judge(compressed, tmp_path)
    assert outcome.problems == []
    assert "sycl_kernel_argument_abi_changed" in outcome.kinds


@_icpx
def test_execution_oracle_sees_a_device_link_failure(tmp_path):
    """The oracle is not vacuous: the export removal really fails at run time."""
    outcome = judge(EDIT_BY_NAME["device_export_removed"], tmp_path)
    assert outcome.consumer == "fails"


@_icpx
def test_new_driver_object_targets_are_read(tmp_path):
    """``--offload-new-driver -c`` leaves an OffloadBinary in the object; its
    triples name the targets, so a removed target is a finding, not unknown."""
    import subprocess
    from pathlib import Path

    from abicheck.checker import compare
    from abicheck.dumper import dump

    src = tmp_path / "t.cpp"
    src.write_text(
        "#include <sycl/sycl.hpp>\n"
        "void f(sycl::queue &q, float *p) { q.single_task([=]{ p[0] = 1; }).wait(); }\n"
    )
    snaps = {}
    for name, targets in (("old", "spir64,spir64_x86_64"), ("new", "spir64")):
        obj = tmp_path / f"{name}.o"
        cmd = ["icpx", "-fsycl", "--offload-new-driver", f"-fsycl-targets={targets}"]
        done = subprocess.run(
            [*cmd, "-fPIC", "-c", str(src), "-o", str(obj)],
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        snaps[name] = dump(Path(obj), [])
    assert [i["target"] for i in snaps["old"].elf.sycl_images] == [
        "spir64",
        "spir64_x86_64",
    ]
    kinds = {c.kind.value for c in compare(snaps["old"], snaps["new"]).changes}
    assert "sycl_image_target_removed" in kinds
    assert "sycl_image_coverage_unknown" not in kinds

    # Preserve the compiled host object and make the actual device container
    # advertise a length larger than the bytes available in its ELF section.
    healthy = tmp_path / "new.o"
    with healthy.open("rb") as stream:
        container = ELFFile(stream).get_section_by_name(".llvm.offloading")
        assert container is not None
        size_field = container["sh_offset"] + 8
        excessive_size = container["sh_size"] + 1
    broken = tmp_path / "unreadable_offload.o"
    contents = bytearray(healthy.read_bytes())
    contents[size_field : size_field + 8] = excessive_size.to_bytes(8, "little")
    broken.write_bytes(contents)

    changes = compare(snaps["old"], dump(broken, [])).changes
    findings = [
        (c.kind.value, c.symbol) for c in changes if c.kind.value.startswith("sycl_")
    ]
    expected = [("sycl_image_coverage_unknown", "sycl::images")]
    record(
        ICPX,
        "unreadable_compiled_offload_object",
        expected=[kind for kind, _ in expected],
        kinds=[kind for kind, _ in findings],
        passed=findings == expected,
    )
    assert findings == expected
