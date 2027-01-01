# When the relocated pointer crosses a page boundary

A client can bind every symbol and still fail on its first data read.
The same executable and two function providers as in the
[data replacement experiment](DATA_RELOCATION.md) now accept a wider
class of data libraries. The four-byte word may be unaligned, cross a
page boundary, or include zeros supplied by the loader. Once binding
finishes, either of two pages can become inaccessible.

The [two-reader experiment](SHARED_READS.md) replaces the second
function provider with another pointer reader. It keeps that new host
fixed while varying the data owner. This adds partial overlap and
second-call faults that record the first return.

[PageCertificate](lean/AbiLean/PageCertificate.lean) states the results
over loader refusal and the instruction machine. Given a successful old
run, a supported replacement and independently chosen legal placements
and page modes, Lean proves both directions of the following criteria.

| What the client requires | Local evidence of loss |
| --- | --- |
| Complete eager installation | Missing dependency, failed version admission, or unresolved definition |
| Preserve both results and the exit byte | A loader refusal, the first denied byte of a reached load, or the first different byte of the selected word |
| Preserve a successful exit with the same status | A loader refusal, the first denied byte of a reached load, or a different low nibble of the first selected byte |
| Preserve every possible outcome when the mode can vary | One old event and a different new event under the old event's canonical mode |

The last row compares sets. It allows the two runs to choose different
modes. The first three rows describe particular replacements and
environments. Changing only the environment can cause the read failure.
To attribute it to the library, hold the policy fixed. None of these
contracts asks whether a C or C++ client can be rebuilt.

## One example, three observations

The same versioned pointer resolves to offset 12286 in two libraries.
The last two bytes of the word start at the next page, offset 12288.

| Case | Bytes at 12286 through 12289 | First return | Second return | Exit |
| --- | --- | ---: | ---: | ---: |
| `file2` | `35 44 55 64` | 1,683,309,621 | 11 | 91 |
| `bss2` | `35 44 00 00` | 17,461 | 11 | 91 |

[The provenance theorem](lean/PageRealized.lean) checks the RELA addend,
the four mapped bytes and both ends of the containing PT_LOAD. For
`bss2` the file-backed region ends at 12288 and the mapping ends at
16384. For `file2` both end at 16384. The first difference is byte 2.

Both exits are 91 because the client
exits with `(16 * first + second) % 256`. Protect the last page after
binding and both runs fail instead at `read_a+10`, byte 2 of the word.
Protect the preceding page and the pointer read fails first at
`read_a+7`, byte 0 of the eight-byte slot. The kernel checks
[zero_fill_collision](lean/PageRealized.lean) at every admitted placement.

A second pair, `bss4` and `bss5`, returns zero in both cases. When the
last page is inaccessible the same instruction faults on byte 0, with
the same reason, at offsets **12288** and **12289** respectively.
[Address sensitivity](lean/PageRealized.lean) proves equality under
both address-hiding views in every mode. Neither full set of possible
events includes the other. A checker that discards the address cannot
decide this stronger contract from those views alone.

## What is connected in Lean

The input is the complete ET_EXEC, the two named readers, and either a
named data ELF or an absent file. The host and graph follow the
[earlier grammar](DATA_RELOCATION.md#from-elf-bytes-to-registers).
The owner has one read-only and one writable PT_LOAD. The latter ends
at or before 16384. The sole relocated pointer is initialized, aligned
to eight bytes and lies in [8192, 12288). Its nonnegative RELA addend
selects four mapped bytes in [8192, 16384), disjoint from the slot.
The new policy acts on [8192, 12288) and [12288, 16384) relative to the
owner. On each page it permits access, denies permission or removes the
mapping. The choice remains fixed during both calls.

| Step | Statement and boundary |
| --- | --- |
| Raw bytes | [PageImage](lean/AbiLean/PageImage.lean) proves the parser equivalence and characterizes each mapped byte by a file offset or the zero-filled tail up to `p_memsz`. Padding beyond that limit is outside the grammar. Dynamic metadata stays file-backed. [PageTables](lean/AbiLean/PageTables.lean) checks the relocation and object bounds. |
| Inventory and binding | [PageFiles](lean/AbiLean/PageFiles.lean) relates the parsed owner to [the lookup graph](lean/AbiLean/DataLink.lean). The client needs both readers. The first needs the owner. GNU version requirements and SysV hash lookup select strong definitions. The install relation determines the two eager JUMP_SLOTs, one GLOB_DAT and one RELATIVE write. |
| Domain and projection | [PageModel](lean/AbiLean/PageModel.lean) separates a relational specification of access from the executable inspector. `domain_iff` and `inspect_iff` give both directions. [PageCertificate.coverage](lean/AbiLean/PageCertificate.lean) characterizes the domain by existence of a unique graph or machine event at each permitted placement and mode. Unsupported inputs have no compatibility verdict. |
| Memory and control | [PagePlacement](lean/AbiLean/PagePlacement.lean) separates the four writes. [PageExecution](lean/AbiLean/PageExecution.lean) checks both load widths on one relocated byte map in **every** permutation of those writes. The PLT transfer, GOT reads, pointer dereference, return states and process exit use the instruction semantics. `no_divergence` excludes an infinite live run for all initial modeled registers once installed. |
| Faults | [PageCPU.Trap](lean/AbiLean/PageCPU.lean) needs a reachable register state, MOV bytes at the live PC, a first denial at RAX plus the index, and a stopped step. A decoder failure alone cannot establish a trap. [PageRead](lean/AbiLean/PageRead.lean) handles an arbitrary width. A missing allowed byte leaves a read unsupported. |
| Earlier results | [PageRefinement](lean/AbiLean/PageRefinement.lean) embeds the initialized data profile under normal permissions. At placements valid for the larger owner, successful instruction runs coincide. The new view retains the refusal stage and drops request names fixed by the host. |

### Witnesses and nondeterminism

For a successful old pair, [pair_loss](lean/AbiLean/PageCertificate.lean)
gives **17** mutually exclusive causes with the declared witness meanings.
Three are loader refusals. There are two reasons for denying the slot,
four byte positions times two reasons for the word, and four possible
first differences in a readable word. [Changed.sources](lean/AbiLean/PageContract.lean)
traces a differing byte to both mapped sources. For the exit contract,
[exit_loss](lean/AbiLean/PageCertificate.lean) and
[hidden_iff](lean/AbiLean/PageExit.lean) replace four differences by
one low-nibble test, leaving **14** causes.
[PageRealized](lean/PageRealized.lean) realizes every cause and proves
that deleting any one leaves a gap on a single frozen host. A different
definition of a cause may group these witnesses differently.

[PageModes](lean/AbiLean/PageModes.lean) exhausts the nine page choices.
A slot denial masks the last page, so five modes suffice. One admitted
candidate yields exactly one event if binding fails, three if the
linked word stays on the slot page, or five if the word touches the
last page. All five are necessary in that last case.

[PageAlternatives](lean/AbiLean/PageAlternatives.lean) proves that each
possible event has a replay mode determined by that event alone. Use
open pages for returns and loader refusals. For a fault, deny only the
failed page with the indicated reason. A mismatch in this mode rules out
that old event in **every** new mode. Reversing the comparison detects
new possibilities. Mutual inclusion is equivalent here to pointwise
agreement under every shared mode. This depends on the ordered reads and
the availability of all nine choices.

### How many cases preserve every observation?

The next table hides the relative fault address. It retains the refusal
stage or the PC offset, denied index and reason. On success it uses
the indicated return information. All numbers below are **exact minima
for the pinned host** over the entire admitted input domain.

| Successful observation | Distinct observations, one mode per candidate selection | Candidate selections if all modes can be reused |
| --- | ---: | ---: |
| Both 32-bit returns and exit | 2³² + 13 | 2³² + 3 |
| Only the exit byte | 29 | 19 |

A candidate is a named file or absence. [PageViews](lean/AbiLean/PageViews.lean)
proves code equality exactly when the views agree on attainable events.
The second return is fixed. [DataSharp](lean/DataSharp.lean) constructs
every 32-bit first value by editing four bytes of a real file. There
are 16 successful exit values for this client. Add three refusal stages
and ten distinct fault views. [PageWitness.minimum](lean/PageRealized.lean)
proves the upper and lower bounds. These are existence results, with
no exhaustive run of billions of inputs.

One file can demonstrate several faults under different permissions.
[PageGroups](lean/AbiLean/PageGroups.lean) counts candidate selections
separately. [PageMinimum](lean/PageMinimum.lean) exhibits four files
covering the four possible denied indices with distinct normal results
even after reducing to exit values. They can serve as representatives
of those normal outcomes too. Each installation supplies at most one
normal outcome, giving the matching lower bound.

With relative fault addresses retained, [PageBound](lean/AbiLean/PageBound.lean)
proves an **upper bound** of 2³² + 9,219 for any fixed admitted host.
The extra terms are 3 refusals, 512 aligned slot locations times two
reasons, and 4,096 word starts reaching the last page times two reasons.
Sharpness of this address-sensitive bound remains open. Absolute ASLR
addresses are outside this count.

### Overlapping writes

A separate [order theorem](lean/AbiLean/PageOrder.lean) considers any
list of eight-byte writes and a fully backed read window. The read result
is invariant under all permutations exactly when it is denied or all
writers of each observed byte agree there. Otherwise swapping the last
two writes of a suitable order exhibits the difference. The executable
test `stable` is proved equivalent to invariance. The ELF profile here
admits disjoint writes. A future loader proof must derive the allowed
orders for any overlapping writes it admits.

## Reproduce

Run from the repository root with Lean 4.15.0.

```sh
bash formal/experiments/page_kernel.sh
```

The script checks the earlier data certificates, then the pinned
[whole ELF inputs](lean/PageWitness.lean), their consequences and the
[transitive axiom audit](lean/PageAudit.lean). The certificates use
kernel reduction in batches of four. Allow about 5 GiB for a single
certificate process on the measured Linux build. This path runs no
native fixtures. A regular `lake build` checks the library modules.
Use the script to check the literal inputs and lower bounds as well.

For fresh native fixtures use Linux x86-64 with 4096-byte pages, glibc,
GNU ld.bfd, Python with pyelftools and the matching C and C++ drivers.
Use separate output directories.

```sh
bash formal/experiments/page_replay.sh "$(mktemp -d)" gcc
bash formal/experiments/page_replay.sh "$(mktemp -d)" clang
```

[page_access](experiments/page_access.py) builds 12 owners per build
with six word starts from 12284 through 12289 and two choices for the
last page. The unchanged executable runs with open pages. A separate
two-word probe records both values. Loader logs check bindings. An
auxiliary RTLD_NOW probe checks the relocated pointer, applies
`mprotect` or `munmap` after binding and records the signal code, fault
address and RIP. The probe calls the same reader code. It does not run
the original executable under changed permissions.

[page_combined](experiments/page_combined.py) repeats all nine modes,
denying the last page first when both are denied. The two scripts compare
with [PageInspect](lean/PageInspect.lean) under `--check-lean`.
[page_witness](experiments/page_witness.py) independently reads the files
and native observations for five representative modes and emits Lean
literals. It ignores CLI predictions. The script checks that the C17 and
C++17 certificates coincide within each compiler build. Compiler versions
can change the bytes across builds.

On GCC 14 and Clang 19 with glibc 2.41 and binutils 2.44, the nine-mode
experiment compared 432 observations across four language builds.
64 returned, 184 reported SEGV_ACCERR and 184 reported SEGV_MAPERR.
Four additional inputs per build went to the reader alone. It declined
a word overlapping the slot, one past the mapping limit, an oversized
segment and an unsupported instruction. These checks sample the Linux
correspondence. The proof quantifies over the declared input grammar.

## Trust and remaining work

The proofs check Lean definitions against each other and evaluate
literal files. They rely on the specified ELF, graph, page and instruction
semantics. The link between captured bytes and an actual kernel run,
the probes and signal normalization, glibc lookup and mapping, hardware
fault priority, and the effects of permission-changing system calls
remain external. The model treats a signal as a terminal observation.
It does not simulate signal handlers, retries or concurrent remapping.

The grammar omits general file search, weak or hidden interposition,
GNU hash lookup, constructors, COPY, TLS, IFUNC, lazy binding, arbitrary
aliases and mutation. The unaligned MOVs are machine observations.
They carry no claim about defined source-language dereferences.
C++17 readers use C linkage. Virtual dispatch, exceptions and raw source
translation need their own proofs. The [expansion plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
separates these obligations from [finite relay cycles](RELAY_GRAPH.md)
and the [limits of deciding arbitrary returns](DSO_SCOPE.md#limits-of-finite-evidence).
