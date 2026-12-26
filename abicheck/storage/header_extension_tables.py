# SPDX-License-Identifier: Apache-2.0
"""Snapshot attribute bindings for the optional header extension facts."""

from __future__ import annotations

from typing import Any

from .castxml_source_contracts import CASTXML_SOURCE_CONTRACTS
from .extension_fact_catalog import (
    CLASS_TEMPLATE_DEFINED,
    CLASS_TEMPLATE_MIN_ARGS,
    CXX_CONCEPT_CONSTRAINTS,
    CXX_DEDUCTION_GUIDES,
    CXX_SOURCE_NAMES,
    CXX_TEMPLATE_DEFAULTS,
    PACK_INDEX_CONSTANT_VALUES,
)
from .extension_fact_types import ExtensionFact
from .lambda_extension_facts import LAMBDA_CALL_KINDS, LAMBDA_CALL_STATIC
from .module_reexports import MODULE_REEXPORTS
from .public_macro_constants import PUBLIC_MACRO_CONSTANTS
from .record_extension_values import CXX_WITNESSED_BASE_MEMBERS
from .record_reexports import ENUM_USING_BINDINGS, PUBLIC_RECORD_REEXPORTS
from .resolved_slot_types import RESOLVED_SLOT_TYPES

__all__ = ["HEADER_TABLES"]

HEADER_TABLES: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("enum_using_bindings", ENUM_USING_BINDINGS),
    ("module_reexports", MODULE_REEXPORTS),
    ("public_record_reexports", PUBLIC_RECORD_REEXPORTS),
    ("resolved_slot_types", RESOLVED_SLOT_TYPES),
    ("pack_index_constant_values", PACK_INDEX_CONSTANT_VALUES),
    ("lambda_call_static", LAMBDA_CALL_STATIC),
    ("lambda_call_kinds", LAMBDA_CALL_KINDS),
    ("cxx_concept_constraints", CXX_CONCEPT_CONSTRAINTS),
    ("castxml_source_contracts", CASTXML_SOURCE_CONTRACTS),
    ("public_macro_constants", PUBLIC_MACRO_CONSTANTS),
    ("cxx_deduction_guides", CXX_DEDUCTION_GUIDES),
    ("cxx_source_names", CXX_SOURCE_NAMES),
    ("class_template_min_args", CLASS_TEMPLATE_MIN_ARGS),
    ("class_template_defined", CLASS_TEMPLATE_DEFINED),
    ("cxx_witnessed_base_members", CXX_WITNESSED_BASE_MEMBERS),
    ("cxx_template_defaults", CXX_TEMPLATE_DEFAULTS),
)
