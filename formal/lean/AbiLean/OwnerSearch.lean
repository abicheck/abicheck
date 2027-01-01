/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerPath
import AbiLean.OwnerModel

/-!
# Searching for the required owner before binding

The first file with the requested basename wins even if parsing fails.
The optional earlier provider is held fixed. A row keeps the same
directory order for every mode, retaining unsupported results as none.
-/
namespace AbiLean.OwnerSearch
open AliasFiles (Host Base Primary parseBase_iff)
open OwnerPath (Search Hit Miss Chosen select select_iff representatives)
open OwnerModel (Report demand)
open PageModel (Mode)
open RelayFiles (File)

def inspect (h : Host) (s : Search) (pre : Option File) (m : Mode) : Option Report := do
  let r ← demand h
  OwnerModel.inspect h (select s r.need) pre m

abbrev Row := List (Option Report)

def row (h : Host) (s : Search) (pre : Option File) (ms : List Mode) : Row :=
  ms.map (inspect h s pre)

def ownerRow (h : Host) (c pre : Option File) (ms : List Mode) : Row :=
  ms.map (OwnerModel.inspect h c pre)

variable {h : Host} {s t : Search} {c pre : Option File} {u : Base} {m : Mode}
  {ms : List Mode} {r : Report} {rs xs ys : Row} {f g : File}
  {head tail ds : List Nat} {a b : Nat}

theorem inspect_of (base : Primary h u) :
    inspect h s pre m = OwnerModel.inspect h (select s u.need) pre m := by
  rw [inspect,demand,parseBase_iff.mpr base]
  rfl

theorem inspect_iff :
    inspect h s pre m = some r ↔
      ∃ u c, Primary h u ∧ Chosen s u.need c ∧ OwnerModel.inspect h c pre m = some r := by
  constructor
  · intro hit
    obtain ⟨_,found,_⟩ := Option.bind_eq_some.mp hit
    obtain ⟨_,parsed,_⟩ := Option.map_eq_some.mp found
    have base := parseBase_iff.mp parsed
    exact ⟨_,_,base,select_iff.mp rfl,(inspect_of base).symm.trans hit⟩
  · rintro ⟨_,_,base,choice,hit⟩
    rw [inspect_of base,select_iff.mpr choice,hit]

theorem row_of (base : Primary h u) : row h s pre ms = ownerRow h (select s u.need) pre ms :=
  List.map_inj_left.mpr (fun _ _ => inspect_of base)

theorem row_iff (base : Primary h u) :
    row h s pre ms = rs ↔ ∃ c, Chosen s u.need c ∧ ownerRow h c pre ms = rs := by
  rw [row_of base]
  simp only [← select_iff,exists_eq_left']

theorem shadow (base : Primary h u) (miss : Miss s u.need head) (hit : Hit s u.need a f) :
    row h {s with order := head ++ a :: tail} pre ms = ownerRow h (some f) pre ms := by
  rw [row_of base,OwnerPath.shadow miss hit]

theorem unsupported (base : Primary h u) (choice : Chosen s u.need (some f))
    (bad : OwnerModel.offer f = none) : inspect h s pre m = none := by
  rw [inspect_of base,select_iff.mpr choice]
  simp [OwnerModel.inspect,OwnerModel.offerOpt,bind,bad]

def PossibleRow (h : Host) (s : Search) (pre : Option File) (ms : List Mode) (rs : Row) :=
  ∃ ds, ds.Perm s.order ∧ row h {s with order := ds} pre ms = rs

theorem permutation_iff (base : Primary h u) :
    (∃ ds, ds.Perm s.order ∧ inspect h {s with order := ds} pre m = some r) ↔
      ∃ c, OwnerPath.Possible s u.need c ∧ OwnerModel.inspect h c pre m = some r := by
  constructor
  · rintro ⟨ds,perm,hit⟩
    rw [inspect_of base] at hit
    exact ⟨_,⟨ds,perm,select_iff.mp rfl⟩,hit⟩
  · rintro ⟨_,⟨ds,perm,choice⟩,hit⟩
    exact ⟨ds,perm,by rw [inspect_of base,select_iff.mpr choice,hit]⟩

theorem possible_row_iff (base : Primary h u) :
    PossibleRow h s pre ms rs ↔
      ∃ c, OwnerPath.Possible s u.need c ∧ ownerRow h c pre ms = rs := by
  constructor
  · rintro ⟨ds,perm,hit⟩
    obtain ⟨_,choice,eq⟩ := (row_iff base).mp hit
    exact ⟨_,⟨ds,perm,choice⟩,eq⟩
  · rintro ⟨_,⟨ds,perm,choice⟩,hit⟩
    exact ⟨ds,perm,(row_iff base).mpr ⟨_,choice,hit⟩⟩

/-- At most one representative order per directory. With no parseable
host or no hits, a single order already gives every possible row. -/
def outcomes (h : Host) (s : Search) (pre : Option File) (ms : List Mode) : List Row :=
  match demand h with
  | none => [row h s pre ms]
  | some r => (representatives s r.need).map fun ds => row h {s with order := ds} pre ms

theorem bound (h : Host) (s : Search) (pre : Option File) (ms : List Mode) :
    (outcomes h s pre ms).length ≤ max 1 s.order.length := by
  unfold outcomes
  split
  · exact Nat.le_max_left 1 _
  · rw [List.length_map]
    exact OwnerPath.bound _ _

theorem mem_iff : rs ∈ outcomes h s pre ms ↔ PossibleRow h s pre ms rs := by
  unfold outcomes
  cases parsed : demand h with
  | none =>
    have equal (ds : List Nat) : row h {s with order := ds} pre ms = row h s pre ms := by
      simp [row,inspect,parsed]
    constructor
    · intro mem
      exact ⟨s.order,.refl _,(List.mem_singleton.mp mem).symm⟩
    · rintro ⟨ds,_,eq⟩
      exact List.mem_singleton.mpr (eq.symm.trans (equal ds))
  | some r =>
    obtain ⟨u,ok,rfl⟩ := Option.map_eq_some.mp parsed
    have base := parseBase_iff.mp ok
    constructor
    · intro mem
      obtain ⟨ds,hit,eq⟩ := List.mem_map.mp mem
      exact ⟨ds,OwnerPath.valid hit,eq⟩
    · intro possible
      obtain ⟨c,can,eq⟩ := (possible_row_iff base).mp possible
      obtain ⟨ds,hit,selected⟩ := OwnerPath.representatives_iff.mp can
      exact List.mem_map.mpr ⟨ds,hit,by rw [row_of base,selected,eq]⟩

def Equivalent (h : Host) (s t : Search) (pre : Option File) (ms : List Mode) :=
  ∀ rs, PossibleRow h s pre ms rs ↔ PossibleRow h t pre ms rs

theorem equivalent_iff : Equivalent h s t pre ms ↔
    outcomes h s pre ms ⊆ outcomes h t pre ms ∧ outcomes h t pre ms ⊆ outcomes h s pre ms := by
  simp only [Equivalent,← mem_iff]
  exact ⟨fun eq => ⟨fun {_} => (eq _).mp,fun {_} => (eq _).mpr⟩,
    fun ⟨forward,back⟩ _ => ⟨fun hit => forward hit,fun hit => back hit⟩⟩

instance (h : Host) (s : Search) (pre : Option File) (ms : List Mode) (rs : Row) :
    Decidable (PossibleRow h s pre ms rs) := decidable_of_iff _ mem_iff

instance (h : Host) (s t : Search) (pre : Option File) (ms : List Mode) :
    Decidable (Equivalent h s t pre ms) := decidable_of_iff _ equivalent_iff.symm

/-- Invariance only requires equivalence of observed rows. Different
file bytes and identities are allowed to give identical observations. -/
theorem invariant_iff (base : Primary h u) :
    (∀ ds, ds.Perm s.order → row h {s with order := ds} pre ms = row h s pre ms) ↔
      ∀ a ∈ s.order, ∀ f, Hit s u.need a f → ownerRow h (some f) pre ms = row h s pre ms := by
  constructor
  · intro stable d mem f hit
    have can := OwnerPath.possible_some.mpr ⟨d,mem,hit⟩
    obtain ⟨ds,perm,eq⟩ := (possible_row_iff (pre := pre) (ms := ms) base).mpr ⟨_,can,rfl⟩
    exact eq.symm.trans (stable ds perm)
  · intro all ds perm
    have can : PossibleRow h s pre ms (row h {s with order := ds} pre ms) := ⟨ds,perm,rfl⟩
    obtain ⟨c,possible,eq⟩ := (possible_row_iff base).mp can
    rw [← eq]
    cases c with
    | none => rw [row_of base,OwnerPath.absent_iff.mp possible]
    | some f =>
      obtain ⟨a,mem,hit⟩ := OwnerPath.possible_some.mp possible
      exact all a mem f hit

theorem swap_iff (base : Primary h u) :
    row h {s with order := head ++ a :: b :: tail} pre ms ≠
      row h {s with order := head ++ b :: a :: tail} pre ms ↔
    Miss s u.need head ∧ ∃ f g, Hit s u.need a f ∧ Hit s u.need b g ∧
      ownerRow h (some f) pre ms ≠ ownerRow h (some g) pre ms := by
  constructor
  · intro ne
    have files : select {s with order := head ++ a :: b :: tail} u.need ≠
        select {s with order := head ++ b :: a :: tail} u.need := by
      intro eq
      apply ne
      rw [row_of base,row_of base,eq]
    obtain ⟨miss,f,g,first,second,_⟩ := OwnerPath.swap_iff.mp files
    rw [shadow base miss first,shadow base miss second] at ne
    exact ⟨miss,f,g,first,second,ne⟩
  · rintro ⟨miss,f,g,first,second,ne⟩
    rwa [shadow base miss first,shadow base miss second]

private theorem present {d : Option File} {need : DsoLoad.Bytes}
    (left : OwnerPath.Possible s need c) (right : OwnerPath.Possible s need d)
    (ne : c ≠ d) : ∃ f, c = some f := by
  cases c with
  | some f => exact ⟨f,rfl⟩
  | none =>
    cases d with
    | none => exact (ne rfl).elim
    | some g =>
      obtain ⟨a,mem,hit⟩ := OwnerPath.possible_some.mp right
      exact (OwnerPath.possible_none.mp left a mem g hit).elim

/-- Any two distinct reports for the same frozen directory inventory
can be reproduced by exchanging just the first two directories. -/
theorem exchange (base : Primary h u) (left : PossibleRow h s pre ms xs)
    (right : PossibleRow h s pre ms ys) (ne : xs ≠ ys) :
    ∃ a b rest, (a :: b :: rest).Perm s.order ∧ (b :: a :: rest).Perm s.order ∧
      row h {s with order := a :: b :: rest} pre ms = xs ∧
      row h {s with order := b :: a :: rest} pre ms = ys := by
  obtain ⟨c,ca,rfl⟩ := (possible_row_iff base).mp left
  obtain ⟨d,cb,rfl⟩ := (possible_row_iff base).mp right
  have diff : c ≠ d := fun eq => ne (by rw [eq])
  obtain ⟨f,rfl⟩ := present ca cb diff
  obtain ⟨g,rfl⟩ := present cb ca (Ne.symm diff)
  obtain ⟨a,b,rest,pa,pb,ha,hb⟩ := OwnerPath.exchange ca cb (fun eq => diff (by rw [eq]))
  exact ⟨a,b,rest,pa,pb,by rw [row_of base,ha],by rw [row_of base,hb]⟩

end AbiLean.OwnerSearch
