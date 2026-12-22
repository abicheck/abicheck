import AbiLean.ClangOptions

open AbiLean.ClangOptions

private def history : List History := [.baseline, .variant, .cancel, .reenable]

private def spell (h : History) : String :=
  String.join ((switches h).map fun b => if b then "1" else "0")

def main : IO Unit := do
  IO.println "mode,first,second,representative_first,representative_second"
  for (mode, label) in [(Mode.simple,"simple"), (.macro,"macro"), (.dual,"dual")] do
    for a in history do
      for b in history do
        let r := representative mode (a,b)
        IO.println (String.intercalate "," [label, spell a, spell b, spell r.1, spell r.2])
