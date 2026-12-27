import AbiLean.BuildOptions

open AbiLean.BuildOptions

private def levelName : Level → String
  | .l0 => "L0"
  | .l2 => "L2"
  | .l512 => "L512"

/-- The constructor name without its namespace. -/
private def name {α : Type} [Repr α] (v : α) : String :=
  ((reprStr v).splitOn ".").getLast!

private def maybe (v : Option Nat) : String := (v.map toString).getD "-1"

private def outcome (b : Build) : List String :=
  let k := key b
  let l := layout k
  [levelName k.level, toString k.openmp.toNat, toString l.size, toString l.alignment,
   maybe l.wideAt, maybe l.lockAt, toString l.tailAt]

private def line (cells : List String) : IO Unit :=
  IO.println (String.intercalate "," cells)

/-- The twelve builds, or with `--layouts` the 120 header states. -/
def main (args : List String) : IO Unit := do
  let measured := ["level", "omp_on", "size", "align", "wide_at", "lock_at", "tail_at"]
  if args.contains "--layouts" then
    line (["isa", "feature", "openmp"] ++ measured)
    for i in isas do
      for w in features do
        for o in openmps do
          line ([name i, name w, name o] ++ outcome ⟨i, w, o, .none, .none⟩)
  else
    line (["index", "isa", "feature", "openmp", "codegen", "link"] ++ measured)
    for (b, n) in schedule.zip (List.range schedule.length) do
      line ([toString n, name b.isa, name b.feature, name b.openmp, name b.codegen,
        name b.link] ++ outcome b)
