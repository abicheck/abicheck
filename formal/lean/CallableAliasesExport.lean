import AbiLean.CallableAliases

open AbiLean.CallableAliases

def main (args : List String) : IO Unit := do
  if args == ["member"] then
    for ((oldRef, oldSpec), (newRef, newSpec)) in memberCanonical do
      IO.println s!"{oldRef.val},{oldSpec.val},{newRef.val},{newSpec.val}"
  else if args == ["evaluated"] then
    for (old, new) in evaluatedCanonical do
      IO.println s!"{old.val / 3},{old.val % 3},{new.val / 3},{new.val % 3}"
  else
    for (old, new) in canonical do
      IO.println s!"{old.val},{new.val}"
