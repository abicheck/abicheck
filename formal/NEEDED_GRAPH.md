# Two calls through a transitive ELF dependency graph

For one frozen Linux x86-64 SysV executable, how many different outcomes
can replacing its shared objects produce? The answer depends on which
observations the caller retains and which binaries the model accepts.

For the profile below, keep the first failing **stage** or the ordered pair
of 32-bit return values and the process exit byte. At most **28** outcomes
are possible for each fixed executable. One real executable attains all
28. A comparison that only keeps the exit byte loses information even on
successful runs. This is a result about these observations. It does not
count possible ELF edits, supplier identities, or all C and C++ failures.

## Contracts and their evidence

| Contract | Guarantee | Evidence of loss |
| --- | --- | --- |
| Eager binary binding | Every reachable name is present, each named version requirement is satisfied, each import has a definition in scope | A missing reachable object, an unmet named version requirement after loading, or an unsupplied import after admission |
| Return values for a fixed client | A run exists and all allowed runs give the same two expected words | One of the three binding failures, a changed first return, or a changed second return after the first agreed |
| Deployment alternatives | Every new choice binds and yields a pair possible in one old choice | A failed binding, a first value absent from all old pairs, or a second value absent after the same first value |
| Source compatibility | Outside this proof | The client uses assembler and the C++ readers have C linkage |

The alternatives contract allows dropping choices. It is vacuously true for
an empty new family. It excludes newly reaching any binding failure, even one
that an old family could also encounter. For an actual replacement the old
run is required to succeed. The two return witnesses distinguish **sites**
of the same result mechanism. A behavioral change does not by itself imply
a violation of the published binary interface.

### Proof map

* [NeededGraph](lean/AbiLean/NeededGraph.lean) proves total FIFO traversal
  with no user-supplied fuel. A visit consumes the outgoing edges of a
  previously unseen name. Duplicate requests and cycles terminate.
  `order_iff` relates the traversal to inductive queue steps, `mem_order`
  to reachability by paths, and `order_nodup` proves uniqueness of names.
  A requested missing name remains in the closure as a leaf.
* [NeededBinding](lean/AbiLean/NeededBinding.lean) and
  [NeededLink](lean/AbiLean/NeededLink.lean) work with arbitrary finite
  catalogs and import vectors. Lookup compares version **names** across
  objects. Admission of a version by the required dependency is separate
  from selection of the earliest matching symbol in the global scope.
  `NeededLink.complete` gives necessary and sufficient local evidence for
  one unique failing stage. The stage need not have a unique failing row.
  [NeededPrefix](lean/AbiLean/NeededPrefix.lean) characterizes the exact
  first failed request, committed prefix, and unchanged words.
* [GnuImage](lean/AbiLean/GnuImage.lean) proves parser equivalence to a
  program-header and dynamic-record grammar. `read_bytes` and `tag_bytes`
  relate memory and tags to file offsets. `slice_fast` proves agreement
  between the kernel and compiled implementations of slicing.
  [GnuTables](lean/AbiLean/GnuTables.lean) checks the dynamic table shapes
  and proves that the two relocation slots are distinct.
  [NeededFiles](lean/AbiLean/NeededFiles.lean) connects names and symbols
  to the actual winning file, even with duplicate catalog rows.
* [NeededAgreement](lean/AbiLean/NeededAgreement.lean) gives
  `domain_iff` and `returned_iff` on complete byte arrays. A failed bind
  needs no call-shape premise. For a successful bind the two selected
  targets must satisfy the instruction and record grammar. `none` means
  outside the domain. `placement_exists` prevents an empty quantifier
  over the selected code mappings.
* [NeededRelocation](lean/AbiLean/NeededRelocation.lean) starts from the
  file's original PLT tail words. `relocation_execution` applies the
  sequential loader to them, preserves all other word addresses and
  executes the [machine](lean/AbiLean/NeededMachine.lean) for every
  admissible pair of load biases and all initial argument, result and R12
  values. At steps 3 and 9 control reaches the selected definitions. Steps
  5 and 11 are the two returns. Step 13 combines the words and step 16 exits.
  On a symbol error `partial_update` describes the committed words and
  the untouched suffix. The model does not transfer control to the caller
  after a failed bind.
* [NeededRecord](lean/AbiLean/NeededRecord.lean) derives both four-byte
  loads from a single eight-byte record. `returned_readers` relates the
  literal provider instruction bytes to the earlier
  [field-access model](lean/AbiLean/SysvAccessProjection.lean).
  `frozen_record` fixes the address and bytes across replacements.
* [NeededContract](lean/AbiLean/NeededContract.lean) defines `Seen` using
  paths, a FIFO relation, first matches, word constraints and actual
  register states of the small-step model. This relation calls neither
  the inspector nor its instruction-shape recognizer. It shares the ELF
  grammar, low-level decoding primitives and machine semantics. `seen_iff`
  proves reflection and preservation on supported inputs. `binding_complete`
  is independent of the instruction grammar. `replacement_complete`
  gives the unique first failing site or stage for the pair contract.
* [NeededCover](lean/AbiLean/NeededCover.lean) obtains the finite bound from
  the executable alone. Four-byte reads fit at offsets 0 through 4, including
  overlapping unaligned windows. Both returns use the same record. The exit
  byte equals `(16 * first + second) mod 256`. Thus there are at most
  `5 × 5 + 3` observations. Changing a displacement need not change the
  value. Changing either value requires a different displacement here.
* [NeededAlternatives](lean/AbiLean/NeededAlternatives.lean) proves
  `complete`, `compare_domain`, `compare_correct` and `small_comparison`.
  Even infinite families of supported choices have subfamilies of at most
  28 deployments per side giving the same verdict. This is an existence
  theorem. The finite checker takes explicit lists and does not discover
  representatives of an arbitrary predicate. The choice of deployment is
  made once before both calls.
* [WindowWitness](lean/WindowWitness.lean) contains full GNU ld images
  compressed by sharing literal list constructors. Kernel reduction checks
  25 successful pairs and three failures. `minimal` proves that no list
  of fewer than 28 supported catalogs can cover the observations of this
  executable. `exit_insufficient` refutes recovery of the two words from
  the exit byte. `correlated` shows why separate per-call sets lose the
  difference between old pairs (7,7), (11,11) and the new pair (7,11).

## Exactly which files and executions

The search input is an ordered inventory of literal basenames and complete
file bytes. It stands for already eligible files in a closed namespace.
First occurrence wins. Every supplied file must parse, even if unreachable.
Only reachable providers enter symbol lookup. The FIFO order uses the
declared order of repeated DT_NEEDED entries. A missing node can still be
listed in diagnostic output. Its descendants are unknown.

The byte parser accepts a constrained GNU ld.bfd layout. ELF64 is
little-endian. ET_EXEC and ET_DYN have two nonoverlapping PT_LOAD segments
(RX then RW), an embedded PT_DYNAMIC and a fixed dynamic tag layout. The
client requests the Linux x86-64 interpreter. Sections are irrelevant to
Lean. Each object uses the one-bucket SysV hash chain covering both non-null
symbols. Each DSO defines a SONAME base version, one non-base version, one
versioned ordinary function and the absolute version symbol. Only the
ordinary function and non-base version are exposed. The client has two
strong versioned imports, two VERNEED entries and two distinct eager
R_X86_64_JUMP_SLOT relocations with zero addends. Providers can depend on
other objects but have no imports or relocation work of their own.

The executable reloads RDI with the same record address for both calls.
Each signed relative CALL reaches an indirect RIP-relative PLT jump through
the corresponding GOT word. Relocation order must agree with call order.
Readers are MOV EAX from RDI with offset zero or a nonnegative disp8, then
RET. The client saves the first result in R12D, combines both results,
and issues Linux exit. A single saved continuation abstracts the stack.
These finite paths terminate. An unsupported instruction gives no verdict
about divergence. [ReturnLimits](lean/AbiLean/ReturnLimits.lean) treats
the obstruction to finite return evidence for unbounded computations.

## Replay

Use Lean 4.15.0, Linux x86-64 with glibc, GNU binutils, GCC/G++ and Python
with pyelftools. For the second compiler use Clang and Clang++. Run from
the repository root with fresh output directories.

```sh
(cd formal/lean && lake build && lake env lean NeededAudit.lean)
(cd formal/lean && lake env lean -j1 -s 131072 WindowWitness.lean)
bash formal/experiments/needed_replay.sh /tmp/needed-gcc
bash formal/experiments/needed_replay.sh /tmp/needed-clang clang
```

The script builds the client once per language and compiler, changes the
directory of shared libraries, and checks actual glibc diagnostics and
exit status against the model. The 25-pair sweep uses the same executable
bytes and a **separate** fixed probe to expose both registers through
stdout. Both processes must bind to the same providers. Python uses ELF
sections and LD_DEBUG logs to check names, order, versions, addresses and
outcomes. The CLI takes one client and any number of files.

```sh
cd formal/lean
root=/tmp/needed-gcc/images/c17
lake env lean --run NeededInspect.lean -- --values "$root/client" "$root"/diamond/*.so.1
```

| Experiment | Native evidence |
| --- | --- |
| Diamond and cycle | Right wins before the deeper shared provider. Leaf supplies the second result. The pair (7,11) exits 123 |
| Changed displacement | The same winners return (11,11) and exit 187 |
| Reversed siblings and version skip | Traversal order changes the winner. An earlier wrong symbol version can be skipped |
| Missing dependency | The leaf file is absent before version checks |
| Missing version | The required right library lacks TAG_1.0 |
| Missing second symbol | The first binding appears in the trace before read_b fails |
| Window sweep | 25 distinct pairs give nine successful exit values. Nine pairs exit zero |

The two failure paths for missing file and missing symbol both exited 127
on the development host. This number is not part of the failure contract.
The CLI reports only complete relocation plans. The prefix theorem gives
the earlier writes in the model. A glibc binding log does not expose those
memory writes directly. Nineteen one-byte negative controls are passed
only to the inspector. They test unsupported input handling.

The replay generates GraphWitness.lean with the exact two replies, three
failure payloads, first committed patch and loss of the first return despite
successful binding. WindowWitness.lean proves the observation bound is
attained. Both files use kernel reduction on embedded bytes. The Lean CI
job checks the frozen certificate. The language job records freshly
generated sources and reports separately, since linker output can vary.
The combined replay above checks the freshly generated certificates too.

## Trust and open obligations

The claims are about Lean's model. File acquisition, the outside association
between a native trace and an embedded array, and the fidelity of the
specification to Linux, glibc and the processor remain external obligations.
The proofs need no compiler-correctness premise about how the embedded bytes
were produced. They do not certify a compilation from C or C++ semantics.

The profile assumes normal auxiliary headers, stable mapped bytes, no
interfering metadata aliases or external changes, valid stack and syscall
conditions, and a closed set of eligible files. The parser does not check
all effects of auxiliary headers, pairwise disjointness of dynamic tables,
or the complete OS address-space layout. Base-version symbol requests are
outside the intended correspondence. Platform defaults, path search,
aliases, preload and audit hooks, multiple namespaces, GNU hash, weak and
hidden symbols, lazy binding, IFUNC, TLS, constructors, internal DSO
relocations, C++ object semantics, exceptions, concurrency and arbitrary
programs are outside this profile. The [relay extension](RELAY_GRAPH.md)
covers eager function imports from reachable DSOs and distinguishes
relocation order from lookup order. The [data profile](DATA_RELOCATION.md)
follows one exported pointer initialized by RELATIVE. General object
initialization remains open.
