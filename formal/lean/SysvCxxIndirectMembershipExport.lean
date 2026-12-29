import AbiLean.SysvCxxIndirectMembership

open AbiLean.SysvCxxIndirectMembership

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let values := (observe (schedule ++ [.channelWidth]) e).flatMap fun (a, b) => [toString a, toString b]
    IO.println (String.intercalate "," (s!"{label old}-to-{label new}" :: witness e :: values))
