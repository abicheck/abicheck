import AbiLean.RecursiveLayout

open AbiLean.RecursiveLayout AbiLean.RecursiveLayout.Example

def main : IO Unit := do
  IO.println "alignment,count,index,size,align,offset,extent"
  for r in requests do
    let root := summary (outer r)
    let extent := (summary wordTy).size
    IO.println s!"{r.alignment},{r.count},{r.index},{root.size},{root.alignment},{(selected r).offset},{extent}"
