# Does the checker say the right thing about a real release?

Fixed before abicheck was run on any of these files.

* **Pairs.** Every held-out library whose shared library keeps its SONAME from Ubuntu 22.04 to 24.04 ([`pairs.csv`](pairs.csv)), so that a client built against the old release does start with the new one. Input: the distributed (stripped) binary and the public headers the survey sampled.
* **Sample of findings.** 120 findings of grade `COMPATIBLE_WITH_RISK` or above, drawn at random with seed 20261225 from all findings, at most 10 per library.
* **Sample of silence.** 60 declarations drawn from those the survey says were edited and no finding names, and 60 drawn from all public declarations no finding names; same seed and cap.
* **Oracle.** A small client of the declaration, never a checker: it is compiled against the old headers, linked to the old library and run with both libraries, then compiled against the new headers. For a function it takes the address at the old type and binds the symbol; for a record it prints `sizeof` and each member's offset; for an enumerator or a macro it prints the value.
* **Verdict.** *False finding*: the client shows no effect of the stated grade. *Missed*: the client breaks, is rejected or prints another value, and the report is silent. A case the client cannot decide is read by hand and counted apart.

**Amendment**, made while the comparisons ran and before any finding was sampled or probed: `exported_not_public` and `public_not_exported` are left out of the sample of findings. They state a standing property of one release, not a change, and with at most 60 headers per library given they are bound to name exports of the headers that were not.

## Result

Checker: commit `68a5991c3`, CastXML headers, before any fix made from this study. Of the 84 pairs, 78 gave a report. KF5CoreAddons did not parse, cpprest and fcl ran out of memory, phonenumber ran out of time, and heif and openjp2 were refused because their headers moved to another include directory.

| Sample | Size | Wrong | Undecided |
|---|---:|---:|---:|
| Findings | 120 | 12 false (10 %) | 1 |
| Edited declarations no finding names | 60 | 3 missed (5 %) | 0 |
| Any declarations no finding names | 60 | 0 missed of 35 decided | 25 |

The rates hold for these samples. With at most 10 cases per library they are not rates per finding. "Not false" means that the reported fact is in the two releases; it does not say that its grade is the best one.

**False findings.** Seven are `public_reachability_changed` for C library names in Qt6Qml, a kind that made up 2944 of the 6990 findings. The header parse had dropped 56 of 60 headers on one side, and the comparison took the missing declarations for non-public ones. Two are `func_became_inline` for members of sdbus-c++ that got a member template of the same name. One each: `typedef_base_changed` for a renamed handle tag in openal, a parameter change between two unrelated lambda instantiations in sdbus-c++, and a static assertion that GLib's macros, not GStreamer, had changed.

**Missed edits.** The value of `GINACLIB_MICRO_VERSION` (macros were compared only when a library had exactly one public header), the removed macro `Q_QUICK_EXPORT` in Qt6Qml, and a removed conversion operator in TKernel. The last two are in headers the parse dropped: Qt headers need `-fPIC`, and Open CASCADE uses `std::tr2::direct_bases`, which Clang lacks.

**Since then.** Fixed with tests: the reachability finding, the renamed handle tag and the macros of libraries with several headers. The other causes are in [known gaps](../../../../docs/contribute/known-gaps.md). The 84 pairs were not compared again with the fixed checker, so there is no "after" rate. Four were, on the branch of this study: in Qt6Qml the reachability findings went from 2941 to 0, in openal the breaking findings from 30 to 1, in ginac the changed release number is named, and sdbus-c++ kept its two wrong kinds.
