import AbiLean.SysvCxxDiamondRankedAccess

namespace AbiLean.SysvCxxDiamondRankedJoint

open AbiLean.HiddenContracts
open AbiLean.SysvCxxDiamondRankedAccess (Access modes rank isPublic narrowing)
open AbiLean.SysvCxxDiamondJoint (Edge Shape VirtualEdit virtualEdit)

structure Layout where
  lv : Bool
  rv : Bool
  la : Access
  ra : Access
  deriving DecidableEq

abbrev Edit := Layout × Layout

def layouts : List Layout := [false, true].flatMap fun lv => [false, true].flatMap fun rv =>
  modes.flatMap fun la => modes.map fun ra => ⟨lv, rv, la, ra⟩

def edits : List Edit := layouts.flatMap fun old => layouts.map (old, ·)

theorem layout_complete (v : Layout) : v ∈ layouts := by
  rcases v with ⟨lv, rv, la, ra⟩
  cases lv <;> cases rv <;> cases la <;> cases ra <;> decide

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

def project (v : Layout) : SysvCxxDiamondJoint.Layout :=
  ⟨v.lv, v.rv, isPublic v.la, isPublic v.ra⟩

def projectEdit (e : Edit) : SysvCxxDiamondJoint.Edit := (project e.1, project e.2)
def shape (v : Layout) : Shape := SysvCxxDiamondJoint.shape (project v)
def trace (e : Edit) : Shape × Shape := (shape e.1, shape e.2)
def lost (e : Edit) : Bool := SysvCxxDiamondJoint.lost (projectEdit e)

set_option maxRecDepth 4096 in
theorem transition_count : edits.length = 1296 := by decide +kernel

set_option maxRecDepth 4096 in
theorem handler_loss_count : (edits.filter lost).length = 155 := by decide +kernel

def observe (probes : List Edge) (e : Edit) : List (Bool × Bool) :=
  SysvCxxDiamondJoint.observe probes (projectEdit e)

theorem header_exact : Exact (observe SysvCxxDiamondJoint.edges) lost := by
  obtain ⟨decode, exactOld⟩ := SysvCxxDiamondJoint.header_exact
  exact ⟨decode, fun e => exactOld (projectEdit e)⟩

private def lift (v : SysvCxxDiamondJoint.Layout) : Layout :=
  ⟨v.lv, v.rv, if v.lp then .publicPath else .protectedPath,
    if v.rp then .publicPath else .protectedPath⟩

private theorem project_lift (v : SysvCxxDiamondJoint.Layout) : project (lift v) = v := by
  rcases v with ⟨lv, rv, lp, rp⟩
  cases lp <;> cases rp <;> rfl

theorem minimum_edges (probes : List Edge) (sufficient : Exact (observe probes) lost) :
    4 ≤ probes.length := by
  obtain ⟨decode, exactNew⟩ := sufficient
  apply SysvCxxDiamondJoint.minimum_edges probes
  refine ⟨decode, fun e => ?_⟩
  simpa [observe, lost, projectEdit, project_lift] using exactNew (lift e.1, lift e.2)

def traceLayouts : List Layout :=
  [⟨false, false, .privatePath, .privatePath⟩, ⟨true, true, .privatePath, .privatePath⟩,
   ⟨true, true, .publicPath, .privatePath⟩]

def runtimeBasis : List Edit := traceLayouts.flatMap fun old => traceLayouts.map (old, ·)

theorem runtime_covers (e : Edit) : trace e ∈ runtimeBasis.map trace := by
  unfold trace
  cases shape e.1 <;> cases shape e.2 <;> decide

theorem minimum_runtime (selected : List Edit)
    (covers : ∀ e ∈ edits, trace e ∈ selected.map trace) : 9 ≤ selected.length := by
  have subset : runtimeBasis.map trace ⊆ selected.map trace := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [runtimeBasis, traceLayouts] using
    PackIndexing.required_length _ _ (by decide : (runtimeBasis.map trace).Nodup) subset

structure DiagnosticKey where
  traces : Shape × Shape
  leftVirtuality : VirtualEdit
  rightVirtuality : VirtualEdit
  leftAccess : Option (Access × Access)
  rightAccess : Option (Access × Access)
  deriving DecidableEq

/-- The retained trace and both branches' direction and narrowing determine
    the verdict, identities, values, and text of the fixture's diagnostics. -/
def diagnosticKey (e : Edit) : DiagnosticKey :=
  ⟨trace e, virtualEdit e.1.lv e.2.lv, virtualEdit e.1.rv e.2.rv,
   narrowing (e.1.la, e.2.la), narrowing (e.1.ra, e.2.ra)⟩

abbrev Direction := VirtualEdit × VirtualEdit

def directions : List Direction :=
  let changes : List VirtualEdit := [.lost, .unchanged, .gained]
  changes.flatMap fun left => changes.map (left, ·)

def direction (k : DiagnosticKey) : Direction := (k.leftVirtuality, k.rightVirtuality)

def candidates (d : Direction) : List Edit := edits.filter fun e => decide (direction (diagnosticKey e) = d)

def diagnosticGroup (d : Direction) : List Edit :=
  SysvCxxDiamondJoint.selectRepresentatives diagnosticKey [] (candidates d)

def diagnosticBasis : List Edit := directions.flatMap diagnosticGroup

/-- Emit the selected pairs in the generator's original enumeration order. -/
def exportBasis : List Edit := edits.filter fun e => decide (e ∈ diagnosticBasis)

theorem export_basis_membership (e : Edit) : e ∈ exportBasis ↔ e ∈ diagnosticBasis := by
  simp [exportBasis, enumeration e]

private theorem direction_complete (d : Direction) : d ∈ directions := by
  rcases d with ⟨l, r⟩
  cases l <;> cases r <;> decide

theorem diagnostic_covers (e : Edit) : diagnosticKey e ∈ diagnosticBasis.map diagnosticKey := by
  let d := direction (diagnosticKey e)
  have candidate : e ∈ candidates d := List.mem_filter.mpr ⟨enumeration e, by simp [d]⟩
  have covered : diagnosticKey e ∈ (diagnosticGroup d).map diagnosticKey := by
    simpa [diagnosticGroup] using SysvCxxDiamondJoint.select_covers diagnosticKey [] (candidates d) e candidate
  obtain ⟨picked, member, same⟩ := List.mem_map.mp covered
  exact List.mem_map.mpr ⟨picked, List.mem_flatMap.mpr ⟨d, direction_complete d, member⟩, same⟩

private theorem picked_direction {d : Direction} {k : DiagnosticKey}
    (member : k ∈ (diagnosticGroup d).map diagnosticKey) : direction k = d := by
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

private def groupSize : VirtualEdit → VirtualEdit → Nat
  | .lost, .lost => 19
  | .lost, .unchanged => 35
  | .lost, .gained => 16
  | .unchanged, .lost => 35
  | .unchanged, .unchanged => 42
  | .unchanged, .gained => 39
  | .gained, .lost => 16
  | .gained, .unchanged => 39
  | .gained, .gained => 23

set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
private theorem group_length (l r : VirtualEdit) : (diagnosticGroup (l, r)).length = groupSize l r := by
  cases l <;> cases r <;> decide +kernel

theorem diagnostic_count : diagnosticBasis.length = 264 := by
  simp [diagnosticBasis, directions, group_length, groupSize]

theorem minimum_diagnostics (selected : List Edit)
    (covers : ∀ e ∈ edits, diagnosticKey e ∈ selected.map diagnosticKey) : 264 ≤ selected.length := by
  have subset : diagnosticBasis.map diagnosticKey ⊆ selected.map diagnosticKey := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa only [List.length_map, diagnostic_count] using
    PackIndexing.required_length _ _ diagnostic_unique subset

def label (v : Layout) : String := s!"ranked-joint-{v.lv.toNat}{v.rv.toNat}{rank v.la}{rank v.ra}"

def csvRow (e : Edit) : String :=
  let (old, new) := e
  let fields (v : Layout) := [v.lv.toNat, v.rv.toNat, rank v.la, rank v.ra]
  let data := fields old ++ fields new ++ SysvCxxDiamondJoint.values (project old) ++
    SysvCxxDiamondJoint.values (project new)
  String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: data.map toString)

end AbiLean.SysvCxxDiamondRankedJoint
