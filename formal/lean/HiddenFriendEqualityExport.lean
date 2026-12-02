import AbiLean.HiddenFriendEquality

open AbiLean.HiddenFriendEquality

private def code : State → Nat
  | .callable => 0
  | .deleted => 1
  | .absent => 2

def main : IO Unit := do
  for (old, new, _, _, client) in canonical do
    IO.println s!"{code old},{code new},{client.val}"
