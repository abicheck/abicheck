---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# An exported instantiation of a `detail::` base of a public class template is out of contract

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-09): PARTIAL.** `false-clean` on the CastXML-only canary.

## Shape

Found on oneDAL 2026.3.0 (`libonedal.so.4`, public header `oneapi/dal.hpp`).
The public API is a class template whose members are inline and call
out-of-line members of an internal-namespace base template:

```cpp
namespace kmeans::detail::v1 {
template <typename Task> class descriptor_base {
protected: void set_cluster_count_impl(std::int64_t);   // out of line
};
}
namespace kmeans::v1 {
template <typename Float, typename Method, typename Task>
class descriptor : public detail::descriptor_base<Task> {
public: auto& set_cluster_count(std::int64_t v) { set_cluster_count_impl(v); return *this; }
};
}
```

The library exports only the explicit instantiation
`detail::v1::descriptor_base<task::v1::clustering>::*` (25 weak symbols for
k-means alone). Every consumer that calls `descriptor<>::set_cluster_count`
references that exported symbol, so it is ABI.

## CastXML-only result

`dump` reports `Export resolution: N exports — 0 in contract, N internal`, and
the snapshot holds none of these members. In a `compare`, retyping
`set_count_impl(std::int64_t)` to `std::int32_t` produces a
`func_params_changed` finding that is scope-excluded as non-public:
`Compatibility: NO_CHANGE`, exit 0. The consumer built against v1 fails on v2
with `symbol lookup error: undefined symbol: ...descriptor_base<...>::set_count_impl(long)`.
The disposition audit keeps the finding visible ("1 scope-excluded"); the
verdict is wrong.

## Clang result

Clang with Itanium mangling can instantiate the default arguments of a public
template named by a using declaration. The snapshot records exact accessible
member names of the selected concrete public base. A stored comparison can
then include those names when the binary exports them and the derived template
is reachable. The oneDAL k-means control covers the constructor, count getter,
and count setter imported by the default descriptor's client. The separate
test asserts that an unrelated specialization and a private method stay out
of the public contract.

## Root cause

The `detail` segment alone decides. `model/symbol_ownership.DEFAULT_INTERNAL_NAMESPACES`
(`detail`, `impl`, `internal`, `__detail`, `_impl`) classifies the exports as
internal, and `policy/public_surface_closure.INTERNAL_NAMESPACE_SEED_VETO`
only yields to a type that a public *signature* reaches. Here nothing public
is in the snapshot to reach it: the public class template `descriptor<...>`
is never instantiated in the binary, and an uninstantiated class template is
not recorded, so the base-class edge `descriptor<Task> -> detail::descriptor_base<Task>`
and the inline call `set_cluster_count -> set_cluster_count_impl` are never seen.
The same shape outside a `detail::` namespace is reported as a break (exit 4).

Not the cause (checked): the weak (`W`) binding, the `v1` inline-style
namespace with `using v1::...`, the default template argument, and passing
every algorithm header with `-H`. PR #2262 (public template instantiations)
does not cover this shape.

## Closing it

Either record a public class template's bases (and the internal-namespace
templates its inline members call) as public-surface edges, so the closure
reaches the exported base instantiation, or treat an exported instantiation of
an internal-namespace template whose primary template is declared in a public
header and named by a public template as in contract. Both need an ADR-049
contract ruling. Add the shape to `tests/field_shapes/` with the fix.
Owner: `policy/public_surface_closure.py`, `extract/headers/`.
