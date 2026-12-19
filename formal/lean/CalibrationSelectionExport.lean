import AbiLean.CalibrationSelection

open AbiLean.CalibrationSelection

def polarityLabel : Polarity → String
  | .positive => "break"
  | .control => "control"
  | .mixed => "mixed"

def faultLabel : Fault → String
  | .always_breaking => "always_breaking"
  | .always_compatible => "always_compatible"
  | .always_unknown => "always_unknown"
  | .all_records_public => "all_records_public"
  | .ignore_pointer_records => "ignore_pointer_records"
  | .wrong_entity => "wrong_entity"

def main : IO Unit := do
  IO.println "case,polarity,fault"
  for row in witnesses do
    for fault in row.hits do
      IO.println s!"{row.name},{polarityLabel row.polarity},{faultLabel fault}"
