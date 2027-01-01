/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayOrder
import AbiLean.RelayTables

/-!
# From raw GNU ld files to per-object work

The inventory supplies the relocation schedule, not the lookup scope.
Unreachable entries schedule no work. Names of missing dependencies are
appended for schedule validation and rejected before the first write.
-/
namespace AbiLean.RelayFiles
open DsoLoad (Bytes)
open GnuImage (Raw Image Profile parse)
open NeededBinding (Library Requirement Import Client Target)
open DsoScope (pick pick_some First)
open RelayLink RelayPatch

abbrev File := Bytes × Raw

structure Object where
  img : Image
  lib : Library
  task : Option (Requirement × Import)
  deriving DecidableEq, Repr

def Object.jobs (d : Object) : Jobs :=
  match d.task with
  | none => ⟨[],[]⟩
  | some (q,r) => ⟨[q],[r]⟩

def object (img : Image) : Option Object := do
  if img.tags.lookup 23 = none then
    return ⟨img,← GnuTables.sharedData img,none⟩
  else
    let d ← RelayTables.relayData img
    return ⟨img,d.lib,some (d.requirement,d.request)⟩

def Metadata (img : Image) (d : Object) : Prop :=
  d.img = img ∧
    match d.task with
    | none => img.tags.lookup 23 = none ∧ GnuTables.Shared img d.lib
    | some (q,r) => img.tags.lookup 23 ≠ none ∧ RelayTables.Forwarder img ⟨d.lib,q,r⟩

def SmallCode (lib : Library) : Prop := ∀ s ∈ lib.symbols, s.value + s.size ≤ 4096

instance (lib) : Decidable (SmallCode lib) := by unfold SmallCode; infer_instance

def parseFile (f : File) : Option Object := do
  let img ← parse f.2 false
  let d ← object img
  if f.1 = d.lib.name ∧ SmallCode d.lib then some d else none

def Valid (f : File) (d : Object) : Prop :=
  Profile f.2 false d.img ∧ Metadata d.img d ∧ f.1 = d.lib.name ∧ SmallCode d.lib

inductive Inventory : List File → List Object → Prop
  | nil : Inventory [] []
  | cons {f fs d ds} (valid : Valid f d) (rest : Inventory fs ds) :
      Inventory (f::fs) (d::ds)

structure Input where
  app : Image
  client : Client
  libs : List Object
  deriving Repr, DecidableEq

def matchesName (x : Bytes) (d : Object) : Prop := d.lib.name = x
instance (x) : DecidablePred (matchesName x) := fun _ => by unfold matchesName; infer_instance

def Input.find (i : Input) (name : Bytes) := pick (matchesName name) i.libs

def Input.world (i : Input) : World :=
  ⟨i.client,i.libs.map Object.lib,fun n => ((i.find n).map Object.jobs).getD ⟨[],[]⟩⟩

def Input.schedule (i : Input) : Schedule :=
  let names := i.world.names
  let present := i.libs.map (fun d => d.lib.name)
  present.filter (· ∈ names) ++ names.filter (· ∉ present)

def AppSlots (c : Client) : Prop :=
  ∀ r ∈ c.imports, 0x401000 ≤ r.got ∧ r.got+8 ≤ 0x402000

instance (c : Client) : Decidable (AppSlots c) := by unfold AppSlots; infer_instance

/-- Include zero-fill tails when checking both page reservations. -/
def ImageBounds (img : Image) (lo : Nat) : Prop :=
  ∀ s ∈ img.loads, lo ≤ s.va ∧ s.va + s.memsz ≤ lo + 8192

instance (img lo) : Decidable (ImageBounds img lo) := by unfold ImageBounds; infer_instance

def SmallLoads (i : Input) : Prop :=
  ImageBounds i.app 0x400000 ∧ ∀ d ∈ i.libs, ImageBounds d.img 0

instance (i) : Decidable (SmallLoads i) := by unfold SmallLoads; infer_instance

def parseApp (raw : Raw) (fs : List File) : Option Input := do
  let app ← parse raw true
  let c ← GnuTables.executableData app
  let libs ← fs.mapM parseFile
  let i := Input.mk app c libs
  if i.schedule.Perm i.world.names ∧ AppSlots i.client ∧ SmallLoads i ∧
      0x402000 + 8192 * i.world.names.length ≤ 2^47 then return i else none

def Inputs (raw : Raw) (fs : List File) (i : Input) : Prop :=
  Profile raw true i.app ∧ GnuTables.Executable i.app i.client ∧
  Inventory fs i.libs ∧ ScheduleOK i.world i.schedule ∧ AppSlots i.client ∧
  SmallLoads i ∧ 0x402000 + 8192 * i.world.names.length ≤ 2^47

variable {img : Image} {f : File} {d : Object} {fs : List File} {ds : List Object}
  {raw : Raw} {i : Input} {x : Bytes} {t : Target}

theorem object_iff : object img = some d ↔ Metadata img d := by
  rcases d with ⟨image,lib,_ | ⟨q,r⟩⟩ <;>
    by_cases h : img.tags.lookup 23 = none <;>
    simp [object,Metadata,h,bind,Option.bind_eq_some,pure,GnuTables.shared_iff,
      RelayTables.relay_iff]
  · simp [and_comm,eq_comm]
  · constructor
    · rintro ⟨⟨l,u,v⟩,ok,rfl,h1,h2,h3⟩
      cases h1
      cases h2
      cases h3
      exact ⟨rfl,ok⟩
    · rintro ⟨rfl,ok⟩
      exact ⟨_,ok,rfl,rfl,rfl,rfl⟩

theorem parseFile_iff : parseFile f = some d ↔ Valid f d := by
  constructor
  · intro ok
    obtain ⟨img,layout,rest⟩ := Option.bind_eq_some.mp ok
    obtain ⟨d,meta,h⟩ := Option.bind_eq_some.mp rest
    obtain ⟨eq,e⟩ := Option.ite_none_right_eq_some.mp h
    cases e
    have spec := object_iff.mp meta
    rw [← spec.1] at layout spec
    exact ⟨(GnuImage.parse_iff _ _ _).mp layout,spec,eq⟩
  · rintro ⟨layout,meta,name,small⟩
    simp [parseFile,(GnuImage.parse_iff _ _ _).mpr layout,object_iff.mpr meta,name,small]

theorem inventory_iff : fs.mapM parseFile = some ds ↔ Inventory fs ds := by
  constructor
  · induction fs generalizing ds with
    | nil => intro ok; cases ok; exact .nil
    | cons f fs ih =>
      simp only [List.mapM_cons,bind,Option.bind_eq_some,pure,Option.some.injEq]
      rintro ⟨d,valid,rest,h,rfl⟩
      exact .cons (parseFile_iff.mp valid) (ih h)
  · intro h
    induction h with
    | nil => rfl
    | cons valid _ ih => simp [List.mapM_cons,parseFile_iff.mpr valid,ih]

theorem parseApp_iff : parseApp raw fs = some i ↔ Inputs raw fs i := by
  constructor
  · intro h
    obtain ⟨app,layout,rest⟩ := Option.bind_eq_some.mp h
    obtain ⟨client,meta,rest⟩ := Option.bind_eq_some.mp rest
    obtain ⟨libs,ds,ok⟩ := Option.bind_eq_some.mp rest
    obtain ⟨perm,e⟩ := Option.ite_none_right_eq_some.mp ok
    cases e
    exact ⟨(GnuImage.parse_iff _ _ _).mp layout,(GnuTables.executable_iff _ _).mp meta,
      inventory_iff.mp ds,perm⟩
  · rintro ⟨layout,meta,inventory,h,slots,bounds,cap⟩
    unfold ScheduleOK at h
    simp [parseApp,(GnuImage.parse_iff _ _ _).mpr layout,(GnuTables.executable_iff _ _).mpr meta,
      inventory_iff.mpr inventory,h,slots,bounds,cap]

theorem Inputs.clean (ok : Inputs raw fs i) : Clean i.world := by
  intro d
  cases d with
  | none => exact GnuTables.slots_distinct ok.2.1
  | some name =>
    simp only [World.jobs,Input.world]
    cases i.find name with
    | none => simp
    | some o => cases h : o.task <;> simp [Object.jobs,h]

theorem Inventory.member (valid : Inventory fs ds) (mem : d ∈ ds) :
    ∃ f ∈ fs, Valid f d := by
  induction valid with
  | nil => cases mem
  | cons file _ ih =>
    rcases List.mem_cons.mp mem with rfl | later
    · exact ⟨_,List.mem_cons_self _ _,file⟩
    obtain ⟨f,hf,ok⟩ := ih later
    exact ⟨f,List.mem_cons_of_mem _ hf,ok⟩

theorem find_select (i : Input) (x : Bytes) :
    (i.find x).map Object.lib = NeededLink.select i.world.libs x := by
  unfold Input.find Input.world
  induction i.libs with
  | nil => rfl
  | cons a ds ih =>
    by_cases h : a.lib.name = x <;>
      simp [pick,matchesName,NeededLink.select,NeededLink.named,h] at ih ⊢
    exact ih

theorem target_file (valid : Inputs raw fs i) (mem : t ∈ i.world.targets) :
    ∃ d f, i.find t.owner = some d ∧ f ∈ fs ∧ Valid f d ∧ d.lib.name = t.owner ∧
      t.sym ∈ d.lib.symbols ∧ t.owner ∈ i.world.names := by
  obtain ⟨lib,hit,inside⟩ := List.mem_flatMap.mp mem
  obtain ⟨sym,found,rfl⟩ := List.mem_map.mp inside
  obtain ⟨path,first⟩ := NeededLink.member_iff.mp hit
  have eq := NeededLink.select_iff.mpr first
  rw [← find_select] at eq
  cases got : i.find lib.name with
  | none => simp [got] at eq
  | some d =>
    have seen := First.member _ ((pick_some _ _ _).mp got)
    obtain ⟨f,hf,parsed⟩ := valid.2.2.1.member seen
    simp [got] at eq
    exact ⟨d,f,rfl,hf,parsed,congrArg Library.name eq,by rw [eq]; exact found,
      NeededGraph.mem_order.mpr path⟩

end AbiLean.RelayFiles
