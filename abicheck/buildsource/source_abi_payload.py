# SPDX-License-Identifier: Apache-2.0
"""Normalize serialized L4 source projections for content hashing."""

from __future__ import annotations

from typing import Any

# Replay timing and cache counters describe the collection run.
_VOLATILE_COVERAGE_KEYS = frozenset(
    {
        "cache_lookup_s",
        "extract_s",
        "link_s",
        "elapsed_s",
        "extractor_jobs",
        "cache_misses",
        "cache_hits",
    }
)


def normalize_source_abi_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Ignore run-specific counters in each projection for content hashing."""
    normalized = _normalize_projection_coverage(payload)
    device = normalized.get("sycl_spir64")
    if isinstance(device, dict):
        normalized["sycl_spir64"] = _normalize_projection_coverage(device)
    devices = normalized.get("sycl_device_targets")
    if isinstance(devices, dict):
        normalized["sycl_device_targets"] = {
            name: _normalize_projection_coverage(surface)
            if isinstance(surface, dict)
            else surface
            for name, surface in devices.items()
        }
    return normalized


def _normalize_projection_coverage(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(payload)
    coverage = payload.get("coverage")
    if isinstance(coverage, dict):
        normalized["coverage"] = {
            k: v for k, v in coverage.items() if k not in _VOLATILE_COVERAGE_KEYS
        }
    return normalized
