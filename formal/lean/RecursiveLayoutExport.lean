import AbiLean.RecursiveLayout

open AbiLean.RecursiveLayout AbiLean.RecursiveLayout.Example

def main : IO Unit := do
  IO.println "alignment,count,index,size,align,offset,extent"
  for r in requests do
    let root := summary (outer r)
    let extent := (summary wordTy).size
    let some offset := (selected r).replay
      | throw (IO.userError s!"missing field offset for index {r.index}")
    IO.println s!"{r.alignment},{r.count},{r.index},{root.size},{root.alignment},{offset},{extent}"
