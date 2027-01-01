/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseDelta
import AbiLean.PhaseWire

/-!
# A post-binding certificate from an observer byte stream

The trace must finish linking. A relocation refusal has no constructor
snapshot. A refusal can still be checked by PhaseCheck.inspect.
The measurement is before the client's calls, so later outcomes in
non-default modes are predictions about a stated page policy.
-/
namespace AbiLean.PhaseProof
open PhaseCheck PhaseCapture
open PhaseCertificate (Observed)
open PhaseFiles (Selected)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open LiveInstall (Order)
open DsoLoad (Bytes)

def ready (t : PhaseMachine.Trace) :=
  match t.reloc.stop with
  | .ready _ _ => true
  | _ => false

def verify (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) (raw : Bytes) : Option (PhaseMachine.Trace × Report) := do
  guard (Placed b)
  let some x ← PhaseFiles.parse h s pre b z | none
  let (some t,r) ← inspect o v h s pre b z m | none
  guard (ready t)
  let rows ← PhaseWire.decode b z raw
  guard (check x b t rows)
  return (t,r)

/-- The specification constrains raw ELF selection, the entire startup
and relocation path, the caller and the actual bytes of the capture.
No existential alignment or post-state address is chosen by the proof. -/
def Evidence (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) (raw : Bytes) (t : PhaseMachine.Trace) (r : Report) :=
  Placed b ∧ ∃ x rows, Selected h s pre b z (some x) ∧
    PhaseMachine.Run o (v x) x b z t ∧ (∃ a c, t.reloc.stop = .ready a c) ∧
    PhaseStop.finish x b m r t ∧ PhaseWire.Format b z raw rows ∧
    Covers x rows ∧ Matches x b t rows

variable {o : Order} {v : Policy} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {m : Mode} {raw : Bytes} {t : PhaseMachine.Trace} {r : Report}

theorem ready_iff : ready t = true ↔ ∃ a c, t.reloc.stop = .ready a c := by
  unfold ready
  cases t.reloc.stop <;> simp

private theorem passed {p : Prop} [Decidable p] {u : Unit} (hit : guard p = some u) : p := by
  by_cases ok : p
  · exact ok
  · simp [guard,ok] at hit

theorem verify_iff :
    verify o v h s pre b z m raw = some (t,r) ↔ Evidence o v h s pre b z m raw t r := by
  constructor
  · intro hit
    unfold verify at hit
    obtain ⟨_,place,hit⟩ := Option.bind_eq_some.mp hit
    have placed := passed place
    obtain ⟨_|x,parsed,hit⟩ := Option.bind_eq_some.mp hit
    · contradiction
    obtain ⟨⟨_|result,answer⟩,inspected,hit⟩ := Option.bind_eq_some.mp hit
    · contradiction
    obtain ⟨_,linked,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨rows,decoded,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨_,checked,eq⟩ := Option.bind_eq_some.mp hit
    cases Option.some.inj eq
    have ok := passed checked
    have done := passed linked
    obtain ⟨input,sel,run⟩ := (PhaseCertificate.projection placed).mp inspected
    cases Option.some.inj ((PhaseFiles.parse_iff.mpr sel).symm.trans parsed)
    rw [PhaseCertificate.Local] at run
    exact ⟨placed,x,rows,sel,run.1,ready_iff.mp done,run.2,PhaseWire.decode_iff.mp decoded,
      check_iff.mp ok⟩
  · rintro ⟨placed,x,rows,sel,run,done,finish,fmt,table,bytes⟩
    have hit := (PhaseCertificate.projection (t := some t) (o := o) (v := v) placed).mpr
      (show Observed o v h s pre m b z (some t) r from ⟨_,sel,run,finish⟩)
    simp only [verify,guard,placed,if_true,bind,Option.some_bind,pure,
      PhaseFiles.parse_iff.mpr sel,hit,ready_iff.mpr done,PhaseWire.decode_iff.mpr fmt,
      check_iff.mpr ⟨table,bytes⟩]
    <;> rfl

theorem unique (a : Evidence o v h s pre b z m raw t r) {u w}
    (c : Evidence o v h s pre b z m raw u w) : t = u ∧ r = w :=
  Prod.mk.inj (Option.some.inj ((verify_iff.mpr a).symm.trans (verify_iff.mpr c)))

end AbiLean.PhaseProof
