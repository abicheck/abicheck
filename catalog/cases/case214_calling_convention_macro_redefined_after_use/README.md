# Case 214: Convention Macro Redefined After Use (Negative Control)

**Category:** Calling Convention | **Verdict:** 🟠 API_BREAK

## Verdict and consumer impact

Negative control for
[`case212`](../case212_calling_convention_macro_undefined_after_use/README.md).
`vector_dot` is declared through `MATHLIB_CALL = __attribute__((ms_abi))` in
both versions. After the declaration the header `#undef`s and redefines
`MATHLIB_CALL` for later use, and only that later definition differs
(`sysv_abi` in v1, `ms_abi` in v2). Both libraries are `ms_abi`, so an old
consumer works against either: there is no binary break.

The later definition is what every file that includes the header sees. A client
that writes `MATHLIB_CALL` on its own functions (a callback, say) gets the
System V convention from v1 and the Microsoft one from v2 when it is recompiled.
That is a source-level break, `public_macro_value_changed`, about the macro and
not about `vector_dot`.

A reader that uses the final macro table expands the *later* definition into
the earlier declaration and reports a false `calling_convention_changed`;
the 2026-10-11 re-audit saw exactly that on the CastXML lane.

## Old/new diff

| v1.h | v2.h |
|---|---|
| `#define MATHLIB_CALL __attribute__((ms_abi))` | same |
| `MATHLIB_CALL double vector_dot(...);` | same |
| `#undef MATHLIB_CALL` / `#define MATHLIB_CALL __attribute__((sysv_abi))` | `#undef MATHLIB_CALL` / `#define MATHLIB_CALL __attribute__((ms_abi))` |

## abicheck command

```bash
gcc -shared -fPIC -g v1.c -o libv1.so
gcc -shared -fPIC -g v2.c -o libv2.so
for v in v1 v2; do
  mkdir -p $v && cp $v.c $v.h $v/
  echo "[{\"directory\": \"$PWD/$v\", \"command\": \"gcc -fPIC -c $v.c\", \"file\": \"$v.c\"}]" \
    > $v/compile_commands.json
done
abicheck compare libv1.so libv2.so -H old=v1/v1.h -H new=v2/v2.h \
  --sources old=v1 --sources new=v2 \
  --build-info old=v1/compile_commands.json --build-info new=v2/compile_commands.json
```

## Expected abicheck finding

```text
Verdict: API_BREAK (exit 2)
  public_macro_value_changed: MATHLIB_CALL
  (no calling_convention_changed, no func_return_changed)
```

Same result with the CastXML and the Clang header backend
(`ABICHECK_AST_FRONTEND=castxml|clang`).

## Minimum evidence

`L4` (source replay) for the macro. From binaries and headers alone (`L0`-`L2`)
abicheck reports NO_CHANGE: those scans compare the macros of two headers only
when both have one name, and these are `v1.h` and `v2.h`. The `calling_convention_changed` control needs `L2`, where
conventions are read from headers.

## Why abicheck catches it

Each declaration is read from its own preprocessed line, so a definition that
comes after it cannot change it, exactly as for the compiler.

## Runtime failure demonstration

```bash
gcc app.c -L. -l:libv1.so -Wl,-rpath,. -lm -o app && ./app   # 32.0, exit 0
cp libv2.so libv1.so && ./app                                 # 32.0, exit 0
```

## Safe redesign

Leave the published value of a convention macro alone, or `#undef` it before the
header ends so that clients never see the later definition. Give a new convention
a new macro name.
