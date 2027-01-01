/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayImages
import AbiLean.FiniteViews

/-!
# A frozen flat directory search

Directory entries and file contents are separate finite maps. Each
association list uses its first matching key. Multiple entries can
refer to one object. A missing entry or object is a miss. An object
with any contents, including an empty file, ends the search. No ELF
checks, process state, or permission decisions enter this operation.
-/
namespace AbiLean.OwnerPath
open DsoLoad (Bytes)
open GnuImage (Raw)
open RelayFiles (File)

structure Search where
  order : List Nat
  entries : List ((Nat × Bytes) × Nat)
  objects : List (Nat × Raw)
  deriving Repr, DecidableEq

def probe (s : Search) (need : Bytes) (dir : Nat) : Option File := do
  let id ← s.entries.lookup (dir,need)
  let raw ← s.objects.lookup id
  return (need,raw)

def select (s : Search) (need : Bytes) : Option File :=
  s.order.findSome? (probe s need)

def Hit (s : Search) (need : Bytes) (dir : Nat) (f : File) : Prop :=
  f.1 = need ∧ ∃ id, s.entries.lookup (dir,need) = some id ∧ s.objects.lookup id = some f.2

def Miss (s : Search) (need : Bytes) (ds : List Nat) : Prop :=
  ∀ dir ∈ ds, ∀ f, ¬ Hit s need dir f

/-- Split immediately before a present file. Every earlier directory
must miss the basename. The suffix has no further requirements. -/
def Chosen (s : Search) (need : Bytes) : Option File → Prop
  | none => Miss s need s.order
  | some f => ∃ pre dir post, s.order = pre ++ dir :: post ∧ Miss s need pre ∧ Hit s need dir f

variable {s : Search} {need : Bytes} {c c' : Option File} {f g : File} {a b : Nat}
  {ds pre post : List Nat}

theorem probe_iff : probe s need a = some f ↔ Hit s need a f := by
  constructor
  · intro hit
    obtain ⟨id,key,h⟩ := Option.bind_eq_some.mp hit
    obtain ⟨raw,obj,eq⟩ := Option.bind_eq_some.mp h
    cases eq
    exact ⟨rfl,id,key,obj⟩
  · rintro ⟨name,id,key,obj⟩
    simp [probe,key,obj]
    rw [← name]

private theorem skipped : ds.findSome? (probe s need) = none ↔ Miss s need ds := by
  rw [List.findSome?_eq_none_iff]
  constructor
  · intro empty d mem f hit
    cases (empty d mem).symm.trans (probe_iff.mpr hit)
  · intro miss d mem
    cases h : probe s need d with
    | none => rfl
    | some g => exact (miss d mem g (probe_iff.mp h)).elim

private theorem found : ds.findSome? (probe s need) = some f ↔
    ∃ pre dir post, ds = pre ++ dir :: post ∧ Miss s need pre ∧ Hit s need dir f := by
  constructor
  · induction ds with
    | nil => simp
    | cons dir tail ih =>
      rw [List.findSome?_cons]
      cases h : probe s need dir with
      | some t =>
        intro eq
        cases eq
        exact ⟨[],dir,tail,rfl,by simp [Miss],probe_iff.mp h⟩
      | none =>
        intro ok
        obtain ⟨head,d,rest,rfl,miss,hit⟩ := ih ok
        refine ⟨dir::head,d,rest,rfl,?_,hit⟩
        rw [← skipped,List.findSome?_cons,h]
        exact skipped.mpr miss
  · rintro ⟨head,d,rest,rfl,miss,hit⟩
    rw [List.findSome?_append,skipped.mpr miss,Option.none_or,List.findSome?_cons,probe_iff.mpr hit]

theorem select_iff : select s need = c ↔ Chosen s need c := by
  cases c with
  | none => exact skipped
  | some => exact found

theorem Chosen.unique (left : Chosen s need c) (right : Chosen s need c') : c = c' :=
  (select_iff.mpr left).symm.trans (select_iff.mpr right)

theorem Chosen.name (chosen : Chosen s need (some f)) : f.1 = need := by
  obtain ⟨_,_,_,_,_,hit⟩ := chosen
  exact hit.1

theorem shared {id : Nat}
    (ha : s.entries.lookup (a,need) = some id) (hb : s.entries.lookup (b,need) = some id) :
    probe s need a = probe s need b := by simp [probe,ha,hb]

theorem shadow (miss : Miss s need pre) (hit : Hit s need a f) (tail : List Nat) :
    select {s with order := pre ++ a :: tail} need = some f :=
  select_iff.mpr ⟨pre,a,tail,rfl,miss,hit⟩

/-- Changing only a suffix after the winning directory cannot change the
result. This also applies across filesystems that agree on the prefix. -/
theorem replace_suffix {t : Search} {tail : List Nat}
    (order : s.order = pre ++ a :: post) (order' : t.order = pre ++ a :: tail)
    (miss : Miss s need pre) (hit : Hit s need a f)
    (agree : ∀ d ∈ pre ++ [a], probe s need d = probe t need d) :
    select s need = select t need := by
  have win : Chosen s need (some f) := ⟨_,_,_,order,miss,hit⟩
  rw [select_iff.mpr win]
  symm
  apply select_iff.mpr
  refine ⟨_,_,_,order',?_,?_⟩
  · intro d mem g other
    exact miss d mem g (probe_iff.mp
      ((agree d (List.mem_append_left _ mem)).trans (probe_iff.mpr other)))
  · rw [← probe_iff,← agree a (by simp)]
    exact probe_iff.mpr hit

def Possible (s : Search) (need : Bytes) (c : Option File) : Prop :=
  ∃ ds, ds.Perm s.order ∧ Chosen {s with order := ds} need c

theorem possible_some : Possible s need (some f) ↔ ∃ a ∈ s.order, Hit s need a f := by
  constructor
  · rintro ⟨ds,perm,head,d,rest,eq,_,hit⟩
    have shape : ds = head ++ d :: rest := eq
    exact ⟨d,perm.mem_iff.mp (by simp [shape]),hit⟩
  · rintro ⟨d,mem,hit⟩
    exact ⟨d :: s.order.erase d,(List.perm_cons_erase mem).symm,
      [],d,_,rfl,by simp [Miss],hit⟩

theorem possible_none : Possible s need none ↔ Miss s need s.order := by
  constructor
  · rintro ⟨ds,perm,miss⟩ a mem
    exact miss a (perm.mem_iff.mpr mem)
  · intro miss
    exact ⟨s.order,.refl _,miss⟩

theorem absent_iff : Possible s need none ↔ select s need = none :=
  possible_none.trans skipped.symm

/-- Distinct possible answers can already be distinguished by a single
swap of adjacent directories. The remaining suffix is identical. -/
theorem exchange (left : Possible s need (some f)) (right : Possible s need (some g))
    (ne : f ≠ g) :
    ∃ a b rest, (a :: b :: rest).Perm s.order ∧ (b :: a :: rest).Perm s.order ∧
      select {s with order := a :: b :: rest} need = some f ∧
      select {s with order := b :: a :: rest} need = some g := by
  obtain ⟨a,ma,ha⟩ := possible_some.mp left
  obtain ⟨b,mb,hb⟩ := possible_some.mp right
  have diff : b ≠ a := by
    rintro rfl
    exact ne (Option.some.inj ((probe_iff.mpr ha).symm.trans (probe_iff.mpr hb)))
  have rem := (List.mem_erase_of_ne diff).mpr mb
  have perm := ((List.perm_cons_erase rem).symm.cons a).trans (List.perm_cons_erase ma).symm
  exact ⟨_,_,_,perm,(List.Perm.swap _ _ _).trans perm,
    shadow (pre := []) (by simp [Miss]) ha _,shadow (pre := []) (by simp [Miss]) hb _⟩

/-- Moving each hit to the front suffices. Repeated directory names
or identical contents need not give distinct representatives. -/
def representatives (s : Search) (need : Bytes) : List (List Nat) :=
  match select s need with
  | none => [s.order]
  | some _ =>
    (s.order.filter (fun d => (probe s need d).isSome)).map (fun d => d :: s.order.erase d)

theorem bound (s : Search) (need : Bytes) :
    (representatives s need).length ≤ max 1 s.order.length := by
  unfold representatives
  split
  · exact Nat.le_max_left 1 _
  · rw [List.length_map]
    exact Nat.le_trans (List.length_filter_le _ _) (Nat.le_max_right _ _)

theorem valid (mem : ds ∈ representatives s need) : ds.Perm s.order := by
  unfold representatives at mem
  split at mem
  · cases List.mem_singleton.mp mem
    exact .refl _
  · obtain ⟨d,hit,rfl⟩ := List.mem_map.mp mem
    exact (List.perm_cons_erase (List.mem_filter.mp hit).1).symm

theorem representatives_iff :
    Possible s need c ↔ ∃ ds ∈ representatives s need, select {s with order := ds} need = c := by
  constructor
  · intro possible
    cases c with
    | none =>
      have miss := absent_iff.mp possible
      exact ⟨s.order,by simp [representatives,miss],miss⟩
    | some f =>
      obtain ⟨d,mem,hit⟩ := possible_some.mp possible
      have win := probe_iff.mpr hit
      refine ⟨d :: s.order.erase d,?_,shadow (pre := []) (by simp [Miss]) hit _⟩
      unfold representatives
      split
      · next miss => exact False.elim ((skipped.mp miss) d mem f hit)
      · exact List.mem_map.mpr ⟨d,List.mem_filter.mpr ⟨mem,by simp [win]⟩,rfl⟩
  · rintro ⟨ds,mem,chosen⟩
    exact ⟨ds,valid mem,select_iff.mp chosen⟩

def rev (s : Search) : Search := {s with order := s.order.reverse}

def named (need : Bytes) (c : Option File) : Option File :=
  c.filter (fun f => f.1 == need)

private def entry (need : Bytes) (n : Nat) (c : Option File) :=
  (named need c).toList.map (fun f => ((n,f.1),n))

private def object (n : Nat) (c : Option File) := c.toList.map (fun f => (n,f.2))

/-- A small literal search for a specified basename. The order is
[0,1]. Files with a different basename cannot satisfy this request. -/
def two (need : Bytes) (early late : Option File) : Search :=
  ⟨[0,1],entry need 0 early ++ entry need 1 late,object 0 early ++ object 1 late⟩

private theorem probes (need : Bytes) (early late : Option File) :
    probe (two need early late) need 0 = named need early ∧
    probe (two need early late) need 1 = named need late := by
  have ab : (((0 : Nat),need) == (1,need)) = false := by simp
  have ba : (((1 : Nat),need) == (0,need)) = false := by simp
  cases early with
  | none =>
    cases late with
    | none => exact ⟨rfl,rfl⟩
    | some g =>
      by_cases b : g.1 = need <;> simp [two,probe,named,entry,object,Option.filter,List.lookup,Prod.ext_iff,ab,ba,b]
  | some f =>
    cases late with
    | none =>
      by_cases a : f.1 = need <;> simp [two,probe,named,entry,object,Option.filter,List.lookup,Prod.ext_iff,ab,ba,a]
    | some g =>
      by_cases a : f.1 = need <;> by_cases b : g.1 = need <;>
        simp [two,probe,named,entry,object,Option.filter,List.lookup,Prod.ext_iff,ab,ba,a,b]

theorem two_select (need : Bytes) (early late : Option File) :
    select (two need early late) need = (named need early).or (named need late) := by
  change [0,1].findSome? (probe (two need early late) need) = _
  obtain ⟨a,b⟩ := probes need early late
  simp only [List.findSome?_cons,List.findSome?_nil,a,b]
  cases named need early <;> cases named need late <;> rfl

theorem two_rev (need : Bytes) (early late : Option File) :
    select (rev (two need early late)) need = select (two need late early) need := by
  rw [two_select]
  change [1,0].findSome? (probe (two need early late) need) = _
  obtain ⟨a,b⟩ := probes need early late
  simp only [List.findSome?_cons,List.findSome?_nil,a,b]
  cases named need early <;> cases named need late <;> rfl

/-- A local exchange changes the selected file precisely when its prefix
misses and the two adjacent hits have distinct contents. -/
theorem swap_iff :
    select {s with order := pre ++ a :: b :: post} need ≠
      select {s with order := pre ++ b :: a :: post} need ↔
    Miss s need pre ∧ ∃ f g, Hit s need a f ∧ Hit s need b g ∧ f ≠ g := by
  change (pre ++ a :: b :: post).findSome? (probe s need) ≠
    (pre ++ b :: a :: post).findSome? (probe s need) ↔ _
  simp only [← skipped,← probe_iff,List.findSome?_append,List.findSome?_cons]
  cases pre.findSome? (probe s need) <;> cases probe s need a <;> cases probe s need b <;> simp

theorem two_first (hit : f.1 = need) (late : Option File) :
    select (two need (some f) late) need = some f := by
  simp [two_select,named,Option.filter,hit]

theorem two_second (hit : f.1 = need) :
    select (two need none (some f)) need = some f := by
  simp [two_select,named,Option.filter,hit]

instance (s : Search) (need : Bytes) (c : Option File) : Decidable (Chosen s need c) :=
  decidable_of_iff _ select_iff

instance (s : Search) (need : Bytes) (c : Option File) : Decidable (Possible s need c) :=
  decidable_of_iff _ representatives_iff.symm

end AbiLean.OwnerPath
