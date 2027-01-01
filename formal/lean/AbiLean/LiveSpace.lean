/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerPlacement

/-!
# Local and relocated address ranges

The executable uses absolute link addresses. Each DSO uses addresses
relative to its own load bias. The permitted placement separates all
five reserved ranges, including the optional earlier provider.
-/
namespace AbiLean.LiveSpace
open OwnerPlacement (Bases Placed)
open DataMemory (Apart)

inductive Site
  | app | left | right | owner | extra
  deriving Repr, DecidableEq

def base (b : Bases) : Site → Nat
  | .app => 0
  | .left => b.left
  | .right => b.right
  | .owner => b.owner
  | .extra => b.extra

def lo : Site → Nat
  | .app => 0x400000
  | _ => 0

def hi : Site → Nat
  | .app => 0x402000
  | .left | .right => 8192
  | .owner | .extra => 16384

variable {b : Bases} {s t : Site} {x y n k : Nat}

theorem disjoint (placed : Placed b) (ne : s ≠ t) :
    base b s + hi s ≤ base b t + lo t ∨ base b t + hi t ≤ base b s + lo s := by
  obtain ⟨⟨⟨⟨l,_⟩,⟨r,_⟩,lr⟩,⟨d,_⟩,_,dl,dr⟩,⟨e,_⟩,_,el,er,ed⟩ := placed
  cases s <;> cases t <;> simp only [base,lo,hi,Nat.zero_add,Nat.add_zero] <;>
    first | exact (ne rfl).elim | assumption | apply Or.symm; assumption |
      left; assumption | right; assumption

/-- A local check is necessary and sufficient. Other images cannot
overlap these ranges under any allowed choice of load addresses. -/
theorem apart_iff (placed : Placed b)
    (lower : lo s ≤ x) (upper : x+n ≤ hi s) (start : lo t ≤ y) (stop : y+k ≤ hi t) :
    Apart (base b s+x) n (base b t+y) k ↔ (s = t → Apart x n y k) := by
  unfold Apart
  by_cases same : s = t
  · subst t
    simp only [forall_const, Nat.add_assoc,Nat.add_le_add_iff_left]
  · have sep := disjoint placed same
    exact ⟨fun _ eq => (same eq).elim,fun _ => by omega⟩

theorem away (placed : Placed b) (lower : lo s ≤ x) (upper : x < hi s)
    (start : lo t ≤ y) (stop : y+8 ≤ hi t) (localOK : s = t → x < y ∨ y+8 ≤ x) :
    base b s+x < base b t+y ∨ base b t+y+8 ≤ base b s+x :=
  (apart_iff (n := 1) placed lower upper start stop).mpr localOK

theorem unique (placed : Placed b) (lower : lo s ≤ x) (upper : x < hi s)
    (start : lo t ≤ y) (stop : y < hi t) :
    base b s+x = base b t+y ↔ s = t ∧ x = y := by
  by_cases same : s = t
  · subst t
    simp
  · have sep := disjoint placed same
    exact ⟨fun eq => by omega,fun h => (same h.1).elim⟩

end AbiLean.LiveSpace
