/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveSpace
import AbiLean.LiveTags
import AbiLean.LiveLoop

/-!
# A local check for metadata preserved by every relocation prefix

The check uses only link-time addresses. The two possible data providers
have identical slot layouts. Neither provider's selected operands nor
the values stored by any relocation enter this check.
-/
namespace AbiLean.LiveLayout
open AliasFiles (Base Data)
open OwnerPlacement (Bases Placed)
open LiveSpace (Site base lo hi)
open LiveSlices (Window)
open DataPlan (Patch Covers applyAll)
open DataMemory (Memory Apart)

def slots (u : Base) : Site → List Nat
  | .app => [u.frame.left.got,u.frame.right.got]
  | .left => [u.a.request.got]
  | .right => [u.b.request.got]
  | .owner | .extra => [8192,8200]

def Fits (u : Base) (b : Bases) (ps : List Patch) :=
  ∀ p ∈ ps, ∃ s y, y ∈ slots u s ∧ p.addr = base b s + y

def guard (u : Base) (s : Site) (ws : List Window) : Bool :=
  ws.all fun w =>
    decide (lo s ≤ w.start ∧ w.start+w.size ≤ hi s) &&
      (slots u s).all fun y => decide (w.start+w.size ≤ y ∨ y+8 ≤ w.start)

variable {u : Base} {d : Data} {b : Bases} {ps qs : List Patch}
  {s : Site} {ws : List Window} {m : Memory} {p : Patch} {x : Nat}

theorem guard_iff : guard u s ws = true ↔ ∀ w ∈ ws,
    lo s ≤ w.start ∧ w.start+w.size ≤ hi s ∧ ∀ y ∈ slots u s, Apart w.start w.size y 8 := by
  simp [guard,List.all_eq_true,Apart,and_assoc]

theorem guard_leaf (u v : Base) (ws : List Window) :
    guard u .owner ws = guard v .extra ws := rfl

theorem Fits.subset (fits : Fits u b ps) (sub : qs ⊆ ps) : Fits u b qs :=
  fun p h => fits p (sub h)

theorem Fits.perm (fits : Fits u b ps) (perm : qs.Perm ps) : Fits u b qs :=
  fits.subset (fun _ h => perm.mem_iff.mp h)

theorem single (u : Base) (d : Data) (b : Bases) :
    Fits u b (AliasPlacement.patches u d b.toBases) := by
  intro p hit
  simp [AliasPlacement.patches] at hit
  rcases hit with rfl|rfl|rfl|rfl|rfl|rfl
  · exact ⟨.owner,8192,by simp [slots],rfl⟩
  · exact ⟨.owner,8200,by simp [slots],rfl⟩
  · exact ⟨.right,_,List.mem_cons_self _ _,rfl⟩
  · exact ⟨.left,_,List.mem_cons_self _ _,rfl⟩
  · exact ⟨.app,_,List.mem_cons_self _ _,(Nat.zero_add _).symm⟩
  · exact ⟨.app,u.frame.right.got,by simp [slots],(Nat.zero_add _).symm⟩

theorem dual (u : Base) (d t : Data) (a z : Bool) (b : Bases) :
    Fits u b (OwnerPlacement.patches u d t a z b) := by
  intro p hit
  simp [OwnerPlacement.patches] at hit
  rcases hit with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl
  · exact ⟨.owner,8192,by simp [slots],rfl⟩
  · exact ⟨.owner,8200,by simp [slots],rfl⟩
  · exact ⟨.extra,8192,by simp [slots],rfl⟩
  · exact ⟨.extra,8200,by simp [slots],rfl⟩
  · exact ⟨.right,_,List.mem_cons_self _ _,rfl⟩
  · exact ⟨.left,_,List.mem_cons_self _ _,rfl⟩
  · exact ⟨.app,_,List.mem_cons_self _ _,(Nat.zero_add _).symm⟩
  · exact ⟨.app,u.frame.right.got,by simp [slots],(Nat.zero_add _).symm⟩

theorem bounds (valid : AliasPlacement.Valid u d) {y : Nat} (mem : y ∈ slots u s) :
    lo s ≤ y ∧ y+8 ≤ hi s := by
  obtain ⟨a,b,_,c,e,_,_,_,l,_,_,r,_⟩ := valid
  cases s <;> simp [slots,lo,hi] at mem ⊢ <;> omega

/-- A byte protected by a local metadata check. -/
def keep (bias : Nat) (ws : List Window) (x : Nat) :=
  ∃ w ∈ ws, ∃ j < w.size, x = bias+w.start+j

theorem outside (placed : Placed b) (valid : AliasPlacement.Valid u d)
    (safe : guard u s ws = true) (fits : Fits u b ps)
    (hit : keep (base b s) ws x) (mem : p ∈ ps) : ¬ Covers p x := by
  obtain ⟨w,hw,j,hj,rfl⟩ := hit
  obtain ⟨t,y,slot,addr⟩ := fits p mem
  obtain ⟨low,high,apart⟩ := guard_iff.mp safe w hw
  obtain ⟨start,stop⟩ := bounds valid slot
  have far := (LiveSpace.apart_iff placed low high start stop).mpr
    (fun same => apart y (same.symm ▸ slot))
  unfold Apart at far
  unfold Covers
  omega

theorem same (placed : Placed b) (valid : AliasPlacement.Valid u d)
    (safe : guard u s ws = true) (fits : Fits u b ps) :
    LiveTags.Same m (applyAll m ps) (base b s) ws := by
  intro w hw j hj
  exact DataPlan.frame m fun _ hp => outside placed valid safe fits ⟨w,hw,j,hj,rfl⟩ hp

theorem stable (placed : Placed b) (valid : AliasPlacement.Valid u d)
    (safe : guard u s ws = true) (fits : Fits u b ps) :
    LiveLoop.Stable m (keep (base b s) ws) ps := by
  apply LiveLoop.stable_iff.mpr
  rintro ⟨p,hp,x,hx,overlap,_⟩
  exact outside placed valid safe fits hx hp overlap

end AbiLean.LiveLayout
