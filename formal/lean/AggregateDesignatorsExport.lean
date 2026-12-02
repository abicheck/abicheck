import AbiLean.AggregateDesignators

open AbiLean.AggregateDesignators

def main : IO Unit := do
  for row in canonical do
    let ((oldName, oldOrder), (newName, newOrder), client) := row
    IO.println s!"{oldName.toNat},{oldOrder.toNat},{newName.toNat},{newOrder.toNat},{client.val}"
