import AbiLean.HiddenContracts
import AbiLean.PackIndexing
import AbiLean.Layout

namespace AbiLean.SysvCxxNestedPadding

open AbiLean.HiddenContracts

abbrev Profile := Bool × Bool

def released : Profile := (true, true)

def profiles : List Profile :=
  [true, false].flatMap fun baseReuse => [true, false].map fun member => (baseReuse, member)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨a, b⟩
  cases a <;> cases b <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  "prefix-" ++ (if p.1 then "reuse" else "separate") ++
    "-member-" ++ (if p.2 then "overlap" else "ordinary")

inductive Query
  | middle | outerBase | outerMember
  deriving DecidableEq

def allQueries : List Query := [.middle, .outerBase, .outerMember]

def offset (p : Profile) (query : Query) : Nat :=
  let inner := if p.1 then 1 else 8
  match query with
  | .middle => inner
  | .outerBase => inner + 1
  | .outerMember => if p.2 then inner + 1 else 16

def geometry (p : Profile) : List Nat :=
  [16, 16, offset p .middle, 32, 32, offset p .outerBase, 32, 32, offset p .outerMember]

structure Extent where
  data : Nat
  complete : Nat
  fits : data ≤ complete

/-- The profile supplies the ABI decision on whether this subobject's
    tail padding is reusable. A following field starts after the data
    extent in that case and otherwise after the complete object. -/
def Extent.following (extent : Extent) (reuse : Bool) (alignment : Nat) : Nat :=
  Layout.alignUp (if reuse then extent.data else extent.complete) alignment

theorem Extent.following_clears_data (extent : Extent) (reuse : Bool)
    (alignment : Nat) (valid : 0 < alignment) :
    extent.data ≤ extent.following reuse alignment := by
  cases reuse <;>
    simp only [Extent.following, Bool.false_eq_true, if_false, if_true] <;>
    first | exact Layout.le_alignUp _ _ valid
          | exact Nat.le_trans extent.fits (Layout.le_alignUp _ _ valid)

def middlePayload (p : Profile) : Nat :=
  (Extent.mk 1 8 (by decide)).following p.1 1

def geometryFromPlacement (p : Profile) : List Nat :=
  let payload := middlePayload p
  let middle : Extent := ⟨payload + 1, 16, by
    unfold payload middlePayload
    cases p.1 <;> decide⟩
  [16, 16, payload, 32, 32, middle.following true 1, 32, 32, middle.following p.2 1]

theorem placement_refines_geometry (p : Profile) : geometryFromPlacement p = geometry p := by
  rcases p with ⟨reuse, overlap⟩
  cases reuse <;> cases overlap <;> decide

def breaks (p : Profile) : Bool := p != released

def sample (qs : List Query) (p : Profile) : List Nat := qs.map (offset p)

def nativeSchedule : List Query := [.middle, .outerMember]

theorem one_query_suffices : Exact (fun p => offset p .outerMember) breaks := by
  refine ⟨fun n => n != 2, ?_⟩
  intro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem no_query_insufficient : ¬ Exact (fun _ : Profile => ()) breaks := by
  intro h
  cases h.same_label released (true, false) rfl

def Separates (qs : List Query) : Prop :=
  ∀ p q, sample qs p = sample qs q → p = q

theorem two_queries_recover : Separates nativeSchedule := by
  intro ⟨a, b⟩ ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem two_queries_minimum (qs : List Query) (h : Separates qs) :
    nativeSchedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h released (false, true) rfl
  | cons query rest =>
    cases rest with
    | nil =>
      cases query with
      | middle | outerBase => cases h released (true, false) (by decide)
      | outerMember => cases h (true, false) (false, false) (by decide)
    | cons _ _ => simp [nativeSchedule]

def diagnostics (p : Profile) : List (Option Nat) :=
  allQueries.map fun q =>
    if offset p q = offset released q then none else some (8 * offset p q)

theorem subjects_alone_coincide :
    (diagnostics (false, true)).map Option.isSome =
      (diagnostics (false, false)).map Option.isSome := by
  decide

theorem operands_distinguish (p q : Profile) : diagnostics p = diagnostics q → p = q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem diagnostic_minimum (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, diagnostics p = diagnostics q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (operands_distinguish p q same).symm ▸ member

/- Arbitrary chains of nonvirtual bases and nonempty members, each with
   alignment eight and a one-byte field immediately after the subobject.
   The data extent is also the nonvirtual data extent in this fragment. -/
inductive Containment
  | base | overlapping | ordinary
  deriving DecidableEq

def containments : List Containment := [.base, .overlapping, .ordinary]

def Containment.label : Containment → String
  | .base => "base"
  | .overlapping => "overlap"
  | .ordinary => "ordinary"

def complete8 (data : Nat) : Nat := Layout.alignUp data 8

def marker (data : Nat) : Containment → Nat
  | .base | .overlapping => data
  | .ordinary => complete8 data

def chain (data : Nat) : List Containment → List (Nat × Nat)
  | [] => []
  | mode :: rest =>
    let pos := marker data mode
    (pos, complete8 (pos + 1)) :: chain (pos + 1) rest

theorem marker_preserves_subobject (data : Nat) (mode : Containment) :
    data ≤ marker data mode := by
  cases mode <;> simp [marker, complete8, Layout.le_alignUp]

theorem complete8_shift (data blocks : Nat) :
    complete8 (8 * blocks + data) = 8 * blocks + complete8 data := by
  simp only [complete8, Layout.alignUp]
  omega

private theorem marker_shift (data blocks : Nat) (mode : Containment) :
    marker (8 * blocks + data) mode = 8 * blocks + marker data mode := by
  cases mode <;> simp [marker, complete8_shift]

/-- The same aligned displacement acts on every offset and complete size,
    without a bound on nesting depth or on the number of ordinary members. -/
theorem chain_shift (data blocks : Nat) (modes : List Containment) :
    chain (8 * blocks + data) modes =
      (chain data modes).map (fun row => (8 * blocks + row.1, 8 * blocks + row.2)) := by
  induction modes generalizing data with
  | nil => rfl
  | cons mode rest ih =>
    simp only [chain, marker_shift, List.map_cons]
    rw [Nat.add_assoc, complete8_shift, ih]

def phase (data : Nat) : Nat := (data - 1) % 8 + 1

theorem chain_by_phase (data : Nat) (positive : 0 < data) (modes : List Containment) :
    chain data modes = (chain (phase data) modes).map
      (fun row => (8 * ((data - 1) / 8) + row.1, 8 * ((data - 1) / 8) + row.2)) := by
  have eq : 8 * ((data - 1) / 8) + phase data = data := by
    unfold phase
    omega
  simpa only [eq] using chain_shift (phase data) ((data - 1) / 8) modes

/-- An ordinary member exposes the preceding extent's padding, so all
    eight phases are distinguishable by one relative offset. -/
theorem phase_minimal (left right : Nat) (hl : 1 ≤ left ∧ left ≤ 8)
    (hr : 1 ≤ right ∧ right ≤ 8)
    (same : marker left .ordinary - left = marker right .ordinary - right) :
    left = right := by
  simp only [marker, complete8, Layout.alignUp] at same
  omega

def transitions : List (Nat × Containment) :=
  (List.range 8).flatMap fun i => containments.map fun mode => (i + 1, mode)

theorem transition_count : transitions.length = 24 := by decide

def relativeKey (row : Nat × Containment) : Nat × Nat :=
  let pos := marker row.1 row.2
  (pos - row.1, complete8 (pos + 1) - row.1)

theorem relativeKey_phase (data : Nat) (mode : Containment) (positive : 0 < data) :
    relativeKey (data, mode) = relativeKey (phase data, mode) := by
  have trace := chain_by_phase data positive [mode]
  simp only [chain, List.map_cons, List.map_nil, List.cons.injEq, Prod.mk.injEq, and_true] at trace
  have split : 8 * ((data - 1) / 8) + phase data = data := by unfold phase; omega
  unfold relativeKey
  dsimp only
  rw [trace.2, trace.1]
  apply Prod.ext
  · change 8 * ((data - 1) / 8) + marker (phase data) mode - data = _
    omega
  · change 8 * ((data - 1) / 8) + complete8 (marker (phase data) mode + 1) - data = _
    omega

/-- Keep one representative of the two reuse modes and coalesce ordinary
    containment with reuse when the incoming extent has no tail padding. -/
def relativeBasis : List (Nat × Containment) :=
  transitions.filter fun (n, mode) => decide (mode = .base ∨ (mode = .ordinary ∧ n < 8))

theorem relative_basis_count : relativeBasis.length = 15 := by decide

theorem relative_basis_coverage (row : Nat × Containment) (member : row ∈ transitions) :
    relativeKey row ∈ relativeBasis.map relativeKey := by
  have coverage : transitions.all (fun row =>
      decide (relativeKey row ∈ relativeBasis.map relativeKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp coverage row member)

theorem relative_basis_minimum (selected : List (Nat × Containment))
    (covers : ∀ row ∈ transitions, relativeKey row ∈ selected.map relativeKey) :
    15 ≤ selected.length := by
  have unique : (relativeBasis.map relativeKey).Nodup := by decide
  have subset : relativeBasis.map relativeKey ⊆ selected.map relativeKey := by
    intro key member
    obtain ⟨row, belongs, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp belongs).1
  simpa only [List.length_map, relative_basis_count] using
    PackIndexing.required_length _ _ unique subset

def transitionTable : List ((Nat × Containment) × (Nat × Nat)) :=
  transitions.map fun (n, mode) =>
    let pos := marker n mode
    ((n, mode), (pos, complete8 (pos + 1)))

def tableStep (data : Nat) (mode : Containment) : Option (Nat × Nat) :=
  let origin := phase data
  let delta := 8 * ((data - 1) / 8)
  (transitionTable.find? fun row => decide (row.1 = (origin, mode))).map
    fun (_, pos, size) => (delta + pos, delta + size)

theorem tableStep_exact (data : Nat) (mode : Containment) (positive : 0 < data) :
    tableStep data mode = some (marker data mode, complete8 (marker data mode + 1)) := by
  have found : transitions.find? (fun row => decide (row = (phase data, mode))) =
      some (phase data, mode) := by
    have index : phase data - 1 < 8 := by unfold phase; omega
    have modeMember : mode ∈ containments := by cases mode <;> decide
    have present : (phase data, mode) ∈ transitions := by
      exact List.mem_flatMap.mpr ⟨phase data - 1, List.mem_range.mpr index,
        List.mem_map.mpr ⟨mode, modeMember, by unfold phase; simp⟩⟩
    cases eq : transitions.find? (fun row => decide (row = (phase data, mode))) with
    | none => exact False.elim (List.find?_eq_none.mp eq _ present (by simp))
    | some row =>
      have selected := List.find?_some (p := fun row => decide (row = (phase data, mode))) eq
      exact congrArg some (of_decide_eq_true selected)
  have trace := chain_by_phase data positive [mode]
  simp only [chain, List.map_cons, List.map_nil, List.cons.injEq, and_true] at trace
  unfold tableStep transitionTable
  simp only [List.find?_map, Function.comp_def, found, Option.map_some]
  exact congrArg some trace.symm

def tableChain (data : Nat) : List Containment → Option (List (Nat × Nat))
  | [] => some []
  | mode :: rest => do
    let row ← tableStep data mode
    let tail ← tableChain (row.1 + 1) rest
    return row :: tail

theorem tableChain_exact (data : Nat) (positive : 0 < data) (modes : List Containment) :
    tableChain data modes = some (chain data modes) := by
  induction modes generalizing data with
  | nil => rfl
  | cons mode rest ih =>
    have next := ih (marker data mode + 1) (Nat.zero_lt_succ _)
    simp [chain, tableChain, tableStep_exact _ _ positive, next]

def chains : List (Nat × List Containment) :=
  (List.range 8).flatMap fun i => containments.flatMap fun a =>
    containments.flatMap fun b => containments.map fun c => (i + 1, [a, b, c])

theorem chain_fixture_coverage (n : Nat) (bounds : 1 ≤ n ∧ n ≤ 8) (a b c : Containment) :
    (n, [a, b, c]) ∈ chains := by
  have member (x : Containment) : x ∈ containments := by cases x <;> decide
  exact List.mem_flatMap.mpr ⟨n - 1, List.mem_range.mpr (by omega),
    List.mem_flatMap.mpr ⟨a, member _, List.mem_flatMap.mpr ⟨b, member _,
      List.mem_map.mpr ⟨c, member _, by simp; omega⟩⟩⟩⟩

def longChains : List (Nat × List Containment) :=
  [ (1, List.replicate 17 .base), (8, List.replicate 17 .overlapping)
  , (25, (List.replicate 6 containments).flatten)
  , (1, List.replicate 17 .overlapping)
  , (1, List.replicate 10 .overlapping ++ [.ordinary] ++ List.replicate 6 .overlapping) ]

end AbiLean.SysvCxxNestedPadding
