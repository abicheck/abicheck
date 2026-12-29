import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvElfTlsDlopen

open AbiLean.HiddenContracts

inductive Scope
  | localOnly | globalAtOpen | promoteEarly | promoteLate
  deriving DecidableEq

abbrev Profile := Scope × Bool

inductive Probe
  | before | after | sharing
  deriving DecidableEq

def scopes : List Scope := [.localOnly, .globalAtOpen, .promoteEarly, .promoteLate]

def profiles : List Profile := scopes.flatMap fun s => [false, true].map fun b => (s, b)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, b⟩
  cases s <;> cases b <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def scopeName : Scope → String
  | .localOnly => "local"
  | .globalAtOpen => "global"
  | .promoteEarly => "early"
  | .promoteLate => "late"

def caseName (p : Profile) : String :=
  scopeName p.1 ++ "-" ++ if p.2 then "symbolic" else "default"

def globallyVisibleBefore : Scope → Bool
  | .globalAtOpen | .promoteEarly => true
  | _ => false

def native (p : Profile) : Probe → Bool
  | .before => globallyVisibleBefore p.1
  | .after => p.1 != .localOnly
  | .sharing => globallyVisibleBefore p.1 && !p.2

def probes : List Probe := [.before, .after, .sharing]

def trace (qs : List Probe) (p : Profile) : List Bool := qs.map (native p)

def runtime (p : Profile) : List Nat :=
  [if native p .before then 1 else 0, if native p .after then 1 else 0] ++
    (if native p .sharing then [1, 17, 17, 59, 59] else [0, 17, 29, 41, 59])

def broken (p : Profile) : Bool := native p .sharing != native (p.1, false) .sharing

theorem l0_alone_insufficient : ¬ Exact (fun p : Profile => p.2) broken := by
  intro h
  cases h.same_label (.globalAtOpen, true) (.promoteLate, true) rfl

theorem scope_alone_insufficient : ¬ Exact (fun p : Profile => p.1) broken := by
  intro h
  cases h.same_label (.globalAtOpen, false) (.globalAtOpen, true) rfl

theorem first_scope_with_l0_suffices :
    Exact (fun p : Profile => (globallyVisibleBefore p.1, p.2)) broken := by
  refine ⟨fun (visible, symbolic) => visible && symbolic, ?_⟩
  intro ⟨s, b⟩
  cases s <;> cases b <;> rfl

def RetainsNative (qs : List Probe) : Prop :=
  ∀ p q, trace qs p = trace qs q → trace probes p = trace probes q

private def pair : Probe → Profile × Profile
  | .before => ((.globalAtOpen, true), (.promoteLate, true))
  | .after => ((.localOnly, true), (.promoteLate, true))
  | .sharing => ((.globalAtOpen, false), (.globalAtOpen, true))

private theorem needs_probe (qs : List Probe) (probe : Probe) (missing : probe ∉ qs) :
    ¬ RetainsNative qs := by
  intro exactness
  have same : trace qs (pair probe).1 = trace qs (pair probe).2 := by
    apply List.map_congr_left
    intro other member
    have different : probe ≠ other := fun eq => missing (eq ▸ member)
    cases probe <;> cases other <;> first | rfl | exact False.elim (different rfl)
  have different : trace probes (pair probe).1 ≠ trace probes (pair probe).2 := by
    cases probe <;> decide
  exact different (exactness _ _ same)

theorem minimal_native_probes (qs : List Probe) (h : RetainsNative qs) :
    probes.length ≤ qs.length := by
  have subset : probes ⊆ qs := by
    intro q _
    by_cases member : q ∈ qs
    · exact member
    · exact False.elim (needs_probe qs q member h)
  exact PackIndexing.required_length _ _ (by decide) subset

def representative (p : Profile) : Profile :=
  (if p.1 = .promoteEarly then .globalAtOpen else p.1, p.2)

def representatives : List Profile :=
  [(.localOnly, false), (.localOnly, true), (.globalAtOpen, false), (.globalAtOpen, true),
   (.promoteLate, false), (.promoteLate, true)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨s, b⟩
  cases s <;> cases b <;> decide

def combined (p : Profile) : Bool × List Nat := (p.2, runtime p)

theorem representative_exact (p q : Profile) :
    combined p = combined q ↔ representative p = representative q := by
  rcases p with ⟨s, b⟩
  rcases q with ⟨t, c⟩
  cases s <;> cases t <;> cases b <;> cases c <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, combined q = combined p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨s, b⟩
      cases s <;> cases b <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvElfTlsDlopen
