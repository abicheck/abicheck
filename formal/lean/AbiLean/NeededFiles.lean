/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuTables
import AbiLean.NeededLink
import AbiLean.NeededMachine

/-!
# From linked file images to two calls

The catalog contains whole files with literal basenames. Object reuse is by
basename/SONAME. Every file presented to the checker must match the metadata
grammar, including an unused file. Only reachable objects participate in
binding. The two provider images are recovered from the winning names.
-/
namespace AbiLean.NeededFiles
open DsoLoad (Bytes)
open GnuImage (Raw Image read executable parse Profile)
open GnuTables NeededBinding NeededLink
open NeededMachine (Observation)
open DsoScope (First pick pick_some)

abbrev File := Bytes × Raw

structure Mapped where
  lib : Library
  img : Image
  deriving Repr, DecidableEq

structure Input where
  app : Image
  client : Client
  libs : List Mapped
  deriving Repr, DecidableEq

def Input.catalog (i : Input) := i.libs.map Mapped.lib

def mapFile (f : File) : Option Mapped := do
  let img ← parse f.2 false
  let d ← sharedData img
  if f.1 = d.name then some ⟨d,img⟩ else none

def unpack (app : Raw) (files : List File) : Option Input := do
  let img ← parse app true
  let c ← executableData img
  let ds ← files.mapM mapFile
  return ⟨img,c,ds⟩

def ValidFile (f : File) (d : Mapped) : Prop :=
  Profile f.2 false d.img ∧ Shared d.img d.lib ∧ f.1 = d.lib.name

inductive Inventory : List File → List Mapped → Prop
  | nil : Inventory [] []
  | cons {f fs d ds} (valid : ValidFile f d) (rest : Inventory fs ds) :
      Inventory (f::fs) (d::ds)

def Inputs (app : Raw) (fs : List File) (i : Input) : Prop :=
  Profile app true i.app ∧ Executable i.app i.client ∧ Inventory fs i.libs

variable {raw : Raw} {fs : List File} {i : Input} {d : Mapped} {ds : List Mapped}
  {f : File} {x : Bytes}

theorem mapFile_iff : mapFile f = some d ↔ ValidFile f d := by
  constructor
  · intro ok
    obtain ⟨img,parsed,rest⟩ := Option.bind_eq_some.mp ok
    obtain ⟨lib,shared,ok⟩ := Option.bind_eq_some.mp rest
    obtain ⟨same,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    exact ⟨(GnuImage.parse_iff _ _ _).mp parsed,(shared_iff _ _).mp shared,same⟩
  · rintro ⟨p,s,h⟩
    simp [mapFile,(GnuImage.parse_iff _ _ _).mpr p,(shared_iff _ _).mpr s,h]

theorem inventory_iff : fs.mapM mapFile = some ds ↔ Inventory fs ds := by
  constructor
  · induction fs generalizing ds with
    | nil =>
      intro ok
      cases ok
      exact .nil
    | cons f fs ih =>
      simp only [List.mapM_cons,bind,Option.bind_eq_some,pure,Option.some.injEq]
      rintro ⟨d,valid,rest,h,rfl⟩
      exact .cons (mapFile_iff.mp valid) (ih h)
  · intro h
    induction h with
    | nil => rfl
    | cons valid _ ih => simp [List.mapM_cons,mapFile_iff.mpr valid,ih]

theorem unpack_iff : unpack raw fs = some i ↔ Inputs raw fs i := by
  constructor
  · intro ok
    obtain ⟨img,p,rest⟩ := Option.bind_eq_some.mp ok
    obtain ⟨c,meta,tail⟩ := Option.bind_eq_some.mp rest
    obtain ⟨libs,h,eq⟩ := Option.bind_eq_some.mp tail
    cases eq
    exact ⟨(GnuImage.parse_iff _ _ _).mp p,(GnuTables.executable_iff _ _).mp meta,
      inventory_iff.mp h⟩
  · rintro ⟨p,meta,h⟩
    simp [unpack,(GnuImage.parse_iff _ _ _).mpr p,(GnuTables.executable_iff _ _).mpr meta,
      inventory_iff.mpr h]

theorem Inventory.member (h : Inventory fs ds) (mem : d ∈ ds) : ∃ f ∈ fs, ValidFile f d := by
  induction h with
  | nil => cases mem
  | cons valid _ ih =>
    rcases List.mem_cons.mp mem with rfl | later
    · exact ⟨_,List.mem_cons_self _ _,valid⟩
    · obtain ⟨f,hf,file⟩ := ih later
      exact ⟨f,List.mem_cons_of_mem _ hf,file⟩

def isOwner (x : Bytes) (d : Mapped) : Prop := d.lib.name = x
instance (x : Bytes) : DecidablePred (isOwner x) := fun _ => by unfold isOwner; infer_instance

def owner (ds : List Mapped) (x : Bytes) := pick (isOwner x) ds

theorem owner_iff : owner ds x = some d ↔ First (isOwner x) ds d := pick_some _ _ _

theorem owner_select : (owner ds x).map Mapped.lib = select (ds.map Mapped.lib) x := by
  induction ds with
  | nil => rfl
  | cons a rest ih =>
    by_cases same : a.lib.name = x <;>
      simp [owner,isOwner,pick,select,named,same] at ih ⊢
    exact ih

/-- A symbolic target must be backed by an actual file. The selected
metadata and the instruction window must come from that same mapping. -/
theorem target_file {t : Target} (valid : Inputs raw fs i)
    (mem : t ∈ scope (loaded i.client i.catalog)) :
    ∃ d f, owner i.libs t.owner = some d ∧ f ∈ fs ∧ ValidFile f d ∧
      d.lib.name = t.owner ∧ t.sym ∈ d.lib.symbols ∧
      NeededGraph.Reachable (graph i.catalog) i.client.needed t.owner := by
  obtain ⟨lib,hit,inside⟩ := List.mem_flatMap.mp mem
  obtain ⟨sym,found,rfl⟩ := List.mem_map.mp inside
  obtain ⟨path,first⟩ := member_iff.mp hit
  have eq := select_iff.mpr first
  unfold Input.catalog at eq
  rw [← owner_select] at eq
  cases got : owner i.libs lib.name with
  | none => simp [got] at eq
  | some d =>
    have seen := DsoScope.First.member _ (owner_iff.mp got)
    obtain ⟨f,hf,parsed⟩ := valid.2.2.member seen
    simp [got] at eq
    exact ⟨d,f,rfl,hf,parsed,congrArg Library.name eq,by rw [eq]; exact found,path⟩

/-- Guard the caller's code and record against a file mapping that only
supplies the bytes in writable memory. Provider executable extents are
checked separately by ExportOK. -/
abbrev Code (app : Image) (o : Observation) : Prop :=
  executable app app.entry 43 = true ∧ executable app o.pltA 6 = true ∧
  executable app o.pltB 6 = true ∧ executable app o.ptr 8 = true

def calls (i : Input) (a b : Patch) : Option Observation := do
  let u ← owner i.libs a.target.owner
  let v ← owner i.libs b.target.owner
  let o ← NeededMachine.check (read i.app) i.app.entry (read u.img) (read v.img)
    a.request.got b.request.got a.target.sym.value a.target.sym.size
    b.target.sym.value b.target.sym.size
  if Code i.app o then some o else none

def Calls (i : Input) (a b : Patch) (o : Observation) : Prop :=
  ∃ u v, First (isOwner a.target.owner) i.libs u ∧ First (isOwner b.target.owner) i.libs v ∧
    NeededMachine.Shape (read i.app) i.app.entry (read u.img) (read v.img)
      a.request.got b.request.got a.target.sym.value a.target.sym.size
      b.target.sym.value b.target.sym.size o ∧ Code i.app o

theorem calls_iff {a b : Patch} {o : Observation} :
    calls i a b = some o ↔ Calls i a b o := by
  constructor
  · intro h
    obtain ⟨u,hu,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨v,hv,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨obs,ok,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨code,eq⟩ := Option.ite_none_right_eq_some.mp h
    cases eq
    exact ⟨u,v,owner_iff.mp hu,owner_iff.mp hv,NeededMachine.check_iff.mp ok,code⟩
  · rintro ⟨u,v,hu,hv,shape,code⟩
    simp [calls,owner_iff.mpr hu,owner_iff.mpr hv,NeededMachine.check_iff.mpr shape,code]

inductive Reply where
  | dependency (x : Bytes)
  | version (q : Requirement)
  | symbol (r : Import)
  | returned (a b : Patch) (o : Observation)
  deriving Repr, DecidableEq

/-- The executable profile lists its two relocations in call order.
The abstract binding and simultaneous update results have no such limit. -/
def finish (i : Input) : Outcome → Option Reply
  | .dependency name => some (.dependency name)
  | .version req => some (.version req)
  | .symbol req => some (.symbol req)
  | .ready [a,b] => (calls i a b).map (.returned a b)
  | .ready _ => none

def evaluate (i : Input) := finish i (link i.client i.catalog)
def inspect (app : Raw) (files : List File) := (unpack app files).bind evaluate

end AbiLean.NeededFiles
