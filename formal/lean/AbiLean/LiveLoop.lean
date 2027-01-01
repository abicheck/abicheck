/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataPlan

/-!
# Relocation with a new metadata read at every step

The decoder only sees current memory. At step n the loader consumes the
nth write or the end marker. The earlier writes feed both the next
decode and the eventual caller. Neither a bound nor an initial plan is
part of the operational rules.
-/
namespace AbiLean.LiveLoop
open DataMemory (Memory write encode)
open DataPlan (Patch applyAll Covers)

variable {α : Type} {mem : Memory} {ps qs : List Patch} {p : Patch}
  {x : Nat} {keep : Nat → Prop}

/-- A local discrepancy has a concrete slot and a byte in that slot. -/
def Conflict (mem : Memory) (keep : Nat → Prop) (ps : List Patch) :=
  ∃ p ∈ ps, ∃ x, keep x ∧ Covers p x ∧ (encode p.value 8)[x-p.addr]? ≠ mem x

def Stable (mem : Memory) (keep : Nat → Prop) (ps : List Patch) :=
  ∀ front back, (front ++ back).Perm ps →
    ∀ x, keep x → applyAll mem front x = mem x

theorem unchanged (ok : ¬ Conflict mem keep ps) (sub : qs ⊆ ps) (hit : keep x) :
    applyAll mem qs x = mem x := by
  suffices aux : ∀ (l : List Patch) (m : Memory), l ⊆ ps → m x = mem x →
      applyAll m l x = mem x from aux qs mem sub rfl
  intro l
  induction l with
  | nil => exact fun _ _ eq => eq
  | cons p rest ih =>
    intro m subset eq
    refine ih _ (fun _ h => subset (List.mem_cons_of_mem _ h)) ?_
    rw [DataMemory.write]
    split
    · exact eq
    · rename_i h
      exact Classical.byContradiction fun ne =>
        ok ⟨p,subset (by simp),x,hit,by unfold Covers; omega,ne⟩

/-- Sharp for raw metadata bytes, even with overlapping stores. A
discrepancy can always be exposed by putting one write first. -/
theorem stable_iff : Stable mem keep ps ↔ ¬ Conflict mem keep ps := by
  constructor
  · rintro stable ⟨p,hp,x,hx,c,bad⟩
    obtain ⟨l,r,rfl⟩ := List.append_of_mem hp
    have seen := stable [p] (l ++ r) (List.perm_middle (a := p) (l₁ := l) (l₂ := r)).symm x hx
    change write mem p.addr p.value x = _ at seen
    rw [DataMemory.write,if_neg (by unfold Covers at c; omega)] at seen
    exact bad seen
  · intro ok front back perm x hx
    exact unchanged ok (fun _ h => perm.mem_iff.mp (List.mem_append_left _ h)) hx

structure Tape (α : Type) where
  writes : List Patch
  stop : α
  deriving Repr, DecidableEq

abbrev Read (α : Type) := Memory → Option (Tape α)

/-- Decode again, even for the termination or refusal test. -/
inductive Run (read : Read α) : Memory → Nat → List Patch → α → Prop
  | stop {m n t} (now : read m = some t) (done : t.writes.length = n) :
      Run read m n [] t.stop
  | step {m n t p rest s} (now : read m = some t) (next : t.writes[n]? = some p)
      (tail : Run read (write m p.addr p.value) (n+1) rest s) :
      Run read m n (p :: rest) s

variable {read : Read α} {n : Nat} {s z : α} {t : Tape α}

theorem Run.unique (one : Run read mem n ps s) (two : Run read mem n qs z) :
    ps = qs ∧ s = z := by
  induction one generalizing qs z with
  | stop now done =>
    cases two with
    | stop later => cases Option.some.inj (now.symm.trans later); exact ⟨rfl,rfl⟩
    | step later next =>
      cases Option.some.inj (now.symm.trans later)
      rw [List.getElem?_eq_none (by omega)] at next
      contradiction
  | step now next _ ih =>
    cases two with
    | stop later done =>
      cases Option.some.inj (now.symm.trans later)
      rw [List.getElem?_eq_none (by omega)] at next
      contradiction
    | step later other rest =>
      cases Option.some.inj (now.symm.trans later)
      cases Option.some.inj (next.symm.trans other)
      obtain ⟨rfl,rfl⟩ := ih rest
      exact ⟨rfl,rfl⟩

def Infinite (read : Read α) (m : Memory) (n : Nat) :=
  ∃ (ms : Nat → Memory), ms 0 = m ∧ ∀ i, ∃ t p, read (ms i) = some t ∧
    t.writes[n+i]? = some p ∧ ms (i+1) = write (ms i) p.addr p.value

theorem Run.finite (one : Run read mem n ps s) : ¬ Infinite read mem n := by
  induction one with
  | stop now done =>
    rintro ⟨ms,start,steps⟩
    obtain ⟨_,_,again,hit,_⟩ := steps 0
    rw [start] at again
    cases Option.some.inj (now.symm.trans again)
    rw [List.getElem?_eq_none (by omega)] at hit
    contradiction
  | step now next _ ih =>
    rintro ⟨ms,start,steps⟩
    obtain ⟨_,_,again,hit,eq⟩ := steps 0
    rw [start] at again eq
    cases Option.some.inj (now.symm.trans again)
    cases Option.some.inj (next.symm.trans hit)
    apply ih
    refine ⟨fun i => ms (i+1),eq,fun i => ?_⟩
    simpa only [Nat.add_assoc,Nat.add_comm 1 i] using steps (i+1)

theorem append (front : List Patch) (mem : Memory) (p : Patch) :
    applyAll mem (front ++ [p]) = write (applyAll mem front) p.addr p.value := by
  induction front generalizing mem with
  | nil => rfl
  | cons _ _ ih => exact ih _

theorem run (fresh : ∀ front, front ⊆ t.writes → read (applyAll mem front) = some t) :
    Run read mem 0 t.writes t.stop := by
  suffices h : ∀ rest front, t.writes = front ++ rest →
      Run read (applyAll mem front) front.length rest t.stop from h _ [] rfl
  intro rest
  induction rest with
  | nil =>
    intro front eq
    exact .stop (fresh front (by simp [eq])) (by simp [eq])
  | cons p rest ih =>
    intro front eq
    have now := fresh front (by rw [eq]; exact fun _ h => List.mem_append_left _ h)
    have step := ih (front ++ [p]) (by simp [eq])
    rw [append,List.length_append,List.length_cons,List.length_nil] at step
    exact .step now (by rw [eq,List.getElem?_append_right (Nat.le_refl _),Nat.sub_self]; simp) step

theorem run_iff (fresh : ∀ front, front ⊆ t.writes → read (applyAll mem front) = some t) :
    Run read mem 0 ps s ↔ ps = t.writes ∧ s = t.stop := by
  constructor
  · exact fun h => h.unique (run fresh)
  · rintro ⟨rfl,rfl⟩
    exact run fresh

end AbiLean.LiveLoop
