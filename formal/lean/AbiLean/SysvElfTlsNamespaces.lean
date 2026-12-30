import AbiLean.SysvElfTlsInterposition

namespace AbiLean.SysvElfTlsNamespaces

open AbiLean.HiddenContracts
open AbiLean.SysvElfTlsInterposition (Mode Order modes canonical localBinding)

inductive Scope
  | base | newShared | newIsolated
  deriving DecidableEq

abbrev Profile := Scope × Order × Mode × Mode

def scopes : List Scope := [.base, .newShared, .newIsolated]
def orders : List Order := [.leftFirst, .rightFirst]

def profiles : List Profile :=
  scopes.flatMap fun s => orders.flatMap fun o => modes.flatMap fun l =>
    modes.map fun r => (s, o, l, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, o, l, r⟩
  cases s <;> cases o <;> cases l <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide
theorem profile_count : profiles.length = 54 := by decide

def scopeName : Scope → String
  | .base => "base"
  | .newShared => "new-shared"
  | .newIsolated => "new-isolated"

def orderName : Order → String
  | .leftFirst => "left"
  | .rightFirst => "right"

def caseName (p : Profile) : String :=
  scopeName p.1 ++ "/" ++ orderName p.2.1 ++ "/" ++
    SysvElfTlsInterposition.caseName p.2.2

def binaryFacts (p : Profile) : Bool × Bool :=
  SysvElfTlsInterposition.binaryFlags p.2.2

def aliases (p : Profile) : Bool :=
  p.1 != .newIsolated && !SysvElfTlsInterposition.split p.2.2 p.2.1

def runtime (p : Profile) : List Nat :=
  let tls :=
    if aliases p then
      let seed := if p.2.1 = .leftFirst then 17 else 29
      [1, seed, seed, 59, 59]
    else [0, 17, 29, 41, 59]
  [if p.1 = .base then 1 else 0, if p.1 = .newIsolated then 0 else 1] ++
    tls ++ tls.take 3 ++ tls.drop 3

inductive Provider
  | left | right
  deriving DecidableEq

/-- A TLS address is represented by a namespace and a provider identity.
    Threads keep their own store for those identities. -/
abbrev Cell := Nat × Provider

def bindings (p : Profile) : Cell × Cell :=
  let (scope, order, left, right) := p
  match scope, order with
  | .newIsolated, _ => ((1, .left), (2, .right))
  | _, .leftFirst =>
    let ns := if scope = .base then 0 else 1
    ((ns, .left), (ns, if localBinding right then .right else .left))
  | _, .rightFirst =>
    let ns := if scope = .base then 0 else 1
    ((ns, if localBinding left then .left else .right), (ns, .right))

def initialTLS (cell : Cell) : Nat :=
  if cell.2 = .left then 17 else 29

def writeTLS (store : Cell → Nat) (cell : Cell) (value : Nat) : Cell → Nat :=
  fun address => if address = cell then value else store address

def runtimeFromBindings (p : Profile) : List Nat :=
  let (left, right) := bindings p
  let before := [if left = right then 1 else 0, initialTLS left, initialTLS right]
  let main := writeTLS (writeTLS initialTLS left 41) right 59
  let after := [main left, main right]
  [if left.1 = 0 then 1 else 0, if left.1 = right.1 then 1 else 0] ++
    before ++ after ++ before ++ after

/-- The worker starts with a fresh TLS store. Its initial values do not
    include either write from the main thread. -/
theorem binding_machine_refines_trace (p : Profile) : runtimeFromBindings p = runtime p := by
  rcases p with ⟨scope, order, left, right⟩
  cases scope <;> cases order <;> cases left <;> cases right <;> decide

def broken (p : Profile) : Bool := runtime p != runtime (p.1, p.2.1, .ordinary, .ordinary)

theorem namespace_binding_needs_context : ¬ Exact binaryFacts aliases := by
  intro h
  cases h.same_label (.newShared, .leftFirst, .ordinary, .ordinary)
    (.newIsolated, .leftFirst, .ordinary, .ordinary) rfl

theorem binary_facts_alone_insufficient : ¬ Exact binaryFacts broken := by
  intro h
  cases h.same_label (.newShared, .leftFirst, .ordinary, .symbolic)
    (.newIsolated, .leftFirst, .ordinary, .symbolic) rfl

theorem alias_probe_exact :
    Exact (fun p => (p.1 == .newIsolated, aliases p)) broken := by
  refine ⟨fun (isolated, sharedSlot) => !isolated && !sharedSlot, ?_⟩
  intro ⟨s, o, l, r⟩
  cases s <;> cases o <;> cases l <;> cases r <;> rfl

def classFacts (p : Profile) : Scope × Order × (Bool × Bool) := (p.1, p.2.1, binaryFacts p)
def joint (p : Profile) : (Scope × Order × (Bool × Bool)) × List Nat := (classFacts p, runtime p)

def canonicalFlag (flag : Bool) : Mode := if flag then .symbolic else .ordinary

def representative (p : Profile) : Profile :=
  (p.1, p.2.1, canonical p.2.2.1, canonical p.2.2.2)

def representatives : List Profile :=
  profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 24 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨s, o, l, r⟩
  cases s <;> cases o <;> cases l <;> cases r <;> decide

theorem joint_representative (p : Profile) : joint (representative p) = joint p := by
  rcases p with ⟨s, o, l, r⟩
  cases s <;> cases o <;> cases l <;> cases r <;> rfl

theorem preserves_compatibility (p : Profile) : broken (representative p) = broken p := by
  rcases p with ⟨s, o, l, r⟩
  cases s <;> cases o <;> cases l <;> cases r <;> rfl

def fromClassFacts (facts : Scope × Order × (Bool × Bool)) : Profile :=
  (facts.1, facts.2.1, canonicalFlag facts.2.2.1, canonicalFlag facts.2.2.2)

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  constructor
  · intro h
    exact congrArg (fun x => fromClassFacts x.1) h
  · intro h
    rw [← joint_representative p, ← joint_representative q, h]

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvElfTlsNamespaces
