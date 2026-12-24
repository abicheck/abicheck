# Case 122: Uninstantiated Template Signature Change

**Category:** Modern C/C++ Contract | **Verdict:** 🟠 API_BREAK

## Verdict and consumer impact

`clamp<T>`'s parameter types change from `int, int` to `long, long` between
v1 and v2. The library ships `clamp` header-only and instantiates nothing —
it exports only an ordinary `library_version()` function — so the `.so` is
unchanged where `clamp` is concerned, and nothing already linked against the
library breaks. The break is in consumer source: `consumer_address.cpp` binds
`&clamp<int>` to `int (*)(int, int, int)`, which compiles against `v1.h` and is
rejected against `v2.h`. A plain call `clamp<int>(5, 0, 10)` compiles against
both. The canonical verdict is therefore `API_BREAK`, not a binary break.

## Old/new diff

| v1.h | v2.h |
|------|------|
| `template <typename T> T clamp(T value, int lo, int hi);` | `template <typename T> T clamp(T value, long lo, long hi);` |

## abicheck command

The public headers are enough:

```bash
g++ -shared -fPIC -g v1.cpp -o libtpl_v1.so
g++ -shared -fPIC -g v2.cpp -o libtpl_v2.so
abicheck compare libtpl_v1.so libtpl_v2.so --header old=v1.h --header new=v2.h
# → API_BREAK (exit 2)
```

The castxml and clang header frontends give the same answer.

## Expected abicheck finding

```text
Compatibility: API_BREAK (exit 2)

- header_only_function_params_changed: clamp
  type-param-0 clamp(type-param-0, int, int)
  -> type-param-0 clamp(type-param-0, long, long)
```

## Minimum evidence

`min_evidence: L2`. The binary never instantiates `clamp`, so L0 and L1 have
nothing to compare. The public headers declare the template, and abicheck reads
that declaration with either header frontend. CastXML's own output omits
uninstantiated templates; abicheck reads them from Clang's AST of the same
headers. L4 source replay reports the same finding.

## Why abicheck catches it

The header extraction records each template's parameter list and return type as
written, with template parameters numbered by position. The comparison
(`abicheck/compare/source_names.py`) reports a parameter list that differs and
ignores a template parameter that is only renamed. A body-only edit is a
different finding, `template_body_changed` (a RISK), and needs L4.

## Runtime failure demonstration

**Severity: source-level, not a runtime crash.** Nothing in the shipped
`.so` changes, so there is no "swap the library, watch it crash" scenario
here — the break lives entirely in what a *consumer* compiles against.
`app.cpp` instantiates `clamp<int>(5, 0, 10)` itself; compiling it against
each header shows the mangled symbol the consumer's own object file gets:

```bash
g++ -std=c++17 -c app.cpp -I. -o app_v1.o          # includes v1.h
g++ -std=c++17 -DUSE_V2 -c app.cpp -I. -o app_v2.o  # includes v2.h
nm app_v1.o | grep clamp
# → W _Z5clampIiET_S0_ii    (int, int)
nm app_v2.o | grep clamp
# → W _Z5clampIiET_S0_ll    (long, long)
```

Each consumer object is only ever paired with the header it was compiled
against, so both link and run fine on their own:

```bash
g++ -std=c++17 app.cpp -I. -L. -ltpl -Wl,-rpath,. -o app          # v1.h
./app
# → 5 1
g++ -std=c++17 -DUSE_V2 app.cpp -I. -L. -ltpl -Wl,-rpath,. -o app  # v2.h
./app
# → 5 1
```

The problem isn't a runtime mismatch between an old consumer and a new
library — it's that a consumer's *existing source*, unchanged, silently
resolves against a different template signature (and produces a differently
mangled symbol) the next time it's recompiled against updated headers,
which can surface as overload-resolution or linker surprises elsewhere in a
larger codebase.

## Safe redesign

For ABI-sensitive templates, ship explicit instantiations (`template class
Foo<int>;` or `template T clamp<int>(T, int, int);`) so the instantiation
becomes a real symbol abicheck can track at L0/L1 like any other function
(see `case17_template_abi`), or pass the public headers to `abicheck compare`, since the binary alone cannot
show this class of change.

**Real-world example:** header-only template libraries (much of the C++
standard library's own design, or libraries like Eigen/fmt) routinely change
template internals between releases; this case is why "the binary didn't
change" is not sufficient evidence that a template-heavy library's ABI
contract with source consumers is stable.

## Cross-tool comparison

`abidw`/`abidiff`/`abi-compliance-checker` were not run for this case. They
work from compiled binaries or castxml-derived header ASTs, and neither holds
an uninstantiated template, so they are not expected to report this change.

## Reference label (updated 2026-12)

This case was once labelled `COMPATIBLE_WITH_RISK` (`template_body_changed`).
The consumer witness above contradicts that label, so it is `API_BREAK`. Until
2026-12 the default castxml frontend missed the change.
