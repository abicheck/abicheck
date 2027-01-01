/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveExact

/-!
# Running the live loop with proved fuel

One unit of fuel pays for a complete fresh decode, including the last
end-of-plan test. A failed decode or exhausted fuel is distinct from
a modeled refusal. For admitted inputs the bound follows from the
operational rules and the decoded relocation counts.
-/
namespace AbiLean.LiveDrive
open LiveLoop (Tape Read Run)
open DataMemory (Memory write)
open DataPlan (Patch)
open AliasFiles (Base Data Host Primary Supplied)
open OwnerFiles (Preload)
open RelayFiles (File)
open OwnerPlacement (Bases Placed)
open LiveInstall (Order)

variable {α : Type} {read : Read α} {m : Memory} {ps : List Patch}
  {s : α} {n k : Nat}

def drive (read : Read α) (m : Memory) (n : Nat) : Nat → Option (Tape α)
  | 0 => none
  | k+1 => do
    let t ← read m
    if t.writes.length = n then return ⟨[],t.stop⟩
    else
      let p ← t.writes[n]?
      let rest ← drive read (write m p.addr p.value) (n+1) k
      return ⟨p :: rest.writes,rest.stop⟩

theorem complete (run : Run read m n ps s) (fuel : ps.length < k) :
    drive read m n k = some ⟨ps,s⟩ := by
  induction run generalizing k with
  | stop now done =>
    cases k with
    | zero => omega
    | succ k => simp only [drive,now,bind,Option.some_bind,if_pos done]; rfl
  | step now next _ ih =>
    cases k with
    | zero => omega
    | succ k =>
      have ne := (List.getElem?_eq_some_iff.mp next).choose
      simp only [List.length_cons] at fuel
      simp only [drive,now,bind,Option.some_bind,if_neg (Nat.ne_of_gt ne),next,
        ih (Nat.lt_of_succ_lt_succ fuel)]
      <;> rfl

theorem sound (hit : drive read m n k = some ⟨ps,s⟩) :
    Run read m n ps s ∧ ps.length < k := by
  induction k generalizing m n ps s with
  | zero => simp [drive] at hit
  | succ k ih =>
    rw [drive] at hit
    obtain ⟨t,now,hit⟩ := Option.bind_eq_some.mp hit
    by_cases done : t.writes.length = n
    · rw [if_pos done] at hit
      cases Option.some.inj hit
      exact ⟨.stop now done,Nat.succ_pos _⟩
    rw [if_neg done] at hit
    obtain ⟨p,next,more⟩ := Option.bind_eq_some.mp hit
    obtain ⟨⟨rest,status⟩,step,eq⟩ := Option.bind_eq_some.mp more
    cases Option.some.inj eq
    obtain ⟨run,lt⟩ := ih step
    exact ⟨.step now next run,Nat.succ_lt_succ lt⟩

theorem drive_iff :
    drive read m n k = some ⟨ps,s⟩ ↔ Run read m n ps s ∧ ps.length < k :=
  ⟨sound,fun h => complete h.1 h.2⟩

variable {u : Base} {d t : Data} {h : Host} {f g : File} {b : Bases}

def single (o : Order) (u : Base) (d : Data) (b : Bases) :=
  drive (LiveInstall.single o u d b) (LiveMap.single u d b.toBases) 0 7

def dual (o : Order) (u : Base) (d t : Data) (b : Bases) :=
  drive (LiveInstall.dual o u d t b) (OwnerPlacement.initial u d t b) 0 9

theorem single_eq (base : Primary h u) (file : Supplied u f d)
    (ok : LiveExact.singleOK u d b = true) (placed : Placed b) (o : Order) :
    single o u d b = some (o.plan (LivePlan.single u d b)) := by
  have run := LiveLoop.run (LiveExact.single_fresh base file ok placed o)
  apply complete run
  rw [(o.permutation _).length_eq]
  exact Nat.lt_succ_of_le ((LivePlan.single_prefix base file b).length_le)

theorem dual_eq (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : LiveExact.dualOK u d t b = true) (placed : Placed b) (o : Order) :
    dual o u d t b = some (o.plan (LivePlan.dual u d t b)) := by
  have run := LiveLoop.run (LiveExact.dual_fresh base file pre ok placed o)
  apply complete run
  rw [(o.permutation _).length_eq]
  exact Nat.lt_succ_of_le ((LivePlan.dual_prefix base file pre b).length_le)

end AbiLean.LiveDrive
