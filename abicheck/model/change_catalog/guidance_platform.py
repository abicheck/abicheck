# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Guidance rows for ELF, PE, Mach-O, kernel, SYCL and toolchain-mode kinds (see ``guidance.py``)."""

from __future__ import annotations

from .guidance_row import ConsumerAction as Do, GuidanceRow

ROWS: tuple[GuidanceRow, ...] = (
    (
        Do.CHECK_DEPLOYMENT,
        "Make sure every supported target ships the new dependency, or drop it.",
        (
            "needed_added",
            "needed_order_changed",
            "symbol_version_required_added",
            "symbol_version_required_added_compat",
            "imported_symbol_added",
            "dt_relr_introduced",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Build against the oldest runtime or OS you support, or announce the raised minimum.",
        (
            "runtime_floor_raised",
            "platform_baseline_floor_raised",
            "os_deployment_floor_raised",
            "macos_deployment_target_raised",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Build for the older instruction set and dispatch at run time, or announce the raised CPU requirement.",
        (
            "x86_isa_baseline_raised",
            "target_isa_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the removed instruction-set variants as forwarding wrappers for consumers that pinned them.",
        ("cpu_dispatch_isa_dropped",),
    ),
    (
        Do.REVIEW,
        "Mention the change in the release notes; nothing has to be fixed.",
        (
            "needed_removed",
            "imported_symbol_removed",
            "symbol_version_required_removed",
            "symbol_version_defined_added",
            "dt_relr_removed",
            "static_tls_removed",
            "text_relocation_removed",
            "executable_stack_removed",
            "pe_hardening_improved",
            "branch_protection_improved",
            "cet_protection_improved",
            "ifunc_introduced",
            "ifunc_removed",
            "symbol_binding_strengthened",
            "sycl_runtime_version_changed",
            "sycl_spirv_builtin_storage_class_changed",
        ),
    ),
    (
        Do.REBUILD,
        "Keep the old version node defined, with compat aliases (.symver) for the symbols it carried.",
        (
            "symbol_version_defined_removed",
            "symbol_version_node_removed",
            "symbol_moved_version_node",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Keep the previous default version as a non-default alias, so binaries that request it still resolve.",
        ("symbol_version_alias_changed",),
    ),
    (
        Do.REVIEW,
        "Assign the symbol to a version node in the version script.",
        ("unversioned_exported_symbol",),
    ),
    (
        Do.REVIEW,
        "Add a version script that lists the public symbols and hides the rest.",
        ("version_script_missing",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Update packaging for the new SONAME, and ship the old library or a compatibility symlink only if the ABI is unchanged.",
        ("soname_changed",),
    ),
    (
        Do.REVIEW,
        "Set a SONAME when linking (-Wl,-soname,libname.so.N), and change it only for ABI breaks.",
        ("soname_missing",),
    ),
    (
        Do.REVIEW,
        "Bump the SONAME to announce the ABI break.",
        ("soname_bump_recommended",),
    ),
    (
        Do.REVIEW,
        "Keep the old SONAME unless you want to force a rebuild.",
        ("soname_bump_unnecessary",),
    ),
    (
        Do.REBUILD,
        "Restore the compatibility version, or ship the dylib under a new install name.",
        ("compat_version_changed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Fix the file version, or confirm that shipping an older build is intended.",
        ("library_version_downgraded",),
    ),
    (
        Do.REVIEW,
        "Hide the symbols that are not public API (-fvisibility=hidden or a version script).",
        (
            "visibility_leak",
            "abi_surface_explosion",
            "symbol_leaked_from_dependency_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Compile with -fno-common, or give the variable one initialized definition.",
        ("common_symbol_risk",),
    ),
    (
        Do.REVIEW,
        "Confirm that no strong definition elsewhere is meant to replace this symbol; restore global binding otherwise.",
        ("symbol_binding_changed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Confirm that hosts do not need to unload the library, or build with -fno-gnu-unique.",
        ("symbol_binding_became_unique",),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm that no consumer relies on one process-wide instance of this object.",
        ("symbol_binding_lost_unique",),
    ),
    (
        Do.REVIEW,
        "Confirm that preload or interposition of this symbol is not supported usage.",
        ("symbol_elf_visibility_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the symbol's type, or export the new entity under a new name.",
        ("symbol_type_changed",),
    ),
    (
        Do.REBUILD,
        "Restore the alias relationship between the exports, or export the new object under a new name.",
        ("exported_object_alias_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Restore the alignment with an explicit alignas, or confirm that no consumer relies on it.",
        ("exported_object_alignment_reduced",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Restore the hardening flag in the build, or record why it was dropped.",
        (
            "relro_weakened",
            "bind_now_disabled",
            "pie_disabled",
            "stack_canary_removed",
            "fortify_source_weakened",
            "cet_protection_weakened",
            "branch_protection_weakened",
            "pe_hardening_weakened",
            "writable_executable_segment",
            "text_relocation_introduced",
        ),
    ),
    (
        Do.REVIEW,
        "Link with -Wl,-z,noexecstack, and mark assembly sources as not needing an executable stack.",
        ("executable_stack",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Use the dynamic TLS model (global-dynamic) if the library may be loaded with dlopen.",
        ("static_tls_introduced",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Check that dlopen hosts, preloads and search paths still work; restore the old linker setting if the change was not intended.",
        (
            "dynamic_loading_flags_changed",
            "symbolic_binding_mode_changed",
            "rpath_type_changed",
            "elf_init_fini_changed",
            "hash_style_removed",
            "interpreter_changed",
            "elf_osabi_changed",
            "macho_linkage_flags_changed",
            "macho_reexport_changed",
            "pe_import_load_mode_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Confirm that the new search path is intended and exists on target systems.",
        (
            "rpath_changed",
            "runpath_changed",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Document that the library replaces the process-wide allocator, or keep operator new and delete private.",
        ("allocator_replacement_added",),
    ),
    (
        Do.CHECK_USAGE,
        "Tell consumers that allocations now use the default allocator, and re-check pooling and alignment guarantees.",
        ("allocator_replacement_removed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the SysV-preserved machine state on return from the exported function.",
        ("sysv_return_state_violated",),
    ),
    (
        Do.REBUILD,
        "Ship a build for the old architecture next to the new one; the two cannot replace each other.",
        (
            "elf_class_changed",
            "elf_endianness_changed",
            "elf_machine_changed",
            "elf_abi_flags_changed",
            "macho_cpu_type_changed",
            "pe_machine_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Ship the old file type as well, since a bundle cannot be linked like a dylib.",
        ("macho_filetype_changed",),
    ),
    (
        Do.REBUILD,
        "Point the forwarder back, or make sure the new target exists and behaves the same.",
        ("pe_forwarder_changed",),
    ),
    (
        Do.REBUILD,
        "Fix released ordinals in the .def file, and give new exports unused ones.",
        ("pe_ordinal_retargeted",),
    ),
    (
        Do.REBUILD,
        "Remove the sanitizer from release builds.",
        ("sanitizer_runtime_required",),
    ),
    (
        Do.REBUILD,
        "Link the library that provides the symbol, or remove the import.",
        ("imported_symbol_unprovided",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Ship the missing dependency, or add its location to the library search path.",
        ("runtime_needed_unresolved",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Check which library now provides the symbol, and restore the dependency order if the change was not intended.",
        (
            "runtime_symbol_provider_changed",
            "runtime_weak_resolution_changed",
        ),
    ),
    (
        Do.REBUILD,
        "Restore the old build setting, or ship both ABIs under different library names.",
        (
            "glibcxx_dual_abi_changed",
            "integer_model_changed",
            "long_double_abi_changed",
            "time64_abi_changed",
            "vector_abi_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Check the _GLIBCXX_USE_CXX11_ABI setting of both builds, and use the value consumers use.",
        ("glibcxx_dual_abi_flip_detected",),
    ),
    (
        Do.CHECK_USAGE,
        "Build the library and its consumers against the same standard-library implementation and ABI version.",
        (
            "libcpp_abi_version_changed",
            "stdlib_implementation_changed",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "If the scheme is intended, suppress the renames with one rule; otherwise keep the old versioned names exported.",
        ("versioned_symbol_scheme_detected",),
    ),
    (
        Do.REVIEW,
        "Provide debug info for the new binary (-g or a separate debug file), then compare again.",
        ("dwarf_info_missing",),
    ),
    (
        Do.REBUILD,
        "Restore the exported signature, or have module authors rebuild against the new kernel.",
        ("kabi_crc_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the symbol or its export type and namespace, or tell module authors what replaces it.",
        (
            "kabi_export_type_changed",
            "kabi_symbol_namespace_changed",
            "kabi_symbol_removed",
        ),
    ),
    (
        Do.NONE,
        "Confirm that the new export is intentional; once released it has to be kept.",
        ("kabi_symbol_added",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Keep building device images for the targets you support, or announce which devices were dropped.",
        (
            "sycl_image_target_removed",
            "sycl_kernel_aspect_required",
            "sycl_kernel_device_resources_increased",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Drop the fixed size from the kernel, or document the size a launch must now use.",
        ("sycl_kernel_launch_size_required",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old kernel, constant or device function available until the next major version.",
        (
            "sycl_kernel_removed",
            "sycl_spec_constant_removed",
            "sycl_device_export_removed",
            "sycl_overload_set_removed",
        ),
    ),
    (
        Do.REBUILD,
        "Keep the old signature or type and add the new one under a new name.",
        (
            "sycl_kernel_argument_abi_changed",
            "sycl_device_global_size_changed",
            "sycl_spec_constant_size_changed",
            "sycl_device_function_abi_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Restore the old default, or announce it so consumers can set the constant themselves.",
        ("sycl_spec_constant_default_changed",),
    ),
    (
        Do.REVIEW,
        "Run the kernels on each supported device with the new packaging.",
        ("sycl_image_packaging_changed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Capture the baseline again with this version, so the comparison can be decided.",
        ("sycl_spirv_builtin_storage_class_unverified",),
    ),
    (
        Do.REVIEW,
        "Capture both sides with a readable device-image inventory, then compare again.",
        ("sycl_image_coverage_unknown",),
    ),
    (
        Do.REBUILD,
        "Announce the runtime change, and rebuild every plugin and SYCL consumer.",
        (
            "sycl_implementation_changed",
            "sycl_pi_version_changed",
        ),
    ),
    (
        Do.REBUILD,
        "Restore the entry point, or raise the plugin interface version so old users are rejected cleanly.",
        ("sycl_pi_entrypoint_removed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Ship the backend plugin again, or announce that the backend is no longer supported.",
        ("sycl_plugin_removed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Announce the new driver or path requirement, and check it on target systems.",
        (
            "sycl_backend_driver_req_changed",
            "sycl_plugin_search_path_changed",
        ),
    ),
    (
        Do.NONE,
        "Document the new backend or entry point.",
        (
            "sycl_plugin_added",
            "sycl_pi_entrypoint_added",
        ),
    ),
)
