import AbiLean.HiddenContracts
import AbiLean.PackIndexing
import AbiLean.Fragment

namespace AbiLean.SysvCxxDiamondJoint

open AbiLean.HiddenContracts

structure Layout where
  lv : Bool
  rv : Bool
  lp : Bool
  rp : Bool
  deriving DecidableEq

abbrev Edit := Layout × Layout

def layouts : List Layout :=
  [false, true].flatMap fun lv => [false, true].flatMap fun rv =>
    [false, true].flatMap fun lp => [false, true].map fun rp => ⟨lv, rv, lp, rp⟩

def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem layout_complete (v : Layout) : v ∈ layouts := by
  rcases v with ⟨lv, rv, lp, rp⟩
  cases lv <;> cases rv <;> cases lp <;> cases rp <;> decide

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

/-- The subobject is shared when both edges are virtual. A shared subobject
    is accessible when at least one path is public. Both branches exist. -/
def catches (v : Layout) : Bool := (v.lv && v.rv) && (v.lp || v.rp)

def lost (e : Edit) : Bool := catches e.1 && !catches e.2

inductive Edge
  | leftVirtual | rightVirtual | leftPublic | rightPublic
  deriving DecidableEq

def edges : List Edge := [.leftVirtual, .rightVirtual, .leftPublic, .rightPublic]

def bit : Edge → Layout → Bool
  | .leftVirtual, v => v.lv
  | .rightVirtual, v => v.rv
  | .leftPublic, v => v.lp
  | .rightPublic, v => v.rp

def observe (probes : List Edge) (e : Edit) : List (Bool × Bool) :=
  probes.map fun q => (bit q e.1, bit q e.2)

def decode : List Bool → Bool
  | [lv, rv, lp, rp] => (lv && rv) && (lp || rp)
  | _ => false

theorem header_exact : Exact (observe edges) lost :=
  ⟨fun pairs => decode (pairs.map Prod.fst) && !decode (pairs.map Prod.snd), by intro e; rfl⟩

def released : Layout := ⟨true, true, true, true⟩

def preserving : Edge → Edit
  | .leftVirtual | .rightVirtual => (released, released)
  | .leftPublic => (released, ⟨true, true, true, false⟩)
  | .rightPublic => (released, ⟨true, true, false, true⟩)

def breaking : Edge → Edit
  | .leftVirtual => (released, ⟨false, true, true, true⟩)
  | .rightVirtual => (released, ⟨true, false, true, true⟩)
  | .leftPublic | .rightPublic => (released, ⟨true, true, false, false⟩)

private theorem sole_difference (p q : Edge) (other : q ≠ p) :
    (bit q (preserving p).1, bit q (preserving p).2) =
      (bit q (breaking p).1, bit q (breaking p).2) := by
  cases p <;> cases q <;> simp_all [preserving, breaking, bit, released]

theorem needs_edge (q : Edge) (probes : List Edge) (missing : q ∉ probes) :
    ¬ Exact (observe probes) lost := by
  intro h
  have same : observe probes (preserving q) = observe probes (breaking q) := by
    apply List.map_congr_left
    intro p member
    exact sole_difference q p (fun eq => missing (eq ▸ member))
  have contradiction := h.same_label _ _ same
  cases q <;> cases contradiction

theorem minimum_edges (probes : List Edge) (h : Exact (observe probes) lost) :
    4 ≤ probes.length := by
  have subset : edges ⊆ probes := by
    intro q _
    by_cases member : q ∈ probes
    · exact member
    · exact False.elim (needs_edge q probes member h)
  simpa [edges] using PackIndexing.required_length _ _ (by decide : edges.Nodup) subset

inductive Shape
  | separate | inaccessible | publicShared
  deriving DecidableEq

def shape (v : Layout) : Shape :=
  if v.lv && v.rv then
    if v.lp || v.rp then .publicShared else .inaccessible
  else .separate

def trace (e : Edit) : Shape × Shape := (shape e.1, shape e.2)

def separate : Layout := ⟨false, false, true, true⟩
def inaccessible : Layout := ⟨true, true, false, false⟩
def rightPublic : Layout := ⟨true, true, false, true⟩
def leftPublic : Layout := ⟨true, true, true, false⟩

/-- Representatives preserve the ordered handler and base-identity trace.
    They do not identify edits with identical checker diagnostics. -/
def basis : List Edit :=
  [(separate, ⟨false, true, true, false⟩), (separate, inaccessible), (separate, released),
   (inaccessible, separate), (inaccessible, inaccessible), (inaccessible, released),
   (released, separate), (released, inaccessible), (rightPublic, leftPublic)]

theorem basis_covers (e : Edit) : trace e ∈ basis.map trace := by
  unfold trace
  cases shape e.1 <;> cases shape e.2 <;> decide

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, trace e ∈ selected.map trace) : 9 ≤ selected.length := by
  have subset : basis.map trace ⊆ selected.map trace := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [basis] using PackIndexing.required_length _ _ (by decide : (basis.map trace).Nodup) subset

inductive VirtualEdit
  | unchanged | gained | lost
  deriving DecidableEq

def virtualEdit (old new : Bool) : VirtualEdit :=
  if old == new then .unchanged else if new then .gained else .lost

/-- Virtuality direction determines the two virtuality-dependent diagnostic
    rows per branch. Public-to-protected is the only access diagnostic. -/
abbrev DiagnosticKey := (Shape × Shape) × VirtualEdit × VirtualEdit × Bool × Bool

def diagnosticKey (e : Edit) : DiagnosticKey :=
  (trace e, virtualEdit e.1.lv e.2.lv, virtualEdit e.1.rv e.2.rv,
   e.1.lp && !e.2.lp, e.1.rp && !e.2.rp)

def selectRepresentatives [DecidableEq β] (key : α → β) (seen : List β) : List α → List α
  | [] => []
  | e :: rest =>
    if key e ∈ seen then selectRepresentatives key seen rest
    else e :: selectRepresentatives key (key e :: seen) rest

def diagnosticBasis : List Edit := selectRepresentatives diagnosticKey [] edits

theorem select_covers [DecidableEq β] (key : α → β) (seen : List β) (candidates : List α)
    (e : α) (member : e ∈ candidates) :
    key e ∈ seen ∨ key e ∈ (selectRepresentatives key seen candidates).map key := by
  induction candidates generalizing seen with
  | nil => simp at member
  | cons candidate rest ih =>
    by_cases h : key candidate ∈ seen
    · rw [selectRepresentatives, if_pos h]
      rcases List.mem_cons.mp member with rfl | inRest
      · exact Or.inl h
      · exact ih seen inRest
    · rw [selectRepresentatives, if_neg h, List.map_cons]
      rcases List.mem_cons.mp member with rfl | inRest
      · exact Or.inr (List.mem_cons_self ..)
      · rcases ih (key candidate :: seen) inRest with known | picked
        · rcases List.mem_cons.mp known with same | previous
          · exact Or.inr (List.mem_cons.mpr (Or.inl same))
          · exact Or.inl previous
        · exact Or.inr (List.mem_cons_of_mem _ picked)

private theorem select_avoids [DecidableEq β] (key : α → β) (seen : List β)
    (candidates : List α) {k : β} (known : k ∈ seen) :
    k ∉ (selectRepresentatives key seen candidates).map key := by
  induction candidates generalizing seen with
  | nil => simp [selectRepresentatives]
  | cons candidate rest ih =>
    by_cases h : key candidate ∈ seen
    · rw [selectRepresentatives, if_pos h]
      exact ih seen known
    · rw [selectRepresentatives, if_neg h, List.map_cons]
      intro member
      rcases List.mem_cons.mp member with same | picked
      · exact h (same ▸ known)
      · exact ih (key candidate :: seen) (List.mem_cons_of_mem _ known) picked

theorem select_nodup [DecidableEq β] (key : α → β) (seen : List β) (candidates : List α) :
    ((selectRepresentatives key seen candidates).map key).Nodup := by
  induction candidates generalizing seen with
  | nil => simp [selectRepresentatives]
  | cons candidate rest ih =>
    by_cases h : key candidate ∈ seen
    · rw [selectRepresentatives, if_pos h]
      exact ih seen
    · rw [selectRepresentatives, if_neg h, List.map_cons, List.nodup_cons]
      exact ⟨select_avoids key _ rest (List.mem_cons_self ..), ih (key candidate :: seen)⟩

theorem select_subset [DecidableEq β] (key : α → β) (seen : List β) (candidates : List α) :
    selectRepresentatives key seen candidates ⊆ candidates := by
  induction candidates generalizing seen with
  | nil => simp [selectRepresentatives]
  | cons candidate rest ih =>
    intro picked member
    by_cases h : key candidate ∈ seen
    · rw [selectRepresentatives, if_pos h] at member
      exact List.mem_cons_of_mem _ (ih seen member)
    · rw [selectRepresentatives, if_neg h] at member
      rcases List.mem_cons.mp member with same | later
      · exact List.mem_cons.mpr (Or.inl same)
      · exact List.mem_cons_of_mem _ (ih (key candidate :: seen) later)

theorem diagnostic_basis_covers (e : Edit) : diagnosticKey e ∈ diagnosticBasis.map diagnosticKey := by
  simpa [diagnosticBasis] using select_covers diagnosticKey [] edits e (enumeration e)

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
theorem minimum_diagnostic_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, diagnosticKey e ∈ selected.map diagnosticKey) :
    72 ≤ selected.length := by
  have subset : diagnosticBasis.map diagnosticKey ⊆ selected.map diagnosticKey := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  have distinct : (diagnosticBasis.map diagnosticKey).Nodup := by decide
  have count : (diagnosticBasis.map diagnosticKey).length = 72 := by decide
  rw [← count]
  simpa only [List.length_map] using PackIndexing.required_length _ _ distinct subset

def label (v : Layout) : String := s!"joint-{v.lv.toNat}{v.rv.toNat}{v.lp.toNat}{v.rp.toNat}"

def values (v : Layout) : List Nat :=
  match shape v with
  | .separate => [0, 0]
  | .inaccessible => [0, 1]
  | .publicShared => [17, 1]

def csvRow (e : Edit) : String :=
  let bits := (edges.map fun q => (bit q e.1).toNat) ++ (edges.map fun q => (bit q e.2).toNat)
  let data := bits ++ values e.1 ++ values e.2
  String.intercalate "," (s!"{label e.1}:{label e.2}" :: toString (!lost e) :: data.map toString)

end AbiLean.SysvCxxDiamondJoint
