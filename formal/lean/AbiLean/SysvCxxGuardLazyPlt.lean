import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardLazyPlt

open AbiLean.HiddenContracts

inductive Mode
  | now | lazyCold | lazyWarm
  deriving DecidableEq

def modes : List Mode := [.now, .lazyCold, .lazyWarm]

def Mode.label : Mode → String
  | .now => "now"
  | .lazyCold => "lazy-cold"
  | .lazyWarm => "lazy-warm"

/-- A new seed export, global late visibility, and the pre-load binding path. -/
abbrev Profile := Bool × Bool × Mode

def profiles : List Profile :=
  [false, true].flatMap fun exported => [false, true].flatMap fun visible =>
    modes.map fun mode => (exported, visible, mode)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨e, v, m⟩
  cases e <;> cases v <;> cases m <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "exposed" else "hidden") ++ (if p.2.1 then "-global-" else "-local-") ++
    p.2.2.label

def unresolved (p : Profile) : Bool := p.2.2 == .lazyCold

def preempted (p : Profile) : Bool := p.1 && p.2.1 && unresolved p

def cached (p : Profile) : Int := if preempted p then 41 else 17

def runtime (p : Profile) : List Int :=
  let initial := if p.2.2 == .now then 1 else 0
  let prior := if unresolved p then 0 else 1
  [if p.2.1 then 1 else 0, initial, prior, prior, if preempted p then 2 else 1, 0, 0, 2,
    if p.2.2 == .lazyWarm then 17 else -1, cached p, cached p]

def released (p : Profile) : Profile := (false, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

def exportFinding (p : Profile) : Bool := p.1

theorem lazy_flag_and_export_and_scope_insufficient :
    ¬ Exact (fun p => (exportFinding p, p.2.1, p.2.2 != .now)) broken := by
  intro h
  cases h.same_label (true, true, .lazyCold) (true, true, .lazyWarm) rfl

theorem export_scope_and_unresolved_slot_suffice :
    Exact (fun p => (exportFinding p, p.2.1, unresolved p)) broken := by
  refine ⟨fun (e, v, u) => e && v && u, ?_⟩
  intro ⟨e, v, m⟩
  cases e <;> cases v <;> cases m <;> rfl

theorem cached_result_suffices : Exact cached broken := by
  refine ⟨fun value => value == 41, ?_⟩
  intro ⟨e, v, m⟩
  cases e <;> cases v <;> cases m <;> rfl

theorem no_observation_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, true, .lazyCold) (true, true, .lazyCold) rfl

def joint (p : Profile) : Bool × List Int := (exportFinding p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨e, v, m⟩
  rcases q with ⟨a, b, n⟩
  cases e <;> cases v <;> cases m <;> cases a <;> cases b <;> cases n <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardLazyPlt
