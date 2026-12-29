# SPDX-License-Identifier: Apache-2.0
"""Decode optional fields and normalize L4 payloads for content hashing."""

from __future__ import annotations

from typing import Any

from .model import LayerConfidence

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


EXCEPTION_CALLBACK_SCHEDULE = "exception:cleanup-schedule"
TLS_FIRST_CALL = "thread:first"
TLS_CALLBACK_SCHEDULE = "thread:callback-schedule"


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


def _confidence(raw: Any) -> LayerConfidence:
    try:
        return LayerConfidence(raw if raw is not None else "unknown")
    except ValueError:
        return LayerConfidence.UNKNOWN


def _as_bool(raw: Any, default: bool) -> bool:
    """Forward-compat boolean parse: a hand-edited pack may carry the string
    ``"false"``, which ``bool(...)`` would misread as True (evidence/CLAUDE.md
    "never abort/misload a hand-edited pack")."""
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        token = raw.strip().lower()
        if token in ("true", "1", "yes", "on"):
            return True
        if token in ("false", "0", "no", "off", ""):
            return False
    return default


def _string_dict(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items()}


def _string_maps(raw: Any) -> dict[str, dict[str, str]]:
    return (
        {str(k): _string_dict(v) for k, v in raw.items() if isinstance(v, dict)}
        if isinstance(raw, dict)
        else {}
    )


def _edge_list(raw: Any) -> list[dict[str, Any]]:
    """Defensive parse for a ``source_edges`` field (CodeRabbit review):
    ``list(None)`` raises and ``list("...")`` yields character entries, so a
    malformed/forward-versioned persisted value must not abort loading or
    poison the graph with junk entries -- only well-formed dict rows survive.
    """
    if not isinstance(raw, list):
        return []
    return [dict(edge) for edge in raw if isinstance(edge, dict)]
