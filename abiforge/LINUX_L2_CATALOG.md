# Calibrating Linux x86-64 diagnostics with stripped ELF libraries

This audit uses the C and C++ kinds eligible for a stripped ELF and public
headers (B+H). The denominator is a **diagnostic catalog**. One named
experiment per kind cannot establish coverage over every C or C++ program,
all build options, or all production failures. SYCL and dependency-only
experiments need their own evidence and coverage accounting.

| Default impact | Obligations |
| --- | ---: |
| BREAKING | 99 |
| API_BREAK | 42 |
| COMPATIBLE_WITH_RISK | 78 |
| COMPATIBLE | 75 |
| Total | 294 |

## Running the audit

On Linux x86-64, install the package with `python -m pip install -e .` in a
virtual environment. Use GCC/G++, Clang/Clang++, binutils and the libstdc++
and libc++ development packages. The CastXML and Clang backends are measured
independently. The provider compiler may differ from the header frontend.

```sh
python -m abiforge.run.l2_catalog plan.json --mode plan --backend castxml
python -m abiforge.run.l2_catalog sample.json --mode sample --backend clang
python -m abiforge.run.l2_catalog extra.json --mode extended --backend castxml
for backend in castxml clang; do
  python -m abiforge.run.l2_catalog "$backend.json" --mode full \
    --backend "$backend" --require-libcxx
done
```

- `plan` checks membership, disjointness and operator expectations without
  building providers. Coverage credit remains zero.
- `sample` runs ten extension obligations on pull requests. It exercises
  compatible, risk and API findings, including paired source clients.
- `extended` evaluates the 195 additional obligations and leaves the 99
  BREAKING checklist entries marked `not-run`.
- `full` also replays the existing 99-obligation checklist and retains its
  exact payload checks, alternate diagnoses and dependency-closure distinction.
  Scheduled and manually dispatched CI runs use this mode.

The Linux L2 calibration workflow uploads a JSON report per backend. Native
builds live in a temporary directory. Set `--require-libcxx` to fail when the
libstdc++ to libc++ compiler probe is unavailable, as CI does.

## Evidence and accounting

The extension partitions the 195 obligations into four groups.

| Count | Evidence |
| ---: | --- |
| 168 | A registry edit independently requires the kind on this profile. A multi-kind choice alone is insufficient. |
| 3 | Explicit surface metrics on declaration growth, withdrawal or a new undocumented export. |
| 18 | C++20 public header changes with clients rebuilt against the old, new and private-control headers. |
| 6 | Named scope limits retained in the denominator with an individual reason. |

The first two groups share 158 operator experiments. Their default is
`-O2`. Stack protector removal, a new requirement on an older glibc version,
and a leaked standard-library instantiation use `-O0` to preserve the
trigger. All providers remain stripped. CET uses explicit on and off
baselines with the same other linker options, independent of the distribution
default. The scanner gets the public headers and binaries only. The consumer
oracle and rebuilds are independent checks.

Each row under `diagnostics` links by `case` to `experiments`, except when no
experiment is applicable. Read the target kind, subject, individual impact
and release verdict separately. Removing the last AVX2 variant promotes the
dispatch finding to BREAKING. A recommendation to bump the SONAME is itself
compatible even when the release breaks ABI. The control changes private
implementation while keeping the public header identical. A blocking
control or a finding on the same target fails the experiment. Known
background warnings about other subjects are retained in the report.

For each impact class, use only `matched` in the numerator for direct
diagnosis coverage. Report every other status separately.

| Status | Interpretation |
| --- | --- |
| `matched` | The designated diagnosis and subject passed the experiment and control. |
| `alternative` | A specific other diagnosis identified the same subject. See `observed`. |
| `missing` | The trial ran, but the designated diagnosis was absent. |
| `dependency-closure` | The result needed the dependency graph in addition to the library pair. |
| `scope-limit` | This experiment needs a different command mode, flags, private source, or installation context. |
| `not-run` | The selected mode omitted the experiment. |
| `unavailable` | The toolchain capability probe prevented execution. |
| `failed` | A build, client, oracle, subject, impact, evidence or control check failed. |

A green run can still contain explicitly recorded gaps. Current probes
separate absent body and template diagnoses from equivalent signals
such as `CONSTANT_CHANGED` on a changed public constexpr. A known missing
diagnosis is allowed only for its named trial and backend. Strengthen this
gate when the corresponding checker fix lands. An ordinary operator without
a direct match fails the run.

A generic consumer that sees no change cannot exclude a broken downstream
client. In the report, `classification: non-observable` refers to that
consumer. For the 18 additional public-header challenges,
`rebuilt_clients` records a compiler rejection or the program exit code on
each side. These establish source-level behavior. They provide no evidence
of failure of an existing executable. The audit measures paired controls on
this corpus and does not estimate a production false-positive rate.

### Public macro controls

Both backends must identify removal of `LIMIT` and its change from 4 to 8.
The C++20 client asserts the released value and must fail to rebuild against
each edit. A private implementation change must preserve compilation.
The companion C and C++ snapshot tests also cover an equivalent octal
spelling, a renamed include guard and a definition moved into an include.

L2 checks uppercase object-like names beginning with a letter in one
declared public header. It accepts unsuffixed integer literals up to 32767
(the portable positive range of `int`), including zero, hexadecimal, octal
and parentheses. A different frontend, header basename or external macro
stream prevents a comparison. Unsupported replacements block removal
inference. Re-dump both sides to supply the optional inventory.
These are API findings. They cannot establish binary incompatibility.

### Negative control for an uninstantiated template

A missing template key alone cannot establish removal. The
`UNINSTANTIATED_TEMPLATE_REMOVED` trial starts with a public C++20 header
containing `template<class T> int plus(T x){return x+1;}`. Keep the exported
C anchor unchanged and compare two possible upgrades.

| Upgrade to the public header | Client compiling `return plus(2)-3;` |
| --- | --- |
| Delete the template | GCC 14 rejects the call |
| Replace it with `#include "impl/detail.hpp"` where that file defines `int plus(auto x){return x+1;}` | GCC 14 accepts the call |

With a stripped provider compiled using `-std=c++20 -O2 -g0 -s`, CastXML
0.8.0 with Clang enrichment exposed the same relevant evidence for both
upgrades. There was no function or surface graph node for `plus`, and
the template defaults and constraint maps agreed. A successful graph pass
does not guarantee a complete inventory of public function templates.

Use both upgrades when testing a removal rule. Require evidence that the
two scans covered comparable public declarations, including transitively
included headers and using-declarations. Until that evidence exists, keep
the CastXML miss visible. This control is a separate manual experiment
and adds no credit to the catalog.
