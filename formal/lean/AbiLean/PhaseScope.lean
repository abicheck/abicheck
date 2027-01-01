/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseCheck

/-!
# Totality on the declared domain

Directory selection and the preload grammar constrain only the chosen
objects. They allow arbitrary inaccessible suffixes and a genuine miss.
Geometry and arithmetic are checked separately from the client outcome.
-/
namespace AbiLean.PhaseScope
open PhaseData PhaseFiles PhaseCheck
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open LiveInstall (Order)

def Domain (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat) :=
  ∃ input, Selected h s pre b z input

variable {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {input : Option Inputs} {m : Mode} {o : Order} {v : Policy} {r : Report} {t : Trace}

theorem domain_iff : Domain h s pre b z ↔ (parse h s pre b z).isSome = true := by
  simp only [Domain,← parse_iff,Option.isSome_iff_exists]

theorem previous (dom : Domain h s pre b z) : OwnerCertificate.Domain h s pre := by
  obtain ⟨_,sel⟩ := dom
  cases sel with
  | absent a miss valid => exact ⟨_,_,a,miss,_,a,by simp,valid⟩
  | single a pick plain file _ =>
    subst pre
    exact ⟨_,_,a,pick,_,a,by rintro _ eq; cases eq; exact ⟨_,file⟩,by simp⟩
  | dual a pick loaded file extra _ =>
    subst pre
    exact ⟨_,_,a,pick,_,a,by rintro _ eq; cases eq; exact ⟨_,file⟩,
      by rintro _ eq; cases eq; exact ⟨_,extra⟩⟩

theorem factors :
    inspect o v h s pre b z m = some (t,r) ↔
    (∃ input, Selected h s pre b z input ∧ trace o v b z input = some t) ∧
    OwnerSearch.inspect h s pre m = some r := by
  constructor
  · intro hit
    obtain ⟨_,found,tail⟩ := Option.bind_eq_some.mp hit
    obtain ⟨_,run,stop⟩ := Option.bind_eq_some.mp tail
    obtain ⟨_,ans,eq⟩ := Option.bind_eq_some.mp stop
    cases Option.some.inj eq
    exact ⟨⟨_,parse_iff.mp found,run⟩,ans⟩
  · rintro ⟨⟨_,sel,run⟩,ans⟩
    simp only [inspect,parse_iff.mpr sel,bind,Option.some_bind,run,ans]
    <;> rfl

theorem exists_trace (placed : Placed b) (dom : Domain h s pre b z) (o : Order) (v : Policy) :
    ∃ input t, Selected h s pre b z input ∧ trace o v b z input = some t := by
  obtain ⟨input,sel⟩ := dom
  cases input with
  | none => exact ⟨_,_,sel,rfl⟩
  | some x =>
    have run := PhaseMachine.drive_eq (sel.safe placed) o (v x)
    exact ⟨_,_,sel,by rw [trace,run,Option.map_some]⟩

theorem reports (placed : Placed b) (dom : Domain h s pre b z) (o : Order) (v : Policy) :
    (∃ t, inspect o v h s pre b z m = some (t,r)) ↔
    OwnerCertificate.Execution h s pre m b r := by
  rw [← OwnerCertificate.projection placed]
  constructor
  · rintro ⟨_,ok⟩; exact (factors.mp ok).2
  · intro ok
    obtain ⟨_,_,sel,run⟩ := exists_trace placed dom o v
    exact ⟨_,factors.mpr ⟨⟨_,sel,run⟩,ok⟩⟩

end AbiLean.PhaseScope
