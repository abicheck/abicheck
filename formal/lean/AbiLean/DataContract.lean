/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataRun
import AbiLean.DataBytes
import AbiLean.FiniteViews

/-!
# Which replacements lose a successful pair of returns?

Three ways to lose binding, then four possible positions of the first
changed byte. Positions refer to the operands selected after relocation,
not to absolute virtual addresses or equal file offsets. The binary and
return-pair contracts have different failure predicates.
-/
namespace AbiLean.DataContract
open DataFiles DataAgreement DataBytes
open RelayFiles (File)
open DataPlacement (Placed)

def Bindable (h : Host) (c : Option File) : Prop :=
  ∃ u f d, c = some f ∧ Primary h u ∧ Supplied u f d ∧ Bound u d

def Keeps (h : Host) (c : Option File) (x y : Nat) : Prop :=
  ∀ b, Placed b → ∃ status, DataRun.Runs h c b x y status

inductive Cause where
  | dependency
  | version
  | symbol
  | field (index : Fin 4)
  deriving Repr, DecidableEq

def catalog : List Cause :=
  [.dependency,.version,.symbol,.field 0,.field 1,.field 2,.field 3]

theorem size : catalog.length = 7 ∧ catalog.Nodup := by decide

theorem member (k : Cause) : k ∈ catalog := by
  cases k with
  | field i => exact (show ∀ j : Fin 4, Cause.field j ∈ catalog by decide) i
  | _ => decide

/-- Loader witnesses use reachable requests from the graph. The data
witness only inspects the two selected ranges after successful binding. -/
inductive Witness (h : Host) (old : Option File) : Option File → Cause → Prop
  | dependency {u} (base : Primary h u)
      (failed : RelayLink.Failure (DataLink.world u none) .dependency) :
      Witness h old none .dependency
  | version {u f d} (base : Primary h u) (file : Supplied u f d)
      (failed : RelayLink.Failure (DataLink.world u (some d)) .versionAdmission) :
      Witness h old (some f) .version
  | symbol {u f d} (base : Primary h u) (file : Supplied u f d)
      (failed : RelayLink.Failure (DataLink.world u (some d)) .name) :
      Witness h old (some f) .symbol
  | field {u f g d t k} (base : Primary h u) (source : old = some f)
      (a : Supplied u f d) (b : Supplied u g t) (bound : Bound u d) (bound' : Bound u t)
      (diff : First d.img d.info.addend t.img t.info.addend k) :
      Witness h old (some g) (.field k)

/-- A check on the event alone, to replay concrete byte certificates. -/
def At (x : Nat) : Event → Cause → Prop
  | .dependency _, .dependency => True
  | .version .., .version => True
  | .symbol .., .symbol => True
  | .returned z _, .field k => Digit x z k
  | _, _ => False

variable {h : Host} {old c : Option File} {x y z r : Nat} {k l : Cause} {e : Event}

theorem keeps_iff : Keeps h c x y ↔ Seen h c (.returned x y) := by
  constructor
  · intro kept
    obtain ⟨b,ok⟩ := DataRun.possible
    obtain ⟨status,run⟩ := kept b ok
    exact inspect_iff.mp (DataRun.projection.mpr ⟨b,status,ok,run⟩)
  · intro seen b ok
    exact ⟨_,(DataRun.runs_iff ok).mpr ⟨seen.checked,rfl⟩⟩

theorem bindable_iff : Bindable h c ↔ ∃ x y, Seen h c (.returned x y) := by
  constructor
  · rintro ⟨_,_,_,rfl,base,file,bound⟩
    obtain ⟨_,a⟩ := file.operand
    obtain ⟨_,b⟩ := base.operand
    exact ⟨_,_,.returned base file bound a b⟩
  · rintro ⟨_,_,obs⟩
    obtain ⟨_,_,_,eq,base,file,bound,_⟩ := returned_iff.mp obs
    exact ⟨_,_,_,eq,base,file,bound⟩

private theorem field_iff (a : Seen h old (.returned x y)) (b : Seen h c (.returned z r))
    {i : Fin 4} : Witness h old c (.field i) ↔ Digit x z i := by
  obtain ⟨u,f,d,rfl,base,source,bound,left,_⟩ := returned_iff.mp a
  obtain ⟨v,g,t,rfl,other,file,ready,right,_⟩ := returned_iff.mp b
  cases base.unique other
  rw [← first_iff source.1.ordered file.1.ordered left right]
  constructor
  · intro w
    cases w with
    | field p eq aa bb _ _ diff =>
      cases base.unique p
      cases eq
      cases source.unique aa
      cases file.unique bb
      exact diff
  · exact .field base rfl source file bound ready

theorem witness_iff (a : Seen h old (.returned x y)) (b : Seen h c e) :
    Witness h old c k ↔ At x e k := by
  constructor
  · intro w
    cases w with
    | dependency p err =>
      cases b.unique (.dependency p err)
      trivial
    | version p f err =>
      cases b.unique (.version p f err)
      trivial
    | symbol p f err =>
      cases b.unique (.symbol p f err)
      trivial
    | field p eq aa bb ba ab diff =>
      obtain ⟨_,zv⟩ := bb.operand
      obtain ⟨_,rv⟩ := p.operand
      have new := Seen.returned p bb ab zv rv
      cases b.unique new
      exact (field_iff a new).mp (.field p eq aa bb ba ab diff)
  · cases b with
    | dependency p err => cases k <;> simp [At]; exact .dependency p err
    | version p f err => cases k <;> simp [Base.missingVersion,At]; exact .version p f err
    | symbol p f err => cases k <;> simp [Base.missingSymbol,At]; exact .symbol p f err
    | returned p f bound left right =>
      cases k <;> simp only [At] <;> try exact False.elim
      exact (field_iff a (.returned p f bound left right)).mpr

theorem binary_loss (dom : Domain h c) :
    ¬ Bindable h c ↔ ∃ k ∈ [Cause.dependency,.version,.symbol], Witness h old c k := by
  rw [bindable_iff]
  constructor
  · intro fail
    obtain ⟨_,seen⟩ := dom.total
    cases seen with
    | dependency p err => exact ⟨_,by decide,.dependency p err⟩
    | version p f err => exact ⟨_,by decide,.version p f err⟩
    | symbol p f err => exact ⟨_,by decide,.symbol p f err⟩
    | returned p f b x y => exact False.elim (fail ⟨_,_,.returned p f b x y⟩)
  · rintro ⟨k,mem,w⟩ ⟨x,y,ok⟩
    cases w with
    | dependency p err => cases ok.unique (.dependency p err)
    | version p f err => cases ok.unique (.version p f err)
    | symbol p f err => cases ok.unique (.symbol p f err)
    | field => simp at mem

theorem loss (a : Seen h old (.returned x y)) (dom : Domain h c) :
    ¬ Keeps h c x y ↔ ∃ k ∈ catalog, Witness h old c k := by
  rw [keeps_iff]
  constructor
  · intro fail
    by_cases ok : Bindable h c
    · obtain ⟨z,r,b⟩ := bindable_iff.mp ok
      have ne : x ≠ z := by
        intro eq
        cases eq
        cases fixed_second a b
        exact fail b
      obtain ⟨_,_,_,rfl,base,source,ready,left,_⟩ := returned_iff.mp a
      obtain ⟨_,_,_,rfl,other,file,bound,right,_⟩ := returned_iff.mp b
      cases base.unique other
      obtain ⟨i,diff⟩ := (word_ne_iff source.1.ordered file.1.ordered left right).mp ne
      exact ⟨.field i,member _,.field base rfl source file ready bound diff⟩
    · obtain ⟨k,_,w⟩ := (binary_loss (old := old) dom).mp ok
      exact ⟨k,member k,w⟩
  · rintro ⟨k,_,w⟩ ok
    have mark := (witness_iff a ok).mp w
    cases k <;> simp [At,Digit] at mark

theorem unique (a : Seen h old (.returned x y)) (dom : Domain h c)
    (wk : Witness h old c k) (wl : Witness h old c l) : k = l := by
  obtain ⟨_,b⟩ := dom.total
  have m := (witness_iff a b).mp wk
  have n := (witness_iff a b).mp wl
  cases b with
  | returned p f ready left right =>
    cases k <;> cases l <;> simp only [At] at m n <;> try contradiction
    obtain ⟨_,_,_,_,_,s,_,oldWord,_⟩ := returned_iff.mp a
    exact congrArg Cause.field (First.unique
      ((first_iff s.1.ordered f.1.ordered oldWord left).mpr m)
      ((first_iff s.1.ordered f.1.ordered oldWord left).mpr n))
  | _ => cases k <;> cases l <;> simp_all only [At,Base.missingVersion,Base.missingSymbol] <;> rfl

end AbiLean.DataContract
