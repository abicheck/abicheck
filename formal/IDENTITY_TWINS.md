# Qualified owner identity

[GENERATED_EDITS.md](GENERATED_EDITS.md) covers more kinds of confusable names.

Run `python -m abiforge.run.identity_twins OUT --driver g++ --seed 0`.
A seed permutes four nested scopes with the same leaf record, forward
declaration, alias and overloaded function names. Reverse the declaration
order in the new header and move one member in just one scope, then repeat
for each other scope. A separate compiled offsetof probe supplies the
expected identity and direction. The unchanged control reverses order only.
Inspect `identity.json` and the corresponding case reports. This projection
does not establish ELF provider identity or general overload resolution.

For isolated reduction, pass `--replay left::api::Record` and a fresh
output directory containing axes.json with a declarations array of qualified
names from the campaign. Each normal run writes axes.json for its seed.
The replay writes failure.json containing null on agreement or when the edit
was removed. Otherwise it records the phase, rule, owner, expected and observed
offset changes. The input only accepts unique names from the fixed fixture.
