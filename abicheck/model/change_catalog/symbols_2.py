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


"""Ordinal part 2 of ``symbols.py``'s entry list -- not a separate owner.

``symbols.py`` remains the taxonomy and the single public name
(``SYMBOLS_ENTRIES``); see its docstring for this taxonomy's scope, its
boundary against the other four, and the methodology the entries were
categorized by. This file holds a contiguous slice of that one list and
claims no responsibility of its own, so nothing should import it directly.

The split is by declaration-order line position, not by concern, purely so
each file stays under ADR-061's 800-line ceiling -- the same reason and the
same shape as ``kind_names_{1,2,3}.py``, whose own docstring records that an
ordinal split is the right tool when the content is a data table rather than
behavior. Partitioning *this* list by a named sub-concern would be a
different change: it would move the D9 ownership boundary that
``symbols``/``types``/``platform``/``build``/``source`` already draws, and
the "Adding a new ChangeKind" procedure names those five modules by name.
"""

from __future__ import annotations

from .observability import observable
from .registry import (
    ChangeEntity,
    ChangeKindMeta,
    ChangeOperation,
    ContractSubject,
    Verdict,
)

_OBS_H_OR_D = observable(
    ("B", "H"),
    ("B", "D"),
    rationale="access level: the public header declares it, DWARF carries it as DW_AT_accessibility",
)
_OBS_H = observable(
    ("B", "H"), rationale="declaration-only fact: visible in the public header"
)
_B = Verdict.BREAKING
_C = Verdict.COMPATIBLE
_A = Verdict.API_BREAK
_R = Verdict.COMPATIBLE_WITH_RISK
_E = ChangeKindMeta
_ENT = ChangeEntity
_OP = ChangeOperation
_CS = ContractSubject

SYMBOLS_ENTRIES_2: list[ChangeKindMeta] = [
    _E(
        "type_access_changed",
        _A,
        impact="A nested class, enumeration or typedef became protected or "
        "private. The type and every symbol that mentions it are unchanged, so "
        "existing binaries keep working, but source that names it from outside "
        "the class no longer compiles.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Nested type access level narrowed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_access_widened",
        _C,
        impact="A nested class, enumeration or typedef became more accessible "
        "(e.g. private→public); this only grants new source-level access.",
        description_template="Nested type access level widened: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_access_widened",
        _C,
        impact="A field's access level widened (e.g. private→protected or "
        "protected→public); this only grants new source-level access, so "
        "derived or outside code may now use it, and nothing that already "
        "compiled can break.",
        description_template="Field access level widened: {name}::{detail} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H_OR_D,),
    ),
    _E(
        "method_access_widened",
        _C,
        impact="A method's access level widened (e.g. private→public); this "
        "only grants new source-level access and cannot break anything that "
        "already compiled.",
        description_template="Method access level widened: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_constexpr_removed",
        _A,
        impact="A public function lost constexpr. Old source that evaluates a call in a required constant expression can fail to compile.",
        description_template="Function lost constexpr: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_became_consteval",
        _A,
        impact="A public function became consteval. Every call must now be a constant expression, so old source that passes a run-time argument, or takes the function's address, no longer compiles. A built consumer keeps the copy compiled into it.",
        description_template="Function became consteval: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "python_abi3_dropped",
        _R,
        impact="A CPython extension module that was previously a stable-ABI (`abi3` / `Py_LIMITED_API`) build — loadable on every interpreter at or above its floor — is now a version-specific build (its SOABI tag pins it to a single `cpython-3XX`). Consumers running any other interpreter in the module's former supported range can no longer import it. Nothing in the export table reveals the narrowed support; the promise lived in the wheel/SOABI tag. It affects anyone not on that exact interpreter.",
        description_template="extension '{name}' dropped its abi3 promise: {old} → {new}",
        entity=_ENT.BUILD,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_abi3_floor_raised",
        _R,
        impact="Both builds of a CPython extension are stable-ABI (`abi3`) and both carry an explicit `cpXY-abi3` wheel/SOABI tag, but the new build's declared `Py_LIMITED_API` floor is higher than the old one's (e.g. `cp39-abi3` → `cp310-abi3`). Every interpreter in the dropped range — CPython at or above the old floor but below the new one — can no longer import the module, even though its exported and imported symbols may be unchanged. Because the floor is read from the explicit tag on *both* sides, this is exact (no heuristic min-of-imports inference). Whether it breaks depends on which interpreters the consumer must support.",
        description_template="abi3 extension '{name}' raised its Py_LIMITED_API floor: {old} → {new}",
        entity=_ENT.BUILD,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_callable_kind_changed",
        _A,
        impact="A callable's *protocol* changed in the module's Python-visible API even though its parameter list did not: `def`↔`async def` (callers must now `await`, or must stop awaiting, the result), or a class member changed between instance method, `@staticmethod`, `@classmethod`, and `@property`. Each of these changes how an existing site calls or accesses the member — an awaited call, a class-level vs instance-level bind, or attribute access vs a call — so it breaks callers. The compiled binary is unchanged.",
        description_template="Python callable kind changed for {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_class_added",
        _C,
        is_addition=True,
        impact="A new public class was added to the module's Python-visible API. "
        "Additive — existing callers are unaffected.",
        description_template="New Python class in extension API: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
    ),
    _E(
        "python_api_class_removed",
        _A,
        impact="A public class was removed from a CPython extension module's Python-visible API. The binary still loads, but consumers that reference the class break at import/attribute-access time. The C ABI does not show it.",
        description_template="Python class removed from extension API: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "python_api_default_removed",
        _A,
        impact="A parameter lost its default value in the module's Python-visible API, making a previously optional argument mandatory. Callers relying on the default now raise a missing-argument `TypeError`.",
        description_template="Python parameter default removed in {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_function_added",
        _C,
        is_addition=True,
        impact="A new public top-level function was added to the module's "
        "Python-visible API. Additive — existing callers are unaffected.",
        description_template="New Python function in extension API: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
    ),
    _E(
        "python_api_function_removed",
        _A,
        impact="A public top-level function was removed from a CPython extension module's Python-visible API (recovered from its `.pyi` type stub). The compiled `.so`/`.pyd` still loads — its C-ABI export table is unchanged — but any consumer that `import`s and calls the function now fails with an `AttributeError` / `ImportError`. The native ABI check cannot see this.",
        description_template="Python function removed from extension API: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "python_api_method_added",
        _C,
        is_addition=True,
        impact="A new public method was added to an existing class in the "
        "module's Python-visible API. Additive — existing callers are "
        "unaffected.",
        description_template="New Python method in extension API: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
    ),
    _E(
        "python_api_method_removed",
        _A,
        impact="A public method was removed from a class that still exists in the module's Python-visible API. Callers of the method break at attribute-access time even though the class and the compiled binary are otherwise unchanged.",
        description_template="Python method removed from extension API: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "python_api_overload_removed",
        _A,
        impact="An `@overload` signature variant was dropped from an overloaded function/method in the module's Python-visible API. Typed callers that relied on that particular call shape (e.g. passing an `int` where only a `str` overload now remains) lose a supported signature — a source-level break invisible to the export table. Adding an overload is compatible and not reported.",
        description_template="Python overload removed from {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "python_api_parameter_added",
        _A,
        impact="A new *required* parameter (one with no default) was added to a function/method in the module's Python-visible API. Every existing call that omitted it now raises a missing-argument `TypeError`. A new *optional* parameter would be compatible and is not reported.",
        description_template="Required Python parameter added to {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_parameter_kind_changed",
        _A,
        impact="A parameter's *binding* changed in the module's Python-visible API even though its name did not: it went positional↔keyword-only, keyword→positional-only, or the positional order/position shifted (a reordered or mid-inserted parameter). Existing call sites that pass the argument by position or by keyword now bind it differently — a positional caller lands on the wrong parameter, or a keyword caller hits an unexpected-keyword `TypeError`. The compiled binary is unchanged; the break lives in the call shape.",
        description_template="Python parameter binding changed in {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_parameter_removed",
        _A,
        impact="A parameter was removed from a function/method in the module's Python-visible API. Any caller that passed that argument (by position or keyword) now raises a `TypeError`. The C-ABI is unchanged; the break lives in the Python signature.",
        description_template="Python parameter removed from {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,  # the function persists (Codex, PR #1284)
    ),
    _E(
        "python_api_parameter_renamed",
        _A,
        impact="A parameter was renamed in a function/method of the module's Python-visible API. Callers that passed it by keyword hit an unexpected-keyword `TypeError`. The compiled binary is byte-identical — this is the canonical break the native-ABI check misses.",
        description_template="Python parameter renamed in {name}: {old} → {new}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_parameter_type_changed",
        _R,
        impact="A parameter's type annotation changed in the module's Python-visible API. This is a type-checker / behavioural signal, not a hard runtime break: existing calls still execute, but static analysis and callers relying on the old contract may be affected.",
        description_template="Python parameter type changed in {name}: {detail} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_return_type_changed",
        _R,
        impact="A function/method's return type annotation changed in the module's Python-visible API. Callers may mishandle the returned value, but existing calls still execute — this affects behaviour and type checking.",
        description_template="Python return type changed for {name}: {old} → {new}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_api_stub_invalid",
        _A,
        impact="A shipped Python type stub for the new extension artifact could "
        "not be safely parsed (syntax error, unreadable file, or size "
        "limit). The Python API surface is therefore untrusted and must "
        "fail closed rather than disabling Python-level API checks.",
        description_template="Invalid Python API stub for extension module: {detail}",
        entity=_ENT.BUILD,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_gil_abi_changed",
        _R,
        impact="A CPython extension module switched between the regular (GIL) and the free-threaded (PEP 703, `Py_GIL_DISABLED`) CPython ABI — its SOABI tag gained or lost the free-threaded `t` marker (`cpython-3XX` ↔ `cpython-3XXt`). The two builds target different, non-interchangeable interpreter ABIs: a consumer running the regular interpreter cannot load a free-threaded build and vice versa (different extension suffix, different struct layouts, and — since `Py_LIMITED_API` is incompatible with `Py_GIL_DISABLED` — a free-threaded build can never be `abi3`). Whether it breaks depends on which interpreter the consumer runs.",
        description_template="extension '{name}' changed GIL/free-threaded ABI: {old} → {new}",
        entity=_ENT.BUILD,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "python_stable_abi_violation",
        _R,
        impact="A stable-ABI (`abi3` / `Py_LIMITED_API`) CPython extension module — produced by Cython, pybind11, nanobind, or a hand-written C extension — gained an import of a CPython C-API symbol that is not part of the Limited API (typically a private `_Py*` symbol). The module still exports only `PyInit_<mod>`, so the export-table view sees no change, but the module now links a symbol outside its abi3 promise. On an interpreter built without that symbol exported it fails to import with an `undefined symbol` error. Whether it breaks depends on the target interpreter, not on the module's own consumers.",
        description_template="abi3 extension '{name}' imports non-stable CPython symbol: {detail}",
        entity=_ENT.BUILD,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "serialization_tag_changed",
        _B,
        observable_at=(_OBS_H,),
        impact="A serialization tag ID (or equivalent constant identifying a class "
        "for persistence) changed value or was swapped with another class's "
        "tag. Symbol table, types, and layout are all unchanged — every "
        "conventional ABI check passes. But saved models / persisted state "
        "from the old library deserialize as the wrong class against the new "
        "library, silently corrupting data. Common in "
        "SerializationIface-style designs.",
        # Polymorphic: `_collect_valued_declarations` pools constants, variables and
        # enum members, so the declared entity is only the fallback (the one
        # two of the three resolve to) -- reasoning and contract in
        # `TestSerializationTagFindingsKeepTheirContributingSource`.
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
    ),
    _E(
        "param_default_value_added",
        _C,
        impact="A parameter gained a default argument. Source that passes it "
        "still compiles, and an already-compiled consumer is unaffected "
        "because a default is substituted at the caller's compile time. "
        "Source may now omit it, but a call that omits it can become "
        "ambiguous when another overload also matches the shortened call "
        "(void f(int); plus void f(int, int = 0) makes f(1) ambiguous). "
        "Reported so an added default is visible API evolution, as its "
        "removal and change are.",
        description_template="Parameter default added: {name} param {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
]
