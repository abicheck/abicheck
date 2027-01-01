/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasModel
import AbiLean.AliasLink

/-! The independent graph and memory specification of a run.
An unsupported input cannot be mistaken for a load refusal. -/
namespace AbiLean.AliasModel
open AliasFiles AliasLink
open PageModel (Mode policy)
open RelayFiles (File)

inductive Seen (h : Host) (c : Option File) (m : Mode) : Event → Prop
  | absent {u} (base : Primary h u) (absent : c = none)
      (failed : RelayLink.Failure (world u none) .dependency) : Seen h c m .dependency
  | version {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : Version u d) : Seen h c m .version
  | peer {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : MissingPeer u d) : Seen h c m .missingPeer
  | slot {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (failed : MissingSlot u d) : Seen h c m .missingSlot
  | ran {u f d e} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bound : Bound u d) (obs : Access d m e) : Seen h c m e

variable {u : Base} {d : Data} {f : File} {m : Mode} {e v : Event} {h : Host} {c : Option File}

theorem total (file : Supplied u f d) (m : Mode) : ∃ e, Access d m e := by
  cases a : m.slot with
  | some => exact ⟨_,.slot a⟩
  | none =>
    obtain ⟨v,hv⟩ := PageRead.total (policy := policy m 0) file.left
    cases v with
    | fault => exact ⟨_,.first a ((PageRead.fault_iff file.left).mp hv)⟩
    | value =>
      obtain ⟨allow,left⟩ := PageRead.value_iff.mp hv
      obtain ⟨w,hw⟩ := PageRead.total (policy := policy m 0) file.right
      cases w with
      | fault => exact ⟨_,.second a allow left ((PageRead.fault_iff file.right).mp hw)⟩
      | value =>
        obtain ⟨permit,right⟩ := PageRead.value_iff.mp hw
        exact ⟨_,.returned a allow left permit right⟩

theorem Access.checked (file : Supplied u f d) (obs : Access d m e) : reads d m = some e := by
  cases obs with
  | slot eq => simp [reads,eq]
  | first eq fail => simp [reads,eq,(PageRead.fault_iff file.left).mpr fail]
  | second eq allow left fail =>
    simp [reads,eq,PageRead.value_iff.mpr ⟨allow,left⟩,(PageRead.fault_iff file.right).mpr fail]
  | returned eq allow left permit right =>
    simp [reads,eq,PageRead.value_iff.mpr ⟨allow,left⟩,PageRead.value_iff.mpr ⟨permit,right⟩]

theorem Domain.total (dom : Domain h c) (m : Mode) : ∃ e, Seen h c m e := by
  obtain ⟨u,base,files⟩ := dom
  cases c with
  | none => exact ⟨_,.absent base rfl (dependency_failure base)⟩
  | some f =>
    obtain ⟨d,file⟩ := files f rfl
    by_cases ver : u.a.requirement.version ∈ d.lib.versions
    · by_cases peer : u.b.request.key = d.peer.key
      · by_cases slot : u.a.request.key = d.slot.key
        · obtain ⟨_,obs⟩ := AliasModel.total file m
          exact ⟨_,.ran base rfl file ((binds_iff base file).mpr ⟨ver,peer,slot⟩) obs⟩
        · exact ⟨_,.slot base rfl file ((slot_iff base file).mpr ⟨ver,peer,slot⟩)⟩
      · exact ⟨_,.peer base rfl file ((peer_iff base file).mpr ⟨ver,peer⟩)⟩
    · exact ⟨_,.version base rfl file ((version_iff base file).mpr ver)⟩

private theorem present (base : Primary h u) (file : Supplied u f d) :
    inspect h (some f) m = evaluate u d m := by
  simp [inspect,bind,parseBase_iff.mpr base,parseData_iff.mpr file]

theorem Seen.checked (seen : Seen h c m e) : inspect h c m = some e := by
  cases seen with
  | absent base eq => simp [inspect,bind,eq,parseBase_iff.mpr base]
  | version base eq file fail =>
    simp [eq,present base file,evaluate,(version_iff base file).mp fail]
  | peer base eq file fail =>
    obtain ⟨yes,no⟩ := (peer_iff base file).mp fail
    simp [eq,present base file,evaluate,yes,no]
  | slot base eq file fail =>
    obtain ⟨yes,somePeer,no⟩ := (slot_iff base file).mp fail
    simp [eq,present base file,evaluate,yes,somePeer,no]
  | ran base eq file bound access =>
    obtain ⟨ver,b,a⟩ := (binds_iff base file).mp bound
    simp [eq,present base file,evaluate,ver,b,a,access.checked file]

theorem Seen.unique (a : Seen h c m e) (b : Seen h c m v) : e = v :=
  Option.some.inj (a.checked.symm.trans b.checked)

theorem domain_iff : Domain h c ↔ ∃ e, inspect h c m = some e := by
  constructor
  · intro dom
    obtain ⟨_,obs⟩ := dom.total m
    exact ⟨_,obs.checked⟩
  · rintro ⟨_,hit⟩
    obtain ⟨_,parsed,tail⟩ := Option.bind_eq_some.mp hit
    refine ⟨_,parseBase_iff.mp parsed,?_⟩
    rintro f rfl
    obtain ⟨_,file,_⟩ := Option.bind_eq_some.mp tail
    exact ⟨_,parseData_iff.mp file⟩

theorem inspect_iff : inspect h c m = some e ↔ Seen h c m e := by
  refine ⟨fun hit => ?_,Seen.checked⟩
  obtain ⟨_,obs⟩ := (domain_iff.mpr ⟨_,hit⟩).total m
  cases Option.some.inj (obs.checked.symm.trans hit)
  exact obs

theorem Seen.domain (obs : Seen h c m e) : Domain h c := domain_iff.mpr ⟨_,obs.checked⟩

end AbiLean.AliasModel
