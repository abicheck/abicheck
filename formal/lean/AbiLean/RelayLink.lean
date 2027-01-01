/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayPatch
import AbiLean.NeededLink

/-!
# Linking the executable and all reachable DSOs

Lookup uses the breadth-first global scope. Version checks follow the
executable then the breadth-first order. The eager relocation schedule
is a separate parameter, with the executable processed last. Every
permutation of the loaded DSO names has the same binding criterion.
-/
namespace AbiLean.RelayLink
open DsoLoad (Bytes)
open DsoScope (First pick pick_some pick_none)
open NeededGraph NeededLink RelayPatch
open NeededBinding (Client Requirement Import Target scope HasSymbol)
open SysvBoundary (Slot)

structure Jobs where
  needs : List Requirement
  imports : List Import
  deriving Repr, DecidableEq

structure World where
  app : Client
  libs : Catalog
  work : Bytes → Jobs

abbrev Schedule := List Bytes
abbrev Check := Owner × Requirement

def World.names (w : World) := order (graph w.libs) w.app.needed
def World.targets (w : World) := scope (loaded w.app w.libs)

def World.jobs (w : World) : Owner → Jobs
  | none => ⟨w.app.requirements,w.app.imports⟩
  | some d => w.work d

def World.active (w : World) : Owner → Prop
  | none => True
  | some d => Reachable (graph w.libs) w.app.needed d

def World.checks (w : World) : List Check :=
  (none :: w.names.map some).flatMap fun d => (w.jobs d).needs.map (Prod.mk d)

def World.block (w : World) (d : Owner) := (w.jobs d).imports.map (Request.mk d)

def World.requests (w : World) (s : Schedule) :=
  (s.map some ++ [none]).flatMap w.block

def ScheduleOK (w : World) (s : Schedule) := s.Perm w.names

def Requires (w : World) (q : Check) :=
  w.active q.1 ∧ q.2 ∈ (w.jobs q.1).needs

def Requests (w : World) (r : Request) :=
  w.active r.requester ∧ r.entry ∈ (w.jobs r.requester).imports

def Versions (w : World) :=
  ∀ q, Requires w q → Admitted w.app w.libs q.2

def Binds (w : World) : Prop :=
  AllFiles w.app w.libs ∧ Versions w ∧ ∀ r, Requests w r → Supplied w.app w.libs r.entry

inductive Failure (w : World) : Slot → Prop
  | file {x} (path : Reachable (graph w.libs) w.app.needed x) (absent : ¬ Available w.libs x) :
      Failure w .dependency
  | version {q} (files : AllFiles w.app w.libs) (request : Requires w q)
      (missing : ¬ Admitted w.app w.libs q.2) : Failure w .versionAdmission
  | symbol {r} (files : AllFiles w.app w.libs) (vs : Versions w)
      (request : Requests w r) (missing : ¬ Supplied w.app w.libs r.entry) : Failure w .name

inductive Report where
  | dependency (name : Bytes)
  | version (q : Check)
  | symbol (prior : List Write) (bad : Request)
  | ready (ps : List Write)
  deriving Repr, DecidableEq

def versionError (w : World) := pick (fun q : Check => ¬ accepts (loaded w.app w.libs) q.2) w.checks

def link (w : World) (s : Schedule) : Report :=
  match fileMiss w.app w.libs with
  | some x => .dependency x
  | none =>
    match versionError w with
    | some q => .version q
    | none =>
      match commit w.targets (w.requests s) with
      | (ps,some r) => .symbol ps r
      | (ps,none) => .ready ps

variable {w : World} {s z : Schedule} {r : Request} {q : Check} {x : Bytes}
  {d : Owner} {ps qs : List Write} {k : Slot}

theorem checks_iff : q ∈ w.checks ↔ Requires w q := by
  have active (d : Owner) : d ∈ none :: w.names.map some ↔ w.active d := by
    cases d <;> simp [World.active,World.names,mem_order]
  simp only [World.checks,List.mem_flatMap,List.mem_map,active]
  constructor
  · rintro ⟨_,inGraph,_,hit,rfl⟩
    exact ⟨inGraph,hit⟩
  · exact fun h => ⟨q.1,h.1,q.2,h.2,rfl⟩

theorem requests_iff (valid : ScheduleOK w s) : r ∈ w.requests s ↔ Requests w r := by
  have active (d : Owner) : d ∈ s.map some ++ [none] ↔ w.active d := by
    cases d with
    | none => simp [World.active]
    | some a =>
      have mem : a ∈ s ↔ a ∈ w.names := List.Perm.mem_iff valid
      simp [World.active,mem,show w.names = order (graph w.libs) w.app.needed from rfl,mem_order]
  simp only [World.requests,List.mem_flatMap,World.block,List.mem_map,active]
  constructor
  · rintro ⟨_,inGraph,_,hit,rfl⟩
    exact ⟨inGraph,hit⟩
  · exact fun h => ⟨_,h.1,_,h.2,rfl⟩

theorem versions_iff : versionError w = none ↔ Versions w := by
  simp [versionError,pick_none,checks_iff,Versions,accepts_iff]

theorem dependency_iff : link w s = .dependency x ↔
    First (fun y => ¬ Available w.libs y) w.names x := by
  have aux : fileMiss w.app w.libs = some x ↔
      First (fun y => ¬ Available w.libs y) w.names x := by
    simp only [World.names,fileMiss,pick_some,present_iff]
  rw [← aux,link]
  cases fileMiss w.app w.libs <;> cases versionError w <;>
    rcases commit w.targets (w.requests s) with ⟨_,_|_⟩ <;> simp

theorem version_iff : link w s = .version q ↔
    AllFiles w.app w.libs ∧ First (fun v : Check => ¬ Admitted w.app w.libs v.2) w.checks q := by
  have aux : versionError w = some q ↔
      First (fun v : Check => ¬ Admitted w.app w.libs v.2) w.checks q := by
    simp only [versionError,pick_some,accepts_iff]
  rw [← aux,← files_iff,link]
  cases fileMiss w.app w.libs <;> cases versionError w <;>
    rcases commit w.targets (w.requests s) with ⟨_,_|_⟩ <;> simp

theorem symbol_iff : link w s = .symbol ps r ↔
    AllFiles w.app w.libs ∧ Versions w ∧
    commit w.targets (w.requests s) = (ps,some r) := by
  rw [← files_iff,← versions_iff,link]
  cases fileMiss w.app w.libs <;> cases versionError w <;>
    rcases commit w.targets (w.requests s) with ⟨_,_|_⟩ <;> simp

theorem ready_iff : link w s = .ready ps ↔
    AllFiles w.app w.libs ∧ Versions w ∧ Plan w.targets (w.requests s) ps := by
  rw [← files_iff,← versions_iff,← success_iff,link]
  cases fileMiss w.app w.libs <;> cases versionError w <;>
    rcases commit w.targets (w.requests s) with ⟨_,_|_⟩ <;> simp

theorem binding_iff (valid : ScheduleOK w s) : Binds w ↔ ∃ ps, link w s = .ready ps := by
  unfold Binds
  have aux : (∃ ps, Plan w.targets (w.requests s) ps) ↔
      ∀ r, Requests w r → Supplied w.app w.libs r.entry := by
    simp only [total,World.targets,supplied_iff,requests_iff valid]
  simp only [ready_iff,← aux]
  constructor
  · rintro ⟨a,b,ps,h⟩
    exact ⟨ps,a,b,h⟩
  · rintro ⟨ps,a,b,h⟩
    exact ⟨a,b,ps,h⟩

def stage : Report → Option Slot
  | .dependency _ => some .dependency
  | .version _ => some .versionAdmission
  | .symbol _ _ => some .name
  | .ready _ => none

theorem failure_iff (valid : ScheduleOK w s) : Failure w k ↔ stage (link w s) = some k := by
  constructor
  · intro bad
    cases bad with
    | file path absent =>
      cases eq : fileMiss w.app w.libs with
      | none => exact (absent (files_iff.mp eq _ path)).elim
      | some _ => simp [link,eq,stage]
    | version files req missing =>
      cases eq : versionError w with
      | none => exact (missing (versions_iff.mp eq _ req)).elim
      | some _ => simp [link,files_iff.mpr files,eq,stage]
    | symbol files vs request missing =>
      rw [link,files_iff.mpr files,versions_iff.mpr vs]
      rcases eq : commit w.targets (w.requests s) with ⟨prior,_ | _⟩
      · have found := (success_iff.mp eq).has ((requests_iff valid).mpr request)
        exact (missing (supplied_iff.mp found)).elim
      · rfl
  · intro h
    cases eq : link w s with
    | dependency x =>
      rw [eq] at h
      cases h
      have first := dependency_iff.mp eq
      have path := mem_order.mp (First.member _ first)
      obtain ⟨_,_,_,_,absent⟩ := first
      exact .file path absent
    | version q =>
      rw [eq] at h
      cases h
      obtain ⟨files,first⟩ := version_iff.mp eq
      have req := checks_iff.mp (First.member _ first)
      obtain ⟨_,_,_,_,missing⟩ := first
      exact .version files req missing
    | symbol ps r =>
      rw [eq] at h
      cases h
      obtain ⟨files,vs,err⟩ := symbol_iff.mp eq
      have first := first_error.mp ⟨_,err⟩
      have req := (requests_iff valid).mp (First.member _ first)
      obtain ⟨_,_,_,_,missing⟩ := first
      exact .symbol files vs req (fun supplied => missing (supplied_iff.mpr supplied))
    | ready _ => rw [eq] at h; cases h

theorem complete : ¬ Binds w ↔
    ∃ k ∈ mechanisms, Failure w k ∧ ∀ j, Failure w j → j = k := by
  have valid : ScheduleOK w w.names := List.Perm.refl _
  constructor
  · intro lost
    have cause : ∃ k ∈ mechanisms, stage (link w w.names) = some k := by
      cases eq : link w w.names with
      | dependency _ => exact ⟨.dependency,by decide,rfl⟩
      | version _ => exact ⟨.versionAdmission,by decide,rfl⟩
      | symbol _ _ => exact ⟨.name,by decide,rfl⟩
      | ready ps => exact (lost ((binding_iff valid).mpr ⟨_,eq⟩)).elim
    obtain ⟨k,mem,h⟩ := cause
    exact ⟨k,mem,(failure_iff valid).mpr h,
      fun _ bad => Option.some.inj (((failure_iff valid).mp bad).symm.trans h)⟩
  · rintro ⟨_,_,bad,_⟩ ok
    obtain ⟨_,eq⟩ := (binding_iff valid).mp ok
    have h := (failure_iff valid).mp bad
    rw [eq] at h
    cases h

end AbiLean.RelayLink
