/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataParse
import AbiLean.DataLink

/-!
# The input domain, graph failures and selected operands

An absent DSO is an installation outcome. A file outside the declared
profile is outside the domain. Neither the domain nor a successful
binding assumes that the predicted result is correct.
-/
namespace AbiLean.DataAgreement
open DataFiles DataLink
open RelayFiles (File)
open GnuImage (read)

def Domain (h : Host) (c : Option File) : Prop :=
  ∃ u, Primary h u ∧ (∀ f, c = some f → ∃ d, Supplied u f d)

def Bound (u : Base) (d : Data) := RelayLink.Binds (world u (some d))

def Left (d : Data) (x : Nat) := ElfCall.word (read d.img) d.info.addend = some x
def Right (u : Base) (y : Nat) := ElfCall.word (read u.app) (u.frame.ptr+4) = some y

/-- The two graph failure witnesses quantify over reachable requests.
The machine-level interpretation of success is proved in DataRun. -/
inductive Seen (h : Host) : Option File → Event → Prop
  | dependency {u} (host : Primary h u)
      (absent : RelayLink.Failure (world u none) .dependency) :
      Seen h none (.dependency u.need)
  | version {u f d} (host : Primary h u) (file : Supplied u f d)
      (failure : RelayLink.Failure (world u (some d)) .versionAdmission) :
      Seen h (some f) u.missingVersion
  | symbol {u f d} (host : Primary h u) (file : Supplied u f d)
      (failure : RelayLink.Failure (world u (some d)) .name) :
      Seen h (some f) u.missingSymbol
  | returned {u f d x y} (host : Primary h u) (file : Supplied u f d)
      (bound : Bound u d) (first : Left d x) (second : Right u y) :
      Seen h (some f) (.returned x y)

variable {h : Host} {c : Option File} {u : Base} {f : File} {d : Data} {e e' : Event}
  {x y : Nat}

private theorem absent (base : Primary h u) :
    inspect h none = some (.dependency u.need) := by
  simp [inspect,bind,parseBase_iff.mpr base]

private theorem present (base : Primary h u) (file : Supplied u f d) :
    inspect h (some f) = evaluate u d := by
  simp [inspect,bind,parseBase_iff.mpr base,parseData_iff.mpr file]

theorem Seen.checked (obs : Seen h c e) : inspect h c = some e := by
  cases obs with
  | dependency base _ => exact absent base
  | version base file err =>
    have miss := (version_failure_iff base file).mp err
    simp [present base file,evaluate,miss]
  | symbol base file err =>
    obtain ⟨has,miss⟩ := (symbol_failure_iff base file).mp err
    simp [present base file,evaluate,has,miss]
  | returned base file bound first second =>
    obtain ⟨has,eq⟩ := (binds_iff base file).mp bound
    unfold Left at first
    unfold Right at second
    simp [present base file,evaluate,has,eq,first,second]

theorem Seen.unique (a : Seen h c e) (b : Seen h c e') : e = e' :=
  Option.some.inj (a.checked.symm.trans b.checked)

theorem Domain.total (dom : Domain h c) : ∃ e, Seen h c e := by
  obtain ⟨u,base,ok⟩ := dom
  cases c with
  | none => exact ⟨_,.dependency base (dependency_failure base)⟩
  | some f =>
    obtain ⟨d,file⟩ := ok f rfl
    by_cases ver : u.a.requirement.version ∈ d.info.lib.versions
    · by_cases sym : u.a.request.key = d.slot.key
      · obtain ⟨x,hx⟩ := file.operand
        obtain ⟨y,hy⟩ := base.operand
        exact ⟨_,.returned base file ((binds_iff base file).mpr ⟨ver,sym⟩) hx hy⟩
      · exact ⟨_,.symbol base file ((symbol_failure_iff base file).mpr ⟨ver,sym⟩)⟩
    · exact ⟨_,.version base file ((version_failure_iff base file).mpr ver)⟩

theorem domain_iff : Domain h c ↔ ∃ e, inspect h c = some e := by
  constructor
  · intro dom
    obtain ⟨e,seen⟩ := dom.total
    exact ⟨e,seen.checked⟩
  · rintro ⟨e,ok⟩
    obtain ⟨u,base,hit⟩ := Option.bind_eq_some.mp ok
    refine ⟨u,parseBase_iff.mp base,?_⟩
    rintro f rfl
    obtain ⟨d,file,_⟩ := Option.bind_eq_some.mp hit
    exact ⟨d,parseData_iff.mp file⟩

theorem inspect_iff : inspect h c = some e ↔ Seen h c e := by
  constructor
  · intro ok
    obtain ⟨z,seen⟩ := (domain_iff.mpr ⟨e,ok⟩).total
    cases Option.some.inj (seen.checked.symm.trans ok)
    exact seen
  · exact Seen.checked

theorem returned_iff : Seen h c (.returned x y) ↔
    ∃ u f d, c = some f ∧ Primary h u ∧ Supplied u f d ∧
      Bound u d ∧ Left d x ∧ Right u y := by
  constructor
  · intro obs
    cases obs with
    | returned base file bound a b => exact ⟨_,_,_,rfl,base,file,bound,a,b⟩
  · rintro ⟨_,_,_,rfl,base,file,bound,a,b⟩
    exact .returned base file bound a b

theorem fixed_second {c' : Option File} {x' y' : Nat}
    (a : Seen h c (.returned x y)) (b : Seen h c' (.returned x' y')) : y = y' := by
  obtain ⟨_,_,_,_,base,_,_,_,hy⟩ := returned_iff.mp a
  obtain ⟨_,_,_,_,base',_,_,_,hy'⟩ := returned_iff.mp b
  cases base.unique base'
  exact Option.some.inj (hy.symm.trans hy')

end AbiLean.DataAgreement
