/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasCertificate

/-!
# Recovering the possible events from two controlled observations

A mode comparison asks whether a new owner preserves all old observations.
It need not *exhibit* each event in the set. Both policies apply to the entire
execution. A second-call fault preserves the complete first result.
-/
namespace AbiLean.AliasProbes
open AliasModel (Domain Event Rejected inspect)
open AliasModes (Includes observation slot Clear operand classify replay)
open AliasCertificate (Possible)
open PageModel (Mode normal)
open PageRead (Denial)
open RelayFiles (File)
open AliasFiles (Host)

def boundary : Mode := ⟨none, some .protectedPage⟩

def reason (r : Denial) : Event → Event
  | .first pc addr k _ => .first pc addr k r
  | .second x pc addr k _ => .second x pc addr k r
  | t => t

private instance (e : Event) : Decidable (Rejected e) := by cases e <;> simp [Rejected] <;> infer_instance

def predict (a b : Event) (m : Mode) : Event :=
  match m.slot, m.data with
  | some r,_ => if Rejected a then a else slot r
  | none,none => a
  | none,some r => reason r b

variable {h : Host} {old c : Option File} {a b t : Event}

theorem reconstruct (opened : inspect h c normal = some a)
    (closed : inspect h c boundary = some b) (m : Mode) :
    inspect h c m = some (predict a b m) := by
  rcases classify (AliasModes.domain_of opened) with
    ⟨e,bad,seen⟩ | ⟨_,_,d,x,y,_,_,_,_,_,_,seen⟩
  · cases Option.some.inj ((seen normal).symm.trans opened)
    cases Option.some.inj ((seen boundary).symm.trans closed)
    rw [seen]
    obtain ⟨s,q⟩ := m
    cases s <;> cases q
    all_goals cases a <;> first | rfl | cases bad
  · cases Option.some.inj ((seen normal).symm.trans opened)
    cases Option.some.inj ((seen boundary).symm.trans closed)
    obtain ⟨s,q⟩ := m
    rw [seen]
    cases s with
    | some r => rfl
    | none =>
      cases q with
      | none => rfl
      | some r =>
        by_cases safe : Clear d
        · simp [predict,observation,boundary,if_pos safe,reason,AliasModel.success]
        · by_cases left : d.p+4 ≤ 12288 <;>
            simp [predict,observation,boundary,safe,operand,left,reason]

theorem normal_form (opened : inspect h c normal = some a) :
    replay a = normal ∧ ∀ r, reason r a = a := by
  rcases classify (AliasModes.domain_of opened) with
    ⟨e,bad,seen⟩ | ⟨_,_,d,x,y,_,_,_,_,_,_,seen⟩
  · cases Option.some.inj ((seen normal).symm.trans opened)
    cases a <;> first | exact ⟨rfl,fun _ => rfl⟩ | cases bad
  · cases Option.some.inj ((seen normal).symm.trans opened)
    exact ⟨rfl,fun _ => rfl⟩

/-- A new data fault is allowed by inclusion when the old installation
did not fault there and the old success survives with open pages. -/
theorem includes_iff (dom : Domain h old) (new : Domain h c) :
    Includes h old c ↔ inspect h old normal = inspect h c normal ∧
      (inspect h old boundary = inspect h old normal ∨
        inspect h old boundary = inspect h c boundary) := by
  obtain ⟨a,opened⟩ := AliasModes.total dom normal
  obtain ⟨b,closed⟩ := AliasModes.total dom boundary
  obtain ⟨t,other⟩ := AliasModes.total new boundary
  rw [opened,closed]
  constructor
  · intro inc
    have first := AliasModes.may_iff.mp (inc _ ⟨_,opened⟩)
    rw [(normal_form opened).1] at first
    refine ⟨first.symm,?_⟩
    rcases AliasModes.canonical closed with ⟨_,same⟩ | fault
    · exact .inl (same.symm.trans opened)
    · have preserved := AliasModes.may_iff.mp (inc _ ⟨_,closed⟩)
      rw [fault] at preserved
      exact .inr preserved.symm
  · rintro ⟨agree,matchB⟩ e ⟨m,hit⟩
    rw [reconstruct opened closed] at hit
    cases Option.some.inj hit
    rcases matchB with eq|eq
    · cases Option.some.inj eq
      cases slotMode : m.slot with
      | some r =>
        exact ⟨m,by rw [reconstruct agree.symm other]; simp [predict,slotMode]⟩
      | none =>
        refine ⟨normal,?_⟩
        rw [agree.symm]
        cases dat : m.data <;> simp [predict,slotMode,dat,(normal_form opened).2]
    · exact ⟨m,reconstruct agree.symm eq.symm m⟩

theorem preservation (dom : Domain h old) (new : Domain h c) :
    (∀ e, Possible h old e → Possible h c e) ↔
    inspect h old normal = inspect h c normal ∧
      (inspect h old boundary = inspect h old normal ∨
        inspect h old boundary = inspect h c boundary) := by
  simp only [AliasCertificate.possible_iff]
  exact includes_iff dom new

def Separates (h : Host) (ms : List Mode) : Prop :=
  ∀ old c, Domain h old → Domain h c →
    ((∀ e, Possible h old e ↔ Possible h c e) ↔
      ∀ m ∈ ms, inspect h old m = inspect h c m)

theorem two (h : Host) : Separates h [normal,boundary] := by
  intro old c dom new
  have both : (∀ e, Possible h old e ↔ Possible h c e) ↔
      (∀ e, Possible h old e → Possible h c e) ∧ (∀ e, Possible h c e → Possible h old e) :=
    ⟨fun eq => ⟨fun e => (eq e).mp,fun e => (eq e).mpr⟩,
      fun ⟨ab,ba⟩ e => ⟨ab e,ba e⟩⟩
  rw [both,preservation dom new,preservation new dom]
  simp [List.forall_mem_cons]
  constructor
  · rintro ⟨⟨eq,ab⟩,_,ba⟩
    refine ⟨eq,?_⟩
    rcases ab with a|a
    · rcases ba with b|b
      · exact a.trans (eq.trans b.symm)
      · exact b.symm
    · exact a
  · rintro ⟨a,b⟩
    exact ⟨⟨a,.inr b⟩,a.symm,.inr b.symm⟩

end AbiLean.AliasProbes
