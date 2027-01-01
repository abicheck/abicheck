/- SPDX-License-Identifier: Apache-2.0 -/
import OriginViews

/-!
# Coverage of an address-free observation table

Compare actual ordered marks, not row counts. Duplicates do not supply
missing views. The equivalence speaks about the deployment model.
-/
namespace AbiLean.OriginMatrix
open DiscoverKinds (View)
open OriginViews (catalog Realized)
open SealAtlas (Kind encode)
open SealScript (Mark)
open OwnerPlacement (Placed Bases)

abbrev Row := Option Nat × Bool × List String

def mark : Mark → String
  | .seal site => "seal " ++ SealReceipt.role site
  | event => SealReceipt.render ⟨⟨0,0,0⟩,0⟩ event

def row (w : View) : Row := (w.1,w.2.1,(encode w.2.2).map mark)

def decode (ms : List String) : Option Kind :=
  SealAtlas.catalog.find? (fun k => (encode k).map mark == ms)

set_option maxHeartbeats 2500000 in
theorem inverse (kind : Kind) : decode ((encode kind).map mark) = some kind := by
  cases kind with
  | slot z => cases z <;> decide +kernel
  | dual a z => cases a <;> cases z <;> decide +kernel
  | _ => decide +kernel

theorem unique {w u : View} (same : row w = row u) : w = u := by
  obtain ⟨d,p,k⟩ := w
  obtain ⟨e,q,l⟩ := u
  simp only [row,Prod.mk.injEq] at same
  have eq := Option.some.inj ((inverse k).symm.trans ((congrArg decode same.2.2).trans (inverse l)))
  exact Prod.ext same.1 (Prod.ext same.2.1 eq)

def check (rows : List Row) :=
  let expected := catalog.map row
  rows.all (fun r => decide (r ∈ expected)) && expected.all (fun r => decide (r ∈ rows))

theorem check_iff (rows : List Row) {b : Bases} {z : Nat}
    (placed : Placed b) (debug : z < 2^64) (v : PhaseCheck.Policy) :
    check rows = true ↔ ∀ r, r ∈ rows ↔ ∃ w c s pre out,
      Realized v c AliasWitness.host s pre b z w out ∧ row w = r := by
  have exactRows (r : Row) : r ∈ catalog.map row ↔ ∃ w c s pre out,
      Realized v c AliasWitness.host s pre b z w out ∧ row w = r := by
    rw [List.mem_map]
    constructor
    · rintro ⟨w,mem,eq⟩
      obtain ⟨c,s,pre,out,ok⟩ := (OriginViews.exact_iff placed debug v).mp mem
      exact ⟨w,c,s,pre,out,ok,eq⟩
    · rintro ⟨w,c,s,pre,out,ok,eq⟩
      exact ⟨w,OriginViews.upper ok,eq⟩
  simp only [check,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq,← exactRows]
  exact ⟨fun h r => ⟨h.1 r,h.2 r⟩,fun h => ⟨fun r => (h r).mp,fun r => (h r).mpr⟩⟩

end AbiLean.OriginMatrix
