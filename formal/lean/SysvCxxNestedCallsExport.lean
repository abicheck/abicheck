import AbiLean.SysvCxxNestedCalls

open AbiLean.SysvCxxNestedCalls

def main : IO Unit :=
  edits.forM fun e => do
    let words := ([Probe.registerArg, .stackArg, .returned]).flatMap fun q =>
      let (a, b) := value q e
      [toString a, toString b]
    IO.println (String.intercalate "," (caseName e :: caseName (canonical e) :: toString (broken e) :: words))
