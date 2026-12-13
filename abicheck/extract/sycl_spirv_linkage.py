# SPDX-License-Identifier: Apache-2.0
"""Read direct OpenCL SPIR-V calls to functions with explicit linkage."""

from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass, field

from .sycl_spirv_arguments import (
    _CONSTANT,
    _DECORATE,
    _ENTRY_POINT,
    _FORWARD_POINTER,
    _FUNCTION,
    _FUNCTION_END,
    _FUNCTION_TYPE,
    _GROUP_DECORATE,
    _GROUP_MEMBER_DECORATE,
    _MEMBER_DECORATE,
    _MEMORY_MODEL,
    _PARAMETER,
    _POINTER,
    _TYPES,
    _instructions,
    _kernel_entry,
    _Module,
    _spirv_order,
    _spirv_string,
)

_LINKAGE_ATTRIBUTES = 41
_BUILTIN = 11  # SPIR-V Decoration BuiltIn
_UNDECORATED = -1  # A vote for "no BuiltIn decoration"; never a BuiltIn value.
_CALL, _LABEL = 57, 248
_EXPORT, _IMPORT, _LINK_ONCE_ODR = 0, 1, 2
_VARIABLE, _UNTYPED_POINTER, _UNTYPED_VARIABLE = 59, 4417, 4418
_WEAK_AMD = 3
_SIGNATURE_TYPES = _TYPES | {_CONSTANT, _FORWARD_POINTER, _MEMBER_DECORATE}


@dataclass
class KernelLinkage:
    exports: list[str]
    entries: set[str]
    calls: dict[str, dict[str, list[str]]]
    export_signatures: dict[str, str]
    import_signatures: dict[str, str]


def _function_signature(
    result: int,
    function_type: int,
    parameters: list[tuple[int, int]],
    module: _Module,
) -> str | None:
    if len(parameters) > 256 or module.types.get(function_type) != (
        _FUNCTION_TYPE,
        (result, *(type_id for type_id, _ in parameters)),
    ):
        return None
    result_shape = module.shape(result)
    if result_shape is None:
        return None
    budget = 8192 - len(result_shape)
    arguments = []
    for type_id, param_id in parameters:
        shape = module.parameter_signature(type_id, param_id)
        if shape is None:
            return None
        budget -= len(shape) + 2
        if budget < 0:
            return None
        arguments.append(shape)
    return f"{result_shape} ({', '.join(arguments)})"


def _function_signatures(
    names: dict[int, str],
    functions: dict[int, tuple[int, int, list[tuple[int, int]]]],
    module: _Module,
) -> dict[str, str]:
    shapes: dict[str, str | None] = {}
    for function, name in names.items():
        result, function_type, parameters = functions[function]
        signature = _function_signature(result, function_type, parameters, module)
        shapes[name] = signature if shapes.get(name, signature) == signature else None
    return {
        name: signature for name, signature in shapes.items() if signature is not None
    }


def _reachable_linkage(
    entries: dict[str, int],
    edges: dict[int, set[int]],
    exports: dict[int, str],
    imports: dict[int, str],
    budget: int,
) -> dict[str, dict[str, list[str]]] | None:
    result = {}
    for kernel, function in entries.items():
        visited: set[int] = set()
        stack = [function]
        while stack:
            callee = stack.pop()
            if callee in visited:
                continue
            visited.add(callee)
            targets = edges.get(callee, set())
            budget -= 1 + len(targets)
            if budget < 0:
                return None
            stack.extend(targets)
        defined = sorted({exports[f] for f in visited & exports.keys()})
        required = sorted({imports[f] for f in visited & imports.keys()})
        if defined or required:
            result[kernel] = {"defined": defined, "required": required}
    return result


@dataclass
class _LinkageModule:
    bound: int
    types: _Module
    entries: dict[str, int] = field(default_factory=dict)
    linkage: dict[int, tuple[str, int]] = field(default_factory=dict)
    functions: dict[int, tuple[int, int, list[tuple[int, int]]]] = field(
        default_factory=dict
    )
    bodies: set[int] = field(default_factory=set)
    edges: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    current: int | None = None
    opencl: bool = False
    globals: dict[int, tuple[int, int, int, int | None]] = field(default_factory=dict)
    untyped_pointers: dict[int, int] = field(default_factory=dict)
    # id -> BuiltIn value; None when one id carries two different values.
    builtins: dict[int, int | None] = field(default_factory=dict)

    def observe(self, op: int, data: bytes, order: str, start: int, end: int) -> None:
        if op in _SIGNATURE_TYPES:
            self.types.instruction(op, self._operands(data, order, start, end))
        elif op == _ENTRY_POINT:
            if entry := _kernel_entry(data, order, start, end):
                name, function = entry
                if name in self.entries or not 0 < function < self.bound:
                    raise ValueError("invalid kernel entry")
                self.entries[name] = function
        elif op == _MEMORY_MODEL:
            operands = self._operands(data, order, start, end)
            if self.opencl or operands not in ((1, 2), (2, 2)):
                raise ValueError("invalid OpenCL memory model")
            self.opencl = True
            self.types.instruction(op, operands)
        elif op == _DECORATE:
            self._decorate(data, order, start, end)
        elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
            raise ValueError("unsupported grouped linkage decorations")
        elif op in (_FUNCTION, _PARAMETER, _LABEL, _CALL, _FUNCTION_END):
            function_end = min(start + 12, end) if op == _CALL else end
            self._observe_function(op, self._operands(data, order, start, function_end))

    def _observe_global(
        self, op: int, data: bytes, order: str, start: int, end: int
    ) -> None:
        if op == _UNTYPED_POINTER:
            operands = self._operands(data, order, start, end)
            if len(operands) == 2:
                self.untyped_pointers[operands[0]] = operands[1]
        elif op in (_VARIABLE, _UNTYPED_VARIABLE):
            operands = self._operands(data, order, start, end)
            if len(operands) < 3 or len(operands) > (4 if op == _VARIABLE else 5):
                return
            pointer, identifier, storage, *extra = operands
            if 0 < identifier < self.bound and storage != 7:  # Function
                data_type = extra[0] if op == _UNTYPED_VARIABLE and extra else None
                self.globals[identifier] = op, pointer, storage, data_type

    def global_symbols(self) -> tuple[dict[str, str | None], dict[str, str | None]]:
        imports: dict[str, str | None] = {}
        exports: dict[str, str | None] = {}
        for identifier in self.linkage.keys() & self.globals.keys():
            name, kind = self.linkage[identifier]
            if kind not in (_IMPORT, _EXPORT, _LINK_ONCE_ODR, _WEAK_AMD):
                continue
            op, pointer, storage, data_type = self.globals[identifier]
            pointer_kind, operands = self.types.types.get(pointer, (0, ()))
            if op == _VARIABLE:
                data_type = (
                    operands[1]
                    if pointer_kind == _POINTER
                    and len(operands) == 2
                    and operands[0] == storage
                    else None
                )
            elif self.untyped_pointers.get(pointer) != storage:
                data_type = None
            shape = self.types.shape(data_type) if data_type is not None else None
            signature = f"{shape} storage={storage}" if shape is not None else None
            result = imports if kind == _IMPORT else exports
            result[name] = (
                signature if result.get(name, signature) == signature else None
            )
        return imports, exports

    def import_builtins(self) -> dict[str, int | None]:
        """Name -> SPIR-V BuiltIn value of every BuiltIn-decorated global import.

        ``None`` marks a name whose same-named imports disagree on the value.
        An import absent here carries no BuiltIn decoration.
        """
        # Every same-named import votes, undecorated ones included: a name is
        # recorded only when one of its imports is decorated, and it keeps a
        # value only when all of them carry that same value.
        votes: dict[str, set[int | None]] = {}
        for identifier in self.linkage.keys() & self.globals.keys():
            name, kind = self.linkage[identifier]
            if kind == _IMPORT:
                votes.setdefault(name, set()).add(
                    self.builtins[identifier]
                    if identifier in self.builtins
                    else _UNDECORATED
                )
        return {
            name: next(iter(values)) if len(values) == 1 else None
            for name, values in votes.items()
            if values != {_UNDECORATED}
        }

    @staticmethod
    def _operands(data: bytes, order: str, start: int, end: int) -> tuple[int, ...]:
        return struct.unpack_from(f"{order}{(end - start) // 4}I", data, start)

    def _decorate(self, data: bytes, order: str, start: int, end: int) -> None:
        if end - start < 8:
            return
        target, decoration = struct.unpack_from(order + "II", data, start)
        if decoration == _BUILTIN and end - start == 12 and 0 < target < self.bound:
            value = struct.unpack_from(order + "I", data, start + 8)[0]
            self.builtins[target] = (
                value if self.builtins.get(target, value) == value else None
            )
        if decoration != _LINKAGE_ATTRIBUTES:
            self.types.instruction(_DECORATE, self._operands(data, order, start, end))
            return
        if not 0 < target < self.bound or target in self.linkage or end - start < 16:
            raise ValueError("invalid linkage decoration")
        name = _spirv_string(data[start + 8 : end - 4], order)
        kind = struct.unpack_from(order + "I", data, end - 4)[0]
        self.linkage[target] = (name, kind)

    def _observe_function(self, op: int, args: tuple[int, ...]) -> None:
        if op == _FUNCTION:
            self._begin_function(args)
        elif op == _PARAMETER:
            if self.current is not None:
                self._parameter(args)
        elif op == _LABEL:
            if self.current is None or len(args) != 1:
                raise ValueError("invalid block label")
            self.bodies.add(self.current)
        elif op == _CALL:
            self._call(args)
        else:
            if self.current is None or args:
                raise ValueError("invalid function end")
            self.current = None

    def _begin_function(self, args: tuple[int, ...]) -> None:
        if self.current is not None or len(args) != 4:
            raise ValueError("invalid function header")
        result, function, _, function_type = args
        if not 0 < function < self.bound or function in self.functions:
            raise ValueError("invalid function ID")
        self.current = function
        self.functions[function] = (result, function_type, [])

    def _parameter(self, args: tuple[int, ...]) -> None:
        assert self.current is not None
        parameters = self.functions[self.current][2]
        if len(parameters) > 256:
            return
        # Unreadable parameters invalidate the optional shape.
        if len(args) != 2 or not all(0 < arg < self.bound for arg in args):
            parameters.append((0, 0))
        else:
            parameters.append((args[0], args[1]))

    def _call(self, args: tuple[int, ...]) -> None:
        if self.current is None or self.current not in self.bodies or len(args) < 3:
            raise ValueError("invalid function call")
        callee = args[2]
        if not 0 < callee < self.bound:
            raise ValueError("invalid call target")
        self.edges[self.current].add(callee)

    def symbols(self) -> tuple[dict[int, str], dict[int, str]]:
        exports: dict[int, str] = {}
        imports: dict[int, str] = {}
        for function in self.linkage.keys() & self.functions:
            name, kind = self.linkage[function]
            if kind == _IMPORT and function not in self.bodies:
                imports[function] = name
            elif kind in (_EXPORT, _LINK_ONCE_ODR) and function in self.bodies:
                exports[function] = name
            else:
                raise ValueError("linkage attributes disagree with the function body")
        return exports, imports


def read_kernel_linkage(
    data: bytes, *, parameter_extensions: bool = False
) -> KernelLinkage | None:
    """Return image exports and the named functions reached by direct calls."""
    order = _spirv_order(data)
    if order is None:
        return None
    module = _LinkageModule(
        struct.unpack_from(order + "I", data, 12)[0],
        types=_Module(typed_pointers=True, parameter_extensions=parameter_extensions),
    )
    try:
        for op, start, end in _instructions(data, order):
            module.observe(op, data, order, start, end)
        exports, imports = module.symbols()
    except ValueError:
        return None
    if (
        not module.opencl
        or module.current is not None
        or not set(module.entries.values()) <= module.bodies
    ):
        return None
    if any(not targets <= module.functions.keys() for targets in module.edges.values()):
        return None

    calls = (
        _reachable_linkage(
            module.entries, module.edges, exports, imports, len(data) // 2
        )
        if exports or imports
        else {}
    )
    if calls is None:
        return None
    return KernelLinkage(
        sorted(set(exports.values())),
        set(module.entries),
        calls,
        _function_signatures(exports, module.functions, module.types),
        _function_signatures(imports, module.functions, module.types),
    )


@dataclass(frozen=True)
class GlobalLinkage:
    """Program-scope linkage of one image.

    ``import_builtins`` maps each import that carries an ``OpDecorate ...
    BuiltIn`` to its BuiltIn value. It is read from the same pass, so an
    import missing from it was observed undecorated.
    """

    imports: dict[str, str | None]
    exports: dict[str, str | None]
    import_builtins: dict[str, int | None]


def read_global_linkage(data: bytes) -> GlobalLinkage | None:
    """Read program-scope linkage from an image with validated instruction bounds."""
    order = _spirv_order(data)
    if order is None:
        return None
    module = _LinkageModule(
        struct.unpack_from(order + "I", data, 12)[0], types=_Module(typed_pointers=True)
    )
    try:
        for op, start, end in _instructions(data, order):
            if op == _FUNCTION:
                break  # Module-scope variables and their annotations precede functions.
            if op in (_VARIABLE, _UNTYPED_POINTER, _UNTYPED_VARIABLE):
                module._observe_global(op, data, order, start, end)
            elif op in _SIGNATURE_TYPES or op in (
                _MEMORY_MODEL,
                _DECORATE,
                _GROUP_DECORATE,
                _GROUP_MEMBER_DECORATE,
            ):
                module.observe(op, data, order, start, end)
    except ValueError:
        return None
    if not module.opencl:
        return None
    imports, exports = module.global_symbols()
    return GlobalLinkage(imports, exports, module.import_builtins())
