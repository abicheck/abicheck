import AbiLean.BoundedDomains

open AbiLean.BoundedDomains AbiLean.Layout

def join (xs : List String) : String := " ".intercalate xs

def main (args : List String) : IO Unit := do
  match args with
  | ["--calls"] =>
    IO.println "arguments,locations"
    for n in List.range 10 do
      for w in words n do
        let names := w.map fun | .integer => "I" | .sse => "S"
        IO.println s!"{join names},{join ((assign 0 0 0 w).map toString)}"
  | ["--records"] =>
    IO.println "fields,packed,size,align,offsets"
    for n in [1, 2, 3] do
      for r in records n do
        for p in [false, true] do
          let f := if p then pack r else r
          IO.println s!"{join (r.map FType.name)},{p.toNat},{AbiLean.Layout.sizeOf f},{maxAlign f},{join ((offsets f).map toString)}"
  | _ => throw (IO.userError "usage: BoundedDomainsExport.lean (--calls | --records)")
