import AbiLean.SysvCxxCasts

open AbiLean.SysvCxxCasts

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let observations := (observe (schedule ++ [.completeObject]) e).flatMap fun (a, b) => [toString a, toString b]
    IO.println (String.intercalate "," (s!"{mask old}-to-{mask new}" :: toString (broken e) :: observations))
