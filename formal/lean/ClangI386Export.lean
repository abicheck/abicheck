import AbiLean.ClangI386

open AbiLean.ClangI386 AbiLean.ClangOptions

private def spell (h : History) : String :=
  String.join ((switches h).map fun b => if b then "1" else "0")

def main : IO Unit := do
  let histories : List History := [.baseline,.variant,.cancel,.reenable]
  IO.println "return,cleanup,alignment,representative"
  for a in histories do
    for b in histories do
      for d in [false,true] do
        let p := AbiLean.ClangI386.representative (a,b,d)
        IO.println s!"{spell a},{spell b},{d.toNat},{spell p.1}{spell p.2.1}{p.2.2.toNat}"
