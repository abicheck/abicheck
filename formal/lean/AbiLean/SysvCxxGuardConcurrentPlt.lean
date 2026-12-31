import AbiLean.SysvCxxGuardVersionedPlt

namespace AbiLean.SysvCxxGuardConcurrentPlt

open AbiLean.HiddenContracts

/-- The late versions, late visibility, eager binding, and first initialization failure. -/
abbrev Profile := SysvCxxGuardVersionedPlt.Exports × Bool × Bool × Bool

def profiles : List Profile :=
  SysvCxxGuardVersionedPlt.exports.flatMap fun e => [false, true].flatMap fun g =>
    [true, false].flatMap fun now => [false, true].map fun throws => (e, g, now, throws)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨e, g, n, t⟩
  cases e <;> cases g <;> cases n <;> cases t <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def versioned (p : Profile) : SysvCxxGuardVersionedPlt.Profile :=
  (p.1, p.2.1, if p.2.2.1 then .now else .lazyCold)

def caseName (p : Profile) : String :=
  SysvCxxGuardVersionedPlt.caseName (versioned p) ++
    (if p.2.2.2 then "-throws" else "-succeeds")

def initializedValue (p : Profile) : Int :=
  SysvCxxGuardLazyPlt.cached (SysvCxxGuardVersionedPlt.changedLookup (versioned p))

def preempted (p : Profile) : Bool :=
  SysvCxxGuardLazyPlt.preempted (SysvCxxGuardVersionedPlt.changedLookup (versioned p))

def selected (p : Profile) : Int := if preempted p then 2 else 1

def retryPlt (p : Profile) : Int := if p.2.2.2 then selected p else -1

def first (p : Profile) : Int := if p.2.2.2 then -1 else initializedValue p

def behavior (p : Profile) : List Int :=
  let prior := if p.2.2.1 then 1 else 0
  let throws := p.2.2.2
  [if p.2.1 then 1 else 0, prior, prior, selected p, selected p, 0, 0, 2,
   first p, initializedValue p, if throws then 2 else 1, if throws then 1 else 0,
   if throws then 1 else 0, initializedValue p, if throws then initializedValue p else -1, retryPlt p]

def runtime (p : Profile) : List Int :=
  let v := versioned p
  behavior p ++
    [SysvCxxGuardVersionedPlt.defaultResult v, SysvCxxGuardVersionedPlt.seed1 v,
     SysvCxxGuardVersionedPlt.seed2 v]

inductive Owner
  | dependency | late
  deriving DecidableEq

def Owner.label : Owner → Int
  | .dependency => 1
  | .late => 2

def Owner.seed : Owner → Int
  | .dependency => 17
  | .late => 41

structure Initialized where
  plt : Option Owner
  value : Option Int := none
  attempts : Int := 0
  aborts : Int := 0

/-- A guard abort drops the object value. The relocation belongs to the
    loader and remains bound when the waiter retries initialization. -/
def Initialized.call (lateEligible throws : Bool) (s : Initialized) : Int × Initialized :=
  match s.value with
  | some value => (value, s)
  | none =>
    let owner := s.plt.getD (if lateEligible then .late else .dependency)
    let after := { s with plt := some owner, attempts := s.attempts + 1 }
    if throws then (-1, { after with aborts := after.aborts + 1 })
    else (owner.seed, { after with value := some owner.seed })

theorem retry_ignores_changed_scope (eligible : Bool) (s : Initialized)
    (uninitialized : s.value = none) (left right : Bool) :
    Initialized.call left false (Initialized.call eligible true s).2 =
      Initialized.call right false (Initialized.call eligible true s).2 := by
  cases s
  simp_all [Initialized.call]

def runtimeFromEvents (p : Profile) : List Int :=
  let v := versioned p
  let eligible := p.2.1 && SysvCxxGuardVersionedPlt.providesSeed1 v
  let throws := p.2.2.2
  let loaded : Initialized := ⟨if p.2.2.1 then some .dependency else none, none, 0, 0⟩
  let (first, afterFirst) := loaded.call eligible throws
  let (second, final) := afterFirst.call eligible false
  let prior := (loaded.plt.map Owner.label).getD 0
  let bound := (afterFirst.plt.map Owner.label).getD 0
  let retry := (final.plt.map Owner.label).getD 0
  [if p.2.1 then 1 else 0, prior, prior, bound, retry, 0, 0, 2,
    first, second, final.attempts, final.aborts, if throws then 1 else 0,
    (afterFirst.plt.map Owner.seed).getD 0,
    if throws then second else -1, if throws then retry else -1,
    SysvCxxGuardVersionedPlt.defaultResult v, SysvCxxGuardVersionedPlt.seed1 v,
    SysvCxxGuardVersionedPlt.seed2 v]

theorem events_refine_runtime (p : Profile) : runtimeFromEvents p = runtime p := by
  rcases p with ⟨exposed, visible, eager, throws⟩
  cases exposed <;> cases visible <;> cases eager <;> cases throws <;> decide

def released (p : Profile) : Profile := (.hidden, p.2)

def broken (p : Profile) : Bool := behavior p != behavior (released p)

def nameFinding (p : Profile) : Bool := SysvCxxGuardVersionedPlt.nameFinding (versioned p)

theorem abort_preserves_resolved_slot (p : Profile) (h : p.2.2.2 = true) :
    retryPlt p = selected p := by simp [retryPlt, h]

theorem first_result_insufficient : ¬ Exact first broken := by
  intro h
  cases h.same_label (.wrong, true, false, true) (.dual, true, false, true) rfl

theorem reader_result_suffices : Exact initializedValue broken := by
  refine ⟨fun value => value == 41, ?_⟩
  intro ⟨e, g, n, t⟩
  cases e <;> cases g <;> cases n <;> cases t <;> rfl

theorem no_observation_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (.wrong, true, false, true) (.dual, true, false, true) rfl

theorem exact_version_visibility_and_cold_slot_suffice :
    Exact (fun p => (SysvCxxGuardVersionedPlt.providesSeed1 (versioned p), p.2.1, !p.2.2.1)) broken := by
  refine ⟨fun (e, g, cold) => e && g && cold, ?_⟩
  intro ⟨e, g, n, t⟩
  cases e <;> cases g <;> cases n <;> cases t <;> rfl

theorem version_required :
    ¬ Exact (fun p => (p.2.1, p.2.2.1)) broken := by
  intro h
  cases h.same_label (.wrong, true, false, true) (.dual, true, false, true) rfl

theorem scope_required :
    ¬ Exact (fun p => (SysvCxxGuardVersionedPlt.providesSeed1 (versioned p), p.2.2.1)) broken := by
  intro h
  cases h.same_label (.dual, false, false, true) (.dual, true, false, true) rfl

theorem binding_mode_required :
    ¬ Exact (fun p => (SysvCxxGuardVersionedPlt.providesSeed1 (versioned p), p.2.1)) broken := by
  intro h
  cases h.same_label (.dual, true, true, true) (.dual, true, false, true) rfl

def joint (p : Profile) : Bool × List Int := (nameFinding p, runtime p)

def decode (observed : List Int) : Profile :=
  let e := match observed[16]? with
    | some (-1) => SysvCxxGuardVersionedPlt.Exports.hidden
    | some 41 => .matching
    | _ => if observed[17]? == some 41 then .dual else .wrong
  (e, observed[0]? == some 1, observed[1]? == some 1, observed[11]? == some 1)

theorem runtime_decodes (p : Profile) : decode (runtime p) = p := by
  rcases p with ⟨e, g, n, t⟩
  cases e <;> cases g <;> cases n <;> cases t <;> decide

theorem joint_distinguishes (p q : Profile) (h : joint p = joint q) : p = q := by
  have equal := congrArg (fun observed : Bool × List Int => decode observed.2) h
  simpa only [joint, runtime_decodes] using equal

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardConcurrentPlt
