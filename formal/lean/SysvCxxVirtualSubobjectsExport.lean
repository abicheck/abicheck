import AbiLean.SysvCxxVirtualSubobjects

open AbiLean.SysvCxxVirtualSubobjects

def emit (fixture : Fixture) : Option String := do
  let (arms, tail) := fixture
  let row := layout testLeaves arms tail
  let fields ← (arms.zip row.armOffsets).mapM fun (arm, owner) => do
    let paths ← arm.virtuals.mapM fun id => do
      let root ← row.virtualOffsets.lookup id
      let word := displacement owner root
      return [toString root, toString word, toString word]
    return toString owner :: paths.flatten
  let schedule := arms.map fun a => s!"{a.payload}:{String.intercalate "+" (a.virtuals.map toString)}"
  let trace := [toString row.size, toString row.alignment] ++ fields.flatten
  return s!"{String.intercalate ";" schedule},{tail},{String.intercalate ":" trace}"

def main (args : List String) : IO UInt32 := do
  match args with
  | [] =>
    for fixture in fixtures ++ composedFixtures do
      match emit fixture with
      | some row => IO.println row
      | none => return 1
    return 0
  | ["slots"] =>
    for (name, swapped, wide) in [("old", false, false), ("new", true, false),
        ("control", false, false), ("shifted", false, true)] do
      IO.println (String.intercalate "," (name :: (slotProfile swapped wide).map toString))
    return 0
  | _ => return 1
