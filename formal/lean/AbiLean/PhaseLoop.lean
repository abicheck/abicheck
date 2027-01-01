/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveLoop

/-!
# Fresh metadata reads indexed by relocation phase

A decoder sees the current step and current memory. These inputs let it
distinguish unadjusted dynamic values from already adjusted pointers.
There is no initial plan or fuel in the transition relation.
-/
namespace AbiLean.PhaseLoop
open LiveLoop (Tape)
open DataMemory (Memory write)
open DataPlan (Patch applyAll)

abbrev Read (α : Type) := Nat → Memory → Option (Tape α)

variable {α : Type} {read : Read α} {mem : Memory} {ps qs : List Patch}
  {t : Tape α} {s z : α} {n k : Nat}

inductive Run (read : Read α) : Memory → Nat → List Patch → α → Prop
  | stop {m n t} (now : read n m = some t) (done : t.writes.length = n) :
      Run read m n [] t.stop
  | step {m n t p rest s} (now : read n m = some t) (next : t.writes[n]? = some p)
      (tail : Run read (write m p.addr p.value) (n+1) rest s) :
      Run read m n (p :: rest) s

def Infinite (read : Read α) (m : Memory) (n : Nat) :=
  ∃ ms : Nat → Memory, ms 0 = m ∧ ∀ i, ∃ t p, read (n+i) (ms i) = some t ∧
    t.writes[n+i]? = some p ∧ ms (i+1) = write (ms i) p.addr p.value

theorem Run.finite (run : Run read mem n ps s) : ¬ Infinite read mem n := by
  induction run with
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
    refine ih ⟨fun i => ms (i+1),eq,fun i => ?_⟩
    simpa only [Nat.add_assoc,Nat.add_comm 1 i] using steps (i+1)

/-- Consume one fuel unit for each decode, including the end test. -/
def drive (read : Read α) (m : Memory) (n : Nat) : Nat → Option (Tape α)
  | 0 => none
  | k+1 => do
    let t ← read n m
    if t.writes.length = n then return ⟨[],t.stop⟩
    else
      let p ← t.writes[n]?
      let rest ← drive read (write m p.addr p.value) (n+1) k
      return ⟨p :: rest.writes,rest.stop⟩

theorem complete (run : Run read mem n ps s) (fuel : ps.length < k) :
    drive read mem n k = some ⟨ps,s⟩ := by
  induction run generalizing k with
  | stop now done =>
    cases k with
    | zero => omega
    | succ k => simp only [drive,now,bind,Option.some_bind,if_pos done]; rfl
  | step now next _ ih =>
    cases k with
    | zero => omega
    | succ k =>
      obtain ⟨lt,_⟩ := List.getElem?_eq_some_iff.mp next
      simp only [List.length_cons] at fuel
      simp only [drive,now,bind,Option.some_bind,if_neg (Nat.ne_of_gt lt),next,
        ih (Nat.lt_of_succ_lt_succ fuel)]
      <;> rfl

theorem sound (hit : drive read mem n k = some t) :
    Run read mem n t.writes t.stop ∧ t.writes.length < k := by
  induction k generalizing mem n t with
  | zero => simp [drive] at hit
  | succ k ih =>
    rw [drive] at hit
    obtain ⟨row,now,h⟩ := Option.bind_eq_some.mp hit
    by_cases done : row.writes.length = n
    · rw [if_pos done] at h
      cases Option.some.inj h
      exact ⟨.stop (t := row) now done,Nat.succ_pos _⟩
    rw [if_neg done] at h
    obtain ⟨p,next,more⟩ := Option.bind_eq_some.mp h
    obtain ⟨_,step,eq⟩ := Option.bind_eq_some.mp more
    cases Option.some.inj eq
    obtain ⟨run,lt⟩ := ih step
    exact ⟨.step now next run,Nat.succ_lt_succ lt⟩

theorem drive_iff :
    drive read mem n k = some t ↔ Run read mem n t.writes t.stop ∧ t.writes.length < k :=
  ⟨sound,fun h => complete h.1 h.2⟩

theorem Run.unique (first : Run read mem n ps s) (other : Run read mem n qs z) :
    ps = qs ∧ s = z := by
  let fuel := max ps.length qs.length + 1
  have a := complete first (k := fuel) (by unfold fuel; omega)
  have b := complete other (k := fuel) (by unfold fuel; omega)
  exact Tape.mk.inj (Option.some.inj (a.symm.trans b))

/-- Only prefixes that occur in this order require a decoder proof. -/
theorem run (fresh : ∀ front rest, t.writes = front ++ rest →
    read front.length (applyAll mem front) = some t) :
    Run read mem 0 t.writes t.stop := by
  suffices h : ∀ rest front, t.writes = front ++ rest →
      Run read (applyAll mem front) front.length rest t.stop from h _ [] rfl
  intro rest
  induction rest with
  | nil =>
    intro front eq
    exact .stop (fresh front [] eq) (by simp [eq])
  | cons p rest ih =>
    intro front eq
    have step := ih (front ++ [p]) (by simp [eq])
    rw [LiveLoop.append,List.length_append,List.length_cons,List.length_nil] at step
    exact .step (fresh front _ eq)
      (by rw [eq,List.getElem?_append_right (Nat.le_refl _),Nat.sub_self]; simp) step

theorem run_iff (fresh : ∀ front rest, t.writes = front ++ rest →
    read front.length (applyAll mem front) = some t) :
    Run read mem 0 ps s ↔ ps = t.writes ∧ s = t.stop := by
  constructor
  · exact fun h => h.unique (run fresh)
  · rintro ⟨rfl,rfl⟩
    exact run fresh

end AbiLean.PhaseLoop
