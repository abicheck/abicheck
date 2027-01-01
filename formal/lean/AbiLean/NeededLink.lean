/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededGraph
import AbiLean.NeededBinding

/-!
# Binding all imports over the reachable dependency graph

A catalog is an ordered list of already eligible files. A repeated basename
selects its first occurrence, including that file's outgoing edges. The
version requirements and relocations belong to the executable. Dependencies
of a provider add to the global scope but issue no relocations themselves.
-/
namespace AbiLean.NeededLink
open DsoLoad (Bytes)
open DsoScope (First pick pick_none pick_some)
open NeededGraph NeededBinding
open SysvBoundary (Slot)

abbrev Catalog := List Library

def graph (ds : Catalog) : Graph := ds.map (fun d => (d.name,d.needed))

def named (x : Bytes) (d : Library) := d.name = x
instance (x : Bytes) : DecidablePred (named x) := fun _ => by unfold named; infer_instance

def select (ds : Catalog) (x : Bytes) := pick (named x) ds

def present (ds : Catalog) (x : Bytes) : Prop := (select ds x).isSome = true

def chosen (ds : Catalog) (xs : List Bytes) : List Library := xs.filterMap (select ds)

def accepts (loaded : List Library) (q : Requirement) : Prop :=
  ∃ d ∈ loaded, d.name = q.owner ∧ q.version ∈ d.versions

instance (ds : Catalog) (x : Bytes) : Decidable (present ds x) := by unfold present; infer_instance
instance (ds : Catalog) (q : Requirement) : Decidable (accepts ds q) := by unfold accepts; infer_instance

inductive Outcome where
  | dependency (x : Bytes)
  | version (q : Requirement)
  | symbol (r : Import)
  | ready (patches : List Patch)
  deriving DecidableEq, Repr

def link (c : Client) (ds : Catalog) : Outcome :=
  let xs := order (graph ds) c.needed
  let loaded := chosen ds xs
  match pick (fun x => ¬ present ds x) xs with
  | some x => .dependency x
  | none =>
    match pick (fun q => ¬ accepts loaded q) c.requirements with
    | some q => .version q
    | none =>
      match resolve (scope loaded) c.imports with
      | .error miss => .symbol miss
      | .ok ps => .ready ps

/-- This contract uses paths and first-file facts, independently of the
traversal and of the order in which the imports are processed. -/
def Available (ds : Catalog) (x : Bytes) : Prop := ∃ d, First (named x) ds d

def InScope (c : Client) (ds : Catalog) (d : Library) : Prop :=
  Reachable (graph ds) c.needed d.name ∧ First (named d.name) ds d

def Admitted (c : Client) (ds : Catalog) (q : Requirement) : Prop :=
  ∃ d, InScope c ds d ∧ d.name = q.owner ∧ q.version ∈ d.versions

def Supplied (c : Client) (ds : Catalog) (r : Import) : Prop :=
  ∃ d, InScope c ds d ∧ ∃ sym ∈ d.symbols, sym.key = r.key

def AllFiles (c : Client) (ds : Catalog) :=
  ∀ x, Reachable (graph ds) c.needed x → Available ds x

def AllVersions (c : Client) (ds : Catalog) :=
  ∀ q ∈ c.requirements, Admitted c ds q

def Binds (c : Client) (ds : Catalog) :=
  AllFiles c ds ∧ AllVersions c ds ∧ ∀ r ∈ c.imports, Supplied c ds r

/-- Negative evidence is local to one dependency, version record or
relocation. It includes success of preceding phases. -/
inductive Failure (c : Client) (ds : Catalog) : Slot → Prop
  | dependency {x} (path : Reachable (graph ds) c.needed x) (miss : ¬ Available ds x) :
      Failure c ds .dependency
  | version {q} (files : AllFiles c ds) (mem : q ∈ c.requirements) (miss : ¬ Admitted c ds q) :
      Failure c ds .versionAdmission
  | symbol {r} (files : AllFiles c ds) (vers : AllVersions c ds) (mem : r ∈ c.imports)
      (miss : ¬ Supplied c ds r) : Failure c ds .name

variable {c : Client} {ds : Catalog} {x : Bytes} {d : Library} {q : Requirement} {r : Import}
  {ps : List Patch} {k : Slot}

theorem select_iff : select ds x = some d ↔ First (named x) ds d := pick_some _ _ _

/-- A shadowed catalog entry cannot introduce additional edges. -/
theorem select_edges : edges (graph ds) x = ((select ds x).map Library.needed).getD [] := by
  induction ds with
  | nil => rfl
  | cons a rest ih =>
    by_cases eq : a.name = x
    · simp [graph,edges,select,pick,named,eq]
    · have ne : (x == a.name) = false := by simp [Ne.symm eq]
      simp [graph,edges,select,pick,named,eq,ne,List.lookup] at ih ⊢
      exact ih

theorem present_iff : present ds x ↔ Available ds x := by
  simp [present,Available,← select_iff,Option.isSome_iff_exists]

def loaded (c : Client) (ds : Catalog) := chosen ds (order (graph ds) c.needed)

theorem member_iff : d ∈ loaded c ds ↔ InScope c ds d := by
  rw [loaded,chosen,List.mem_filterMap]
  constructor
  · rintro ⟨y,mem,hit⟩
    have first := select_iff.mp hit
    have eq : d.name = y := by obtain ⟨_,_,_,_,e⟩ := first; exact e
    subst y
    exact ⟨mem_order.mp mem,first⟩
  · rintro ⟨reachable,first⟩
    exact ⟨_,mem_order.mpr reachable,select_iff.mpr first⟩

theorem accepts_iff : accepts (loaded c ds) q ↔ Admitted c ds q := by
  simp only [accepts,Admitted,member_iff]

theorem supplied_iff : HasSymbol (scope (loaded c ds)) r ↔ Supplied c ds r := by
  simp only [HasSymbol,scope,List.mem_flatMap,List.mem_map,member_iff,Supplied]
  constructor
  · rintro ⟨_,⟨lib,mem,sym,inside,rfl⟩,eq⟩
    exact ⟨lib,mem,sym,inside,eq⟩
  · rintro ⟨lib,mem,sym,inside,eq⟩
    exact ⟨_,⟨lib,mem,sym,inside,rfl⟩,eq⟩

def fileMiss (c : Client) (ds : Catalog) :=
  pick (fun x => ¬ present ds x) (order (graph ds) c.needed)
def versionMiss (c : Client) (ds : Catalog) :=
  pick (fun q => ¬ accepts (loaded c ds) q) c.requirements

theorem files_iff : fileMiss c ds = none ↔ AllFiles c ds := by
  simp [fileMiss,pick_none,AllFiles,mem_order,present_iff]

theorem versions_iff : versionMiss c ds = none ↔ AllVersions c ds := by
  simp [versionMiss,pick_none,AllVersions,accepts_iff]

theorem link_eq (c : Client) (ds : Catalog) : link c ds =
    match fileMiss c ds with
    | some y => .dependency y
    | none =>
      match versionMiss c ds with
      | some v => .version v
      | none =>
        match resolve (scope (loaded c ds)) c.imports with
        | .error miss => .symbol miss
        | .ok patches => .ready patches := by rfl

theorem ready_iff : link c ds = .ready ps ↔
    AllFiles c ds ∧ AllVersions c ds ∧ Plan (scope (loaded c ds)) c.imports ps := by
  rw [link_eq,← files_iff,← versions_iff,← resolve_ok]
  cases fileMiss c ds <;> cases versionMiss c ds <;>
    cases resolve (scope (loaded c ds)) c.imports <;> simp

theorem binding_iff : Binds c ds ↔ ∃ ps, link c ds = .ready ps := by
  rw [Binds]
  simp only [← supplied_iff,← resolve_total,ready_iff,← resolve_ok]
  constructor
  · rintro ⟨files,vs,ps,ok⟩
    exact ⟨ps,files,vs,ok⟩
  · rintro ⟨ps,files,vs,ok⟩
    exact ⟨files,vs,ps,ok⟩

def category : Outcome → Option Slot
  | .dependency _ => some .dependency
  | .version _ => some .versionAdmission
  | .symbol _ => some .name
  | .ready _ => none

theorem failure_iff : Failure c ds k ↔ category (link c ds) = some k := by
  rw [link_eq]
  constructor
  · intro h
    cases h with
    | dependency path miss =>
      cases f : fileMiss c ds with
      | none => exact (miss (files_iff.mp f _ path)).elim
      | some _ => rfl
    | version files mem miss =>
      rw [files_iff.mpr files]
      cases v : versionMiss c ds with
      | none => exact (miss (versions_iff.mp v _ mem)).elim
      | some _ => rfl
    | symbol files vs mem miss =>
      rw [files_iff.mpr files,versions_iff.mpr vs]
      cases result : resolve (scope (loaded c ds)) c.imports with
      | error _ => rfl
      | ok _ => exact (miss (supplied_iff.mp (resolve_total.mp ⟨_,result⟩ _ mem))).elim
  · intro h
    cases f : fileMiss c ds with
    | some y =>
      rw [f] at h
      cases h
      have first := (pick_some _ _ _).mp f
      have path := mem_order.mp (First.member _ first)
      obtain ⟨_,_,_,_,miss⟩ := first
      exact .dependency path (fun ok => miss (present_iff.mpr ok))
    | none =>
      rw [f] at h
      cases v : versionMiss c ds with
      | some req =>
        rw [v] at h
        cases h
        have first := (pick_some _ _ _).mp v
        have mem := First.member _ first
        obtain ⟨_,_,_,_,miss⟩ := first
        exact .version (files_iff.mp f) mem (fun ok => miss (accepts_iff.mpr ok))
      | none =>
        rw [v] at h
        cases result : resolve (scope (loaded c ds)) c.imports with
        | ok _ => rw [result] at h; cases h
        | error imp =>
          rw [result] at h
          cases h
          have first := resolve_error.mp result
          have mem := First.member _ first
          obtain ⟨_,_,_,_,miss⟩ := first
          exact .symbol (files_iff.mp f) (versions_iff.mp v) mem
            (fun ok => miss (supplied_iff.mpr ok))

def mechanisms : List Slot := [.dependency,.versionAdmission,.name]

theorem complete : ¬ Binds c ds ↔
    ∃ k ∈ mechanisms, Failure c ds k ∧ ∀ j, Failure c ds j → j = k := by
  constructor
  · intro broken
    have cause : ∃ k ∈ mechanisms, category (link c ds) = some k := by
      cases eq : link c ds with
      | dependency _ => exact ⟨.dependency,by decide,rfl⟩
      | version _ => exact ⟨.versionAdmission,by decide,rfl⟩
      | symbol _ => exact ⟨.name,by decide,rfl⟩
      | ready _ => exact (broken (binding_iff.mpr ⟨_,eq⟩)).elim
    obtain ⟨k,mem,ok⟩ := cause
    exact ⟨k,mem,failure_iff.mpr ok,fun j h =>
      Option.some.inj ((failure_iff.mp h).symm.trans ok)⟩
  · rintro ⟨_,_,h,_⟩ bound
    obtain ⟨_,ready⟩ := binding_iff.mp bound
    have bad := failure_iff.mp h
    rw [ready] at bad
    cases bad

end AbiLean.NeededLink
