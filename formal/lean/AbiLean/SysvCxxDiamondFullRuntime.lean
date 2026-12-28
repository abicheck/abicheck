import AbiLean.SysvCxxDiamondRankedAccess

namespace AbiLean.SysvCxxDiamondFullRuntime

open AbiLean.HiddenContracts
open AbiLean.SysvCxxDiamondRankedAccess (Access modes rank isPublic)
open AbiLean.SysvCxxDiamondJoint (Shape)

structure Layout where
  lv : Bool
  rv : Bool
  lo : Access
  ro : Access
  li : Access
  ri : Access
  deriving DecidableEq

abbrev Edit := Layout × Layout

private def grid (xs : List α) (ys : List β) : List (α × β) :=
  xs.flatMap fun x => ys.map (x, ·)

private theorem grid_member {xs : List α} {ys : List β} {x : α} {y : β}
    (hx : x ∈ xs) (hy : y ∈ ys) : (x, y) ∈ grid xs ys :=
  List.mem_flatMap.mpr ⟨x, hx, List.mem_map.mpr ⟨y, hy, rfl⟩⟩

private theorem grid_nodup {xs : List α} {ys : List β} (hx : xs.Nodup) (hy : ys.Nodup) :
    (grid xs ys).Nodup := by
  unfold grid
  apply Fragment.nodup_flatMap hx
  · intro x _
    exact Fragment.nodup_map_of_inj (fun a b h => (Prod.mk.inj h).2) hy
  · intro a b x ha hb
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp ha
    obtain ⟨_, _, eq⟩ := List.mem_map.mp hb
    exact (Prod.mk.inj eq).1.symm

private abbrev Cell := Bool × Bool × Access × Access × Access × Access
private def bits : List Bool := [false, true]
private def cells : List Cell := grid bits (grid bits (grid modes (grid modes (grid modes modes))))
private def toLayout (t : Cell) : Layout :=
  let (lv, rv, lo, ro, li, ri) := t
  ⟨lv, rv, lo, ro, li, ri⟩

def layouts : List Layout := cells.map toLayout

def edits : List Edit := layouts.flatMap fun old => layouts.map (old, ·)

theorem layout_complete (v : Layout) : v ∈ layouts := by
  rcases v with ⟨lv, rv, lo, ro, li, ri⟩
  have boolMember (b : Bool) : b ∈ bits := by cases b <;> decide
  have rankMember (a : Access) : a ∈ modes := by cases a <;> decide
  refine List.mem_map.mpr ⟨(lv, rv, lo, ro, li, ri), ?_, rfl⟩
  exact grid_member (boolMember lv) (grid_member (boolMember rv) (grid_member (rankMember lo)
    (grid_member (rankMember ro) (grid_member (rankMember li) (rankMember ri)))))

theorem enumeration (e : Edit) : e ∈ edits := by
  exact List.mem_flatMap.mpr ⟨e.1, layout_complete e.1,
    List.mem_map.mpr ⟨e.2, layout_complete e.2, rfl⟩⟩

theorem layouts_nodup : layouts.Nodup := by
  apply Fragment.nodup_map_of_inj
  · intro a b h
    rcases a with ⟨alv, arv, alo, aro, ali, ari⟩
    rcases b with ⟨blv, brv, blo, bro, bli, bri⟩
    cases h
    rfl
  · have hb : bits.Nodup := by decide
    have ha : modes.Nodup := by decide
    exact grid_nodup hb (grid_nodup hb (grid_nodup ha (grid_nodup ha (grid_nodup ha ha))))

theorem unique : edits.Nodup := by
  unfold edits
  apply Fragment.nodup_flatMap layouts_nodup
  · intro old _
    exact Fragment.nodup_map_of_inj (fun a b h => (Prod.mk.inj h).2) layouts_nodup
  · intro a b x ha hb
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp ha
    obtain ⟨_, _, eq⟩ := List.mem_map.mp hb
    exact (Prod.mk.inj eq).1.symm

set_option maxRecDepth 4096 in
theorem transition_count : edits.length = 104976 := by
  unfold edits
  rw [Fragment.length_flatMap_const (l := layouts) (f := fun v => layouts.map (v, ·))
    (fun v _ => List.length_map layouts (v, ·))]
  decide

def project (v : Layout) : SysvCxxDiamondJoint.Layout :=
  ⟨v.lv, v.rv, isPublic v.lo && isPublic v.li, isPublic v.ro && isPublic v.ri⟩

def shape (v : Layout) : Shape := SysvCxxDiamondJoint.shape (project v)
def catches (v : Layout) : Bool := SysvCxxDiamondJoint.catches (project v)
def trace (e : Edit) : Shape × Shape := (shape e.1, shape e.2)
def lost (e : Edit) : Bool := catches e.1 && !catches e.2

/-- The loss pairs are a product of the catching and non-catching profiles. -/
def lossPairs : List Edit :=
  (layouts.filter catches).flatMap fun old => (layouts.filter (!catches ·)).map (old, ·)

theorem loss_membership (e : Edit) : e ∈ lossPairs ↔ lost e = true := by
  constructor
  · intro member
    obtain ⟨old, oldMem, next⟩ := List.mem_flatMap.mp member
    obtain ⟨new, newMem, eq⟩ := List.mem_map.mp next
    subst e
    simp [lost, (List.mem_filter.mp oldMem).2, (List.mem_filter.mp newMem).2]
  · intro failed
    have flags := Bool.and_eq_true_iff.mp failed
    exact List.mem_flatMap.mpr ⟨e.1, List.mem_filter.mpr ⟨layout_complete e.1, flags.1⟩,
      List.mem_map.mpr ⟨e.2, List.mem_filter.mpr ⟨layout_complete e.2, flags.2⟩, rfl⟩⟩

set_option maxRecDepth 4096 in
theorem loss_count : lossPairs.length = 5219 := by
  unfold lossPairs
  rw [Fragment.length_flatMap_const (l := layouts.filter catches)
    (f := fun v => (layouts.filter (!catches ·)).map (v, ·))
    (fun v _ => List.length_map _ (v, ·))]
  decide +kernel

inductive Edge
  | leftVirtual | rightVirtual | outerLeft | outerRight | innerLeft | innerRight
  deriving DecidableEq

def edges : List Edge := [.leftVirtual, .rightVirtual, .outerLeft, .outerRight, .innerLeft, .innerRight]

def bit (v : Layout) : Edge → Bool
  | .leftVirtual => v.lv
  | .rightVirtual => v.rv
  | .outerLeft => isPublic v.lo
  | .outerRight => isPublic v.ro
  | .innerLeft => isPublic v.li
  | .innerRight => isPublic v.ri

def observe (probes : List Edge) (e : Edit) : List (Bool × Bool) :=
  probes.map fun p => (bit e.1 p, bit e.2 p)

def decode : List (Bool × Bool) → Bool
  | [(lv, mv), (rv, sv), (lo, mo), (ro, so), (li, mi), (ri, si)] =>
    ((lv && rv) && ((lo && li) || (ro && ri))) && !((mv && sv) && ((mo && mi) || (so && si)))
  | _ => false

theorem header_exact : Exact (observe edges) lost := ⟨decode, fun _ => rfl⟩

def released : Layout := ⟨true, true, .publicPath, .publicPath, .publicPath, .publicPath⟩

def compatibleNarrowing : Layout := { released with ro := .privatePath, ri := .protectedPath }

theorem runtime_trace_does_not_determine_access :
    trace (released, released) = trace (released, compatibleNarrowing) ∧
    (released.ro, released.ri) ≠ (compatibleNarrowing.ro, compatibleNarrowing.ri) := by decide

private def preserving (p : Edge) : Edit := (released,
  match p with
  | .leftVirtual | .rightVirtual => released
  | .outerLeft | .innerLeft => { released with ro := .privatePath }
  | .outerRight | .innerRight => { released with lo := .privatePath })

private def breaking (p : Edge) : Edit := (released,
  match p with
  | .leftVirtual => { released with lv := false }
  | .rightVirtual => { released with rv := false }
  | .outerLeft | .outerRight => { released with lo := .privatePath, ro := .privatePath }
  | .innerLeft => { released with ro := .privatePath, li := .privatePath }
  | .innerRight => { released with lo := .privatePath, ri := .privatePath })

private theorem same_other (p q : Edge) (other : q ≠ p) :
    (bit (preserving p).1 q, bit (preserving p).2 q) =
      (bit (breaking p).1 q, bit (breaking p).2 q) := by
  cases p <;> cases q <;> simp_all [preserving, breaking, released, bit]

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
    6 ≤ probes.length := by
  have subset : edges ⊆ probes := by
    intro q _
    by_cases member : q ∈ probes
    · exact member
    · exact False.elim (needs_edge q probes member sufficient)
  simpa [edges] using PackIndexing.required_length _ _ (by decide : edges.Nodup) subset

def traceLayouts : List Layout :=
  [⟨false, true, .privatePath, .publicPath, .publicPath, .protectedPath⟩,
   ⟨true, true, .publicPath, .protectedPath, .privatePath, .publicPath⟩, released]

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

def label (v : Layout) : String :=
  s!"full-runtime-{v.lv.toNat}{v.rv.toNat}{rank v.lo}{rank v.ro}{rank v.li}{rank v.ri}"

def profileRow (v : Layout) : String :=
  String.intercalate "," (label v :: (SysvCxxDiamondJoint.values (project v)).map toString)

def basisRow (e : Edit) : String :=
  String.intercalate "," (s!"{label e.1}:{label e.2}" ::
    ((SysvCxxDiamondJoint.values (project e.1)) ++ (SysvCxxDiamondJoint.values (project e.2))).map toString)

end AbiLean.SysvCxxDiamondFullRuntime
