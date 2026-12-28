import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsTwoWorkers

open AbiLean.HiddenContracts

/-- Registration for worker one and two, linked NODELETE, and worker two joined first. -/
abbrev Profile := Bool × Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun second => [false, true].flatMap fun first =>
    [false, true].flatMap fun flag => [false, true].map fun order => (first, second, flag, order)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨a, b, f, o⟩
  cases a <;> cases b <;> cases f <;> cases o <;> decide

theorem profiles_unique : profiles.Nodup := by decide
theorem profile_count : profiles.length = 16 := by decide

def bit (b : Bool) : Nat := if b then 1 else 0

def caseName (p : Profile) : String :=
  "mask-" ++ toString (bit p.1 + 2 * bit p.2.1) ++
    (if p.2.2.1 then "-nodelete/" else "-unloadable/") ++
    (if p.2.2.2 then "second-first" else "first-first")

def event (trace digit : Nat) (observed : Bool) : Nat :=
  if observed then 10 * trace + digit else trace

def runtime (p : Profile) : List Nat :=
  let (one, two, flag, secondFirst) := p
  let held := one || two || flag
  let first := if secondFirst then two else one
  let last := if secondFirst then one else two
  let firstDigit := if secondFirst then 2 else 1
  let lastDigit := if secondFirst then 1 else 2
  let closed := event 0 3 (!held)
  let joinedFirst := event closed firstDigit first
  let stillHeld := flag || last
  let probedFirst := event joinedFirst 3 (held && !stillHeld)
  let joinedLast := event probedFirst lastDigit last
  let probedLast := event joinedLast 3 (stillHeld && !flag)
  [closed, bit held, joinedFirst, bit held, probedFirst, bit stillHeld, joinedLast,
    bit stillHeld, probedLast, bit flag, bit flag]

def released (p : Profile) : Profile := (true, true, false, p.2.2.2)
def broken (p : Profile) : Bool := runtime p != runtime (released p)

def linkedNodelete (p : Profile) : Bool := p.2.2.1

theorem old_client_two_pending :
    runtime (true, true, false, false) = [0, 1, 1, 1, 1, 1, 12, 1, 123, 0, 0] := rfl

theorem one_registration_drops_hold_after_its_join :
    runtime (true, false, false, false) = [0, 1, 1, 1, 13, 0, 13, 0, 13, 0, 0] := rfl

theorem initial_residency_and_linked_flag_insufficient :
    ¬ Exact (fun p => (linkedNodelete p, (runtime p)[1]?)) broken := by
  intro h
  cases h.same_label (true, true, false, false) (true, false, false, false) rfl

def joint (p : Profile) : Bool × List Nat × Bool :=
  (linkedNodelete p, runtime p, broken p)

def representative (p : Profile) : Profile :=
  (p.1, p.2.1, p.2.2.1, p.2.2.2 && (p.1 || p.2.1))

def representatives : List Profile := profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 14 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨a, b, f, o⟩
  cases a <;> cases b <;> cases f <;> cases o <;> decide

theorem joint_representative (p : Profile) : joint (representative p) = joint p := by
  rcases p with ⟨a, b, f, o⟩
  cases a <;> cases b <;> cases f <;> cases o <;> rfl

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  constructor
  · rcases p with ⟨a, b, f, o⟩
    rcases q with ⟨c, d, g, t⟩
    intro same
    have flag : f = g := congrArg Prod.fst same
    subst g
    revert same
    cases f <;> cases a <;> cases b <;> cases c <;> cases d <;> cases o <;> cases t <;> decide
  · intro same
    rw [← joint_representative p, ← joint_representative q, same]

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxTlsTwoWorkers
