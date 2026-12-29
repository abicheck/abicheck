import AbiLean.SysvCxxDestructors

open AbiLean.SysvCxxDestructors

def main : IO Unit := do
  visibility.forM fun e => do
    let bits := (lookup symbolSchedule e).map fun b => if b then "1" else "0"
    IO.println (String.intercalate "," ("exports" :: toString (maskNumber e) :: toString (lostExport e) :: bits))
  edits.forM fun e => do
    let (old, new) := e
    let values := [Probe.placement, .owned, .leaf, .size].map fun p => toString (trace new p)
    IO.println (String.intercalate "," ("lifetime" :: s!"{policyName old}:{policyName new}" ::
      toString (broken e) :: values))
