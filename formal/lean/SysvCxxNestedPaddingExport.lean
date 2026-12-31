import AbiLean.SysvCxxNestedPadding

open AbiLean.SysvCxxNestedPadding

def main (args : List String) : IO UInt32 := do
  match args with
  | [] =>
    profiles.forM fun p =>
      IO.println (String.intercalate "," (caseName p :: toString (breaks p) ::
        (geometryFromPlacement p).map toString))
    return 0
  | ["chains"] =>
    let fixtures := (transitions.map fun (extent, mode) => (extent, [mode])) ++ chains ++ longChains
    for (extent, modes) in fixtures do
      match tableChain extent modes with
      | none => return 1
      | some trace => IO.println (String.intercalate "," [toString extent,
          String.intercalate "+" (modes.map Containment.label),
          String.intercalate "+" (trace.map (fun (offset, size) => s!"{offset}:{size}"))])
    return 0
  | ["basis"] =>
    for row in relativeBasis do
      let (offset, size) := relativeKey row
      IO.println s!"{row.1},{row.2.label},{offset},{size}"
    return 0
  | _ => return 1
