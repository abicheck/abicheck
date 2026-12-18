import AbiLean.CompatibilityBasis

open AbiLean.CompatibilityBasis.ArrayAddress

def main : IO Unit := do
  IO.println "old_offset,old_stride,new_offset,new_stride"
  for p in witnesses do
    IO.println s!"{p.oldOffset},{p.oldStride},{p.newOffset},{p.newStride}"
