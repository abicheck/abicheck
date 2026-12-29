# Case 178: Unnamed Type Leaks Into the Public ABI

**Category:** C++ Hygiene / Deployment Risk | **Verdict:** ⚠️ COMPATIBLE_WITH_RISK

## Verdict and consumer impact

`pick_by_policy` is a completely ordinary `extern "C"` function — its own
name is stable, and nothing about the declared ABI surface (`pick_larger`,
`pick_by_policy`) broke. The risk is latent: `pick_by_policy` is built from
a namespace-scope lambda (`descending`) used as a default comparison
policy. Because that lambda has external linkage, the compiler-generated
invoker for its closure type is exported with default visibility, and its
Itanium mangling embeds a compiler-chosen closure-type ordinal
(`_ZN10descendingMUliiE_4_FUNEii`) that a trivial, unrelated source reorder
can silently rename on the next rebuild. Nobody using the stable
`pick_by_policy()` wrapper is affected; anything that links directly
against the raw mangled symbol is.

## Old/new diff

| v1.h / v1.cpp | v2.h / v2.cpp |
|---------------|---------------|
| `extern "C" int pick_larger(int a, int b);` | `extern "C" int pick_larger(int a, int b);`<br>`extern "C" int pick_by_policy(int a, int b);` |
| *(no lambda)* | `inline bool (*descending)(int, int) = [](int a, int b) { return a > b; };`<br>`int pick_by_policy(int a, int b) { return descending(a, b) ? a : b; }` |

## abicheck command

```bash
g++ -std=c++17 -shared -fPIC -g v1.cpp -o libfoo_v1.so
g++ -std=c++17 -shared -fPIC -g v2.cpp -o libfoo_v2.so
abicheck compare libfoo_v1.so libfoo_v2.so
```

## Expected abicheck finding

```text
Verdict: COMPATIBLE_WITH_RISK (exit 0)

Deployment Risk Changes:
- unnamed_type_in_public_abi: Unnamed type leaks into the public ABI:
  descending::{lambda(int, int)#1}::_FUN(int, int) (lambda closure) — its
  mangled name is compiler-ordering-fragile
- unnamed_type_in_public_abi: Unnamed type leaks into the public ABI:
  descending::{lambda(int, int)#1}::operator()(int, int) const (lambda
  closure) — its mangled name is compiler-ordering-fragile
- symbol_binding_became_unique: Symbol binding became GNU_UNIQUE: descending
  — can inhibit dlclose() in its link namespace

Additions:
- func_added: New public function: pick_by_policy
- var_added: New public variable: descending
```

## Minimum evidence

`min_evidence: L0` — the mangled name is parsed directly from the new
side's exported symbol table; abicheck recognizes the Itanium unnamed-type
tokens (`Ul...E_` for a lambda closure, `Ut..._` for an anonymous
struct/enum) without needing DWARF or headers. It is reported only for
symbols newly introduced this revision, so a pre-existing leak does not
spam every comparison.

## Why abicheck catches it

abicheck parses every newly-exported symbol's demangled name for an
Itanium closure-type or unnamed-type token. `descending`'s `_FUN` invoker
(and, at `-O0`, its separately-emitted `operator()`) both embed the
`Ul<signature>E_` token that names an anonymous lambda closure — no
developer chose this string, the compiler invented it, and abicheck flags
it as risk precisely because the token's stability across rebuilds is not
part of any ABI contract.

## Runtime failure demonstration

**Severity: informational — no observable effect on existing binaries.**

**Scenario:** an app that resolves symbols purely by name at runtime
(`dlopen`/`dlsym`), mirroring the fragile direct dependency the finding
warns about.

```bash
g++ -std=c++17 -shared -fPIC -g v1.cpp -o libv1.so
g++ -std=c++17 app.cpp -o app -ldl
./app
# → pick_larger(3, 7) = 7
# → direct lookup of _ZN10descendingMUliiE_4_FUNEii: not present in this
#   build (expected against v1; v2 introduces it)

# Swap in new library (no recompile)
g++ -std=c++17 -shared -fPIC -g v2.cpp -o libv1.so
./app
# → pick_larger(3, 7) = 7
# → direct lookup of _ZN10descendingMUliiE_4_FUNEii succeeded -- but do
#   not rely on this exact name surviving a rebuild.
```

The spelling is itself compiler-specific: GCC names the closure's static
invoker `_FUN` (`_ZN10descendingMUliiE_4_FUNEii`), Clang names it `__invoke`
(`_ZN10descendingMUliiE_8__invokeEii`). The app probes both, so the lookup is
exercised under either toolchain (it previously hard-coded the GCC name and
silently tested nothing under Clang); it fails (exit 1) only if the stable
wrapper stops working.

The stable wrapper (`pick_larger`) resolves identically in both builds and
the app never crashes; the raw closure symbol simply appears once v2
introduces it, and nothing in the Itanium ABI promises it will keep this
exact spelling across a future, unrelated rebuild.

## Safe redesign

Do not link directly against a mangled symbol containing `Ul...E_` /
`Ut..._` — always go through a named, stable wrapper. If a lambda-derived
type must be part of a stable ABI, give it a real name: assign it to a
named function object type, or wrap it in a named `struct` instead of
using it anonymously. Symbol-versioning / ABI-freeze tooling should treat
any newly-exported `Ul`/`Ut`-bearing symbol as informational noise to
exclude from a frozen export list, not as a promise to keep.

## Cross-tool comparison

```bash
abidw --out-file v1.xml libfoo_v1.so
abidw --out-file v2.xml libfoo_v2.so
abidiff v1.xml v2.xml
```

`abidiff`/`abidw` are not installed in this environment, so no output is
reproduced here.

## References

- [Itanium C++ ABI: closure types (`Ul...E`) and unnamed types (`Ut..._`)](https://itanium-cxx-abi.github.io/cxx-abi/abi.html#mangling-closure)
- Related cases: [case122_template_signature_uninstantiated](../case122_template_signature_uninstantiated/README.md)
