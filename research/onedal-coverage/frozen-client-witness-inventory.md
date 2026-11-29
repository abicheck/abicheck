# Frozen-client witness inventory for Linux x86-64

At d2049e2, the [GCC 14.2 C17/C++17 client matrix](forge-client-matrix.json) leaves 80 distinct default ABI-break operators with a tested but silent client and no observed difference on any tested seed. The first two groups summarize local experiments on that revision. The remaining nine groups are proposed experiments for 48 operators. The grouping assigns a first experiment to each candidate. One operator can violate several contracts.

## Observed: old ELF import (26)

Link an old executable with a relocation against the disappearing export. Require successful baseline load and a loader error naming that export after replacement. This includes synthetic imports of ABI-generated symbols.

- `method_const_drop`
- `primary_base_grew`
- `extern_c_linkage_removed`
- `func_became_extern_c`
- `base_became_nonvirtual`
- `inline_namespace_version_bumped`
- `experimental_api_removed`
- `function_became_customization_object`
- `declared_function_lost_definition`
- `declared_function_export_became_c_namesake`
- `cpu_dispatch_variants_dropped`
- `overload_retyped`
- `explicit_instantiation_dropped`
- `exported_instantiation_default_changed`
- `tag_type_renamed`
- `mandatory_template_param_added`
- `class_visibility_hidden`
- `override_removed`
- `destructor_became_nonvirtual`
- `last_virtual_removed`
- `object_renamed`
- `typedef_retargeted_same_size`
- `template_param_added_defaulted`
- `template_param_removed`
- `template_nontype_param_retyped`
- `template_specialization_removed`

## Observed: enum value crossing a return boundary (6)

Return the same named member from each provider. Compare it to the value compiled into the original client. The auxiliary getter is added to both fixtures.

- `enum_class_change_value`
- `fixed_enum_enumerator_inserted`
- `fixed_enum_enumerator_value_changed`
- `fixed_enum_enumerator_values_swapped`
- `enum_class_enumerator_inserted`
- `enum_class_enumerator_values_swapped`

## Enumerator availability (5)

Pass the old numeric value. Observe provider acceptance and surviving values separately. Removing a spelling or hiding a definition can affect only recompilation.

- `enum_remove_member`
- `enum_class_remove`
- `fixed_enum_enumerator_removed`
- `fixed_enum_became_opaque`
- `enum_class_became_opaque`

## Field offsets and stride (7)

Read distinguishable member values from provider-owned adjacent records. Compare direct access and access at index one.

- `field_inserted_at_head`
- `field_inserted_in_middle`
- `field_removed_at_head`
- `field_removed_in_middle`
- `array_shrunk_shifting`
- `record_became_packed`
- `struct_became_union`

## Preserved offsets and padding (4)

Check every surviving field, old-client reads of removed fields where defined, and round trips of old valid inputs. Record when only the source or producer semantics change.

- `field_removed_without_shrink`
- `field_removed_into_tail_padding`
- `array_grown_into_padding`
- `union_member_added`

## Width and value representation (8)

Exchange boundary values through the surviving public API. Record width, signedness and the member read by each side. Include values representable on both sides.

- `union_member_retyped`
- `field_retyped_same_layout`
- `field_retyped_smaller`
- `integer_typedef_widened`
- `object_retyped_same_size`
- `enum_underlying_narrow`
- `enum_class_underlying_narrow`
- `rebuild_short_enums`

## Bit allocation (4)

Set one named bit-field at a time and read it through the other side, checking adjacent sentinels and values at the width boundary.

- `field_became_bitfield`
- `bitfield_became_field`
- `bitfield_width_within_unit`
- `bitfield_width_crosses_unit`

## Storage, alignment and extent (6)

Measure provider and consumer requirements separately. Exercise embedding, tail allocation, or TLS in two threads as applicable. Check the direction of alignment changes before assigning a break.

- `tls_object_grew`
- `object_shrank`
- `flexible_array_member`
- `record_alignment_raised`
- `var_alignment_raised`
- `field_retyped_alignment_only`

## Argument and return transport (5)

Use a stable callable entry point with tagged payloads. Check results, trailing arguments and variadic reads independently. Check the actual instantiated signature for template edits.

- `func_return_type_change`
- `func_became_variadic`
- `func_lost_variadic`
- `template_return_argument_changed`
- `template_param_argument_changed`

## Subobject adjustment (4)

Read distinct base payloads via a converted pointer and via a provider accessor. Track primary, secondary and virtual-base offsets.

- `base_removed`
- `base_added_nonvirtual`
- `virtual_bases_reordered`
- `secondary_base_became_polymorphic`

## Dispatch and destruction (5)

Call via a frozen base pointer in the complete object and during construction. Include an old derived class and count derived destruction. Appending a slot requires checking call direction.

- `vtt_grew`
- `virtual_appended_after_last_slot`
- `method_became_virtual`
- `method_became_nonvirtual`
- `destructor_became_virtual`

## Completeness and acceptance

Reproduce the candidate IDs from the repository root with Python:

```python
import json
from pathlib import Path
from abiforge.operators import matrix
from abiforge.run.competitor_truth import expected_class

data = json.loads(Path("research/onedal-coverage/forge-client-matrix.json").read_text())
silent, detected = set(), set()
for op, seed in matrix():
    if expected_class(op.base()) != "abi_break":
        continue
    tested = data.get(seed.name, {}).get("tested", {})
    if op.name in tested:
        (detected if tested[op.name] else silent).add(op.name)
print("\n".join(sorted(silent - detected)))
```

The saved matrix also leaves 12 operator/seed pairs unavailable and five current pairs absent. Audit them separately under eligible configurations. For every proposed experiment record the old client, baseline, replacement, compatible control, observed failure or stable result, and compiler profile. A diagnostic or a changed sizeof alone does not witness client failure. Record source-only outcomes and unresolved cases explicitly.

For mechanisms missing from the registry entirely, audit the [40 ABI obligations and 12 interactions](../../docs/contribute/plans/abiforge-abi-inventory.md) against both registered and standalone witnesses. Preserve distinct client observations for a single edit: removing a virtual destructor can lose a dynamic import and can independently redirect deletion through the wrong slot ([existing deletion client](../../abiforge/run/linux_client_witnesses.py)). Windows and other ABIs require their own inventories. This list is exhaustive only for the candidate query above.
