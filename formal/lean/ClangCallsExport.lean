import AbiLean.ClangCalls

open AbiLean.ClangCalls

def main : IO Unit := do
  IO.println "family,arity,choice,representative"
  for a in [Arity.one,.two,.three,.four] do
    for i in List.finRange 16 do
      IO.println s!"i386,{words a},{i.val},{(representative a i).val}"
  for i in List.finRange 4 do
    IO.println s!"deleted,0,{i.val},{(mode i).val}"
