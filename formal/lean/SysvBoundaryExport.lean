import AbiLean.SysvBoundary

open AbiLean.SysvBoundary

def operationLabel : Operation → String
  | .load => "load-image"
  | .bind => "bind-symbol"
  | .access => "access-storage"
  | .call => "transfer-call"
  | .dispatch => "follow-class-tables"
  | .protocol => "run-protocol"
  | .value => "use-compiled-value"

def main : IO Unit :=
  slots.forM fun slot =>
    let name := (reprStr slot).splitOn "." |>.getLast!
    IO.println s!"{name},{operationLabel slot.operation}"
