/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportLink
import AbiLean.RecordPolicy

/-!
# Four contracts for an exported object

Binary safety here means a valid binding and a full four-byte read
within the symbol. The frozen contract additionally compares EAX.
The separate page-level relation describes what even a rejected access
can return. No failure of the file recognizer is a contract refusal.
-/
namespace AbiLean.ExportPolicy
open CoverageContract CoverageTransfer ExportBuild ExportLink
open RecordPolicy (traces)

def files (x : Input) : HeaderRaw.Files := ⟨x.client,x.old.header,x.replacement.header⟩

def header (x : Input) (d : Side) :=
  ∃ u e n, HeaderClient.Program x.client u ∧ HeaderRaw.File ((files x).atSide d) e ∧
    HeaderRaw.Returns e u n

def release (x : Input) : Side → Release
  | .old => x.old
  | .replacement => x.replacement

def entry (r : Report) : Side → Entry
  | .old => r.old
  | .replacement => r.replacement

def raw (x : Input) (a : Axis) (d : Side) (n : Nat) : Prop :=
  let b := release x d
  match a with
  | .source => header x d ∧ n = 0
  | .binary => Linked x.old.app x.file b.lib Safe ∧ n = 0
  | .frozenBehavior => Returns x.old.app x.file b.lib n
  | .rebuiltBehavior => Returns b.app x.file b.lib n

def predicted (r : Report) (a : Axis) (d : Side) (n : Nat) : Prop :=
  let p := entry r d
  let bound := Matches r.old.head p.body
  match a with
  | .source => n = 0
  | .binary => (bound ∧ r.old.row.pos < p.row.cells.length) ∧ n = 0
  | .frozenBehavior => bound ∧ p.row.cells[r.old.row.pos]? = some (Int.ofNat n)
  | .rebuiltBehavior => p.row.value.toNat = n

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

open HeaderContract (keep)

theorem headers (ok : Checks x r) :
    HeaderRaw.Domain (files x) ∧
    Compatible HeaderContract.semantics (keep .source) (files x) ∧
    (Compatible HeaderContract.semantics (keep .rebuiltBehavior) (files x) ↔
      r.old.row.value = r.replacement.row.value) := by
  obtain ⟨u,a,prog,left,baseline⟩ := ok.1.source.input
  obtain ⟨v,b,prog',right,updated⟩ := ok.2.source.input
  cases prog.unique prog'
  have ready : HeaderRaw.Ready (files x) u a b := ⟨prog,left,right⟩
  have obs : HeaderCheck.Checked (files x)
      ⟨r.old.row.value,some r.replacement.row.value,HeaderWitness.why b u r.old.row.value⟩ :=
    ⟨u,a,b,ready,baseline,updated,HeaderCheck.reason_iff.mpr rfl⟩
  exact ⟨⟨u,a,b,_,ready,baseline⟩,(HeaderCheck.source obs).mpr (by simp),
    (HeaderCheck.behavior obs).trans (by simp [eq_comm])⟩

theorem rebuilt (ok : Checks x r) :
    Compatible HeaderContract.semantics (keep .rebuiltBehavior) (files x) ↔
      Returns x.replacement.app x.file x.replacement.lib r.old.row.value.toNat := by
  rw [(headers ok).2.2,execution ok.2]
  have := ok.1.source.fits.1
  have := ok.2.source.fits.1
  omega

theorem agreement (ok : Checks x r) :
    raw x a d n ↔ predicted r a d n := by
  have side : Admitted x.client x.file (release x d) (entry r d) := by
    cases d
    · exact ok.1
    · exact ok.2
  cases a with
  | source => exact and_iff_right (source ok)
  | rebuiltBehavior => exact execution side n
  | binary => exact and_congr (safe_iff ok.1 side) Iff.rfl
  | frozenBehavior => exact returns_iff ok.1 side n

theorem translation : Translation Domain semantics graph model := by
  apply CoverageTransfer.domain_iff.mpr
  intro x dom
  refine ⟨ExportBuild.domain_iff.mp dom,fun r hit a d t => ?_⟩
  simp only [semantics,model,traces,agreement (check_iff.mp hit)]

theorem certified (p : Policy Input) :
    CoverageMaximum.Certified Domain semantics graph model p := by
  apply CoverageMaximum.finite translation
  rintro _ _ _ _ _ (⟨_,_,rfl⟩ | ⟨_,rfl⟩) <;> exact ⟨_,_,rfl⟩

def required (r : Report) : Axis → Nat
  | .source | .binary => 0
  | .frozenBehavior | .rebuiltBehavior => r.old.row.value.toNat

theorem initial (ok : Checks x r) : raw x a .old n ↔ required r a = n := by
  have valid := List.getElem?_eq_some_iff.mp ok.1.source.selects
  have safe := (safe_iff ok.1 ok.1).mpr ⟨ok.1.same.2.2.1,valid.choose⟩
  cases a <;> simp [raw,release,required,source ok,safe,execution ok.1,eq_comm]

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

private theorem deterministic {p q : Nat → Prop} {v : Nat}
    (old : ∀ n, p n ↔ v = n) (functional : ∀ i j, q i → q j → i = j) :
    (Includes (traces p) (traces q) ↔ q v) ∧
    (Includes (traces q) (traces p) ↔ q v) := by
  have hit := (old v).mpr rfl
  have same (ok : q v) : p = q := by
    funext i
    exact propext ⟨fun h => (old i).mp h ▸ ok,fun h => (old i).mpr (functional v i ok h)⟩
  constructor
  · constructor
    · intro h
      rcases h _ (.inl ⟨_,hit,rfl⟩) with ⟨_,yes,eq⟩ | ⟨_,eq⟩
      · cases eq; exact yes
      · cases eq
    · intro ok; rw [same ok]; exact fun _ h => h
  · constructor
    · intro h
      by_cases any : ∃ i, q i
      · obtain ⟨i,yes⟩ := any
        rcases h _ (.inl ⟨i,yes,rfl⟩) with ⟨_,back,eq⟩ | ⟨_,eq⟩
        · cases eq; exact (old i).mp back ▸ yes
        · cases eq
      · rcases h _ (.inr ⟨any,rfl⟩) with ⟨_,_,eq⟩ | ⟨none,_⟩
        · cases eq
        · exact (none ⟨_,hit⟩).elim
    · intro ok; rw [same ok]; exact fun _ h => h

theorem inclusion (ok : Checks x r) (direction : Direction) :
    Includes (semantics x a (left direction)) (semantics x a (right direction)) ↔
    raw x a .replacement (required r a) := by
  have h := deterministic (p := raw x a .old) (q := raw x a .replacement)
    (fun _ => initial ok) (fun _ _ => unique ok)
  cases direction
  · exact h.1
  · exact h.2

end AbiLean.ExportPolicy
