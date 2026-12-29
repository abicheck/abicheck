import AbiLean.PackIndexing
import AbiLean.SysvCxxPermutations

namespace AbiLean.SysvCxxEmptyBaseAddresses

open AbiLean.SysvCxxPermutations

/-- The compiler replay verifies this tuple for every member of the fixture. -/
def geometry : List Nat := [4, 4, 0]

def offsets (p : Order) : List Nat :=
  (List.finRange 3).map fun i =>
    if i = p.1 then 0 else if i = p.2.1 then 8 else 16

def measured (qs : List Position) (p : Order) : List Position × List Nat :=
  (observe qs p, geometry)

theorem two_addresses_reconstruct (p : Order) (hp : p ∈ orders) :
    reconstruct (measured selected p).1 = observe (List.finRange 3) p :=
  reconstruction p hp

theorem two_addresses_minimum (qs : List Position)
    (recovers : ∀ a ∈ orders, ∀ b ∈ orders, measured qs a = measured qs b → a = b) :
    selected.length ≤ qs.length :=
  minimum_with_fixed_branch qs geometry recovers

theorem fixed_geometry_misses_a_break :
    measured [] (0, 1, 2) = measured [] (0, 2, 1) ∧ offsets (0, 1, 2) ≠ offsets (0, 2, 1) := by
  decide

/-- Exact L2 diagnostics carry the released and candidate base order, and
    the control carries no findings. The native audit verifies this premise. -/
def diagnosticKey (p : Order) : Option Order :=
  if p = baseline then none else some p

theorem diagnostics_distinguish (a b : Order) :
    diagnosticKey a = diagnosticKey b → a = b := by
  intro h
  by_cases ha : a = baseline <;> by_cases hb : b = baseline <;>
    simp_all [diagnosticKey]

theorem six_comparisons_minimum (qs : List Order)
    (covers : ∀ p ∈ orders, ∃ q ∈ qs, diagnosticKey p = diagnosticKey q) :
    orders.length ≤ qs.length := by
  have subset : orders ⊆ qs := by
    intro p hp
    obtain ⟨q, hq, same⟩ := covers p hp
    have equal := diagnostics_distinguish p q same
    exact equal.symm ▸ hq
  exact PackIndexing.required_length orders qs (by decide) subset

end AbiLean.SysvCxxEmptyBaseAddresses
