# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""SYCL plugin-interface facts as data.

The dataclasses ``abicheck.sycl_metadata`` reads a SYCL runtime into. Holds no
parsing logic (ADR-061 Phase 5)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .availability import FactStatus

SYCL_DEVICE_SOURCE_MARKER = " [SYCL device "

#: A kernel argument that the device code does not have: the kernel never reads it.
UNREAD_ARGUMENT = "unread"


@dataclass
class SyclPluginInfo:
    """Metadata for a single backend plugin (PI or UR)."""

    name: str  # e.g. "level_zero", "opencl", "cuda"
    library: str  # e.g. "libpi_level_zero.so"
    interface_type: str = "pi"  # "pi" (Plugin Interface) or "ur" (Unified Runtime)
    pi_version: str = ""  # interface version (if detectable)
    entry_points: list[str] = field(default_factory=list)  # exported pi*/ur* symbols
    backend_type: str = ""  # "level_zero" | "opencl" | "cuda" | ...
    min_driver_version: str | None = None  # minimum backend driver version

    @property
    def pi_extension_entry_points(self) -> set[str]:
        """PI extensions absent from inventories written before extractor 93."""
        if self.interface_type != "pi":
            return set()
        return {name for name in self.entry_points if name.startswith("piext")}


@dataclass
class SyclMetadata:
    """SYCL runtime + plugin interface metadata for one distribution."""

    implementation: str = ""  # "dpcpp" | "adaptivecpp" | "computecpp"
    runtime_version: str = ""  # e.g. "2025.2.0"
    pi_version: str = ""  # PI interface version of the runtime
    plugins: list[SyclPluginInfo] = field(default_factory=list)
    plugin_search_paths: list[str] = field(default_factory=list)

    # Persist the reason a scan could not establish the full plugin inventory.
    plugin_scan_errors: list[str] = field(default_factory=list)

    @property
    def plugin_inventory_status(self) -> FactStatus:
        return FactStatus.FAILED if self.plugin_scan_errors else FactStatus.PRESENT

    @property
    def plugin_map(self) -> dict[tuple[str, str], SyclPluginInfo]:
        """(interface_type, name) -> SyclPluginInfo lookup.

        Keyed by ``(p.interface_type, p.name)`` so PI and UR plugins
        with the same backend name (e.g. both ``level_zero``) are
        treated as distinct entries.
        """
        return {(p.interface_type, p.name): p for p in self.plugins}


@dataclass(frozen=True)
class SpirvEntryPoints:
    """Observed OpenCL kernels and linkage of a standalone SPIR-V module."""

    target: str
    kernels: tuple[str, ...]
    arguments: dict[str, list[str] | None] | None = None
    function_exports: dict[str, str | None] | None = None
    execution_modes: dict[str, dict[str, int | None]] | None = None
    global_imports: dict[str, str | None] | None = None
    global_exports: dict[str, str | None] | None = None
    # Import name -> SPIR-V BuiltIn value; None when the facts predate the read.
    global_import_builtins: dict[str, int | None] | None = field(
        default=None, kw_only=True
    )
