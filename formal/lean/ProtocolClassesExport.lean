import AbiLean.ProtocolClasses

open AbiLean.ProtocolClasses AbiLean.ProtocolTables

def modelName : Model → String
  | .shared => "shared"
  | .perSelector => "per_selector"

def selectorNames (t : Table) (S : List (Selector t)) : String :=
  " ".intercalate (S.map fun s => t.selectors[s.val]!)

def printClasses (t : Table) (m : Model) : IO Unit := do
  let deps := dependencies t m
  for s in List.finRange t.deps.length do
    let r := representative deps s
    IO.println <| s!"{t.name},{modelName m},{t.selectors[s.val]!}," ++
      s!"{classId deps s},{t.selectors[r.val]!},{irreducible deps s}"

def printMinima (t : Table) (m : Model) : IO Unit := do
  let label := s!"{t.name},{modelName m}"
  let observations := observationSchedule (dependencies t m)
  let detections := detection t m
  let builds := buildSchedule t m
  let count := t.deps.length
  IO.println s!"{label},observations,{count},{observations.length},{selectorNames t observations}"
  IO.println s!"{label},detection,{count},{detections.length},{selectorNames t detections}"
  -- Any nonempty set of atoms is a candidate change to build.
  let names := " ".intercalate (builds.map fun a => (atomNames t m)[a]!)
  IO.println s!"{label},builds,{2 ^ builds.length - 1},{builds.length},{names}"

def main (args : List String) : IO Unit := do
  let minima ← match args with
    | [] => pure false
    | ["--minima"] => pure true
    | _ => throw (IO.userError "usage: ProtocolClassesExport.lean [--minima]")
  IO.println <| if minima then "protocol,change_model,objective,candidates,minimum,schedule"
    else "protocol,change_model,selector,class,representative,irreducible"
  for t in AbiLean.ProtocolTables.all do
    for m in models do
      if minima then printMinima t m else printClasses t m
