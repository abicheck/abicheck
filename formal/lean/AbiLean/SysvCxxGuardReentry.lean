import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardReentry

open AbiLean.HiddenContracts

/-- Global barrier, requested peer slot, starting slot one. -/
abbrev Profile := Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun global => [false, true].flatMap fun peer =>
    [false, true].map fun startOne => (global, peer, startOne)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨g, r, s⟩
  cases g <;> cases r <;> cases s <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def slot (p : Profile) : Int := if p.2.2 then 1 else 0

def caseName (p : Profile) : String :=
  (if p.1 then "global" else "per-slot") ++ (if p.2.1 then "-peer-" else "-same-") ++
    toString (slot p)

def nested (p : Profile) : Bool := p.2.1 && !p.1

def result (p : Profile) : Int := if nested p then 71 - slot p else -1

def runtime (p : Profile) : List Int :=
  let started := if nested p then 1 else 0
  [slot p, if p.2.1 then 1 else 0, 100 + slot p, result p, 100 + slot p,
    71 - slot p, 1, started, 1, started]

def released (p : Profile) : Profile := (false, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

/-- The same-slot API request is rejected before entering the guard under either policy. -/
theorem same_slot_rejected (global startOne : Bool) :
    ¬ nested (global, false, startOne) := by
  cases global <;> cases startOne <;> decide

theorem static_evidence_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, true, false) (true, true, false) rfl

theorem result_alone_insufficient : ¬ Exact result broken := by
  intro h
  cases h.same_label (false, false, false) (true, true, false) rfl

theorem result_against_release_exact :
    Exact (fun p => (result (released p), result p)) broken := by
  refine ⟨fun (a, b) => a != b, ?_⟩
  intro ⟨g, r, s⟩
  cases g <;> cases r <;> cases s <;> rfl

inductive Probe
  | requestedPeer | nestedStarted
  deriving DecidableEq

def observe (p : Profile) : Probe → Bool
  | .requestedPeer => p.2.1
  | .nestedStarted => nested p

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

def schedule : List Probe := [.requestedPeer, .nestedStarted]

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun results => results == [true, false], ?_⟩
  intro ⟨g, r, s⟩
  cases g <;> cases r <;> cases s <;> rfl

theorem minimum_schedule (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (false, true, false) (true, true, false) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | requestedPeer => cases h.same_label (false, true, false) (true, true, false) rfl
      | nestedStarted => cases h.same_label (false, false, false) (true, true, false) rfl
    | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile := if p.2.1 then p else (false, p.2)

def representatives : List Profile :=
  [(false, false, false), (false, false, true), (false, true, false), (false, true, true),
   (true, true, false), (true, true, true)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨g, r, s⟩
  cases g <;> cases r <;> cases s <;> decide

theorem representative_exact (p q : Profile) :
    runtime p = runtime q ↔ representative p = representative q := by
  rcases p with ⟨g, r, s⟩
  rcases q with ⟨h, u, v⟩
  cases g <;> cases r <;> cases s <;> cases h <;> cases u <;> cases v <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, runtime q = runtime p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨g, r, s⟩
      cases g <;> cases r <;> cases s <;>
        first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardReentry
