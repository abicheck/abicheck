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

end AbiLean.SysvCxxNestedPadding
