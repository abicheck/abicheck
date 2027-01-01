/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Which measured bytes determine an observation?

A fault is fixed. A successful read names one byte, possibly shared by
many reads or by both traces. Each completion assigns a byte to every
key and must agree with the partial measurement. Distinct unmeasured
keys may vary independently. The comparison keeps faults and length.
-/
namespace AbiLean.LifetimeEvidence

variable {α : Type} {m : α → Option UInt8} {v w : α → UInt8}
  {k : α} {xs ys : List (Option α)}

def eval (v : α → UInt8) (xs : List (Option α)) : List (Option UInt8) :=
  xs.map (fun r => r.map v)

theorem eval_cons (v : α → UInt8) (a : Option α) (xs : List (Option α)) :
    eval v (a :: xs) = a.map v :: eval v xs := rfl

def Extends (m : α → Option UInt8) (v : α → UInt8) : Prop :=
  ∀ k b, m k = some b → v k = b

def fill (m : α → Option UInt8) (b : UInt8) : α → UInt8 :=
  fun k => (m k).getD b

theorem fill_extends (m : α → Option UInt8) (b : UInt8) : Extends m (fill m b) := by
  intro k c h
  simp [fill,h]

theorem eval_iff : eval v xs = eval w xs ↔ ∀ k, some k ∈ xs → v k = w k := by
  rw [eval,eval,List.map_inj_left]
  constructor
  · exact fun h k mem => Option.some.inj (h _ mem)
  · rintro h (_|k) mem
    · rfl
    · exact congrArg some (h k mem)

/-- The first missing measurement in read order, skipping fault events. -/
def missing (m : α → Option UInt8) (xs : List (Option α)) : Option α :=
  (xs.filterMap id).find? (fun k => (m k).isNone)

def determined (m : α → Option UInt8) (xs : List (Option α)) : Bool :=
  (missing m xs).isNone

theorem support_iff :
    determined m xs = true ↔ ∀ k, some k ∈ xs → ∃ b, m k = some b := by
  simp only [determined,missing,Option.isNone_iff_eq_none,List.find?_eq_none,
    List.mem_filterMap,id_eq,exists_eq_right,← Option.ne_none_iff_exists']

theorem missing_spec (hit : missing m xs = some k) : some k ∈ xs ∧ m k = none := by
  unfold missing at hit
  have mem := List.mem_of_find?_eq_some hit
  have gap := List.find?_some hit
  exact ⟨by simpa [List.mem_filterMap] using mem,Option.isNone_iff_eq_none.mp gap⟩

/-- Two uniform completions suffice to detect any omitted byte. -/
theorem determined_false (no : determined m xs = false) :
    ∃ v w, Extends m v ∧ Extends m w ∧ eval v xs ≠ eval w xs := by
  cases hit : missing m xs with
  | none => simp [determined,hit] at no
  | some k =>
    obtain ⟨mem,gap⟩ := missing_spec hit
    refine ⟨_,_,fill_extends m 0,fill_extends m 1,?_⟩
    intro eq
    have bad := eval_iff.mp eq k mem
    simp [fill,gap] at bad

theorem determined_iff :
    determined m xs = true ↔ ∀ v w, Extends m v → Extends m w → eval v xs = eval w xs := by
  constructor
  · intro ok v w hv hw
    apply eval_iff.mpr
    intro k mem
    obtain ⟨b,h⟩ := support_iff.mp ok k mem
    exact (hv k b h).trans (hw k b h).symm
  · intro eq
    cases ans : determined m xs with
    | true => rfl
    | false =>
      obtain ⟨v,w,hv,hw,diff⟩ := determined_false ans
      exact (diff (eq v w hv hw)).elim

variable [DecidableEq α]


/-- Sample only keys actually read. For a fixed true assignment this
is the least sufficient measurement under inclusion of observed bindings. -/
def capture (v : α → UInt8) (xs : List (Option α)) : α → Option UInt8 :=
  fun k => if some k ∈ xs then some (v k) else none

theorem minimum (v : α → UInt8) (xs : List (Option α)) :
    Extends (capture v xs) v ∧ determined (capture v xs) xs = true ∧
    ∀ m, Extends m v →
      (determined m xs = true ↔ ∀ k b, capture v xs k = some b → m k = some b) := by
  refine ⟨?_,support_iff.mpr ?_,?_⟩
  · intro k b h
    simp [capture] at h
    exact h.2
  · intro k mem
    exact ⟨v k,if_pos mem⟩
  · intro m hv
    rw [support_iff]
    constructor
    · intro measured k b h
      simp [capture] at h
      obtain ⟨c,found⟩ := measured k h.1
      rw [← h.2,hv k c found]
      exact found
    · intro observed k mem
      exact ⟨v k,observed k _ (if_pos mem)⟩

/-- Start all unknowns at zero except the optional key set to one. -/
def complete (m : α → Option UInt8) (change : Option α) : α → UInt8 :=
  fun k => (m k).getD (if change = some k then 1 else 0)

theorem complete_extends (m : α → Option UInt8) (change : Option α) :
    Extends m (complete m change) := by
  intro k c h
  simp [complete,h]

/-- Each missing key that is read matters even if all other bytes
are held fixed. This includes repeated reads of that same key. -/
theorem indispensable (mem : some k ∈ xs) (gap : m k = none) :
    ∃ v w, Extends m v ∧ Extends m w ∧ (∀ j, j ≠ k → v j = w j) ∧
      eval v xs ≠ eval w xs := by
  refine ⟨_,_,complete_extends m none,complete_extends m (some k),?_,?_⟩
  · intro j ne
    simp [complete,Ne.symm ne]
  · intro eq
    have bad := eval_iff.mp eq k mem
    simp [complete,gap] at bad

/-- Test zero, then perturb each endpoint separately. An unknown
compared with itself always shares the same byte on the two sides. -/
private def clash (m : α → Option UInt8) (a b : Option α) : Option (Option α) :=
  [none,a,b].find? fun t => a.map (complete m t) != b.map (complete m t)

private theorem clash_sound {a b t : Option α} (bad : clash m a b = some t) :
    a.map (complete m t) ≠ b.map (complete m t) := by
  unfold clash at bad
  have h := List.find?_some bad
  simpa using h

private theorem clash_none {a b : Option α} (ok : clash m a b = none) (ext : Extends m v) :
    a.map v = b.map v := by
  have agree (t : Option α) (ht : t ∈ [none,a,b]) :
      a.map (complete m t) = b.map (complete m t) := by
    simpa using List.find?_eq_none.mp ok t ht
  have zero := agree none (by simp)
  have first := agree a (by simp)
  have second := agree b (by simp)
  cases a <;> cases b <;> try rfl
  · contradiction
  · contradiction
  rename_i x y
  by_cases same : x = y
  · rw [same]
  cases left : m x <;> cases right : m y <;>
    simp [complete,left,right,same,Ne.symm same] at zero first second
  · exact ((by decide : (0 : UInt8) ≠ 1) (zero.trans first.symm)).elim
  · exact ((by decide : (0 : UInt8) ≠ 1) (zero.symm.trans second)).elim
  · simp [ext x _ left,ext y _ right,zero]

/-- The first possible discrepancy and a selector for its distinguishing
completion. A strict prefix mismatches exactly at the first absent element. -/
def mismatch (m : α → Option UInt8) :
    List (Option α) → List (Option α) → Option (Nat × Option α)
  | [], [] => none
  | [], _ :: _ | _ :: _, [] => some (0,none)
  | a :: left, b :: right =>
    match clash m a b with
    | some t => some (0,t)
    | none => (mismatch m left right).map fun p => (p.1+1,p.2)

def robust (m : α → Option UInt8) (xs ys : List (Option α)) : Bool :=
  (mismatch m xs ys).isNone

private theorem agree_all (ok : mismatch m xs ys = none) (ext : Extends m v) :
    eval v xs = eval v ys := by
  induction xs generalizing ys with
  | nil => cases ys <;> first | rfl | contradiction
  | cons a rest ih =>
    cases ys with
    | nil => contradiction
    | cons b more =>
      cases h : clash m a b with
      | some => simp [mismatch,h] at ok
      | none =>
        have tail : mismatch m rest more = none := by simpa [mismatch,h] using ok
        rw [eval_cons,eval_cons,clash_none h ext,ih tail]

/-- Every completion agrees strictly before this index. The returned
completion differs at the index. The outer option distinguishes the end
of a list from a fault inside it. -/
theorem mismatch_spec {i : Nat} {t : Option α} (bad : mismatch m xs ys = some (i,t)) :
    (∀ v, Extends m v → ∀ j < i, (eval v xs)[j]? = (eval v ys)[j]?) ∧
    (eval (complete m t) xs)[i]? ≠ (eval (complete m t) ys)[i]? := by
  induction xs generalizing ys i t with
  | nil =>
    cases ys with
    | nil => contradiction
    | cons b more => simp [mismatch] at bad; simp [← bad.1,eval]
  | cons a rest ih =>
    cases ys with
    | nil => simp [mismatch] at bad; simp [← bad.1,eval]
    | cons b more =>
      cases h : clash m a b with
      | some key =>
        simp [mismatch,h] at bad
        obtain ⟨rfl,rfl⟩ := bad
        simp [eval,clash_sound h]
      | none =>
        rw [mismatch,h] at bad
        obtain ⟨⟨u,t'⟩,tail,eq⟩ := Option.map_eq_some.mp bad
        cases eq
        obtain ⟨early,diff⟩ := ih tail
        simp only [eval_cons,List.getElem?_cons_succ]
        refine ⟨?_,diff⟩
        intro v ext j lt
        cases j with
        | zero => simp [clash_none h ext]
        | succ j => simpa using early v ext j (Nat.lt_of_succ_lt_succ lt)

theorem robust_false (no : robust m xs ys = false) :
    ∃ v, Extends m v ∧ eval v xs ≠ eval v ys := by
  cases h : mismatch m xs ys with
  | none => simp [robust,h] at no
  | some p =>
    obtain ⟨i,t⟩ := p
    exact ⟨_,complete_extends m t,fun eq =>
      (mismatch_spec h).2 (congrArg (fun l => l[i]?) eq)⟩

theorem robust_iff :
    robust m xs ys = true ↔ ∀ v, Extends m v → eval v xs = eval v ys := by
  constructor
  · intro ok v ext
    exact agree_all (Option.isNone_iff_eq_none.mp ok) ext
  · intro eq
    cases ans : robust m xs ys with
    | true => rfl
    | false =>
      obtain ⟨v,hv,diff⟩ := robust_false ans
      exact (diff (eq v hv)).elim

/-- A shared unknown permits equality, but does not determine a value.
A fault and an exhausted trace are different observations. -/
example :
    let m : Nat → Option UInt8 := fun _ => none
    let xs := [some 3,none]
    determined m xs = false ∧ robust m xs xs = true ∧
    mismatch m xs [some 3] = some (1,none) ∧
    mismatch m xs [some 2,none] = some (0,some 3) := by
  decide +kernel

example :
    let m : Nat → Option UInt8 := fun k => if k < 2 then some 7 else none
    robust m [some 0,some 4] [some 1,some 4] = true := by
  decide +kernel

end AbiLean.LifetimeEvidence
