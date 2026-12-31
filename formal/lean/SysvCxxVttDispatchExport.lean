import AbiLean.SysvCxxVttDispatch

open AbiLean.SysvCxxVttDispatch

def main : IO Unit :=
  edits.forM fun e => do
    let some (old, _, _) := dispatch (witnessTables e.1) (.construction 0) 0 0 none
      | throw (IO.userError s!"missing release construction entry for {name e}")
    let some (new, _, _) := dispatch (witnessTables e.2) (.construction 0) 0 0 none
      | throw (IO.userError s!"missing replacement construction entry for {name e}")
    let some (complete, _, _) := dispatch (witnessTables e.2) .complete 0 0 none
      | throw (IO.userError s!"missing complete-object entry for {name e}")
    IO.println (String.intercalate "," [name e, (kind e).label,
      toString old, toString new, toString complete])
