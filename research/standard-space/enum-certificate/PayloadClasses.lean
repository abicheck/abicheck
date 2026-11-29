import CallRoutes

namespace EnumProfiles
-- Both unused lanes in the bridge have tags distinct from 65. A route
-- disagreement therefore always changes at least one observed component.
def preserves (s d : Fin 5) (v : Fin 256) : Bool := Id.run do
  let a := representative s
  let b := representative d
  let slot := 65 + v.val * 256 ^ off a
  let decoded := slot / 256 ^ off b % (256 ^ width b)
  return inMemory a == inMemory b && decoded == v.val

def category (s d : Fin 5) : Nat :=
  if inMemory (representative s) != inMemory (representative d) then 0
  else if off (representative s) != off (representative d) then 1
  else 2

set_option maxRecDepth 20000 in
set_option maxHeartbeats 10000000 in
theorem outcomePartition : ∀ (s d : Fin 5) (v : Fin 256),
    preserves s d v = true ↔
      category s d = 2 ∨ (category s d = 1 ∧ v.val = 0) := by native_decide

end EnumProfiles
