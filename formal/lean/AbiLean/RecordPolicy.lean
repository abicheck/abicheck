/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordLoss

/-!
# One admission decision, four observations

The old and rebuilt side are each known to succeed. Before loading
the replacement into the frozen executable, neither its success nor
its returned integer is assumed. Refusal is observable. The two
lookup failure reasons have the same external refusal observation.
-/
namespace AbiLean.RecordPolicy
open CoverageContract CoverageTransfer RecordBuild
open DsoCompleteness (Holds)
open RecordLoss (Preserved Available Evidence)

def header (x : Input) (d : Side) :=
  ∃ u e n, HeaderClient.Program x.client u ∧ HeaderRaw.File (x.files.atSide d) e ∧
    HeaderRaw.Returns e u n

def release (x : Input) : Side → Release
  | .old => x.old
  | .replacement => x.replacement

def entry (r : Report) : Side → Entry
  | .old => r.old
  | .replacement => r.replacement

def raw (x : Input) (a : Axis) (d : Side) (n : Nat) : Prop :=
  let b := (release x d).elf
  match a with
  | .source => header x d ∧ n = 0
  | .binary => (∃ v, Holds x.old.elf.app x.file b.lib v) ∧ n = 0
  | .frozenBehavior => Holds x.old.elf.app x.file b.lib n
  | .rebuiltBehavior => Holds b.app x.file b.lib n

def predicted (r : Report) (a : Axis) (d : Side) (n : Nat) : Prop :=
  let p := entry r d
  let bound := r.old.link.version = p.link.version ∧ r.old.link.symbol = p.link.symbol
  match a with
  | .source => n = 0
  | .binary => bound ∧ n = 0
  | .frozenBehavior => bound ∧ r.old.row.cells[p.row.pos]? = some (Int.ofNat n)
  | .rebuiltBehavior => p.row.value.toNat = n

abbrev Observation := Trace Unit Nat Unit

def traces (p : Nat → Prop) (t : Observation) : Prop :=
  (∃ n, p n ∧ t = .finite [] (.returned n)) ∨
  ((¬ ∃ n, p n) ∧ t = .finite [] (.refused ()))

def semantics : Semantics Input Unit Nat Unit := fun x a d => traces (raw x a d)
def model : Semantics Report Unit Nat Unit := fun r a d => traces (predicted r a d)
def graph (x : Input) (r : Report) := check x = some r

variable {x : Input} {r : Report} {a : Axis} {d : Side} {n : Nat}

theorem source (ok : Checks x r) : header x d := by
  cases d
  · obtain ⟨u,e,p,f,ret⟩ := ok.1.source.input
    exact ⟨u,e,_,p,f,ret⟩
  · obtain ⟨u,e,p,f,ret⟩ := ok.2.source.input
    exact ⟨u,e,_,p,f,ret⟩

theorem baseline (ok : Checks x r) :
    Holds x.old.elf.app x.file x.old.elf.lib r.old.row.value.toNat :=
  (ok.1.execution _).mpr rfl

theorem agreement (ok : Checks x r) :
    raw x a d n ↔ predicted r a d n := by
  cases a with
  | source => exact and_iff_right (source ok)
  | rebuiltBehavior =>
    cases d
    · exact ok.1.execution n
    · exact ok.2.execution n
  | binary =>
    cases d with
    | old =>
      have ran : ∃ v, Holds x.old.elf.app x.file x.old.elf.lib v := ⟨_,baseline ok⟩
      simp [raw,release,predicted,entry,ran]
    | replacement => exact and_congr (RecordLoss.available ok) Iff.rfl
  | frozenBehavior =>
    cases d with
    | replacement => exact (ok.frozen n).trans and_assoc.symm
    | old =>
      have nonneg := ok.1.source.fits.1
      simp [raw,release,predicted,entry,ok.1.execution,ok.1.source.selects]
      omega

theorem translation : Translation Domain semantics graph model := by
  apply CoverageTransfer.domain_iff.mpr
  intro x dom
  refine ⟨RecordBuild.domain_iff.mp dom,fun r hit a d t => ?_⟩
  simp only [semantics,model,traces,agreement (check_iff.mp hit)]

theorem certified (p : Policy Input) :
    CoverageMaximum.Certified Domain semantics graph model p := by
  apply CoverageMaximum.finite translation
  rintro _ _ _ _ _ (⟨_,_,rfl⟩ | ⟨_,rfl⟩) <;> exact ⟨_,_,rfl⟩

def required (r : Report) : Axis → Nat
  | .source | .binary => 0
  | .frozenBehavior | .rebuiltBehavior => r.old.row.value.toNat

theorem initial (ok : Checks x r) : raw x a .old n ↔ required r a = n := by
  have ran : ∃ v, Holds x.old.elf.app x.file x.old.elf.lib v := ⟨_,baseline ok⟩
  cases a <;> simp [raw,release,required,source ok,ran,ok.1.execution,eq_comm]

private theorem unique (ok : Checks x r) {i j}
    (l : raw x a d i) (h : raw x a d j) : i = j := by
  rw [agreement ok] at l h
  cases a with
  | source => exact l.trans h.symm
  | binary => exact l.2.trans h.2.symm
  | rebuiltBehavior => exact l.symm.trans h
  | frozenBehavior =>
    have same := Option.some.inj (l.2.symm.trans h.2)
    exact Int.ofNat_inj.mp same

private theorem inclusion (ok : Checks x r) (direction : Direction) :
    Includes (semantics x a (left direction)) (semantics x a (right direction)) ↔
    raw x a .replacement (required r a) := by
  have old : raw x a .old (required r a) := (initial ok).mpr rfl
  have both : raw x a .replacement (required r a) →
      semantics x a .old = semantics x a .replacement := by
    intro hit
    have eq : raw x a .old = raw x a .replacement := by
      funext i
      apply propext
      exact ⟨fun h => (initial ok).mp h ▸ hit,
        fun h => (initial ok).mpr (unique ok hit h)⟩
    rw [semantics,semantics,eq]
  constructor
  · intro h
    cases direction with
    | preserve =>
      rcases h _ (.inl ⟨_,old,rfl⟩) with ⟨_,hit,eq⟩ | ⟨_,eq⟩
      · cases eq; exact hit
      · cases eq
    | restrict =>
      by_cases any : ∃ i, raw x a .replacement i
      · obtain ⟨i,hit⟩ := any
        rcases h _ (.inl ⟨i,hit,rfl⟩) with ⟨_,back,eq⟩ | ⟨_,eq⟩
        · cases eq; exact (initial ok).mp back ▸ hit
        · cases eq
      · rcases h _ (.inr ⟨any,rfl⟩) with ⟨_,_,eq⟩ | ⟨none,_⟩
        · cases eq
        · exact (none ⟨_,old⟩).elim
  · intro hit
    cases direction <;> simp only [left,right,both hit,Includes,imp_self,forall_const] <;> exact fun _ => trivial

inductive Cause where
  | version | symbol | displaced | rebuilt
  deriving DecidableEq, Repr

def catalog : List Cause := [.version,.symbol,.displaced,.rebuilt]

/-- A local explanation is tied to the channel that actually lost
a behavior. A wrong number does not count as failure to bind. -/
def Witness (x : Input) : Axis → Cause → Prop
  | .binary, .version | .frozenBehavior, .version => Evidence x .version
  | .binary, .symbol | .frozenBehavior, .symbol => Evidence x .symbol
  | .frozenBehavior, .displaced => Evidence x .field
  | .rebuiltBehavior, .rebuilt =>
    ∃ r, Checks x r ∧ r.old.row.value ≠ r.replacement.row.value
  | _, _ => False

theorem local_iff (ok : Checks x r) :
    ¬ raw x a .replacement (required r a) ↔ ∃ c ∈ catalog, Witness x a c := by
  have dom : Domain x := ⟨r,ok⟩
  cases a with
  | source => simp [raw,required,source ok,catalog,Witness]
  | binary =>
    change ¬(Available x ∧ 0 = 0) ↔ _
    simp [RecordLoss.unavailable dom,catalog,Witness]
  | frozenBehavior =>
    have loss := RecordLoss.complete dom
    rw [RecordLoss.preserved ok,← ok.returned] at loss
    simpa [RecordLoss.catalog,catalog,Witness,required,raw,release] using loss
  | rebuiltBehavior =>
    simp [raw,release,required,ok.2.execution,catalog,Witness]
    have a := ok.1.source.fits.1
    have b := ok.2.source.fits.1
    constructor
    · intro ne
      exact ⟨_,ok,by omega⟩
    · rintro ⟨r',ok',ne⟩
      cases Option.some.inj ((check_iff.mpr ok).symm.trans (check_iff.mpr ok'))
      omega

theorem complete (dom : Domain x) (p : Policy Input) :
    ¬ Compatible semantics p x ↔
      ∃ a d, p x a d ∧ ∃ c ∈ catalog, Witness x a c := by
  obtain ⟨r,ok⟩ := dom
  constructor
  · intro ne
    obtain ⟨a,h⟩ := Classical.not_forall.mp ne
    obtain ⟨d,h⟩ := Classical.not_forall.mp h
    obtain ⟨on,miss⟩ := Classical.not_imp.mp h
    exact ⟨a,d,on,(local_iff ok).mp (fun hit => miss ((inclusion ok d).mpr hit))⟩
  · rintro ⟨a,d,on,w⟩ yes
    exact (local_iff ok).mpr w ((inclusion ok d).mp (yes a d on))

end AbiLean.RecordPolicy
