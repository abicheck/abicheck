/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseData
import AbiLean.PhaseTagRows

/-!
# Initialization writes on the shared address space

The address adjustment is performed on every selected object. A
per-image layout test protects the other tables, including a RELA
array that starts exactly at the end of PT_DYNAMIC. For the two
providers we also protect the whole range of legal data operands.
-/
namespace AbiLean.PhaseFrame
open PhaseData
open LiveSpace (Site base lo hi)
open OwnerPlacement (Bases Placed)
open LiveTags (segment windows)
open DataMemory (Memory Apart)
open DataPlan (Patch applyAll Covers Separate)
open GnuImage (Segment)

def debug (z : Nat) : Site → Option Nat
  | .app => some z
  | _ => none

def group (x : Inputs) (b : Bases) (z : Nat) (s : Site) :=
  PhaseTags.patches (image x s) (base b s) (debug z s)

def updates (x : Inputs) (b : Bases) (z : Nat) :=
  (members x).flatMap (group x b z)

def ceiling : Site → Nat
  | .owner | .extra => 8192
  | s => hi s

def layout (x : Inputs) (s : Site) : Bool :=
  let ws := body x s
  match segment (image x s) with
  | none => false
  | some d =>
    LiveLayout.guard x.u s (⟨d.va,d.filesz⟩ :: ws) &&
    decide (d.va+d.filesz ≤ ceiling s) &&
    ws.all fun w => decide (w.start+w.size ≤ d.va ∨ d.va+d.filesz ≤ w.start)

def guard (x : Inputs) (b : Bases) (z : Nat) :=
  (members x).all fun s => layout x s &&
    decide (PhaseTags.Fits (image x s) (base b s) (debug z s))

structure Safe (x : Inputs) (b : Bases) (z : Nat) : Prop where
  valid : Valid x
  placed : Placed b
  ok : guard x b z = true

variable {x : Inputs} {b : Bases} {z : Nat} {s t : Site} {d : Segment}
  {p q : Patch} {a : Nat}

theorem Safe.local_ok (ok : Safe x b z) (m : s ∈ members x) :
    layout x s = true ∧ PhaseTags.Fits (image x s) (base b s) (debug z s) := by
  simpa only [Bool.and_eq_true, decide_eq_true_eq] using
    (List.all_eq_true.mp ok.ok s m)

theorem Safe.data (ok : Safe x b z) (m : s ∈ members x)
    (seg : segment (image x s) = some d) :
    LiveLayout.guard x.u s (⟨d.va,d.filesz⟩ :: body x s) = true ∧
    d.va + d.filesz ≤ ceiling s ∧
    ∀ w ∈ body x s, Apart w.start w.size d.va d.filesz := by
  have q := (ok.local_ok m).1
  unfold layout at q
  rw [seg] at q
  simp only [Bool.and_eq_true,decide_eq_true_eq,List.all_eq_true,and_assoc] at q
  exact q

theorem Safe.range (ok : Safe x b z) (m : s ∈ members x)
    (seg : segment (image x s) = some d) :
    lo s ≤ d.va ∧ d.va+d.filesz ≤ hi s :=
  let h := LiveLayout.guard_iff.mp (ok.data m seg).1 _ (List.mem_cons_self _ _)
  ⟨h.1,h.2.1⟩

theorem Safe.inside (ok : Safe x b z) (m : s ∈ members x) (hit : p ∈ group x b z s) :
    base b s + lo s ≤ p.addr ∧ p.addr + 8 ≤ base b s + hi s ∧
    p.addr + 8 ≤ base b s + ceiling s := by
  have e := (ok.valid.tables m).1
  obtain ⟨_,_,d,seg,_⟩ := (ok.valid.tables m).1
  obtain ⟨lower,upper⟩ := PhaseTags.within e seg hit
  obtain ⟨start,stop⟩ := ok.range m seg
  have endAt := (ok.data m seg).2.1
  omega

theorem Safe.separate (ok : Safe x b z) : Separate (updates x b z) := by
  apply List.pairwise_flatMap.mpr
  refine ⟨fun _ _ => PhaseTags.separate _ _ _,List.Pairwise.imp_of_mem ?_ (nodup x)⟩
  intro s t ms mt ne p mp q mq
  have ap := ok.inside ms mp
  have aq := ok.inside mt mq
  have apart := LiveSpace.disjoint ok.placed ne
  unfold Apart
  omega

theorem Safe.local_bytes (ok : Safe x b z) (m : s ∈ members x)
    (mem : Memory) :
    LiveTags.Same (applyAll mem (group x b z s)) (applyAll mem (updates x b z))
      (base b s) (windows (image x s) []) := by
  obtain ⟨_,_,d,seg,_⟩ := (ok.valid.tables m).1
  obtain ⟨start,stop⟩ := ok.range m seg
  intro w member j lt
  simp only [windows,seg,LiveTags.includeSegment,List.mem_singleton] at member
  subst w
  dsimp only at lt ⊢
  by_cases h : ∃ p ∈ group x b z s, Covers p (base b s+d.va+j)
  · obtain ⟨p,hp,c⟩ := h
    have full : p ∈ updates x b z := List.mem_flatMap.mpr ⟨s,m,hp⟩
    exact (DataPlan.byte_slot mem ok.separate full c).trans
      (DataPlan.byte_slot mem (PhaseTags.separate _ _ _) hp c).symm
  have no : ∀ p ∈ group x b z s, ¬ Covers p (base b s+d.va+j) :=
    fun p hp c => h ⟨p,hp,c⟩
  rw [DataPlan.frame _ no]
  apply DataPlan.frame
  intro p mp
  obtain ⟨t,mt,hit⟩ := List.mem_flatMap.mp mp
  by_cases eq : s = t
  · subst t; exact no p hit
  have sep := LiveSpace.disjoint ok.placed eq
  have bnd := ok.inside mt hit
  unfold Covers
  omega

theorem Safe.body_guard (ok : Safe x b z) (m : s ∈ members x) :
    LiveLayout.guard x.u s (body x s) = true := by
  obtain ⟨_,_,_,seg,_⟩ := (ok.valid.tables m).1
  exact LiveLayout.guard_iff.mpr fun w mw =>
    LiveLayout.guard_iff.mp (ok.data m seg).1 w (List.mem_cons_of_mem _ mw)

theorem Safe.unaffected (ok : Safe x b z) (m : s ∈ members x)
    (mem : Memory) : LiveTags.Same mem (applyAll mem (updates x b z)) (base b s) (body x s) := by
  intro w mw j lt
  apply DataPlan.frame
  intro p mp
  obtain ⟨t,mt,hit⟩ := List.mem_flatMap.mp mp
  obtain ⟨start,stop,_⟩ := LiveLayout.guard_iff.mp (ok.body_guard m) w mw
  by_cases eq : s = t
  · subst t
    have e := (ok.valid.tables m).1
    obtain ⟨_,_,_,seg,_⟩ := (ok.valid.tables m).1
    have apart := (ok.data m seg).2.2 w mw
    obtain ⟨low,high⟩ := PhaseTags.within e seg hit
    unfold Apart at apart
    unfold Covers
    omega
  have sep := LiveSpace.disjoint ok.placed eq
  have bnd := ok.inside mt hit
  unfold Covers
  omega

theorem Safe.operand (ok : Safe x b z) (which : Bool) (p : Patch)
    (mp : p ∈ updates x b z) :
    Apart (OwnerPlacement.origin b which+8208) (16384-8208) p.addr 8 := by
  obtain ⟨s,ms,hit⟩ := List.mem_flatMap.mp mp
  have bounds := ok.inside ms hit
  let t := if which then Site.extra else Site.owner
  have start : lo t = 0 := by simp [t]; split <;> rfl
  have stop : hi t = 16384 := by simp [t]; split <;> rfl
  have cutoff : ceiling t = 8192 := by simp [t]; split <;> rfl
  have addr : OwnerPlacement.origin b which = base b t := by cases which <;> rfl
  rw [addr]
  unfold Apart
  by_cases eq : s = t
  · subst s; omega
  have sep := LiveSpace.disjoint ok.placed eq
  omega

end AbiLean.PhaseFrame
