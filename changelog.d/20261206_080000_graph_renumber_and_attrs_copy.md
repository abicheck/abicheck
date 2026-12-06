### Performance

- Renumbering closure markers in a snapshot's graph rewrites only the strings
  that can hold a marker, once per distinct string, instead of every string
  of the graph and a whole-document comparison afterwards.
- Graph nodes, edges and facts copy their JSON `attrs` with a type-dispatched
  copy instead of `copy.deepcopy` (several times faster; anything not plain
  JSON still goes to `deepcopy`).
