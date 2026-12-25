# Does the checker say the right thing about a real release?

Fixed before abicheck was run on any of these files.

* **Pairs.** Every held-out library whose shared library keeps its SONAME from Ubuntu 22.04 to 24.04 ([`pairs.csv`](pairs.csv)), so that a client built against the old release does start with the new one. Input: the distributed (stripped) binary and the public headers the survey sampled.
* **Sample of findings.** 120 findings of grade `COMPATIBLE_WITH_RISK` or above, drawn at random with seed 20261225 from all findings, at most 10 per library.
* **Sample of silence.** 60 declarations drawn from those the survey says were edited and no finding names, and 60 drawn from all public declarations no finding names; same seed and cap.
* **Oracle.** A small client of the declaration, never a checker: it is compiled against the old headers, linked to the old library and run with both libraries, then compiled against the new headers. For a function it takes the address at the old type and binds the symbol; for a record it prints `sizeof` and each member's offset; for an enumerator or a macro it prints the value.
* **Verdict.** *False finding*: the client shows no effect of the stated grade. *Missed*: the client breaks, is rejected or prints another value, and the report is silent. A case the client cannot decide is read by hand and counted apart.

**Amendment**, made while the comparisons ran and before any finding was sampled or probed: `exported_not_public` and `public_not_exported` are left out of the sample of findings. They state a standing property of one release, not a change, and with at most 60 headers per library given they are bound to name exports of the headers that were not.
