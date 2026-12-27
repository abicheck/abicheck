### Fixed

- **`actions/check-libraries` works after the base branch moves on** — on a
  pull request whose base branch had received commits since it was opened, the
  Action could stop with `Expected the PR merge checkout with the event base
  as first parent`. It now takes the base from the merge commit it checked
  out, as the other Actions do, and records that commit in the report. A
  checkout that is not the merge commit of the pull request is still refused,
  with a message that says what to change.
