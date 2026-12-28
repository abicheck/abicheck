import AbiLean.SysvCxxDiamondRankedAccess

namespace AbiLean.SysvCxxDiamondOuterAccess

open AbiLean.HiddenContracts
open AbiLean.SysvCxxDiamondRankedAccess (Access modes rank isPublic)

structure Layout where
  outerLeft : Access
  outerRight : Access
  innerLeft : Bool
  innerRight : Bool
  deriving DecidableEq

abbrev Edit := Layout × Layout

def layouts : List Layout := modes.flatMap fun l => modes.flatMap fun r =>
  [false, true].flatMap fun il => [false, true].map fun ir => ⟨l, r, il, ir⟩

def edits : List Edit := layouts.flatMap fun old => layouts.map (old, ·)

theorem layout_complete (v : Layout) : v ∈ layouts := by
  rcases v with ⟨l, r, il, ir⟩
  cases l <;> cases r <;> cases il <;> cases ir <;> decide

theorem enumeration (e : Edit) : e ∈ edits := by
  exact List.mem_flatMap.mpr ⟨e.1, layout_complete e.1,
    List.mem_map.mpr ⟨e.2, layout_complete e.2, rfl⟩⟩

theorem unique : edits.Nodup := by
  unfold edits
  have distinct : layouts.Nodup := by decide
  apply Fragment.nodup_flatMap distinct
  · intro old _
    exact Fragment.nodup_map_of_inj (fun a b h => (Prod.mk.inj h).2) distinct
  · intro a b x ha hb
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp ha
    obtain ⟨_, _, eq⟩ := List.mem_map.mp hb
    exact (Prod.mk.inj eq).1.symm

def catches (v : Layout) : Bool :=
  (isPublic v.outerLeft && v.innerLeft) || (isPublic v.outerRight && v.innerRight)

def lost (e : Edit) : Bool := catches e.1 && !catches e.2
def trace (e : Edit) : Bool × Bool := (catches e.1, catches e.2)

set_option maxRecDepth 4096 in
theorem transition_count : edits.length = 1296 := by decide +kernel

set_option maxRecDepth 4096 in
theorem handler_loss_count : (edits.filter lost).length = 275 := by decide +kernel

inductive Edge
  | outerLeft | outerRight | innerLeft | innerRight
  deriving DecidableEq

def edges : List Edge := [.outerLeft, .outerRight, .innerLeft, .innerRight]

def bit (v : Layout) : Edge → Bool
  | .outerLeft => isPublic v.outerLeft
  | .outerRight => isPublic v.outerRight
  | .innerLeft => v.innerLeft
  | .innerRight => v.innerRight

def observe (probes : List Edge) (e : Edit) : List (Bool × Bool) :=
  probes.map fun p => (bit e.1 p, bit e.2 p)

def decode : List (Bool × Bool) → Bool
  | [(ol, nl), (or, nr), (il, jl), (ir, jr)] =>
    ((ol && il) || (or && ir)) && !((nl && jl) || (nr && jr))
  | _ => false

theorem header_exact : Exact (observe edges) lost := ⟨decode, fun _ => rfl⟩

def publicLayout : Layout := ⟨.publicPath, .publicPath, true, true⟩
def closedLayout : Layout := ⟨.privatePath, .privatePath, true, true⟩

private def preserving (p : Edge) : Edit := (publicLayout,
  match p with
  | .outerLeft | .innerLeft => ⟨.publicPath, .privatePath, true, false⟩
  | .outerRight | .innerRight => ⟨.privatePath, .publicPath, false, true⟩)

private def breaking (p : Edge) : Edit := (publicLayout,
  match p with
  | .outerLeft => ⟨.privatePath, .privatePath, true, false⟩
  | .outerRight => ⟨.privatePath, .privatePath, false, true⟩
  | .innerLeft => ⟨.publicPath, .privatePath, false, false⟩
  | .innerRight => ⟨.privatePath, .publicPath, false, false⟩)

private theorem same_other (p q : Edge) (other : q ≠ p) :
    (bit (preserving p).1 q, bit (preserving p).2 q) =
      (bit (breaking p).1 q, bit (breaking p).2 q) := by
  cases p <;> cases q <;> simp_all [preserving, breaking, publicLayout, bit]

theorem needs_edge (q : Edge) (probes : List Edge) (missing : q ∉ probes) :
    ¬ Exact (observe probes) lost := by
  intro exactObs
  have same : observe probes (preserving q) = observe probes (breaking q) := by
    apply List.map_congr_left
    intro p member
    exact same_other q p (fun eq => missing (eq ▸ member))
  have impossible := exactObs.same_label _ _ same
  cases q <;> cases impossible

theorem minimum_edges (probes : List Edge) (sufficient : Exact (observe probes) lost) :
    4 ≤ probes.length := by
  have subset : edges ⊆ probes := by
    intro q _
    by_cases member : q ∈ probes
    · exact member
    · exact False.elim (needs_edge q probes member sufficient)
  simpa [edges] using PackIndexing.required_length _ _ (by decide : edges.Nodup) subset

def runtimeBasis : List Edit := [closedLayout, publicLayout].flatMap fun old =>
  [closedLayout, publicLayout].map (old, ·)

theorem runtime_covers (e : Edit) : trace e ∈ runtimeBasis.map trace := by
  unfold trace
  cases catches e.1 <;> cases catches e.2 <;> decide

theorem minimum_runtime (selected : List Edit)
    (covers : ∀ e ∈ edits, trace e ∈ selected.map trace) : 4 ≤ selected.length := by
  have subset : runtimeBasis.map trace ⊆ selected.map trace := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [runtimeBasis] using
    PackIndexing.required_length _ _ (by decide : (runtimeBasis.map trace).Nodup) subset

inductive Narrowing
  | none | toProtected | publicToPrivate | protectedToPrivate
  deriving DecidableEq

def narrowing : Access → Access → Narrowing
  | .publicPath, .protectedPath => .toProtected
  | .publicPath, .privatePath => .publicToPrivate
  | .protectedPath, .privatePath => .protectedToPrivate
  | _, _ => .none

abbrev Direction := Narrowing × Bool × Bool
abbrev DiagnosticKey := Direction × Narrowing × (Bool × Bool)

/-- Each position selects a particular base name in the report. The outer
    diagnostics both name Raised, but Left and Right remain distinct. -/
def diagnosticKey (e : Edit) : DiagnosticKey :=
  ((narrowing e.1.outerLeft e.2.outerLeft, e.1.innerLeft && !e.2.innerLeft,
    e.1.innerRight && !e.2.innerRight), narrowing e.1.outerRight e.2.outerRight, trace e)

def directions : List Direction :=
  let ns : List Narrowing := [.none, .toProtected, .publicToPrivate, .protectedToPrivate]
  ns.flatMap fun n => [false, true].flatMap fun l => [false, true].map fun r => (n, l, r)

def candidates (d : Direction) : List Edit := edits.filter fun e => decide ((diagnosticKey e).1 = d)

def diagnosticGroup (d : Direction) : List Edit :=
  SysvCxxDiamondJoint.selectRepresentatives diagnosticKey [] (candidates d)

def diagnosticBasis : List Edit := directions.flatMap diagnosticGroup

def exportBasis : List Edit := edits.filter fun e => decide (e ∈ diagnosticBasis)

theorem export_basis_membership (e : Edit) : e ∈ exportBasis ↔ e ∈ diagnosticBasis := by
  simp [exportBasis, enumeration e]

private theorem direction_complete (d : Direction) : d ∈ directions := by
  rcases d with ⟨n, l, r⟩
  cases n <;> cases l <;> cases r <;> decide

theorem diagnostic_covers (e : Edit) : diagnosticKey e ∈ diagnosticBasis.map diagnosticKey := by
  let d := (diagnosticKey e).1
  have candidate : e ∈ candidates d := List.mem_filter.mpr ⟨enumeration e, by simp [d]⟩
  have covered : diagnosticKey e ∈ (diagnosticGroup d).map diagnosticKey := by
    simpa [diagnosticGroup] using SysvCxxDiamondJoint.select_covers diagnosticKey [] (candidates d) e candidate
  obtain ⟨picked, member, same⟩ := List.mem_map.mp covered
  exact List.mem_map.mpr ⟨picked, List.mem_flatMap.mpr ⟨d, direction_complete d, member⟩, same⟩

private theorem picked_direction {d : Direction} {k : DiagnosticKey}
    (member : k ∈ (diagnosticGroup d).map diagnosticKey) : k.1 = d := by
  obtain ⟨e, picked, rfl⟩ := List.mem_map.mp member
  have candidate := SysvCxxDiamondJoint.select_subset diagnosticKey [] (candidates d) picked
  exact of_decide_eq_true (List.mem_filter.mp candidate).2

theorem diagnostic_unique : (diagnosticBasis.map diagnosticKey).Nodup := by
  unfold diagnosticBasis
  rw [List.map_flatMap]
  apply Fragment.nodup_flatMap (by decide : directions.Nodup)
  · intro d _
    exact SysvCxxDiamondJoint.select_nodup diagnosticKey [] (candidates d)
  · intro a b k ha hb
    exact (picked_direction ha).symm.trans (picked_direction hb)

private def groupSize : Narrowing → Bool → Bool → Nat
  | .none, false, false => 14
  | .none, false, true => 11
  | .none, true, false => 10
  | .none, true, true => 6
  | .toProtected, false, false | .publicToPrivate, false, false => 10
  | .toProtected, false, true | .publicToPrivate, false, true => 6
  | .toProtected, true, false | .publicToPrivate, true, false => 5
  | .toProtected, true, true | .publicToPrivate, true, true => 4
  | .protectedToPrivate, false, false | .protectedToPrivate, true, false => 8
  | .protectedToPrivate, false, true | .protectedToPrivate, true, true => 5

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
private theorem group_length (n : Narrowing) (l r : Bool) :
    (diagnosticGroup (n, l, r)).length = groupSize n l r := by
  cases n <;> cases l <;> cases r <;> decide +kernel

theorem diagnostic_count : diagnosticBasis.length = 117 := by
  simp [diagnosticBasis, directions, group_length, groupSize]

theorem minimum_diagnostics (selected : List Edit)
    (covers : ∀ e ∈ edits, diagnosticKey e ∈ selected.map diagnosticKey) : 117 ≤ selected.length := by
  have subset : diagnosticBasis.map diagnosticKey ⊆ selected.map diagnosticKey := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa only [List.length_map, diagnostic_count] using
    PackIndexing.required_length _ _ diagnostic_unique subset

def fields (v : Layout) : List Nat := [rank v.outerLeft, rank v.outerRight,
  (!v.innerLeft).toNat, (!v.innerRight).toNat]

def label (v : Layout) : String := "outer-access-" ++ String.intercalate "" ((fields v).map toString)

def csvRow (e : Edit) : String :=
  let (old, new) := e
  let data := fields old ++ fields new ++
    [if catches old then 17 else 0, 1, if catches new then 17 else 0, 1]
  String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: data.map toString)

end AbiLean.SysvCxxDiamondOuterAccess
