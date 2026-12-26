---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# abiforge: SYCL coverage

The `sycl` scope bucket includes every SYCL-specific `ChangeKind`.
The [edit corpus ledger](../testing.md#generated-abi-edit-corpus-coverage)
separates operator expectations from gaps. The remaining gaps include
kernel device resource increases and SPIR-V built-in storage class changes
or unverifiable storage classes.

Step 4 runs icpx builds on OpenCL CPU through `run/sycl_dpcpp.py`.
Step 2 selects the toolchain through `run/sycl_toolchains.py` and
`ABICHECK_SYCL_TOOLCHAIN`. The DPC++ edits use icpx, and the AdaptiveCpp
edits in `run/sycl_acpp.py` use acpp. Tests carry the `sycl` marker.
The `verified_floor["sycl"]` entry includes both SYCL-specific kinds and
generic C++ and source findings exercised by SYCL clients.
`scripts/run_sycl_lane.py` fails CI when coverage drops below this floor.

The [integrated SYCL profile](abiforge-compatibility-basis.md#sycl-profile)
separates operation inventory, host-generated controls and device execution.

## Goal: the whole SYCL surface

**For every way a public host interface can hold a SYCL type, and every change
of that type, the generator builds the change, a Lean model predicts what a
client meets, and the checker reports it.** The most used types come first.

The space is closed, so the goal is a percentage. `abiforge/model/sycl_space.py`
enumerates it: 33 families of SYCL 2020 and DPC++ extension types, 23 positions,
every ordered pair of a family's types in each position, and every ordered pair
of six ways to pass a parameter. That is 40,990 cells.

- **Families.** 18 families cover the runtime classes, data containers and
  accessors. `abiforge/model/sycl_wider_families.py` adds 15 that hold the
  changes real libraries make: raw memory to `std::span` or a vector, ownership
  wrappers, completion (`event` to `future` or `void`), command groups and
  handlers, selectors, errors, properties, reduction operators, information
  descriptors, bindless images, graphs, annotated pointers, work-group memory
  and joint matrices.
- **Positions.** A parameter, a constructor, method, const method or virtual
  method parameter, an operator, a callback and a template argument; a result by
  value, reference or pointer, and a conversion operator; a field, a pointer
  field, an array field, a field next to a bit-field and a base; a variable, a
  static member, an alias, an inline function, a member of an explicit template
  instance and a function object.

A cell counts when three independent answers agree:

1. **The compiler.** `abiforge/run/sycl_host_slots.py` builds both sides and
   reads the exported symbols, the type identity, each layout, the tail padding
   and how a result is returned. The default
   build uses the declarations in `abiforge/fixtures/sycl_decls`, so every pull
   request can run it without an SDK. `--sdk icpx` proves that DPC++ gives the
   same symbols and facts for each cell, sizes included.
2. **The model.** `formal/lean/AbiLean/SyclHostSlots.lean` states which spellings
   name one type and what each position does with a changed type. It proves that
   a respelling changes nothing in any position, that an encoded position breaks
   exactly when the type changes, and that no position hides a changed type.
   The impact follows from six facts about the two types: one type, one size and
   alignment, one tail padding, one way to return a value, an implicit
   conversion, and one ABI tag. The compiler refuted the first model of the last
   fact: libstdc++ puts the `cxx11` tag in the name of a function or variable
   whose type is `std::string`, so `error f()` to `std::string f()` removes the
   old export although no mangled name encodes a result.
3. **The checker**, with the CastXML and with the Clang header parser.

| Part | Measure | Test |
|---|---|---|
| Generator | cells built, equal to the SDK (`sdk`) | `test_the_declarations_match_the_sdk` |
| Lean | cells the model enumerates; none contradicted by a compiler | `tests/test_sycl_lean_models.py` |
| Checker | cells where the report agrees (`castxml`, `clang`) | `tests/test_sycl_surface_goal.py` |

"Use" is the part of the SYCL parameters that a family fills in the exported
functions of oneMKL, oneDAL and dpctl, with equal weight for each library
(`abiforge/run/sycl_surface_census.py`). Header-only libraries export nothing,
so the measure does not see them.

| Family | Use | Cells | sdk | castxml | clang |
|---|---:|---:|---:|---:|---:|
| runtime | 41.5% | 4164 | 4164 | 4164 | 4164 |
| enumeration | 18.1% | 5310 | 5310 | 5310 | 5310 |
| usm | 17.0% | 954 | 954 | 954 | 954 |
| dependencies | 14.9% | 490 | 490 | 490 | 490 |
| buffer | 5.9% | 996 | 996 | 996 | 996 |
| element | 1.3% | 476 | 476 | 476 | 476 |
| span | 1.2% | 306 | 306 | 306 | 306 |
| index | 0.0% | 4190 | 4190 | 4190 | 4190 |
| accessor | 0.0% | 1686 | 1686 | 1686 | 1686 |
| command_group | 0.0% | 710 | 710 | 710 | 710 |
| multi_ptr | 0.0% | 996 | 996 | 996 | 996 |
| allocator | 0.0% | 306 | 306 | 306 | 306 |
| annotated | 0.0% | 690 | 690 | 690 | 690 |
| atomic_ref | 0.0% | 490 | 490 | 490 | 490 |
| bindless | 0.0% | 1318 | 1318 | 1318 | 1318 |
| bundle | 0.0% | 490 | 490 | 490 | 490 |
| completion | 0.0% | 1318 | 1318 | 1318 | 1318 |
| container | 0.0% | 1686 | 1686 | 1686 | 1686 |
| device_data | 0.0% | 276 | 276 | 276 | 276 |
| error | 0.0% | 710 | 710 | 710 | 710 |
| graph | 0.0% | 984 | 984 | 984 | 984 |
| host_accessor | 0.0% | 490 | 490 | 490 | 490 |
| image | 0.0% | 1686 | 1686 | 1686 | 1686 |
| info | 0.0% | 1282 | 1282 | 1282 | 1282 |
| local_accessor | 0.0% | 490 | 490 | 490 | 490 |
| matrix | 0.0% | 974 | 974 | 974 | 974 |
| memory | 0.0% | 1656 | 1656 | 1656 | 1656 |
| ownership | 0.0% | 710 | 710 | 710 | 710 |
| property | 0.0% | 996 | 996 | 996 | 996 |
| reduction_operator | 0.0% | 996 | 996 | 996 | 996 |
| selector | 0.0% | 482 | 482 | 482 | 482 |
| vector | 0.0% | 1686 | 1686 | 1686 | 1686 |
| work_group_memory | 0.0% | 996 | 996 | 996 | 996 |
| **All** | 100% | 40990 | 100.00% (100.00% by use) | 100.00% (100.00% by use) | 100.00% (100.00% by use) |

Covered cells whose report is more severe than the least that the model proves: 13666 (castxml), 13918 (clang).

No cell is a recorded exception. A slot that no mangled name encodes is compared
by the canonical type that both header parsers record for it, so a respelling
through an alias or a default template argument is no change.

A report that is stricter than the model still counts as covered, so 100% does
not mean that every severity is the least one. The line under the table counts
these cells. They are in slots that no mangled name encodes: a variable, field,
base, result or alias that changes to another type of the same layout. The model
says that new client code does not compile. abicheck says that the ABI breaks,
because an old client reads the same bytes as another type.

The model's slot types stand for one way to use them: the variable is a pointer
(`extern T *slot;`), and a changed virtual method breaks the clients whose
classes inherit it, not an ordinary virtual call.

Launch requirements have their own closed space. `AbiLean/SyclLaunch.lean`
proves that a client breaks exactly when an aspect is added, or a work-group or
sub-group size is required that the old kernel did not require. The checker
agrees on all 3,600 pairs of 60 requirement states.

What the goal does not cover:

- A changed enumerator value or default argument. It keeps the type, so it is not
  a pair of types. The C++ seeds generate it.
- The object that `sycl::reduction` returns. Its type has no name, so a header
  cannot declare it. The function objects that it takes are covered.
- `sycl::device_selector`, an abstract class that SYCL 2020 deprecates, and
  `annotated_arg`, which DPC++ 2026.2 does not provide.
- Class conversions. A new type can convert implicitly to the old one, such as
  `range<1>` to `size_t`. The model calls the change a source break.
- Edits of the declaration around a type. They have
  [a goal of their own](#goal-every-edit-of-a-queue-based-function).
- Kernel argument layouts, images, specialization constants and device globals.
  They have [their own goal](#goal-the-device-interface).
- AdaptiveCpp's own layouts. The sizes in the model are those of DPC++.

Regenerate the record with `python -m abiforge.run.sycl_host_slots OUT --write`,
once for each `--backend` and once with `--sdk icpx`, and the table with
`python -m abiforge.model.sycl_goal`.

## Goal: the device interface

A SYCL library has a second interface: kernels that a client launches by name,
specialization constants and device globals that it sets, device functions that its
kernels call, and one image for each kind of device. The goal is the same as above,
on a closed space of its own. `abiforge/model/sycl_device_space.py` lists the states
of seven families, and a cell is an ordered pair of states: 12,918 cells.

`formal/lean/AbiLean/SyclDeviceInterface.lean` states what the runtime does and
proves who breaks:

- A client that launches a kernel by its name breaks exactly when the new kernel has
  fewer arguments, or reads an argument that the client does not give or gives with
  another type. An argument that the kernel never reads does not count, because the
  compiler removes it and the runtime skips its value.
- A client that sets a constant breaks exactly when the members change, also when the
  size stays. A client that does not set it sees only a new default.
- An application that only calls the host API does not notice any of these: the
  library launches its own kernels. It breaks when a device target is removed or a
  kernel needs a new aspect.
- An image records less than the header. It has no type for an argument that the old
  kernel did not read, and no name or type for a member of a constant. The model
  proves which breaks this hides (`hidden`), and that the header shows each of them.

The lanes of `abiforge/run/sycl_device_cells.py`:

- `binary`: a C compiler builds each state from its stated facts
  (`abiforge/model/sycl_device_image.py`), so every pull request can run it. The
  checker gets no headers. A hidden break does not count as covered.
- `headers`: the same libraries with their headers, on the 919 cells where the
  library shows no break: 408 hidden ones, and 511 where nothing breaks.
- `sdk`: DPC++ builds the states. Its property files, read as text, and
  `llvm-spirv --to-text` must give the stated facts. The checker is then judged on
  the DPC++ libraries. The open DPC++ package cannot build the `spir64_gen` and
  `nvptx64` images, so their cells do not count.

| Family | Cells | binary | headers | sdk |
|---|---:|---:|---:|---:|
| arguments | 5256 | 5040 | 370 | 5040 |
| names | 132 | 132 | 69 | 132 |
| images | 870 | 870 | 0 | 30 |
| launch | 5112 | 5112 | 228 | 5112 |
| constant | 1056 | 864 | 224 | 864 |
| function | 420 | 420 | 20 | 420 |
| global | 72 | 72 | 8 | 72 |
| **All** | 12918 | 12510 (96.84%) | 919 (7.11%) | 11670 (90.33%) |

The `headers` lane needs only the 919 cells that the library does not decide. It
reports each of the 408 breaks that `binary` hides, so the two lanes together cover
all 12,918 cells. In `sdk`, 840 cells of `images` need another vendor's compiler and
408 are the same hidden breaks.

`python -m abiforge.run.sycl_device_clients OUT` runs frozen clients on the OpenCL
CPU device and compares each run with the model. It covers the host client, kernel
names, kernel arguments and constants. Device globals, device functions and launch
requirements have their frozen clients in `run/sycl_dpcpp.py` and
`run/sycl_device_functions.py`.

Regenerate the record with `python -m abiforge.run.sycl_device_cells OUT --sdk icpx
--write`, and the table with `python -m abiforge.model.sycl_device_goal`.

## Goal: every edit of a queue-based function

**For every edit of a function that takes a queue, a Lean model predicts which
built clients still run and which client sources still compile, real clients
confirm it, and the checker reports the worst of it.**

The first goal changes a type in a slot. This one changes the declaration around
it. `abiforge/model/sycl_evolution.py` crosses eight kinds of function (free,
method, static, constructor, virtual, template, header-only and a C wrapper) with
the edits that each kind allows: a parameter added, dropped, moved or swapped,
overloads and defaults added or removed, qualifiers, attributes, linkage and the
versioned namespace. That is 328 cells. A cell has a client for each way to use
the function that the edit can tell apart, such as a call, a call with braces, a
kept function address or a class that overrides it: 1,099 clients.

1. **The clients.** `abiforge/run/sycl_evolution.py` compiles each client against
   the old header and runs it with the new library, then compiles the same source
   against the new header and runs it again. The library reports which argument
   values arrived. `clients` uses g++ and the declarations in
   `abiforge/fixtures/sycl_decls`; `sdk` uses DPC++ with its headers and runtime.
2. **The model.** `formal/lean/AbiLean/SyclEvolution.lean` places the arguments in
   x86-64 registers, encodes the names and resolves the overloads.
3. **The checker**, on stripped libraries, with the CastXML and with the Clang
   header parser. A report below the worst client hides a break. A report above it
   is a false positive, except a warning where nothing breaks.

`clients` and `sdk` count clients. `castxml` and `clang` count cells.

| Function | Cells | Clients | clients | sdk | castxml | clang |
|---|---:|---:|---:|---:|---:|---:|
| free | 43 | 138 | 138 | 138 | 43 | 43 |
| method | 45 | 144 | 144 | 144 | 45 | 45 |
| static | 43 | 138 | 138 | 138 | 43 | 43 |
| constructor | 41 | 90 | 90 | 90 | 41 | 41 |
| virtual | 45 | 234 | 234 | 234 | 45 | 45 |
| template | 43 | 138 | 138 | 138 | 43 | 43 |
| header_only | 40 | 129 | 129 | 129 | 40 | 40 |
| c_linkage | 28 | 88 | 88 | 88 | 28 | 28 |
| **All** | 328 | 1099 | 100.00% | 100.00% | 100.00% | 100.00% |

What this goal does not cover: 32-bit and non-Itanium ABIs, arguments passed on
the stack, clients built with optimization, and two edits at once.

Regenerate the record with `python -m abiforge.run.sycl_evolution OUT --write`,
alone, with `--compiler icpx` and with each `--backend`.

## Where coverage stands

| Kind | Generator | Ledger |
|---|---|---|
| `SYCL_IMAGE_TARGET_REMOVED`, `SYCL_IMAGE_PACKAGING_CHANGED`, `SYCL_IMAGE_COVERAGE_UNKNOWN` | `operators/sycl.py` on `c_elf` (`elf.sycl`). DPC++ verifies target removal and compression on linked shared libraries and coverage loss in a compiled relocatable object with a damaged offload container | covered |
| `SYCL_PLUGIN_ADDED`, `SYCL_PLUGIN_REMOVED`, `SYCL_PI_ENTRYPOINT_ADDED`, `SYCL_PI_ENTRYPOINT_REMOVED`, `SYCL_PI_VERSION_CHANGED`, `SYCL_PLUGIN_SEARCH_PATH_CHANGED`, `SYCL_IMPLEMENTATION_CHANGED` | `operators/sycl.py` on the gated `c_sycl_rt` seed (`build.siblings`: `libsycl.so`/`libacpp-rt.so` and `libpi_*.so` built beside the library, a `sycl/` directory). `run/sycl_plugins.py` also verifies inventory and search-path changes with real DPC++ Level Zero UR adapters | covered |
| `SYCL_RUNTIME_VERSION_CHANGED`, `SYCL_BACKEND_DRIVER_REQ_CHANGED` | `operators/sycl.py` on `c_sycl_rt`: the runtime's versioned file (`libsycl.so.9.0.0`) and the driver SONAME the plugin `dlopen`s (`libOpenCL.so.1`), read by `abicheck/extract/sycl_runtime_versions.py` | covered |
| `SYCL_KERNEL_ASPECT_REQUIRED`, `SYCL_KERNEL_LAUNCH_SIZE_REQUIRED`, `SYCL_KERNEL_REMOVED`, `SYCL_DEVICE_GLOBAL_SIZE_CHANGED`, `SYCL_SPEC_CONSTANT_SIZE_CHANGED`, `SYCL_SPEC_CONSTANT_REMOVED`, `SYCL_SPEC_CONSTANT_DEFAULT_CHANGED`, `SYCL_DEVICE_EXPORT_REMOVED` | `operators/sycl.py` on `c_elf` (`elf.sycl_props`: DPC++ property sets) | covered |
| `SYCL_KERNEL_ARGUMENT_ABI_CHANGED` | `run/sycl_dpcpp.py` verifies OpenCL CPU launches and native PVC and BMG widths. `run/sycl_cuda.py` checks CUBIN parameter layouts with NVIDIA's `cuobjdump` | covered |
| `SYCL_DEVICE_FUNCTION_ABI_CHANGED` | `run/sycl_device_functions.py` verifies registered SPIR-V function replacements against a frozen OpenCL CPU client. `run/sycl_mixed_opencl.py` detects loss of a compatible provider when a kernel changes from a local definition to an import | covered |
| `SYCL_OVERLOAD_SET_REMOVED` | `operators/sycl.py` on the gated `cxx_sycl` seed (each entry point has a host and a `sycl::queue&` overload; the queue type is only declared, so g++ and clang build it); `run/onedal_sycl.py` checks the same on oneDAL with icpx | covered |

The siblings are plain C shared objects: they model the runtime inventory a
dump reads, not device execution. The `c_sycl_rt` operators found a checker
false positive, fixed with them: plugin search paths were compared as
absolute paths, so two runtime trees under different roots read as
`SYCL_PLUGIN_SEARCH_PATH_CHANGED`. They are now compared relative to each
side's library directory (`abicheck/diff_sycl.py`).

The indexed payload campaign runs with
`python -m abiforge.run.sycl_images OUT`. It generates plain and compressed
SPIR-V images with several payloads in one ELF section, using the supplied
entry-point names as ground truth. It checks removals, unchanged images and
truncated image coverage through the public comparison command.

Run `python -m abiforge.run.header_coverage OUT --dpcpp /path/to/icpx`
to measure and compare a record under ordinary Clang and both DPC++
frontend contexts. The generated edit changes only the device declaration.
The campaign checks the serialized sizes and alignments, the findings for
the device edit, and unchanged comparisons in each context.

## The space: standards and constructs

Reference documents include Khronos SYCL 2020 revision 13, the Itanium C++
ABI (the host side is ordinary C++), SPIR-V, the DPC++ offload-bundle /
device-image packaging, the Unified Runtime (formerly PI) adapter ABI, the
`sycl_ext_oneapi_*` extensions, and AdaptiveCpp as a second implementation.

Each row is an ABI boundary. "Kind" names the `ChangeKind` that reports an
edit there; **none** marks a catalog gap (no kind exists).

| Surface | Constructs | Edit that breaks a consumer | Kind |
|---|---|---|---|
| Host library interface | `sycl::queue&`, `device`, `context`, `event`, `buffer`/`accessor`, USM pointers, `property_list` in public signatures; overloads under `#ifdef SYCL_LANGUAGE_VERSION` | overload removed or changed | `SYCL_OVERLOAD_SET_REMOVED`, generic function kinds |
| Runtime library | `libsycl.so.N` SONAME, runtime version | SONAME bump, version change | `SYCL_RUNTIME_VERSION_CHANGED` (versioned file), `SYCL_IMPLEMENTATION_CHANGED` |
| Cross-module device code | `SYCL_EXTERNAL` functions and SPIR-V linkage from OpenCL C | export removed, device signature change, or imported function without a replacement definition | `SYCL_DEVICE_EXPORT_REMOVED` uses `SYCL/exported symbols` and reachable SPIR-V linkage. A signature change can also carry the host `func_params_changed` (`run/sycl_dpcpp.py` `device_export_signature_changed`) |
| Device globals | `device_global<T>` | type change (size) | `SYCL_DEVICE_GLOBAL_SIZE_CHANGED`; removal: host `var_removed` |
| Specialization constants | `specialization_id<T>` | type (size) change, removal, default change | `SYCL_SPEC_CONSTANT_SIZE_CHANGED`, `SYCL_SPEC_CONSTANT_REMOVED`, `SYCL_SPEC_CONSTANT_DEFAULT_CHANGED` |
| Kernel arguments | named kernels, scalar captures, by-value device-copyable structs | changed argument representation at a named device entry point | `SYCL_KERNEL_ARGUMENT_ABI_CHANGED` for DPC++ OpenCL SPIR-V, Intel CPU AOT, Intel GPU Zebin and NVIDIA cubins on x86-64 ELF. The selected header context can also yield generic L2 layout findings. |
| Device images | `-fsycl-targets` (spir64, spir64_gen AOT, nvptx64, amdgcn) | target removed, packaging changed | `SYCL_IMAGE_TARGET_REMOVED`, `SYCL_IMAGE_PACKAGING_CHANGED`, `SYCL_IMAGE_COVERAGE_UNKNOWN` |
| Kernel identity | kernel names (`-fsycl-unnamed-lambda`), `kernel_id`, `kernel_bundle` | kernel removed or renamed | `SYCL_KERNEL_REMOVED`, including kernels with no arguments from DPC++ registration |
| Kernel requirements | `[[sycl::device_has]]`/aspects, `reqd_work_group_size`, `reqd_sub_group_size`, kernel properties | requirement added, required work-group dimensions changed | `SYCL_KERNEL_ASPECT_REQUIRED`, `SYCL_KERNEL_LAUNCH_SIZE_REQUIRED` |
| Adapters | PI/UR entry points, interface version, search paths, driver requirement | entry point removed, version bump | `SYCL_PI_*`, `SYCL_PLUGIN_*`, `SYCL_BACKEND_DRIVER_REQ_CHANGED` |
| Interop | `get_native<backend>`, `backend` enum | native type change | the handle type is in the public signature: `func_return_changed` / `func_params_changed` (`run/sycl_dpcpp.py` `interop_native_type_changed`); a `get_native` use inside an inline header function is API, not ABI |

The header-only campaign in `abiforge/run/sycl_headers.py` compiles real
SYCL 2020 clients before and after changes to reductions, group algorithms,
and event-dependent USM operations. Both headers describe the same binary.
The checker judges these edits at L2 using the existing C++ findings
`header_only_function_params_changed` and `inline_function_removed`.
The device-only group algorithm case exercises the device header projection
and checks that the host projection stays clean.
The hierarchical work-item campaign changes the element type of
`private_memory<T, 1>` in a public inline helper. DPC++ and AdaptiveCpp
reject the old client and accept the adapted client, which uses two
`parallel_for_work_item` phases in a `parallel_for_work_group` kernel.
Khronos CTS `9cdbac28` passes all eight hierarchical cases on DPC++ OpenCL
CPU. AdaptiveCpp OpenMP passes the private-memory case and six others.
Its non-uniform local range case fails the output check for the second
global item in one dimension.
The `multi_ptr` case changes the parameter's address space from global to
local. DPC++ rejects the old client against the edited header and compiles
the client adapted to the local accessor. The checker reports `API_BREAK`
and retains the old and new template arguments in the finding. The
provider's export table confirms the declaration is header-only in both
versions.
A second `multi_ptr` case changes the return type from global to generic
address space. The old client checks the return type in a kernel, and DPC++
accepts it after the expected type is updated. The checker retains the
function return and template argument findings and grades both `API_BREAK`
for an inline nonvirtual declaration whose absence from both libraries'
export tables is confirmed.

Changing a public global `multi_ptr` result from `T` to `const T` withdraws
write access from the kernel client. DPC++ and AdaptiveCpp reject the write
and accept the adapted read. Stored header comparisons give
`FUNC_RETURN_CHANGED` and `TEMPLATE_RETURN_TYPE_CHANGED` for the edited
template. Spelling the same qualifier as `T const` preserves the result.

SYCL 2020 requires `address_space_cast` to return `nullptr` when a generic
pointer's runtime storage is incompatible with the requested address space.
With a runtime choice between global and local storage, a probe observed
non-null pointers for both incompatible casts on DPC++ OpenCL CPU and
AdaptiveCpp OpenMP. The compatible casts read the expected values.

The generic narrowing case changes a public template's return from global
to local storage. DPC++ and AdaptiveCpp reject the old client and accept
the adapted client. The clients assign an undecorated pointer to a decorated
generic pointer, then explicitly narrow it back to the original address
space. A DPC++ OpenCL CPU campaign runs the round trip for global, local, and
private storage. The frozen client keeps the global default, and the rebuilt
client uses the local default. The checker reports the enum-valued default
change and preserves a compatible ABI verdict. Khronos CTS at `9cdbac28`
passes the implicit and explicit core conversion cases with 2,080 assertions
each on DPC++ with OpenCL CPU and on AdaptiveCpp with OpenMP. The AdaptiveCpp
CTS configuration disables the OpenCL interop tests.

DPC++ and AdaptiveCpp reject the old
`atomic_ref` argument type after a change to its default order, default
scope, or address space. Both accept a client using the updated
specialization. The header campaign also checks withdrawal of the explicit
scope passed to `atomic_fence` and the separate failure order passed to
`compare_exchange_strong`. The adapted clients still call the SYCL APIs.

The L4 campaign in `abiforge/run/sycl_source.py` replays a real DPC++
compile database and compares saved snapshots. A compiler oracle checks
inline bodies and macro values in both contexts. The campaign covers
host-only edits, device-only edits, edits to the same names in both
contexts, and an unchanged control. The device-only edit uses the new
offload driver, `-fsycl-targets=spir64`, and `-sycl-std=2020`.
The CPU AOT cases use `spir64_x86_64` alone and alongside `spir64` under
both offload drivers. The compile oracle distinguishes the CPU
frontend from the generic frontend and checks the predefines of the
original target list.
The Intel GPU case builds a library for PVC and BMG with the offline
`ocloc` compiler. It changes the PVC header branch and checks that the
checker attributes both findings to PVC even though BMG shares the triple.

The forwarded CPU macro case uses `-Xsycl-target-frontend` in the compile
database. DPC++ checks that the CPU AOT frontend sees its own macro and
that host and generic SPIR-V still see their original preprocessor contexts.
AbiForge verifies that both the macro and inline body changes are attributed
to CPU AOT after snapshot reload. A macro defined globally and through the
wrapper also checks that replay honors the recorded option order.

A separate DPC++ campaign compares a true removal from the SPIR64 public
source surface with a partially recovered AST from an archived translation
unit. Both comparisons preserve the observed device macro change. The
checker reports the inline-function removal when collection completes and
reports incomplete device source evidence when the AST cannot establish
absence. The incomplete replay also lowers source-to-binary mapping
coverage. The checker preserves the export and withholds mapping-loss
findings for the unparsed translation unit. Both comparisons reload the
evidence from saved snapshots.
The L4 coverage row names incomplete or unavailable device projections
even when host replay completes. Device-side default argument changes keep
their target identity when a header-tier comparison reports a change to
the same overload on the host.
Malformed stored device projections report unavailable coverage for the
affected target. Host facts and readable sibling device projections continue
through the comparison.

The Khronos SYCL CTS at `9cdbac28` passed the `kernel`, `kernel_args`,
`is_device_copyable`, `address_space`, `atomic_fence`, and `multi_ptr`
categories on DPC++ 2026.2 with OpenCL CPU and extended type coverage
configured. The `device info` and `context info` cases exercised the
atomic capability queries on the same CPU. The focused core `atomic_ref` compare-exchange case passed
31,104 assertions on the same toolchain. The CTS checks toolchain behavior.
AbiForge checks compatibility across edits.

The Khronos device suite passed three of four cases on DPC++ 2026.2 with
OpenCL CPU. Its common reference semantics case found a potentially throwing
move constructor for `sycl::device`. A standalone traits probe found the same
for DPC++ `sycl::buffer<int, 1>` and found potentially throwing move construction
and assignment for AdaptiveCpp `sycl::queue`. The `sycl::kernel_id` compile probe
fails on the pinned AdaptiveCpp headers.

The public event move case checks an exception guarantee with real
`sycl::event` clients on DPC++ and AdaptiveCpp. Both compilers reject a
client requiring `noexcept` after a replacement header spells the condition
as a parenthesized `false` or `0`. The checker reports
`func_noexcept_removed` in the stored snapshots. Parenthesized `true` and
a condition that tests a same-type reference cast preserve the guarantee.
Clang and CastXML header tests also check the extracted member qualifiers
against the function type accepted by GCC.
The compiler also resolves a `sizeof(Event*)` condition in the explicit
`move_event<sycl::event>` instantiation on both SDKs. A `decltype` witness
ties the evaluated Boolean to that exact specialization. With stable
dependency evidence, the Clang backend can probe unique, directly
addressable declarations in entry headers. The checker records an
assurance gap for public functions whose condition it cannot evaluate,
including dependent template patterns and ambiguous overloads.

Khronos CTS revision `9cdbac28` passed both event reference-semantics cases
on DPC++ with OpenCL CPU. The same CTS source requires `handler::host_task`,
which the pinned AdaptiveCpp headers lack. A standalone probe verified event
copying, moving, equality, hashing, and waiting for a kernel on DPC++ OpenCL
CPU and AdaptiveCpp OpenMP.

### SYCL 2020 coverage matrix

The language inventory follows Khronos SYCL 2020 revision 13. The DPC++
source replay lane selects `-sycl-std=2020`. The table links existing
compatibility witnesses to the standard's public surfaces and names the
edits still needed. A checked finding kind and a passing CTS category
measure different things. The compatibility column requires a before/after
checker comparison checked against a compile, link, execution, or compiled
artifact witness. [SYCL 2020 revision 13 source](https://github.com/KhronosGroup/SYCL-Docs/tree/SYCL-2020/final-rev13/adoc/chapters)

| Specification surface | Compatibility witness and checker depth | Open coverage |
|---|---|---|
| Programming interface, backends, headers, and namespaces | Host, generic device, CPU AOT, and Intel GPU AOT macro/body edits with real frontend replay at L4. Undefining `SYCL_LANGUAGE_VERSION` for SPIR64 withdraws a public feature macro and inline function from the device projection while the host client still compiles. The OpenCL backend case also withdraws a public macro and inline function guarded by `SYCL_BACKEND_OPENCL` only from the SPIR64 projection. DPC++ and AdaptiveCpp header clients include `<CL/sycl.hpp>` and distinguish changing a public alias spelling from `cl::sycl::queue` to `sycl::queue`, retargeting the alias to `sycl::device`, and removing it. Saved header and source snapshots preserve the compiler-resolved record identity | Other backend feature macros, dependent namespace aliases, transitive header compatibility, additional targets and portable extension macros |
| Common interfaces, properties, and information queries | DPC++ OpenCL handle type changes at L2, including frozen-client checks for device and platform handles. DPC++ and AdaptiveCpp compile clients of a `max_work_item_sizes` descriptor whose default rank changes | Additional reference and by-value contracts, including common reference semantics, additional property combinations, and other information descriptors |
| Runtime classes | L2 queue overload withdrawal, changes to the default profiling and in-order queue properties, and removal of a USM copy event parameter. DPC++ and AdaptiveCpp verify withdrawal of a platform device-type filter, a callable device selector, and a context asynchronous handler. Frozen and rebuilt clients on both SDKs check required and denied aspects through the device-selector factory. Changing the default denies the CPU for the rebuilt client, while parenthesizing the original default preserves its selection. DPC++ clients query event status and profiling timestamps and check implicit ordering between submissions on an in-order queue. DPC++ header clients check a change from order to scope capability queries on both the device and its context. Both SDKs verify changes to the exception guarantee of a public event move helper. OpenCL CPU sub-devices check the common atomic and fence capabilities | Other platform filters, multi-aspect selector combinations, context properties, intersections across devices with different atomic capabilities, additional queue properties, and other event queries |
| Data access and storage | L2 `multi_ptr` address spaces, decoration, adding `const` to the pointed-to type, and narrowing from generic storage to global or local storage. DPC++ tests generic pointers originating in global, local, and private storage, and sub-buffer aliasing and construction errors. Both compilers exercise ranged placeholder windows and final-data write-back after buffer destruction. L2 also covers buffer and image accessor modes, local accessor and sampled-image rank, and image-sampler filtering. L0 covers local-accessor captures and SPIR-V, Intel CPU AOT, and Intel GPU AOT arguments for legacy image handles and samplers. Modern host accessors and host tasks verify padded image rows and write-back | Checked casts to incompatible storage, additional decoration and const combinations, sub-buffer alignment and AdaptiveCpp sub-buffer support, other buffer properties and accessor modes, device support for SYCL 2020 images, and extended image types |
| Unified shared memory | L2 compile witness for withdrawal of an event dependency. OpenCL CPU clients query host, shared, and device allocation kinds and the owning device after default-argument changes. Device USM copies use two queues on the same device. Host and shared USM copies use queues on distinct sub-devices in one context when the relevant memory aspects are present. Pointer queries enforce the allocation's context. DPC++ frozen clients check aligned host, shared, and device allocations across queue and explicit-context overloads. AdaptiveCpp verifies the host and device cases | Devices without USM aspects, SDK failures for unsupported alignment, contexts spanning distinct root devices, other memory commands, and broader backend coverage |
| Parallelism, command groups, and handler | L2 compile witnesses for reduction identity, an `nd_range` default rank change, a second command-group dependency, and the element type of hierarchical private memory. L0 launch witnesses for work-group size and rank, required sub-group width, and named kernel lookup. Compiled ELF fixtures preserve confirmed aspect, work-group extent and sub-group changes when another launch property is unreadable | Further range and item type changes, reducer types and initialization, multi-queue dependencies, non-uniform hierarchical local ranges on AdaptiveCpp, and additional handler overloads |
| Specialization constants | L0 DPC++ snapshots for size changes of same-named constants scoped to the affected kernel, scalar, aggregate, and selected-member default changes, and removal from a named kernel's input bundle. OpenCL CPU clients observe defaults for packed and padded aggregates, select a component after a conditional branch, native vector merge, or a runtime index bounded by a bit mask or unsigned remainder, and set a constant through the bundle. A public input-bundle query exposes a changed default member when its kernel reads a different member, and the checker reports the byte offset in live and stored comparisons. The branch and index cases keep a sibling kernel with the same constant names in the image. SPIR-V fixtures also cover typed whole-object stores in separate branches that feed a common read | Escaping pointers, copies through reinterpreted storage, exact reaching stores when branches read different components, other specialization operations, further arithmetic and control-flow bounds on runtime indices, and alternate images with the same registered kernels |
| Host tasks | L2 and frozen-client witnesses for removal of an `interop_handle` callback parameter. The host task follows a device event and queries its native OpenCL queue | Dependency changes, backend changes, and accessor requirements |
| Kernel bundles | L0 execution witnesses for `kernel_id` lookup and direct launch with scalar and record arguments. Frozen clients query input and executable states, join, compile, and link an input bundle, and build and launch a selected input image. An executable bundle requested by kernel name launches on the CPU. Rejecting all images produces an empty bundle, and an empty device list produces an error. DPC++ clients check an exported bundle return type across object and executable states and verify the native OpenCL program type before launch. A public alias changing from executable to input adds a source-compatibility witness. Requiring an incompatible aspect removes the image from the CPU selection while other images remain available | Other state and compatibility combinations, fixed-function kernels, and launch through a bundle selected directly in the executable state |
| Defining kernels and device copyability | L0 named and unnamed kernel identity, including an implicitly named function object, and scalar and by-value argument widths in SPIR-V and native CPU/GPU metadata. DPC++ and AdaptiveCpp compile witnesses for withdrawal of a public `is_device_copyable` opt-in | Additional function-object captures, device-copyability rules for standard library types, and argument categories with incomplete metadata |
| Error handling | L2 and frozen-client witnesses for changing an asynchronous handler from an `exception_list` callback to a single-exception callback. The old handler observes `errc::runtime` at event synchronization. DPC++ frozen and rebuilt clients check queue versus context handler precedence, delivery and consumption through `throw_asynchronous` and `wait_and_throw`, and a synchronous `errc::invalid` from the context constructor | Additional error codes and categories, delivery at destruction and static event synchronization, fallback queues, and AdaptiveCpp error delivery |
| Data types and stream | L2 compile witnesses for `marray` return extent, `vec` parameter width, a `half` return type, and explicit vector swizzle selection on DPC++ and AdaptiveCpp, and for withdrawal of a stream work-item buffer parameter on DPC++ | Additional `half` arithmetic and swizzle operations, more aggregate types, stream behavior and capabilities, and host/device availability |
| Synchronization and atomics | DPC++ and AdaptiveCpp L2 compile witnesses for `atomic_ref` default order, default scope, and address space changes, and for withdrawal of explicit work-group barrier and fence scopes and the separate compare-exchange failure order. A DPC++ OpenCL CPU client exercises successful and failed compare-exchange. Widening the atomic operand reports `atomic64` for the same kernel in live and saved comparisons. Changing signedness at the same width preserves compatibility | Other barrier and fence scopes, other explicit atomic order and scope combinations, other `atomic_ref` value types and address spaces, devices without `atomic64`, device events, and deprecated atomics |
| Built-ins | L2 compile witnesses for group reduction withdrawal and `select_from_group` lane selection. Vector-operand withdrawal compiles with `fma`, `clamp`, and `dot` on both drivers and with `add_sat` and `isgreater` on DPC++ | Additional group and subgroup constraints, function objects, scalar and vector shapes, effects of built-in precision and type constraints, and AdaptiveCpp coverage for the remaining vector overloads |
| Device compilation and offline linking | L0 aspect and launch requirements, packaging changes, and DPC++/AdaptiveCpp device export withdrawal. Separately linked SPIR-V providers have frozen-caller checks for scalar arguments and returns, pointer element and address space, by-value calling conventions, records returned through an output pointer, and recursive records declared with SPIR-V forward pointers. A frozen DPC++ client keeps its launch after changes to `work_group_size_hint` and `vec_type_hint`. L4 parses host and device contexts across DPC++ drivers and AdaptiveCpp generic, OpenMP, and combined generic and OpenMP compiler actions | Kernel attribute combinations and support across backends, language restrictions and diagnostics, address-space deduction, frontend arguments, AdaptiveCpp GPU and mixed CPU/GPU targets, and separate-compilation configurations |
| Feature sets and OpenCL backend | OpenCL CPU launches, native handle type changes, an executable bundle round trip through an OpenCL program, native kernel ownership, and native platform, device, context, queue, single-event, and buffer round trips. The event wait-list case checks two individually imported native dependencies. Device and platform queries against the wrong backend throw `errc::backend_mismatch`. AbiForge reloads and links two compiled OpenCL C objects through the OpenCL runtime. The separate offline case links a SYCL kernel with an OpenCL C helper and checks the argument ABI of the packaged image it launches | Reduced-profile address-space assignment, static variable use and kernel naming on other toolchains, early release of imported contexts and queues, importing multiple OpenCL handles into one SYCL event, other OpenCL object types and bundle states, other toolchains for offline linking, and mixed-language online linking |

Track implementation contracts alongside the core matrix. DPC++ image
containers, Intel native AOT payloads, AdaptiveCpp HCF, PI/UR adapters, and
`sycl_ext_oneapi_*` extensions have their own formats and feature gates.
The ledger and the real-compiler lane cover the specific edits above.
Additional accelerator backends, non-x86 hosts, and unverified feature
and compiler combinations remain open.

### Revision 13 and portable runtime checks

- The default `nd_range` check covers ranks 1, 2, and 3, with zero global
  range, local range, and offset, and checks `noexcept`. DPC++ 2026.2 value-initializes the components
  but its default constructor can throw. AdaptiveCpp 25.10 has no default
  constructor. Both SDKs check the move constructor and move assignment
  for nine public types. The observed SDK gaps are DPC++ device and buffer
  move construction and AdaptiveCpp queue move construction and assignment.
  AbiForge compares an exception-guarantee change on a public event move
  assignment helper. The old source fails against the changed declaration
  and compiles against its equivalent control.
- The split-header conformance check uses the standard feature-test macro.
  DPC++ ships the queue and property-list headers without advertising the
  extension. AdaptiveCpp lacks those headers. On DPC++, frozen and rebuilt
  clients compile the property traits and observe the same queue behavior
  across the umbrella-to-split include change. Live and stored binary
  comparisons give `NO_CHANGE`.
- Host and shared USM use the same context when copying across sub-devices.
  The shared case requires both sub-devices to advertise atomic shared
  allocations. The extreme-alignment check requires a null result when the
  allocation cannot satisfy the requested alignment. AdaptiveCpp passes
  for host and device USM. DPC++ returns a misaligned pointer for all three
  kinds in this probe, and AdaptiveCpp returns one for shared USM.
- The named atomic kernel uses separate counters with matching scopes
  among their users. Local work-group atomics count each group, and global
  device-scope atomics count the entire dispatch. A pointer helper is
  called with both local and global storage, and the kernel reads a static
  constant by value. Both CPU SDKs run it. DPC++ accepts the kernel with
  names required and rejects the unnamed control under the same option.
  The CUDA `sm_80` and AMD `gfx90a` frontends accept the named source
  offline. Reduced-profile conformance requires a reduced-profile SDK.
- On two OpenCL CPU sub-devices, the context's atomic and fence capability
  queries match the intersection of the reported device sets. Both members
  report the same capabilities on this runtime. With atomic shared USM
  and system scope available, each queue and a host `std::atomic_ref`
  increment the same counter and the final value includes all three.
- The modern unsampled device image accessor rank edit is checked through
  saved Clang header evidence and compiler acceptance. Host accessors and
  `image_target::host_task` read a padded two-dimensional image, update a
  pixel, and preserve the row padding. The host tasks exercise ordering
  through the shared unsampled image. The optional device read requires
  `aspect::image`, which the OpenCL CPU used here does not advertise.
  The pinned DPC++ headers return a constant from the device read method
  and produce no image or sampler parameter for this modern accessor in
  SPIR-V. Legacy image argument evidence remains covered separately.
- The bundle test checks a selector that rejects every image, duplicate
  device entries, and the `errc::invalid` result for an empty device list.
  Building the selected input bundle and requesting an executable bundle
  by kernel name each launch the intended kernel on DPC++ OpenCL CPU.
  Both exclude the named sibling. Selecting directly in the executable
  state reaches the membership checks, then DPC++ crashes at submission.
  The CPU JIT and CPU AOT probes reproduce that SDK failure.

To close a row, enumerate its public declarations and behavioral rules.
Record the compiler, target, feature condition, minimum evidence level,
and oracle for each applicable compatibility edit. Pair the change with a
control that preserves the contract. Use the Khronos CTS for requirements
about execution or diagnostics and record the grounds for unsupported
configurations. The reduced feature set needs three explicit comparisons
with the full profile. It can require names for kernel lambdas, use inferred
address spaces, and omit device odr-use of static `const` or `constexpr`
variables. The DPC++ naming campaign changes the order of the explicit
kernel-lambda naming options. Both builds compile a named kernel. The
replacement rejects the unnamed client when the requiring option is last.
If the effective option stays the same, the unnamed client still compiles
and the build comparison stays clean. Live and stored comparisons report
the restricted mode as one build flag change.

Khronos CTS `9cdbac28` passes the static `const` and static `constexpr`
device odr-use tests on DPC++ OpenCL CPU and AdaptiveCpp OpenMP. The AbiForge campaign exposes
both constants in a device-only public header. Frozen and rebuilt clients
take their addresses in a named kernel and observe the old and new values.
Saved source comparisons report both changed values on the SPIR64 target.
Equivalent parenthesized literals preserve the verdict. The checker
captures literal integral initializers for public declarations with
explicit `static` storage and `const` qualification. Running the same checks
on an implementation that omits these declarations from its reduced feature
set remains open.
[SYCL 2020 feature sets](https://github.com/KhronosGroup/SYCL-Docs/blob/SYCL-2020/final-rev13/adoc/chapters/feature_sets.adoc)

The runtime switch builds the same C ABI provider with DPC++ and
AdaptiveCpp. A frozen C client launches the kernel through OpenCL CPU
and OpenMP respectively and returns 11 on both sides. The stored
snapshots report the runtime implementation change from DPC++ to
AdaptiveCpp and the removal of the SPIR-V target. Comparing the
original snapshot with itself yields no SYCL findings.

The adapter inventory case stages the SDK's two Level Zero UR binaries in
different distribution layouts. A separate process loads each staged adapter
and resolves `urGetAdapterProcAddrTable`. Comparing saved snapshots identifies
adding or removing an adapter and moving both into the `sycl/` search
directory. A second copy of the original layout yields no SYCL findings.
The oracle verifies loader-facing ABI on CPU. Device execution still needs
Level Zero hardware.

The release-upgrade case compares the Level Zero UR adapter from DPC++
2025.0.0 with the one from the pinned DPC++ 2026.2.0 SDK. Saved snapshots
report seven added exports, two removed exports, and the runtime version
change from `8.0.0` to `9.0.0`. A separate copy of the original release is
the unchanged control. CI stages the older ELF files from two SHA-256-pinned
Conda packages. The test reads their metadata and exports statically.

The backend-driver case changes the required Level Zero loader SONAME in
the pinned UR adapter from `libze_loader.so.1` to `libze_loader.so.2`. The
glibc loader trace confirms each lookup. The checker reports the old and
new requirement from the saved snapshots.

The legacy PI case stages the DPC++ 2024.2 OpenCL plugin and edits its
embedded version from `15.47.1` to `15.47.2`. `piPluginInit` reports those
versions to the probe. The extractor reads the ELF `SupportedVersion`
object when available, and the checker correlates two exact revisions.
Snapshots with an export-based estimate retain their previous precision.

At Khronos CTS revision `9cdbac28`, the three group barrier cases and
the integer subgroup broadcast and selection case passed on DPC++ with
OpenCL CPU and AdaptiveCpp with OpenMP. With AdaptiveCpp targeting the
Intel OpenCL CPU device, both focused binaries passed their assertions
and then exited with SIGSEGV during shutdown.

The DPC++ sub-group launch campaign changes the required width of a named
kernel from 8 to 16 on an OpenCL CPU that advertises both widths. The frozen
client observes its old width with the original library and observes the
new width with the replacement. The rebuilt client accepts the new width.
Live and stored comparisons give `SYCL_KERNEL_LAUNCH_SIZE_REQUIRED` for
that kernel. Parenthesizing the original attribute value preserves the
width and gives `NO_CHANGE`.

The DPC++ error-delivery cases change public defaults while preserving the
compiled function signatures. A frozen client receives a host task's
`errc::runtime` through the context handler and a rebuilt client receives
it through the higher-priority queue handler. `queue::wait` leaves the
error pending. Both `throw_asynchronous` and `wait_and_throw` deliver it
exactly once. Parenthesizing the original default leaves the comparison
at `NO_CHANGE`. A second edit gives the rebuilt client a synchronous
`errc::invalid` from the empty device-list context constructor. The frozen
client still constructs a context with one device. Both comparisons for
each edit report the changed default as ABI-compatible. The pinned
AdaptiveCpp OpenMP runtime instead throws `errc::platform` for the empty
list. Khronos CTS revision `9cdbac28` passes nine exception cases with
97 assertions on DPC++ OpenCL CPU.

The OpenCL event wait-list case imports two user events individually and
passes them to `handler::depends_on` as a vector. The frozen client finds
both direct dependencies through `event::get_wait_list` while the events
are pending. The rebuilt client with the new default finds only the first.
Both clients complete the kernel after signaling the native events. Live
and stored comparisons report the changed default as ABI-compatible. The
equivalent default keeps both dependencies and reports `NO_CHANGE`. A probe
with both handles in a single OpenCL `make_event` call reaches a runtime
assertion in DPC++ 2026.2 that requires exactly one handle.

On DPC++ 2026.2 with OpenCL CPU, the six Khronos CTS host image and
host image-accessor cases at `9cdbac28` passed. The device reports
`aspect::image` as false and supports the Intel legacy-image aspect.
The legacy campaign changes a sampled image from 2D to 3D and replaces
a sampled read with an unsampled read. Both live and stored comparisons
identify the changed named kernel and target. Changing only the result
calculation preserves the argument ABI. A frozen OpenCL CPU client
returns 11 before and after both signature edits and 13 after the
body-only edit. A direct OpenCL client supplying the original argument
list gets `CL_INVALID_ARG_INDEX` on the samplerless kernel with both
SPIR-V and Intel CPU AOT. The CPU AOT executable metadata distinguishes
image kinds and sampler handles. It uses one descriptor kind for all
three access modes of a 2D image. SPIR-V and Intel BMG Zebin carry the
access qualifier. The BMG tests compare bindless image and sampler
descriptors in the compiled artifacts.

Focused Khronos CTS numerical checks at `9cdbac28` passed for the five
vector built-ins on DPC++ with OpenCL CPU and for `fma`, `clamp`, and
`dot` on AdaptiveCpp with OpenMP. AdaptiveCpp's SDK lacks the tested
`add_sat` and `isgreater` vector overloads.

The specialization-constant campaign builds DPC++ images with one kernel
per image. The old client sets a value through an input bundle and observes
it in the kernel output. Both removal edits break that client. In one edit
another kernel still has the constant, so the finding identifies the losing
kernel and its SPIR-V target. The comparison checks the same findings after
snapshot reload and requires readable property evidence to decide a scoped
removal. On DPC++ with OpenCL CPU, the Khronos CTS at `9cdbac28` passed the
core kernel-bundle cases for varied declarations, multiple constants, and
constants with the same name.

A mixed `spir64` and `spir64_x86_64` build changes the default from 1 to 5
only on `spir64`. The finding names that target with the old and new bytes
in both live and stored comparisons. An OpenCL CPU client observes the
changed output with SPIR-V. A CPU AOT-only build retains 1. Snapshots without
target identities can still report a change when each side has a single
consistent value.

Two separately compiled translation units use same-named local constants
in different `spir64` images. The old client observes 1 and 7. The updated
library produces 5 and 7. The live and stored findings identify only the
registered image whose default changed. Disabling device code splitting
puts the same kernels in one SPIR-V module. The checker follows supported
specialization uses from the entry points and reports the changed default
for one kernel. The checker follows `OpSpecConstantComposite` to the scalar
leaves and requires evidence for the complete default. The padded case
accounts for gaps between leaves and the compiler's trailing padding
descriptor. The defaults blob must match the total of the property extents
before any entry is attributed. Reversing translation-unit link order swaps
the module-local IDs while preserving the kernel association in the verified
builds. The DPC++ debug build also preserves attribution in the presence of
non-semantic debug instructions and Intel alias declarations. Indirect
calls, partial uses, and ambiguous uses can leave the kernel-scoped default
unknown.

The resize case pairs an 8-to-16 byte edit in one kernel with a separate
8-byte constant of the same name in the sibling kernel.
The checker reports the resized kernel on the matched target for both live
and saved snapshots. A SPIR-V `OpCompositeExtract` selecting a single
member can identify the aggregate and its size even when only part of the
value is used. This was verified on DPC++ images rewritten to select
members, validated with SPIR-V Tools, and run on OpenCL CPU. A complete
default requires evidence for all leaves.

The selected-member cases build two same-named vector constants into one
DPC++ device image. The kernels use `OpCompositeExtract` to select their
own lane. A change to a lane read by the old client produces a finding
scoped to the kernel, target, and byte offset. The control changes the
other lane and the frozen client still returns its original result.
Saved snapshots retain the selected byte ranges. Checker matches ranges
of equal width that both builds use at the same offset in an aggregate
of the same size.

A public input-bundle query reads a member of a uniquely named specialization
constant while the kernel reads a different member. The DPC++ property
table supplies both members' offsets and values. Live and saved comparisons
report the changed member at byte offset 4. Comparisons with a historical
snapshot, conflicting layouts, or changed padding retain the full default.

DPC++ emits `OpVectorExtractDynamic` when the frozen client selects a
vector lane at runtime. Both lanes can be reached in the fixture, and a
default change is reported for that kernel after both live and stored
comparison. The checker resolves integer literal indices to one lane.
It also follows module-scope `OpSpecConstantOp CompositeExtract` through
nested composites. OpenCL 2.2 images assembled from this form validate
with SPIR-V Tools and let the frozen client observe the selected change.

Core arithmetic and bitwise opcodes can refer directly to specialization
constants. The DPC++ arithmetic case adds a runtime input of 10 to the
default and observes 11 with the old library and 15 with the replacement.
Both the live and saved-snapshot findings identify the first kernel and
its changed default. A same-named constant in the sibling stays at 7.

For public `sycl::vec<int, 2>`, DPC++ stores the aggregate in a
function-local variable and loads a scalar through a typed pointer or a
constant-index access chain. The OpenCL CPU client observes 1 changing
to 5 when its lane changes and still observes 1 when the other lane
changes. Live and stored comparisons report the changed lane at offset
zero in the first edit. The checker keeps whole-value evidence when a
pointer escapes, an index is dynamic, or a store and its reads span
multiple blocks.

The packaging cases compare real linked libraries from DPC++. Compression
changes the packaging of `spir64` and preserves the client result. Removing
`spir64_x86_64` yields a target removal and the old client still runs through
the retained `spir64` JIT image on OpenCL CPU. Removing `spir64` instead
makes `has_kernel_bundle<input>` false for the named kernel while the
executable bundle remains available. With the original library the client
joins, compiles, and links the input bundle and launches the resulting kernel.
Four focused Khronos CTS cases at `9cdbac28` pass on DPC++ 2026.2 with OpenCL
CPU, covering state queries for a named kernel, join, compile, and link.

A public bundle factory keeps the same Itanium ELF symbol when its
return type changes between `kernel_bundle<executable>` and
`kernel_bundle<object>`. Frozen clients query the native OpenCL program
binary type and reject the substituted state before attempting a launch.
A client rebuilt for an object bundle links it before launching the same
kernel. A client rebuilt for an executable bundle launches it directly.
The checker reports both return-type findings with the bundle states in
live and stored snapshots. Switching between two named-kernel lookup
overloads keeps the executable return contract and yields `NO_CHANGE`.
A separate header case checks an executable-to-input bundle alias change
against old and adapted source clients on DPC++.

The compatibility-query case adds a GPU aspect requirement to a named
kernel and retains its registration. With the original library the frozen
client selects the kernel's input image, excludes an unrelated image,
builds the selected bundle, and launches the kernel on OpenCL CPU.
With the replacement, the input selector still sees the unrelated image
and returns an empty bundle for the requested kernel. `is_compatible`
and `has_kernel_bundle<executable>` both return false on that device.
The live and saved findings identify the GPU requirement on the same kernel.
Khronos CTS at `9cdbac28` passes the executable bundle selector overload
tests for compatible user-defined kernels, along with eight focused
`device_image` and `is_compatible` cases. Two built-in kernel cases skip
because the required kernels are unavailable. On DPC++ 2026.2 with OpenCL
CPU, fetching the kernel from a bundle selected directly in the executable
state produced `SIGSEGV` in separate probes with SPIR-V and CPU AOT builds.

The OpenCL interoperability case extracts a native `cl_program` from an
executable bundle and queries its binary type after the bundle goes out of
scope. The client creates a new SYCL bundle from that program, releases its
native reference, and retrieves the same program through the new bundle.
It creates a native `cl_kernel` from that program, wraps the kernel in SYCL,
and launches it after releasing the original native reference. It then
queries the handle retrieved from SYCL after the wrapper has been destroyed.
The replacement library removes the named kernel. The checker reports the
removal and the frozen client loses access to its native program and
kernel. Khronos CTS `opencl_interop` at `9cdbac28` passes 32 assertions in
four cases on DPC++ 2026.2 with OpenCL CPU.

The native handle cases change an exported return type between
`cl_device_id` and `cl_platform_id` in both directions. Every library
exports the same function symbol. Each frozen client checks native handle
identity before passing it to an OpenCL function, and rejects the new handle.
The rebuilt client imports both handles, executes a kernel on the imported
device, and checks the synchronous exception from a native query for the
wrong backend. The live and serialized checker comparisons identify the
return type change at the same symbol.

The OpenCL event dependency case imports a native context and queue and
wraps a user event from that context. The client releases its original event
reference, submits a dependent kernel through the library, and completes the
event from OpenCL. The frozen client observes the original parameter default
of 13 and the rebuilt client observes 17. Live and saved comparisons report
the changed default and preserve ABI compatibility. The client also checks
that the native handles from `get_native` remain queryable after the SYCL
wrappers are destroyed and the original queue and context references are
released. On the pinned DPC++ 2026.2 SDK, separate probes crashed when the
original context or queue reference was released while its imported wrapper
was still live. Importing a vector of two OpenCL events triggered the SDK's
single-event assertion.

The native buffer case passes the event from a nonblocking write on a separate
OpenCL queue to `make_buffer`. The library releases the original `cl_mem`
reference after import and returns an owned reference from `get_native` to the
same allocation. After the SYCL buffer has been destroyed, the frozen client
reads values scaled by 2 through OpenCL and the rebuilt client reads values
scaled by 3. The checker identifies the changed default in live and stored
comparisons and reports ABI compatibility.

An OpenCL C linking case compiles a helper and a calling kernel separately,
reloads both compiled objects from their binary contents, and links them with
`clLinkProgram`. The client imports the resulting executable bundle and
launches the recovered kernel through SYCL. A public default controls whether
the kernel takes a 32-bit or 64-bit scalar. OpenCL rejects the opposite width
in each client. Both widths produce the expected output after launch, and live
and saved checker comparisons report the change to the public default. This
case uses the OpenCL runtime compiler and linker for both device objects.

The offline campaign compiles a SYCL kernel and an OpenCL C helper to LLVM
bitcode, resolves their C-linkage call with `llvm-link`, and translates the
result to SPIR-V. The DPC++ wrapper puts that image and its registered kernel
name in the shared library used by both checker and consumer. The live
comparison and the command-line comparison of saved snapshots identify the
scalar argument change from `i32` to `i64` on `spir64`. OpenCL CPU rejects
the frozen client's 32-bit argument on the replacement library. The adapted
client passes 64 bits and observes the result of the OpenCL C helper.

In the linkage regression, the replacement keeps the same kernel and `i32`
argument but omits the OpenCL C helper. The kernel's SPIR-V call graph now
reaches an import for `twice`, which the original image defined. Both live
and saved comparisons report `SYCL_DEVICE_EXPORT_REMOVED` for that kernel
and target. The frozen client fails at device link time. A replacement
provider on the same target restores the launch when it has a registered
entry, declares the export, and defines the function in SPIR-V. The caller
also declares its import. The companion can register the export itself or
register a different kernel. The frozen client fails when an edit removes
the entry, the export declaration, the function definition, or the caller's
import declaration. The checker attributes each loss to the calling kernel
in live and stored comparisons. A kernel-name property can coexist with an
empty registration table, which DPC++ 2026.2 rejects in the control.
The checker detects ABI changes when a registered SPIR-V export keeps
its name and changes its signature. A frozen caller on OpenCL CPU fails to
link after changes to a scalar parameter or pointer address space. Changes
to a return type, a pointee type, or the by-value calling convention produce
an incorrect result in the tested cases. Edits that preserve the signature
keep the frozen caller working and produce `NO_CHANGE`. A kernel that moves
from a local definition to an incompatible registered export gets a finding
scoped to that kernel and target. The oracle verifies the finding in live
and stored comparisons. Indirect calls and device-function signatures in
native backends remain open.

A record-return case uses an implicit output pointer in the compiled
SPIR-V signature. Changing the type of the first returned member
breaks the frozen caller's result. A replacement using an explicit
output pointer with the same representation preserves the result and
yields no ABI finding. A separate case assembles an OpenCL SPIR-V
recursive record with a forward pointer. Replacing the first field
with a float changes the frozen caller's result and is reported in
both live and saved comparisons. The same recursive signature with
an equivalent body keeps the original result.

The function-object case uses its C++ type as the implicit kernel name.
Checker identifies the wider scalar member under that name, and OpenCL
rejects the old client's argument. The device-copyability case changes a
public `is_device_copyable` specialization from `std::true_type` to
`std::false_type`. DPC++ and AdaptiveCpp reject the old nontrivial capture
and accept a client that captures its scalar member. Khronos CTS at
`9cdbac28` passes the selected named-kernel and work-group hint cases and
both `is_device_copyable` cases on DPC++ 2026.2 with OpenCL CPU.

The host-task callback case runs the old client on OpenCL CPU. Its callback
checks the predecessor's output, queries the native queue with an
`interop_handle`, and writes its own result. The replacement changes the
callback parameter type, which changes the exported C++ symbol and breaks
the frozen client. The Khronos CTS host-task invocation and OpenCL interop
cases pass on the same toolchain. The CUDA case is skipped on this device.

The asynchronous error-handling case throws from a host task and delivers
the exception to the old client at `event::wait_and_throw`. The client checks
the error category, code, and message. Changing the callback parameter breaks
that client. Khronos CTS at `9cdbac28` passes `exception_handling` and
`exceptions` on DPC++ with OpenCL CPU.

The data type cases compile kernels that use the original public headers
and adapt the clients to the new extent or parameter. The shared library
stays the same while the checker reports the header API break. The Khronos
CTS at `9cdbac28` passes `marray<int, N>` alignment, constructor, and member
tests and the `stream` category on DPC++ with OpenCL CPU. The vector deduction
guide case passes on both DPC++ and AdaptiveCpp.

The `half` case compiles a kernel with an API that changes its result from
`sycl::half` to `float`. The vector swizzle case withdraws an argument that
selects lane order. Both compilers reject the old client with the new header
and accept it after adaptation. The selected Khronos CTS vector-swizzle
batches for `int` and `sycl::half` at `9cdbac28` pass on DPC++ 2026.2
with OpenCL CPU.

The accessor header cases match real DPC++ and AdaptiveCpp device accessors.
Changing a local accessor's rank with the same element count preserves the
SPIR-V argument list and the old client's direct kernel launch. Replacing
the local allocation with a global USM pointer changes the argument address
space. The checker reports the ABI change for the named kernel, and OpenCL
rejects the old launch.

The buffer factory changes from returning a placeholder to requiring the
caller's command-group handler. Both compilers reject the old call and
accept the adapted client, which uses the accessor bound by the constructor.
The runtime case changes the default offset of a one-element buffer window.
Each command group binds the same placeholder with `handler::require`.
The buffer dependency orders addition before multiplication, and a host
accessor observes the final values. The frozen client updates the first
element and the rebuilt client updates the second. The checker reports
the default-argument change and grades the ABI compatible. On DPC++ OpenCL
CPU, the Khronos CTS at `9cdbac28` passes 18 ranged placeholder accessor
cases with offset and the `handler::require` case. AdaptiveCpp with OpenMP
also runs the frozen and rebuilt buffer-window clients.

The DPC++ sub-buffer test changes the default extent from one element to
two. A kernel writes through the sub-buffer, and a host accessor to the
parent observes which elements changed. The same client checks that nested
and out-of-bounds sub-buffers raise `errc::invalid`. The pinned AdaptiveCpp
SDK rejects the sub-buffer constructor while compiling its base-class
initialization. On DPC++ OpenCL CPU, an aligned placeholder sub-buffer
submits successfully. A misaligned sub-buffer reaches enqueue and reports
`UR_RESULT_ERROR_UNKNOWN`. The standard specifies `errc::invalid` from
`handler::require` for that case.

The write-back test sets a final host destination, copies the buffer, and
writes through the surviving handle. The frozen client reads the copied
values after destruction of the last buffer handle. The rebuilt client
observes the original destination values when the new default disables
write-back. Both DPC++ OpenCL CPU and AdaptiveCpp OpenMP pass the runtime
checks and report the default change with a compatible ABI verdict.
Khronos CTS at `9cdbac28` passes the focused buffer constructor, storage,
and destructor cases on DPC++ OpenCL CPU. On AdaptiveCpp OpenMP, the
destructor case passes and the core storage case fails to compile its
`set_final_data` calls with array smart-pointer destinations.

The USM allocation case changes a public default argument from shared to
host allocation. The checker reports the default change and preserves a
compatible ABI verdict. On the new library the old binary still obtains
shared memory. A rebuilt client obtains host memory. Both check the
allocation kind and the owning device through the allocation's context.
The device-to-shared default change also keeps the original allocation kind
for the frozen caller. Both clients chain copies through an event across two
queues in the allocation context and release the memory through that context.
The pointer type query returns `unknown` in a distinct context for the same
device, where the pointer device query raises `errc::invalid`.
For the multi-device cases, DPC++ partitions the OpenCL CPU. The host USM
allocation is accessible on both sub-devices with the host USM aspect.
The shared USM allocation belongs to the first sub-device and is accessible
to the second when both support atomic shared USM. The frozen client reads
through the second queue on the replacement library, and the rebuilt client
uses the first queue. Both check the copied data, allocation owner, and
the queue recorded by the native OpenCL copy event. Live and saved
comparisons report the changed queue-selection default and preserve ABI
compatibility. Device USM is exercised with queues on its allocating device
in accordance with the rev. 13 access rules. The focused Khronos CTS device and
context cases at `9cdbac28` pass 262 assertions on the same runtime.
The Khronos CTS USM category at `9cdbac28` passes all 40 cases on DPC++
2026.2 with OpenCL CPU, including device allocation, aligned allocations,
pointer queries, and memory commands with event dependencies.

The aligned USM cases exercise host, shared, and device allocations on
DPC++ OpenCL CPU and host and device allocations on AdaptiveCpp OpenMP.
Both versions build the typed queue and the explicit-context byte-size
overloads. The frozen client retains a 64-byte default and uses the queue
overload. A rebuilt client requests 256-byte alignment through the
explicit-context overload. Shared and device allocations also pass the owning device. Both clients
check the pointer address, owning device,
and copied values. Live and saved comparisons report the default
change as ABI-compatible. The overload-only control keeps the original
default and yields `NO_CHANGE`. The pinned AdaptiveCpp 25.10.0
shared allocator wrapper drops the alignment before calling its runtime,
so the shared alignment witness uses DPC++.

The command-group cases compile clients that launch a kernel with a typed
`nd_item` and order submissions with `handler::depends_on`. Changing the
default `nd_range` rank or requiring a second prerequisite causes the old
source to fail. DPC++ and AdaptiveCpp accept both adapted clients. Selected
Khronos CTS cases for `nd_range` members, handler invocation, and event
dependencies pass on DPC++ 2026.2 with OpenCL CPU.

The profiling case changes a queue factory's default from enabling profiling
to disabling it. A frozen binary still obtains profiling timestamps on the
replacement library. The rebuilt client receives `errc::invalid` when it
queries profiling on its completed event. The device information case changes
the default query rank from 1 to 2. Old source fails its return-type check,
and source expecting `range<2>` compiles with both SDKs. Khronos CTS at
`9cdbac28` passes the selected DPC++ device-info, queue property, event status,
and profiling cases on OpenCL CPU.

The in-order case changes a queue factory's default from ordered to unordered.
The frozen client still submits two dependent kernels on its in-order queue
without an explicit event dependency. The rebuilt client verifies the
property was withdrawn and supplies the dependency with
`handler::depends_on`. Both clients observe the same result. The three
Khronos CTS queue property cases at `9cdbac28` pass 102 assertions on DPC++
with OpenCL CPU, and the direct event-dependency case passes four.

The runtime-class edits remove a device-type filter from a platform query,
a callable device selector, or an asynchronous handler from a context
factory. On both DPC++ and AdaptiveCpp, the original source compiles against
the original interface, rejects the replacement, and compiles after adapting
the call. The checker reports an API break for each header-only function.

The aspect-selector campaign uses both the required and denied lists. Its
frozen client can still select a CPU when the replacement changes the default
deny list. The rebuilt client exercises the selector's rejection and gets
`errc::runtime` from device construction. Both SDKs preserve the result and
the compatibility verdict when the old default is parenthesized. The
Khronos CTS at `9cdbac28` passes 4,356 assertions across four device-selector
cases on DPC++ OpenCL CPU. The pinned AdaptiveCpp fails to compile that suite
at the empty aspect template and the named-kernel `is_compatible` call.

Khronos CTS at `9cdbac28` passes all platform and context cases on DPC++
2026.2 with OpenCL CPU. The device suite fails the nothrow move-construction
trait. AdaptiveCpp on OpenMP CPU passes the four device cases and the two
selected context API and reference-semantics cases. Its SDK fails to compile
the context constructors with `property_list` or the context atomic
capability descriptors. The platform suite fails its `device_type::automatic`
check and reports that the reference-semantics case was disabled at compile
time.

The Khronos CTS at `9cdbac28` passes 37 selected DPC++ OpenCL CPU cases for
generic and local `int` accessor APIs, accessor reference semantics, USM host
and shared allocation, and USM pointer queries. On AdaptiveCpp OpenMP CPU,
the generic accessor kernel mutation case passes and the kernel reference
case reports failures for the nothrow move construction and assignment
traits. The suite disables its local accessor reference-semantics cases for
AdaptiveCpp.

The Intel GPU AOT edit builds PVC and BMG images with `ocloc`. The Linux
SYCL job installs the pinned offline compiler with
`scripts/install_intel_sycl_aot.sh`. Widening a
named kernel's scalar capture from 32 to 64 bits gives one finding for each
product IP version. A body-only control preserves the input widths. The
compressed variant runs under the new offload driver. These checks use
compiled native images and the existing comparison pipeline.

An unread kernel argument signature is reported in the assurance and
coverage notes for the recorded image target. Stored comparisons keep
checking readable signatures on the other targets. A CUDA archive with
unread argument evidence for `sm_80` still reports the parameter width
change for `sm_90`.

The CUDA campaign builds fatbinaries for `sm_80`, `sm_90` and `sm_90a`
with DPC++ and CUDA 13.2 offline tools. NVIDIA's `cuobjdump` confirms that
widening the second argument from 4 to 8 bytes preserves its offset on both
tested architectures. Live and saved comparisons report the change for
each architecture. Removing `sm_90a` preserves `sm_90`, and removing CUDA
from a mixed SPIR-V and CUDA library preserves SPIR-V. The oracle reads the
compiled device artifacts on CPU. The mixed-target source campaign uses the
compiler's architecture-specific frontend jobs to check a public macro and
inline body at L4. Changing their values for `sm_80` produces findings only
for that architecture after the host, SPIR64, `sm_80`, and `sm_90` clients
compile with their expected values. A saved snapshot control uses DPC++'s
`nvidia_gpu_sm_*` spelling and keeps all four contexts unchanged. CUDA kernel
launches still require a GPU.

The Intel CPU AOT cases build for `spir64_x86_64` with `opencl-aot`.
Widening a scalar capture from 4 to 8 bytes or a record capture from 12
to 16 bytes produces a kernel argument finding from the native
metadata. Both edits pass the baseline launch and fail the old client's
launch against the new library with `INVALID_KERNEL_ARGUMENT_SIZE` on
OpenCL CPU. The control changes the captured value and keeps the layout
and client launch valid. The new offload driver's compressed image is
also checked for the scalar edit.

The mixed CPU build registers the same named kernel for `spir64` and
`spir64_x86_64`. One edit adds `fp64` and changes the required work-group
size from 8 to 16 on `spir64`. Both findings identify that target in live
and saved-snapshot comparisons. The old client still launches the AOT
image with groups of 4. A JIT-only build proves that the old group size
fails on the updated JIT image.

## Steps

1. **Scope and ledger** — done (this change).
2. **Toolchain axis** — done (`run/sycl_toolchains.py`, `sycl` marker,
   `sycl` coverage tier). Original scope: a `sycl` config in `abiforge/model/` (intel/llvm
   `clang++ -fsycl` or icpx; AdaptiveCpp later), a `sycl` pytest marker, and a
   CI image with DPC++ and an OpenCL CPU runtime (a new environment
   dependency; justify it in the PR).
3. **`abiforge/operators/sycl.py`** (image operators done). Remaining: operators with declared ground truth for
   each row above; seeds condensed from `fixtures/sycl_cpu`. Fold
   `sycl_plugins.py` stubs in as operators so they run in a tier.
4. **Execution oracle.** Generalize `fixtures/sycl_cpu/run.sh` into a
   `run/` runner: a consumer built against old runs against new on
   `ONEAPI_DEVICE_SELECTOR=opencl:cpu`.
5. **Catalog gaps** — the device signature and interop handle type edits use
   existing kinds, shown on real icpx builds by `run/sycl_dpcpp.py`. Device
   inline-body and macro edits use existing L4 source kinds with a qualifier
   such as `[SYCL device spir64]` or `[SYCL device spir64_x86_64]`.

Note: clang gives a section named `.llvm.offloading` the type
`SHT_LLVM_OFFLOADING`, not `PROGBITS`, so raw SPIR-V placed there is
correctly reported as `SYCL_IMAGE_COVERAGE_UNKNOWN`. A real
`.llvm.offloading` section (a relocatable object built with
`--offload-new-driver -c`) holds LLVM `OffloadBinary` containers, versions 1
and 2; `extract/sycl_images.read_offload_binaries` reads each entry's
`triple`, so its targets are known (`tests/test_sycl_icpx.py` compares two
real objects). A linked shared library carries the per-target sections the
reader already knew.

## Real-compiler check (icpx 2026.2.0, OpenCL CPU)

Pairs built with icpx from conda-forge (`dpcpp_linux-64`, `intel-opencl-rt`)
and compared with `abicheck compare`:

| Edit | Result |
|---|---|
| AOT `spir64_x86_64` target removed | was `coverage_unknown`; fixed: `target_removed` (AOT image is a native ELF, target from `e_machine`) |
| `--offload-new-driver` vs old | `packaging_changed` (correct) |
| device-code-split, `-fno-sycl-rdc` | no image finding (correct: targets unchanged) |
| captured struct layout, `SYCL_EXTERNAL` signature, `queue&`→`queue` | caught by existing C++ kinds — confirms the reuse plan |
| kernel renamed or removed | now `sycl_kernel_removed` (plus the host-symbol findings) |
| `[[sycl::device_has(fp16)]]` added | was missed; now `sycl_kernel_aspect_required` |
| `[[sycl::reqd_work_group_size]]` added | was missed; now `sycl_kernel_launch_size_required` |
| `reqd_work_group_size(32)` → `reqd_work_group_size(1,32)` | now `sycl_kernel_launch_size_required` even when the stored sizes are both `[32, 1, 1]` |
| Namespace-scope, zero-argument kernel removed | now `sycl_kernel_removed` using the registration table. A CPU consumer confirms the name disappears from `get_kernel_ids()`. The campaign covers both offload drivers and packed relative relocations |
| `specialization_id<int>`→`<long>` | was missed; now `sycl_spec_constant_size_changed` |
| `specialization_id` removed | was missed; now `sycl_spec_constant_removed` |
| `device_global<int>`→`<long>` | was missed; now `sycl_device_global_size_changed` |
| `reqd_sub_group_size` added | now `sycl_kernel_launch_size_required` |
| USM, `accessor`/`buffer` dimension, `vec` width in host signatures | caught by existing C++ kinds |
| `SYCL_EXTERNAL` export removed, `-fsycl-allow-device-image-dependencies` | `sycl_device_export_removed`, also when the new image's export list is empty; only a missing export fact (an older reader, a failed read) leaves it undecided; without the flag the images export nothing on both sides, so nothing is reported (correct) |
| host signature of a function holding an unnamed-lambda kernel | was a false `sycl_kernel_removed` (the lambda's kernel name embeds the function); fixed: only kernels named by a namespace-scope type count |
| A named kernel widens a scalar capture or a captured record field | `sycl_kernel_argument_abi_changed`. A client using `kernel_bundle::get_kernel` and `handler::set_arg` launches the old image successfully and gets an invalid argument size from the replacement image. A changed producer value with identical argument types still launches |
| captured struct gains a `double` | `sycl_kernel_aspect_required` (fp64) plus the layout kinds (correct) |
| `queue&`→`queue`, `usm::alloc` parameter, `SYCL_EXTERNAL` parameter type | `func_params_changed` |
| `buffer<float,1>`→`<float,2>`, `float4`→`float8` | `func_removed` + `func_added` (`declaration_renamed`) |
| one `queue&` overload removed beside a host one | `func_removed`; `SYCL_OVERLOAD_SET_REMOVED` groups two or more entry points (by design) |
| any kernel edit | was a false `exported_object_alignment_reduced` on the runtime headers' `sycl::_V1::detail` per-kernel objects; fixed |

The two requirement kinds read the DPC++ property sets in the host binary
(`abicheck/extract/sycl_properties.py`); `operators/sycl.py` generates both
on `c_elf`'s `elf.sycl_props` role with a plain C compiler, in the same
layout. DPC++ also compiles both standard kernel hints with ignored and
unknown attributes treated as errors. Changing a group-size or vector-type
hint preserves the named kernel's compatibility verdict and the old
client's launch. Khronos CTS revision `9cdbac28` passed 162 assertions in
the two attribute cases on OpenCL CPU. The pinned AdaptiveCpp generic
compiler diagnoses both attributes as unknown with the same strict flags.

A changed specialization-constant default (`specialization_id<int> S{1}` →
`{5}`) is now `sycl_spec_constant_default_changed`; the new offload driver's
per-target sections are read as before. A `SYCL_EXTERNAL` function dropped
from `SYCL/exported symbols` is `sycl_device_export_removed`. `abiforge/run/sycl_dpcpp.py` holds these edits with
their ground truth and builds each with icpx: the checker's SYCL kinds and
verdict are judged against it, and where an edit declares one, a consumer
built against the old library runs with the new one on the OpenCL CPU device
(the execution oracle; a removed `SYCL_EXTERNAL` export really fails the
consumer's program build). `tests/test_sycl_icpx.py` runs every edit; CI's
`sycl-dpcpp` job installs the compiler (`scripts/install_dpcpp.sh`).
With the pinned toolchains on `PATH`, run the same coverage lane locally
after staging the historical release binaries.

```bash
fixture_root="$(mktemp -d)"
python -m abiforge.run.sycl_releases "$fixture_root"
ABIFORGE_SYCL_RELEASE_FIXTURES="$fixture_root" python scripts/run_sycl_lane.py
```

## Configuration space (from the DPC++ and SYCL 2020 documents)

Every option below changes what lands in the binary, so each is a `Flags`
field (`abiforge/model/config.py`) and a factor of the nightly covering array
(`abiforge/run/tiers.py`), not a seed.

| Factor | Values | Binary effect |
|---|---|---|
| `-fsycl-targets` | `spir64` (JIT), `spir64_x86_64` (AOT CPU), `intel_gpu_*` (~42), `nvptx64-nvidia-cuda` (sm_50…sm_90a, 15), `amdgcn-amd-amdhsa` (41 gfx), `native_cpu`, `spir64_gen` (deprecated) | image set and format |
| `-fsycl-device-code-split` | `per_kernel`, `per_source`, `off`, `auto` | number of images, kernel→image map |
| `-f[no-]sycl-rdc` | on, off | cross-TU `SYCL_EXTERNAL` linking |
| offload driver | `--offload-new-driver` (`.llvm.offloading`), old (bundles) | container format |
| `-fpreview-breaking-changes` | on, off | links `libsycl-preview`: another runtime ABI |
| `-fsycl-id-queries-range` | `int`, `uint`, `size_t` | id/range arithmetic width in kernels |
| `-fsycl-device-obj` | `spirv`, `asm`, `llvmir` | image payload |
| `-f[no-]sycl-device-lib` | `libm-fp32`, `libm-fp64`, `libc`, `all` | linked device libraries |
| `-fsycl-embed-ir`, `-sycl-std=2020` | on/off | extra IR image; language level |
| implementation | DPC++ (`libsycl.so`), AdaptiveCpp (`libacpp-rt.so`) | runtime ABI |

Language dimensions for operators: 19 standard aspects, 5 kernel attributes
(`reqd_work_group_size`, `work_group_size_hint`, `reqd_sub_group_size`,
`vec_type_hint`, `device_has`), 3 bundle states, 6 `access_mode`s, 6 targets,
~28 device-copyable leaf type classes (trivially copyable, 11 `std` forms,
`is_device_copyable` specializations, accessors, `local_accessor`, image
accessors, `stream`, `id`, `range`, `marray`, `vec`, `reducer`) in 3
compositions (array of, member, non-virtual base).

Sizing: the full product of the six main factors is 3·4·2·2·2·3 = 288 (×2
with AdaptiveCpp); a pairwise array is 12–16 nightly rows; the PR tier keeps
2–3 (JIT `spir64` and AOT `spir64_x86_64`, rdc on). Expected: ~100–130
operators, ~300 PR cells, ~1500 nightly cells, ~6–8 new `ChangeKind`s.

## Reusing the C++ machinery

SYCL is not a new language axis. The host side is Itanium C++, so:

1. `icpx`/`clang++ -fsycl` is one more `Toolchain` (family `dpcpp`); every
   existing C++ seed and operator runs on it unchanged.
2. Carrier seeds place existing C++ roles in device contexts — a function
   marked `SYCL_EXTERNAL`, a seed struct captured by a kernel or used as
   `device_global`/`specialization_id` type — so function and layout
   operators are reused through the carrier, as `elf.extra` does.
3. Build options above are `Flags` fields, so the covering array spreads them.
4. Only SYCL-only edits (images, attributes, aspects, kernel names, bundles,
   runtime inventory) get operators in `operators/sycl.py`.
5. The execution oracle builds the existing consumers with `-fsycl` and runs
   them on `ONEAPI_DEVICE_SELECTOR=opencl:cpu`.

## Measuring progress

`python -m abiforge.coverage ledger --write` regenerates the declared side;
a SYCL kind moves from `declared_uncovered` to `declared_covered` only when an
operator declares it, and into a `verified_floor` only from a tier run. For the real-compiler
edits that tier is `sycl`: run `python scripts/run_sycl_lane.py` (it checks the
floor), or run the `sycl` tests with `ABICHECK_EDIT_CORPUS_COVERAGE_DIR=DIR`
and raise it with `python -m abiforge.coverage report DIR --raise-floor sycl`.

## AdaptiveCpp (acpp 25.10.0, conda-forge CPU build)

A library built with `acpp --acpp-targets=generic` embeds an HCF container
(a `{.node` / `}.node` text tree in `.rodata`) instead of DPC++'s property
sets. `abicheck/extract/sycl_hcf.py` reads its images (target
`acpp-<variant>`) and each image's `SYCL_EXTERNAL` exports into the same facts
the DPC++ reader fills, so `sycl_device_export_removed` and the image kinds
apply unchanged. AdaptiveCpp names every kernel after its lambda (a
`single_task<K>` name type is not used), so its kernels never count as
consumer-visible. `tests/test_sycl_acpp.py` builds real libraries with acpp.

The L2 campaign also compiles the `multi_ptr` clients with AdaptiveCpp.
The checker runs the wrapper on a C++ translation unit and validates the
same signatures under the wrapper's SDK and generic target macros. The L4
replay cases use `generic`, `omp`, `omp.accelerated`, `omp.library-only`, and
combinations of `generic` with one OpenMP flavor from `--acpp-targets` in the
compile database. The library-only cases select the SDK's Clang as the CPU
compiler. The checker matches the recorded compiler to an installed
AdaptiveCpp driver on its PATH.
An explicit compiler selection takes precedence. The tests compare live and
saved snapshots for an inline body and public macro edit. They set a
different default target to verify that replay uses the recorded flag. GPU
targets and source facts from library-only builds with other CPU compilers
remain open.
The `address_space` and `is_device_copyable` CTS categories at `9cdbac28`
passed with AdaptiveCpp's generic target on CPU. The CTS skipped the FP16
address-space case because the device lacks half precision. It disables
`atomic_fence` and the core `atomic_ref` compare-exchange test for AdaptiveCpp.
The header campaign verifies compiler acceptance for both APIs.
