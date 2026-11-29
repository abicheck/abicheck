# Consumer operations missing from a registry-only audit

Run `python research/standard-space/member-pointers/probe.py` on Linux x86-64 with GCC. The frozen executable consumes a provider-owned record via a pointer to data member (P0 M3) and a pointer to virtual member function (M4). Both clients fit into one executable. The provider varies field order and virtual slot order independently and together. GCC 14.2 produced:

| Provider | Data member | Virtual member |
| --- | ---: | ---: |
| Original | 17 | 17 |
| Same declarations, optimized provider | 17 | 17 |
| Reordered fields | 29 | 17 |
| Reordered virtual slots | 17 | 29 |
| Both reorderings | 29 | 29 |

The payloads establish separate client observations for existing layout/dispatch edits. A direct field access or virtual call may also detect the edits. This experiment adds consumer paths. The client also passes both pointer kinds into the provider, calls a nonvirtual method and passes null pointers. Run the sibling `checker.py` with `PYTHONPATH=.` and an output JSON path to check the scanner against each provider.

## Independent audit queue

| Inventory obligation | Existing evidence or limitation | Next discriminating experiment |
| --- | --- | --- |
| M3, M4 | This same-class probe also covers cross-DSO transfer, null and nonvirtual members. | The secondary-base case checks a converted member-function pointer against the provider receiver address while a direct call stays correct. Data-member base conversions remain open. |
| V3 × C2 | The catalogue models a covariant return in abiforge/operators/vtable.py. A declaration finding alone leaves result adjustment untested. | Return an object through the frozen base interface with a nonzero secondary-base offset. Compare the returned subobject address against a provider accessor. Include a null result control. |
| E4 | The recorded C++ experiment in ../followup/cpp verifies one cleanup on both sides of a handler change. | Use an exception crossing the provider and client frames. Count and order individual cleanups, with both matching and catch-all handlers. Separate handler selection from lost cleanup. |
| R3 × A2 | The inventory lists array cookies and stride as a combined obligation. | Exercise array allocation and destruction across a DSO boundary with numbered elements. Observe destructor order, count and deallocation pointer. Keep the allocation family matched. |

These are audit targets. Absence of a linked distinguishing receipt is not proof that no related test exists elsewhere.

## Defining a finite coverage claim

1. Freeze direction, ABI, compiler options, runtimes and language dialect. Maintain separate binary, source recompilation and behavioral scopes.
2. From the language and ABI specifications enumerate clauses, triggering predicates, old/new rule branches and legal consumer operations. Track implementation-defined choices and exclusions. Start with the [P0 inventory](../../../docs/contribute/plans/abiforge-abi-inventory.md). Its 52 rows are a draft backlog, not an exhaustive specification crosswalk.
3. Define bounds or a justified equivalence relation for each fragment, including recursive types and template instantiations. Retain interactions whenever changing a second predicate changes a client observation. Test boundaries in both directions.
4. For each admissible class retain a generated pair, independently expected outcome, frozen consumer, compatible control and measured result. Track generated, built, witnessed, checker-detected and explained separately. Track unknowns and exclusions explicitly.
5. For a finite enumerated fragment publish the full class denominator, covered IDs and uncovered IDs. For an unbounded fragment prove that the reduction preserves the claimed observable before extending the claim beyond measured instances. Signed-off scope and equivalence assumptions are part of the result.

For source compatibility, separately compile old source against the replacement and check overload resolution, constraints, deduction and constant evaluation where compilation succeeds. The machine ABI inventory cannot supply the denominator for those obligations.
