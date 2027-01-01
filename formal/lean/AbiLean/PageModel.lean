/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageFiles
import AbiLean.PageCPU

/-!
# Reading a versioned pointer under a post-binding page policy

The two page choices are independent. The loader sees the original ELF
mappings. Changes apply after installation and persist for both calls.
Observer coordinates use the function entry and the data object's base.
-/
namespace AbiLean.PageModel
open DataFiles (Host Base Data Primary parseBase)
open PageFiles (Supplied parseData)
open PageRead (Denial Policy First Allowed)
open PageCPU (Outcome)
open DataAgreement (Bound Right)
open DataLink (world)
open RelayFiles (File)

structure Mode where
  slot : Option Denial
  data : Option Denial
  deriving DecidableEq, Repr

def normal : Mode := ⟨none,none⟩

def modes : List Mode :=
  [normal,⟨none,some .protectedPage⟩,⟨none,some .unmapped⟩,
   ⟨some .protectedPage,none⟩,⟨some .unmapped,none⟩]

def policy (m : Mode) (base : Nat) : Policy := fun p =>
  if base+8192 ≤ p ∧ p < base+12288 then m.slot
  else if base+12288 ≤ p ∧ p < base+16384 then m.data
  else none

inductive Event where
  | dependency
  | version
  | symbol
  | ran (outcome : Outcome)
  deriving Repr, DecidableEq

def evaluate (u : Base) (d : Data) (m : Mode) : Option Event := do
  if u.a.requirement.version ∉ d.info.lib.versions then return .version
  if u.a.request.key ≠ d.slot.key then return .symbol
  if let some why := m.slot then return .ran (.fault 7 d.slot.value 0 why)
  match ← PageRead.read (PageImage.byte d.img) (policy m 0) d.info.addend 4 with
  | .fault k why => return .ran (.fault 10 (d.info.addend+k) k why)
  | .value x =>
    let y ← ElfCall.word (GnuImage.read u.app) (u.frame.ptr+4)
    return .ran (.returned x y (NeededMachine.result x y % 256))

def inspect (h : Host) (c : Option File) (m : Mode) : Option Event := do
  let u ← parseBase h
  match c with
  | none => return .dependency
  | some f => evaluate u (← parseData u f) m

def Domain (h : Host) (c : Option File) : Prop :=
  ∃ u, Primary h u ∧ (∀ f, c = some f → ∃ d, Supplied u f d)

/-- Local conditions on the two selected ranges, independent of read
traversal and CPU instruction counts. -/
inductive Access (u : Base) (d : Data) (m : Mode) : Outcome → Prop
  | slot {why} (closed : m.slot = some why) :
      Access u d m (.fault 7 d.slot.value 0 why)
  | operand {k why} (opened : m.slot = none)
      (first : First (policy m 0) d.info.addend 4 k why) :
      Access u d m (.fault 10 (d.info.addend+k) k why)
  | returned {x y} (opened : m.slot = none) (allow : Allowed (policy m 0) d.info.addend 4)
      (left : DataMemory.load (PageImage.byte d.img) d.info.addend 4 = some x)
      (right : Right u y) : Access u d m (.returned x y (NeededMachine.result x y % 256))

inductive Seen (h : Host) (c : Option File) (m : Mode) : Event → Prop
  | dependency {u} (base : Primary h u) (missing : c = none)
      (fail : RelayLink.Failure (world u none) .dependency) : Seen h c m .dependency
  | version {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (fail : RelayLink.Failure (world u (some d)) .versionAdmission) : Seen h c m .version
  | symbol {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (fail : RelayLink.Failure (world u (some d)) .name) : Seen h c m .symbol
  | ran {u f d o} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (linked : Bound u d) (access : Access u d m o) : Seen h c m (.ran o)

variable {h : Host} {c : Option File} {m : Mode} {u : Base} {f : File} {d : Data}
  {e e' : Event} {o : Outcome}

theorem access_exists (base : Primary h u) (file : Supplied u f d) (m : Mode) :
    ∃ o, Access u d m o := by
  cases slot : m.slot with
  | some why => exact ⟨_,.slot slot⟩
  | none =>
    obtain ⟨resp,eq⟩ := PageRead.total (policy := policy m 0) file.total
    cases resp with
    | value x =>
      obtain ⟨allow,left⟩ := PageRead.value_iff.mp eq
      obtain ⟨y,right⟩ := base.operand
      exact ⟨_,.returned slot allow left right⟩
    | fault k why => exact ⟨_,.operand slot ((PageRead.fault_iff file.total).mp eq)⟩

theorem Domain.total (dom : Domain h c) (m : Mode) : ∃ e, Seen h c m e := by
  obtain ⟨u,base,files⟩ := dom
  cases c with
  | none => exact ⟨_,.dependency base rfl (DataLink.dependency_failure base)⟩
  | some f =>
    obtain ⟨d,file⟩ := files f rfl
    by_cases v : u.a.requirement.version ∈ d.info.lib.versions
    · by_cases a : u.a.request.key = d.slot.key
      · obtain ⟨o,access⟩ := access_exists base file m
        exact ⟨_,.ran base rfl file ((DataLink.Export.binds_iff base file.exported).mpr ⟨v,a⟩) access⟩
      · exact ⟨_,.symbol base rfl file
          ((DataLink.Export.symbol_failure_iff base file.exported).mpr ⟨v,a⟩)⟩
    · exact ⟨_,.version base rfl file
        ((DataLink.Export.version_failure_iff base file.exported).mpr v)⟩

private theorem present (base : Primary h u) (file : Supplied u f d) :
    inspect h (some f) m = evaluate u d m := by
  simp [inspect,bind,DataFiles.parseBase_iff.mpr base,PageFiles.parseData_iff.mpr file]

theorem Seen.checked (obs : Seen h c m e) : inspect h c m = some e := by
  cases obs with
  | dependency base missing _ =>
    simp [missing,inspect,bind,DataFiles.parseBase_iff.mpr base]
  | version base eq file fail =>
    have miss := (DataLink.Export.version_failure_iff base file.exported).mp fail
    simp [eq,present base file,evaluate,miss]
  | symbol base eq file fail =>
    obtain ⟨has,miss⟩ := (DataLink.Export.symbol_failure_iff base file.exported).mp fail
    simp [eq,present base file,evaluate,has,miss]
  | ran base eq file linked access =>
    obtain ⟨has,key⟩ := (DataLink.Export.binds_iff base file.exported).mp linked
    rw [eq,present base file]
    cases access with
    | slot closed => simp [evaluate,has,key,closed]
    | operand opened first =>
      have hit := (PageRead.fault_iff file.total).mpr first
      simp [evaluate,has,key,opened,hit]
    | returned opened allow left right =>
      have hit := PageRead.value_iff.mpr ⟨allow,left⟩
      unfold Right at right
      simp [evaluate,has,key,opened,hit,right]

theorem Seen.unique (a : Seen h c m e) (b : Seen h c m e') : e = e' :=
  Option.some.inj (a.checked.symm.trans b.checked)

theorem domain_iff : Domain h c ↔ ∃ e, inspect h c m = some e := by
  constructor
  · intro dom
    obtain ⟨e,obs⟩ := dom.total m
    exact ⟨e,obs.checked⟩
  · rintro ⟨e,check⟩
    obtain ⟨u,hit,ok⟩ := Option.bind_eq_some.mp check
    refine ⟨u,DataFiles.parseBase_iff.mp hit,?_⟩
    rintro f rfl
    obtain ⟨d,file,_⟩ := Option.bind_eq_some.mp ok
    exact ⟨d,PageFiles.parseData_iff.mp file⟩

theorem inspect_iff : inspect h c m = some e ↔ Seen h c m e := by
  constructor
  · intro ok
    obtain ⟨_,seen⟩ := (domain_iff.mpr ⟨e,ok⟩).total m
    cases Option.some.inj (seen.checked.symm.trans ok)
    exact seen
  · exact Seen.checked

end AbiLean.PageModel
