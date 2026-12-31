import AbiLean.SysvCxxVirtualSubobjects

open AbiLean.SysvCxxVirtualSubobjects

def emit (nested : Bool) (fixture : Fixture) : Option String := do
  let (arms, tail) := fixture
  let requests := arms.map fun arm => (arm.payload, nestedRequests 8 arm.virtuals)
  let row := if nested then nestedLayout nestedSubobjects requests tail else layout testLeaves arms tail
  let observe (owner : Nat) (ids : List Nat) := ids.mapM fun id => do
      let root ← row.virtualOffsets.lookup id
      let word := displacement owner root
      return [toString root, toString word, toString word]
  let fields ← (arms.zip row.armOffsets).mapM fun (arm, owner) => do
    let ids := if nested then firstVisits [] (nestedRequests 8 arm.virtuals).preorder else arm.virtuals
    let paths ← observe owner ids
    return toString owner :: paths.flatten
  let nestedFields ← row.virtualOffsets.mapM fun (id, owner) => do
    if !nested then return []
    return (← observe owner (nestedChildren id)).flatten
  let schedule := arms.map fun a => s!"{a.payload}:{String.intercalate "+" (a.virtuals.map toString)}"
  let trace := [toString row.size, toString row.alignment] ++ fields.flatten ++ nestedFields.flatten
  return s!"{String.intercalate ";" schedule},{tail},{String.intercalate ":" trace}"

def main (args : List String) : IO UInt32 := do
  match args with
  | [] =>
    for fixture in fixtures ++ composedFixtures do
      match emit false fixture with
      | some row => IO.println row
      | none => return 1
    return 0
  | ["nested"] =>
    for fixture in nestedFixtures do
      match emit true fixture with
      | some row => IO.println row
      | none => return 1
    return 0
  | ["slots"] =>
    for (name, swapped, wide) in [("old", false, false), ("new", true, false),
        ("control", false, false), ("shifted", false, true)] do
      IO.println (String.intercalate "," (name :: (slotProfile swapped wide).map toString))
    return 0
  | ["nested-slots"] =>
    for (name, swapped) in [("old", false), ("new", true), ("control", false)] do
      match nestedSlotProfile swapped with
      | some row => IO.println (String.intercalate "," (name :: row.map toString))
      | none => return 1
    return 0
  | _ => return 1
