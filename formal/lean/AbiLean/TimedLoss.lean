/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedLoop

/-!
# First observable departure from a supported relocation trace

The contract observes each committed destination and value, then the
loader stop. A failure to decode is a coverage gap. It has its own
diagnosis and is never evidence of a Linux lookup failure.
-/
namespace AbiLean.TimedLoss
open TimedLoop (Plan Move Run next)
open DataPlan (Patch)
open LivePlan (Status)

inductive Kind where
  | unsupported
  | short
  | extra
  | destination
  | value
  | status
  deriving Repr, DecidableEq

def compare : Move → Move → Option Kind
  | _,.stop none => some .unsupported
  | .stop _,.store _ => some .extra
  | .store _,.stop (some _) => some .short
  | .store p,.store q =>
    if p.addr ≠ q.addr then some .destination
    else if p.value ≠ q.value then some .value else none
  | .stop s,.stop (some z) => if s = some z then none else some .status

def find (plan : Plan) (front : List Patch) (s : Status) :
    List Patch → Option (Nat × Kind)
  | [] => (compare (.stop (some s)) (next plan front)).map (front.length,·)
  | p :: ps => match compare (.store p) (next plan front) with
    | some k => some (front.length,k)
    | none => find plan (front ++ [p]) s ps

inductive Witness (plan : Plan) (s : Status) :
    List Patch → List Patch → Nat → Kind → Prop
  | terminal {front k} (why : compare (.stop (some s)) (next plan front) = some k) :
      Witness plan s front [] front.length k
  | first {front p ps k} (why : compare (.store p) (next plan front) = some k) :
      Witness plan s front (p :: ps) front.length k
  | later {front p ps i k} (same : next plan front = .store p)
      (rest : Witness plan s (front ++ [p]) ps i k) :
      Witness plan s front (p :: ps) i k

variable {plan : Plan} {front ps qs : List Patch} {p : Patch} {s : Status}
    {z : Option Status} {i j : Nat} {k l : Kind} {a : Move}

theorem store_iff : compare (.store p) a = none ↔ a = .store p := by
  cases a with
  | stop z => cases z <;> simp [compare]
  | store q =>
    cases p; cases q
    simp [compare,eq_comm,and_comm]; split <;> simp_all; split <;> simp_all

theorem stop_iff : compare (.stop (some s)) a = none ↔ a = .stop (some s) := by
  cases a with
  | stop z => cases z <;> simp [compare,eq_comm]; split <;> simp_all
  | store q => simp [compare]

theorem found_iff :
    find plan front s ps = some (i,k) ↔ Witness plan s front ps i k := by
  induction ps generalizing front with
  | nil =>
    rw [find]

    constructor
    · intro out
      obtain ⟨a,h,eq⟩ := Option.map_eq_some.mp out
      cases eq
      exact .terminal h
    · intro w
      cases w with
      | terminal h => exact Option.map_eq_some.mpr ⟨_,h,rfl⟩
  | cons p ps ih =>
    rw [find]
    constructor
    · split
      · rename_i q h
        intro eq
        cases eq
        exact .first h
      · rename_i h
        exact fun ok => .later (store_iff.mp h) (ih.mp ok)
    · intro w
      cases w with
      | first h => rw [h]
      | later same tail => rw [store_iff.mpr same]; exact ih.mpr tail

theorem same_iff :
    find plan front s ps = none ↔ Run plan front ps (some s) := by
  induction ps generalizing front with
  | nil =>
    simp only [find,Option.map_eq_none',stop_iff]
    constructor
    · exact .stop
    · intro r; cases r; assumption
  | cons p ps ih =>
    rw [find]
    constructor
    · split
      · intro h; contradiction
      · rename_i same
        exact fun tail => .step (store_iff.mp same) (ih.mp tail)
    · intro r
      cases r with
      | step same tail => rw [store_iff.mpr same]; exact ih.mpr tail

theorem unique (x : Witness plan s front ps i k) (y : Witness plan s front ps j l) :
    i = j ∧ k = l := Prod.mk.inj (Option.some.inj
      ((found_iff.mpr x).symm.trans (found_iff.mpr y)))

theorem different (run : Run plan front qs z) :
    (qs ≠ ps ∨ z ≠ some s) ↔ ∃ i k, Witness plan s front ps i k := by
  constructor
  · intro ne
    cases result : find plan front s ps with
    | some h => exact ⟨h.1,h.2,found_iff.mp result⟩
    | none =>
      obtain ⟨rfl,rfl⟩ := run.unique (same_iff.mp result)
      simp at ne
  · rintro ⟨i,k,hit⟩
    by_cases eq : qs = ps
    · right
      intro same
      subst qs z
      have fail := found_iff.mpr hit
      rw [same_iff.mpr run] at fail
      contradiction
    · exact .inl eq

theorem supported (run : Run plan front qs (some s)) {baseline : Status}
    (w : Witness plan baseline front ps i k) : k ≠ .unsupported := by
  induction w generalizing qs with
  | terminal why =>
    cases run with
    | stop done => rw [done] at why; simp [compare] at why; rw [← why.2]; decide
    | step now => rw [now] at why; cases why; decide
  | first why =>
    cases run with
    | stop done => rw [done] at why; cases why; decide
    | step now =>
      rw [now] at why
      simp only [compare] at why
      split at why
      · cases why; decide
      · split at why <;> cases why; decide
  | later same _ ih =>
    cases run with
    | stop done => rw [done] at same; contradiction
    | step now tail =>
      cases Move.store.inj (same.symm.trans now)
      exact ih tail

end AbiLean.TimedLoss
