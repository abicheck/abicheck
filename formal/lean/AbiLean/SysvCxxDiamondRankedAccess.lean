import AbiLean.SysvCxxDiamondJoint

namespace AbiLean.SysvCxxDiamondRankedAccess

open AbiLean.HiddenContracts

inductive Access
  | publicPath | protectedPath | privatePath
  deriving DecidableEq

abbrev Layout := Access × Access
abbrev Edit := Layout × Layout

def modes : List Access := [.privatePath, .protectedPath, .publicPath]
def layouts : List Layout := modes.flatMap fun l => modes.map (l, ·)
def edits : List Edit := layouts.flatMap fun old => layouts.map (old, ·)

theorem layout_complete (v : Layout) : v ∈ layouts := by
  rcases v with ⟨l, r⟩
  cases l <;> cases r <;> decide

theorem enumeration (e : Edit) : e ∈ edits := by
  exact List.mem_flatMap.mpr ⟨e.1, layout_complete e.1,
    List.mem_map.mpr ⟨e.2, layout_complete e.2, rfl⟩⟩

set_option maxRecDepth 4096 in
theorem unique : edits.Nodup := by decide

def rank : Access → Nat
  | .publicPath => 0
  | .protectedPath => 1
  | .privatePath => 2

def isPublic (access : Access) : Bool := decide (access = .publicPath)
def catches (v : Layout) : Bool := isPublic v.1 || isPublic v.2
def lost (e : Edit) : Bool := catches e.1 && !catches e.2
def trace (e : Edit) : Bool × Bool := (catches e.1, catches e.2)

theorem transition_count : edits.length = 81 := by decide
theorem handler_loss_count : (edits.filter lost).length = 20 := by decide

def leftEvidence (e : Edit) : Access × Access := (e.1.1, e.2.1)
def rightEvidence (e : Edit) : Access × Access := (e.1.2, e.2.2)

def publicEvidence (e : Edit) : (Bool × Bool) × (Bool × Bool) :=
  ((isPublic e.1.1, isPublic e.2.1), (isPublic e.1.2, isPublic e.2.2))

theorem header_exact : Exact publicEvidence lost :=
  ⟨fun (l, r) => (l.1 || r.1) && !(l.2 || r.2), by intro e; rfl⟩

theorem left_insufficient : ¬ Exact leftEvidence lost := by
  intro h
  have impossible := h.same_label
    ((.privatePath, .publicPath), (.privatePath, .privatePath))
    ((.privatePath, .publicPath), (.privatePath, .publicPath)) rfl
  cases impossible

theorem right_insufficient : ¬ Exact rightEvidence lost := by
  intro h
  have impossible := h.same_label
    ((.publicPath, .privatePath), (.privatePath, .privatePath))
    ((.publicPath, .privatePath), (.publicPath, .privatePath)) rfl
  cases impossible

def runtimeBasis : List Edit :=
  [((.protectedPath, .privatePath), (.privatePath, .privatePath)),
   ((.privatePath, .privatePath), (.privatePath, .publicPath)),
   ((.publicPath, .privatePath), (.privatePath, .privatePath)),
   ((.publicPath, .protectedPath), (.publicPath, .privatePath))]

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

def narrowing (edge : Access × Access) : Option (Access × Access) :=
  if rank edge.1 < rank edge.2 then some edge else none

abbrev DiagnosticKey := (Bool × Bool) × Option (Access × Access) × Option (Access × Access)

/-- The emitted row retains both ranks and the branch. In particular,
    public-to-private and protected-to-private have distinct descriptions. -/
def diagnosticKey (e : Edit) : DiagnosticKey :=
  (trace e, narrowing (leftEvidence e), narrowing (rightEvidence e))

theorem public_bits_insufficient_for_diagnostics :
    ¬ ∃ decode : ((Bool × Bool) × (Bool × Bool)) → DiagnosticKey,
      ∀ e, decode (publicEvidence e) = diagnosticKey e := by
  rintro ⟨decode, correct⟩
  let narrow : Edit := ((.protectedPath, .privatePath), (.privatePath, .privatePath))
  let same : Edit := ((.privatePath, .privatePath), (.privatePath, .privatePath))
  have equality : diagnosticKey narrow = diagnosticKey same :=
    (correct narrow).symm.trans (correct same)
  have impossible := congrArg (fun key => key.2.1) equality
  cases impossible

def diagnosticBasis : List Edit := SysvCxxDiamondJoint.selectRepresentatives diagnosticKey [] edits

theorem diagnostic_covers (e : Edit) : diagnosticKey e ∈ diagnosticBasis.map diagnosticKey := by
  simpa [diagnosticBasis] using SysvCxxDiamondJoint.select_covers diagnosticKey [] edits e (enumeration e)

set_option maxRecDepth 4096 in
theorem minimum_diagnostics (selected : List Edit)
    (covers : ∀ e ∈ edits, diagnosticKey e ∈ selected.map diagnosticKey) : 26 ≤ selected.length := by
  have subset : diagnosticBasis.map diagnosticKey ⊆ selected.map diagnosticKey := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  have distinct : (diagnosticBasis.map diagnosticKey).Nodup := by decide
  have count : (diagnosticBasis.map diagnosticKey).length = 26 := by decide
  rw [← count]
  simpa only [List.length_map] using PackIndexing.required_length _ _ distinct subset

def label (v : Layout) : String := s!"ranked-access-{rank v.1}{rank v.2}"

def csvRow (e : Edit) : String :=
  let (old, new) := e
  let data := [rank old.1, rank old.2, rank new.1, rank new.2,
    if catches old then 17 else 0, 1, if catches new then 17 else 0, 1]
  String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: data.map toString)

end AbiLean.SysvCxxDiamondRankedAccess
