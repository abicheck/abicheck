import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardTransitiveNeed

open AbiLean.HiddenContracts

inductive Fallback
  | retained | needsOnly | wrongNode
  deriving DecidableEq

inductive Aux
  | retained | plain | hole | wrongNode
  deriving DecidableEq

abbrev Profile := Fallback × Aux × Bool

def fallbacks : List Fallback := [.retained, .needsOnly, .wrongNode]
def auxiliaries : List Aux := [.retained, .plain, .hole, .wrongNode]

def profiles : List Profile :=
  fallbacks.flatMap fun f => auxiliaries.flatMap fun a => [false, true].map fun lazy => (f, a, lazy)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨f, a, l⟩
  cases f <;> cases a <;> cases l <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def Fallback.label : Fallback → String
  | .retained => "retained"
  | .needsOnly => "needs-only"
  | .wrongNode => "wrong-node"

def Aux.label : Aux → String
  | .retained => "retained"
  | .plain => "plain"
  | .hole => "hole"
  | .wrongNode => "wrong-node"

def caseName (p : Profile) : String :=
  p.1.label ++ "/" ++ p.2.1.label ++ (if p.2.2 then "/lazy" else "/now")

def fallbackHasTable (p : Profile) : Bool := p.1 != .needsOnly

def fallbackHasSeed1 (p : Profile) : Bool := p.1 == .retained

def auxHasTable (p : Profile) : Bool := p.2.1 != .plain

def auxHasAux1 (p : Profile) : Bool := p.2.1 == .retained || p.2.1 == .hole

def fallbackRejected (p : Profile) : Bool := fallbackHasTable p && !fallbackHasSeed1 p

def auxRejected (p : Profile) : Bool := auxHasTable p && !auxHasAux1 p

def nodeRejected (p : Profile) : Bool := fallbackRejected p || auxRejected p

def auxSymbolMissing (p : Profile) : Bool := p.2.1 == .hole

def runtime (p : Profile) : List Int :=
  if fallbackRejected p then [0, 1, -1, -1, -1]
  else if auxRejected p then [0, 2, -1, -1, -1]
  else if auxSymbolMissing p then
    if p.2.2 then [1, 4, -1, -1, 0] else [0, 3, -1, -1, -1]
  else [1, 0, 17, 1, if p.2.2 then 0 else 1]

def startup (p : Profile) : List Int :=
  (runtime (p.1, p.2.1, true)).take 3 ++
    [if fallbackHasTable p then 0 else 1, if auxHasTable p then 0 else 1]

def broken (p : Profile) : Bool := runtime p != runtime (.retained, .retained, p.2.2)

/-- Both of these shapes have version symbols and the same strong auxiliary need. -/
def fallbackHasVerneed (_ : Profile) : Bool := true

def fallbackHasVersym (_ : Profile) : Bool := true

theorem versym_and_verneed_insufficient :
    ¬ Exact (fun p => (fallbackHasVersym p, fallbackHasVerneed p, fallbackHasSeed1 p)) nodeRejected := by
  intro h
  cases h.same_label (.needsOnly, .retained, false) (.wrongNode, .retained, false) rfl

theorem needs_only_aux_node_gate (lazy : Bool) :
    runtime (.needsOnly, .wrongNode, lazy) = [0, 2, -1, -1, -1] := by
  cases lazy <;> rfl

theorem successful_startup_warns_on_needs_only :
    startup (.needsOnly, .retained, true) = [1, 0, 17, 1, 0] := rfl

theorem startup_can_warn_on_both_edges :
    startup (.needsOnly, .plain, true) = [1, 0, 17, 1, 1] := rfl

theorem version_facts_suffice :
    Exact (fun p => (fallbackHasTable p, fallbackHasSeed1 p, auxHasTable p, auxHasAux1 p, auxSymbolMissing p))
      broken := by
  refine ⟨fun (ft, fn, auxTable, an, asy) => (ft && !fn) || (auxTable && !an) || asy, ?_⟩
  intro ⟨f, a, l⟩
  cases f <;> cases a <;> cases l <;> rfl

theorem cached_result_suffices : Exact (fun p => (runtime p)[2]?) broken := by
  refine ⟨fun v => v != some 17, ?_⟩
  intro ⟨f, a, l⟩
  cases f <;> cases a <;> cases l <;> rfl

theorem no_observation_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (.retained, .retained, true) (.needsOnly, .hole, true) rfl

def joint (p : Profile) : Fallback × Aux × List Int × List Int :=
  (p.1, p.2.1, runtime p, startup p)

def representative (p : Profile) : Profile :=
  (p.1, p.2.1, p.2.2 && !nodeRejected p)

def representatives : List Profile := profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 18 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨f, a, l⟩
  cases f <;> cases a <;> cases l <;> decide

theorem representative_preserves_compatibility (p : Profile) :
    broken (representative p) = broken p := by
  rcases p with ⟨f, a, l⟩
  cases f <;> cases a <;> cases l <;> rfl

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨f, a, l⟩
  rcases q with ⟨g, b, m⟩
  constructor
  · intro h
    have hf : f = g := congrArg Prod.fst h
    have ha : a = b := congrArg (fun x : Fallback × Aux × List Int × List Int => x.2.1) h
    subst g
    subst b
    revert h
    cases f <;> cases a <;> cases l <;> cases m <;> decide
  · intro h
    have hf : f = g := congrArg Prod.fst h
    have ha : a = b := congrArg (fun x : Profile => x.2.1) h
    subst g
    subst b
    revert h
    cases f <;> cases a <;> cases l <;> cases m <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardTransitiveNeed
