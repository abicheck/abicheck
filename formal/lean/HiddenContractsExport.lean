import AbiLean.HiddenContracts

open AbiLean.HiddenContracts

def familyName : Family → String
  | .payload => "payload"
  | .variadic => "variadic"
  | .callback => "callback"
  | .capacity => "capacity"
  | .ownership => "ownership"
  | .nullable => "nullable"
  | .error => "error"
  | .sized => "sized"
  | .alignment => "alignment"
  | .lifecycle => "lifecycle"

def variantName : Variant → String
  | .control => "control"
  | .hidden => "hidden"
  | .hidden0 => "hidden0"
  | .hiddenBoth => "hidden_both"
  | .visible => "visible"

def assessmentName : Option Bool → String
  | some true => "incompatible"
  | some false => "compatible"
  | none => "unknown"

def schedules : List (String × List Bool) :=
  [("none", []), ("0", [false]), ("1", [true]), ("both", [false, true])]

def main (args : List String) : IO Unit := do
  let bySchedule ← match args with
    | [] => pure false
    | ["--schedules"] => pure true
    | _ => throw (IO.userError "usage: HiddenContractsExport.lean [--schedules]")
  if bySchedule then
    IO.println "family,variant,schedule,assessment"
  else
    IO.println "family,variant,selector,public_changed,client_changed,incompatible"
  for f in [Family.payload, .variadic, .callback, .capacity, .ownership,
      .nullable, .error, .sized, .alignment, .lifecycle] do
    for v in [Variant.control, .hidden, .hidden0, .hiddenBoth, .visible] do
      let label := s!"{familyName f},{variantName v}"
      if bySchedule then
        for (name, probes) in schedules do
          let answer := assess probes (observe f probes v)
          IO.println s!"{label},{name},{assessmentName answer}"
      else
        for s in [false, true] do
          IO.println s!"{label},{s.toNat},{publicChanged f v},{clientChanged f v s},{incompatible f v}"
