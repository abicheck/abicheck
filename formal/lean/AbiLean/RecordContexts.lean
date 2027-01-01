/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordBytes
import AbiLean.CoverageLimit

/-!
# Distinguishing fixed leaf positions by initialized records

Each context independently chooses every nonnegative signed 32-bit
integer in one contiguous record. A reader always selects one in-bounds
position. Its observation is either the decoded word or its low byte.
The budget counts records in a common suite for all pairs of positions.
It does not measure the number of fixtures for a known baseline alone.
-/
namespace AbiLean.RecordContexts

abbrev Row := List Int
abbrev Observe := Nat → Row → Option Nat

def Valid (width : Nat) (r : Row) : Prop :=
  r.length = width ∧ ∀ n ∈ r, RecordBytes.Fits n

def full (i : Nat) (r : Row) : Option Nat :=
  RecordBytes.load (RecordBytes.encode r) (4*i)

def observed (radix i : Nat) (r : Row) : Option Nat :=
  (full i r).map (· % radix)

def status := observed 256

def Separates (width : Nat) (observe : Observe) (rows : List Row) : Prop :=
  (∀ r ∈ rows, Valid width r) ∧ ∀ i < width, ∀ j < width,
    (∀ r ∈ rows, observe i r = observe j r) → i = j

def Budget (width : Nat) (observe : Observe) (k : Nat) : Prop :=
  ∃ rows : List Row, rows.length ≤ k ∧ Separates width observe rows

variable {width i j m k : Nat} {r : Row} {rows : List Row}

theorem full_valid (v : Valid width r) (hi : i < width) :
    ∃ n, n < 2^31 ∧ full i r = some n := by
  have h : i < r.length := v.1.symm ▸ hi
  have fit := v.2 r[i] (List.getElem_mem h)
  refine ⟨_,?_,RecordBytes.read (List.getElem?_eq_getElem h) fit⟩
  unfold RecordBytes.Fits at fit
  omega

/-- Row t records the t-th least significant radix-m digit of every index. -/
def row (width m t : Nat) : Row :=
  (List.range width).map fun i => Int.ofNat ((i / m^t) % m)

def build (width m k : Nat) : List Row :=
  (List.range k).map (row width m)

theorem build_length (width m k : Nat) : (build width m k).length = k := by
  simp [build]

theorem row_valid (width t : Nat) (hm : 0 < m) (fit : m ≤ 2^31) :
    Valid width (row width m t) := by
  refine ⟨by simp [row],?_⟩
  intro n hit
  obtain ⟨i,_,rfl⟩ := List.mem_map.mp hit
  have lt := Nat.mod_lt (i/m^t) hm
  unfold RecordBytes.Fits
  rw [Int.ofNat_eq_coe]
  omega

theorem row_read (hm : 0 < m) (fit : m ≤ 2^31) (hi : i < width) (t : Nat) :
    observed m i (row width m t) = some ((i/m^t)%m) := by
  have h : (row width m t)[i]? = some (Int.ofNat ((i/m^t)%m)) := by
    rw [row,List.getElem?_map,List.getElem?_range hi]
    rfl
  rw [observed,full,RecordBytes.read h ((row_valid width t hm fit).2 _ (List.mem_of_getElem? h))]
  exact congrArg some (Nat.mod_mod _ _)

private theorem digits (hm : 0 < m) (hi : i < m^k) (hj : j < m^k)
    (eq : ∀ t < k, (i/m^t)%m = (j/m^t)%m) : i = j := by
  induction k generalizing i j with
  | zero => simp at hi hj; omega
  | succ k ih =>
    have low : i%m = j%m := by simpa using eq 0 (by omega)
    have high : i/m = j/m := by
      rw [Nat.pow_succ] at hi hj
      apply ih ((Nat.div_lt_iff_lt_mul hm).mpr hi) ((Nat.div_lt_iff_lt_mul hm).mpr hj)
      intro t lt
      rw [Nat.div_div_eq_div_mul,Nat.div_div_eq_div_mul,← Nat.pow_succ']
      exact eq (t+1) (by omega)
    rw [← Nat.mod_add_div i m,low,high,Nat.mod_add_div]

theorem build_separates (hm : 0 < m) (fit : m ≤ 2^31) (cap : width ≤ m ^ k) :
    Separates width (observed m) (build width m k) := by
  constructor
  · intro r hit
    obtain ⟨t,_,rfl⟩ := List.mem_map.mp hit
    exact row_valid width t hm fit
  · intro i hi j hj eq
    apply digits hm (Nat.lt_of_lt_of_le hi cap) (Nat.lt_of_lt_of_le hj cap)
    intro t ht
    have same := eq (row width m t) (List.mem_map.mpr ⟨t,List.mem_range.mpr ht,rfl⟩)
    rw [row_read hm fit hi,row_read hm fit hj] at same
    exact Option.some.inj same

/-- Extend each reader to a total function for the finite alphabet argument.
The extra default is unreachable on every row of a valid suite. -/
private def answer (m i : Nat) (r : Row) := (full i r).getD 0 % m

private theorem answer_eq (hi : i < width) (v : Valid width r) :
    observed m i r = some (answer m i r) := by
  obtain ⟨_,_,eq⟩ := full_valid v hi
  simp [answer,observed,eq]

theorem lower (hm : 0 < m) (sep : Separates width (observed m) rows) :
    width ≤ m ^ rows.length := by
  classical
  have same (i : Nat) (hi : i < width) (j : Nat) (hj : j < width)
      (eq : ∀ r ∈ rows, answer m i r = answer m j r) : i = j := by
    apply sep.2 i hi j hj
    intro r hit
    rw [answer_eq hi (sep.1 _ hit),answer_eq hj (sep.1 _ hit),eq r hit]
  let D := fun f : Row → Nat => ∃ i < width, f = answer m i
  have alphabet : ∀ f, D f → ∀ r, f r ∈ List.range m := by
    rintro _ ⟨i,_,rfl⟩ r
    exact List.mem_range.mpr (Nat.mod_lt _ hm)
  have basis : CoverageLimit.Separates D rows := by
    rintro _ ⟨i,hi,rfl⟩ _ ⟨j,hj,rfl⟩ eq
    cases same j hj i hi eq
    exact fun _ => rfl
  obtain ⟨fs,le,_,all⟩ := CoverageLimit.cover _ alphabet basis
  have nd : ((List.range width).map (answer m)).Nodup := by
    apply List.pairwise_map.mpr
    apply List.pairwise_iff_getElem.mpr
    intro i j hi hj lt
    rw [List.getElem_range,List.getElem_range]
    rw [List.length_range] at hi hj
    intro eq
    exact Nat.ne_of_lt lt (same i hi j hj (fun r _ => congrFun eq r))
  have inside : ∀ f ∈ (List.range width).map (answer m), f ∈ fs := by
    intro f hit
    obtain ⟨i,h,rfl⟩ := List.mem_map.mp hit
    exact all _ ⟨i,List.mem_range.mp h,rfl⟩
  simpa using Nat.le_trans (FiniteViews.cardinality nd inside) le

theorem budget_iff (hm : 0 < m) (fit : m ≤ 2^31) (width k : Nat) :
    Budget width (observed m) k ↔ width ≤ m ^ k := by
  constructor
  · rintro ⟨rows,le,sep⟩
    exact Nat.le_trans (lower hm sep) (Nat.pow_le_pow_right hm le)
  · intro cap
    exact ⟨_,Nat.le_of_eq (build_length width m k),build_separates hm fit cap⟩

theorem status_iff (width k : Nat) :
    Budget width status k ↔ width ≤ 256 ^ k :=
  budget_iff (by decide) (by decide) width k

theorem separates_full_iff :
    Separates width full rows ↔ Separates width (observed (2^31)) rows := by
  constructor
  · rintro ⟨valid,sep⟩
    refine ⟨valid,fun i hi j hj eq => sep i hi j hj ?_⟩
    intro r hit
    obtain ⟨x,lx,hx⟩ := full_valid (valid r hit) hi
    obtain ⟨y,ly,hy⟩ := full_valid (valid r hit) hj
    have same := eq r hit
    rw [observed,observed,hx,hy] at same
    change some (x % 2^31) = some (y % 2^31) at same
    rw [Nat.mod_eq_of_lt lx,Nat.mod_eq_of_lt ly] at same
    exact hx.trans (same.trans hy.symm)
  · rintro ⟨valid,sep⟩
    refine ⟨valid,fun i hi j hj eq => sep i hi j hj ?_⟩
    intro r hit
    rw [observed,observed,eq r hit]

theorem full_iff (width k : Nat) :
    Budget width full k ↔ width ≤ (2^31) ^ k := by
  rw [← budget_iff (m := 2^31) (by decide) (by decide) width k]
  simp only [Budget,separates_full_iff]

/-- If a separating suite exists, agreement on all admissible records
determines the selected position. -/
theorem context_iff {obs : Observe} (tests : Budget width obs k)
    (hi : i < width) (hj : j < width) :
    i = j ↔ ∀ r, Valid width r → obs i r = obs j r := by
  obtain ⟨rs,_,valid,sep⟩ := tests
  exact ⟨fun eq _ _ => by rw [eq],fun eq => sep i hi j hj fun r hit => eq r (valid r hit)⟩

theorem status_context_iff (hi : i < width) (hj : j < width) :
    i = j ↔ ∀ r, Valid width r → status i r = status j r := by
  have cap := Nat.le_trans (Nat.le_of_lt (Nat.lt_two_pow_self (n := width)))
    (Nat.pow_le_pow_left (show 2 ≤ 256 by decide) width)
  exact context_iff ((status_iff ..).mpr cap) hi hj

theorem full_context_iff (hi : i < width) (hj : j < width) :
    i = j ↔ ∀ r, Valid width r → full i r = full j r := by
  constructor
  · exact fun eq _ _ => by rw [eq]
  · intro eq
    apply (status_context_iff hi hj).mpr
    intro r v
    rw [status,observed,observed,eq r v]

/-- Fixing the baseline index changes the quantifiers. One row isolates
it at every width, even if most other positions share the same answer. -/
def marker (width i : Nat) : Row :=
  (List.range width).map fun j => if i = j then 1 else 0

theorem marker_valid (width i : Nat) : Valid width (marker width i) := by
  refine ⟨by simp [marker],?_⟩
  intro n hit
  obtain ⟨j,_,rfl⟩ := List.mem_map.mp hit
  split <;> decide

theorem marker_status (hj : j < width) (i : Nat) :
    status j (marker width i) = some (if i = j then 1 else 0) := by
  rw [status,observed,full,RecordBytes.at_word (marker_valid width i).2,
      marker,List.getElem?_map,List.getElem?_range hj]
  by_cases eq : i = j
  · rw [if_pos eq]
    simp [eq]
  · rw [if_neg eq]
    simp [eq]

theorem fixed (hi : i < width) (hj : j < width) :
    i = j ↔ status i (marker width i) = status j (marker width i) := by
  rw [marker_status hi,marker_status hj]
  by_cases eq : i = j <;> simp [eq]

/-- No constant budget works at all widths, even for full integer results. -/
theorem no_uniform (k : Nat) :
    ∃ width, ¬Budget width full k ∧ ¬Budget width status k := by
  refine ⟨(2^31)^k + 1,?_⟩
  rw [full_iff,status_iff]
  have := Nat.pow_le_pow_left (show 256 ≤ 2^31 by decide) k
  omega

end AbiLean.RecordContexts
