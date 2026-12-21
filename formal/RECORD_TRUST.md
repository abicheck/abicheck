# Record assurance trust object, version 1

The optional record checker emits `trust` on every result, including unknown
and conflicting results. Its claim is limited to old public field starts in
bits. The report retains its top-level verdict and assurance independently.

The record and common target identify the scope. The target is null when
there is no matching pair. Observations identify a side, target and source.
An empty fields list conveys no positive result. Each field records status
and a nullable preservation result. Assumptions are stable codes. The
unverified list names properties outside this check, even on success.
