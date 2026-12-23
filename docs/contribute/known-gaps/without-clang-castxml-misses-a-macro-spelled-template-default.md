---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Macro-expanded template defaults in CastXML

CastXML 0.9 records expanded template defaults in XML. The CastXML backend
uses them when the standalone Clang pass is unavailable. A change from
`DFLT(int)` to `DFLT(long)` on a public alias template now reports
`template_param_default_changed` and `API_BREAK`. The old consumer fails
its type assertion against the new header.

The compiler regression in `tests/test_template_default_header_backends.py`
checks the `alias_macro_default_changed` case with the Clang pass disabled.
For earlier releases, the fallback text scan missed macro expansions.

Only declarations in the public header set qualify. Supply a public include
directory or list the relevant headers explicitly. The [header depth guide](../../use/evidence-depth.md#benefits-and-cost-at-a-glance)
describes the limits on nested templates and concrete instantiations.
