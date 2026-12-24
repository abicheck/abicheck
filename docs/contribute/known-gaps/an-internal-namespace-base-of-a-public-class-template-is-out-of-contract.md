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

**Status (2026-12-11): PARTIAL.** Both frontends cover the default
specialization, with or without a member alias naming the base, provided
that without an alias the probe holds exactly one complete specialization of
the base template: two or more select none, the default one included. The
rule is ADR-049's 2026-12-11 amendment. Exported conversion operators and static data members of the
base are not yet witnessed. Other specialization shapes still depend on
available evidence.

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

## Verified result

Clang with Itanium mangling instantiates the default arguments of a public
template selected by the bounded probe. It records exact accessible member
names of the selected concrete public base. CastXML carries those names from
its existing Clang semantics pass and requires the same pass to confirm a
public definition of the owning template. Both frontends require the binary
to export each recorded name.

Both frontends report exit 4 when the setter parameter is retyped in the
ABIForge fixture. A consumer linked against the old library fails to load
against the modified library with `undefined symbol`. The fixture also
checks that a sibling specialization and a private method remain outside
the public contract. Removing the witness from the old saved snapshot
restores the original gap.

Until 2026-12-11 the witness needed a member alias such as
`using base_t = detail::descriptor_base<Task>;`. oneDAL declares one; the
same code without it still read exit 0, because Clang prints a base whose
arguments equal the defaults as `descriptor_base<>`, which names no record.
The probe now takes the only complete specialization of that base template
it instantiated, and selects none when there are several. The ABIForge
fixture runs both with and without the alias.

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

## Remaining coverage

The witness covers accessible methods of the compiler-selected base for
supported defaults. Coverage of non-default specializations still requires
separate compiler evidence: a call to an inherited member of a dependent
base (`set_cluster_count_impl(v)` inside `descriptor<...>`) names no
declaration until the template is instantiated, so the inline-reach
collector records it as unresolved (scope note `inline-reach-partial`)
rather than guessing the base.

Internal exports reached from public inline bodies *other than* through a
base (a free function, a member of a non-base helper template, a static data
member, an internal-argument member template instantiation) are in contract
on both frontends when Clang provides the body evidence for ADR-049's
2026-12-12 amendment. CastXML reuses its Clang AST join. A skipped or failed
join leaves the fact absent and reports `inline-reach-not-collected` when
the missing evidence affects contract coverage.
Owner: `policy/public_template_instantiations.py`, `policy/inline_reach_exports.py`,
`extract/headers/`.
