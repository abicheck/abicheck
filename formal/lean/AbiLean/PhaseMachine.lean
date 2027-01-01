/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseSchedule

/-!
# Initialization followed by relocation

Startup reads the memory derived from the ELF segments. The machine
then operates on that same memory with the initialization writes applied.
The two traces distinguish adjustments to PT_DYNAMIC from RELA stores.
-/
namespace AbiLean.PhaseMachine
open PhaseData PhaseFrame PhaseSchedule
open OwnerPlacement (Bases)
open DataPlan (Patch applyAll)
open LiveInstall (Order)
open LiveLoop (Tape)
open LivePlan (Status)

structure Trace where
  setup : List Patch
  reloc : Tape Status
  deriving DecidableEq, Repr

def Trace.stores (t : Trace) := t.setup ++ t.reloc.writes

/-- No reference plan or step bound is used by this relation. -/
def Run (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat) (t : Trace) :=
  ∃ cache, PhaseCache.prepare x b z = some (t.setup,cache) ∧
    PhaseLoop.Run (read o v cache b) (applyAll (initial x b) t.setup)
      0 t.reloc.writes t.reloc.stop

def Infinite (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat) :=
  ∃ prep cache, PhaseCache.prepare x b z = some (prep,cache) ∧
    PhaseLoop.Infinite (read o v cache b) (applyAll (initial x b) prep) 0

def drive (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat) :
    Option Trace := do
  let (prep,cache) ← PhaseCache.prepare x b z
  let trace ← PhaseLoop.drive (read o v cache b) (applyAll (initial x b) prep) 0 9
  return ⟨prep,trace⟩

def result (o : Order) (x : Inputs) (b : Bases) (z : Nat) : Trace :=
  ⟨updates x b z,o.plan (tape x b)⟩

variable {x : Inputs} {b : Bases} {z : Nat} {o : Order} {v : Visit} {t : Trace}

theorem run_iff (ok : Safe x b z) :
    Run o v x b z t ↔ t = result o x b z := by
  have test := safe ok (ok.valid.fits b o) v
  constructor
  · rintro ⟨cache,ready,steps⟩
    have pair := Prod.mk.inj (Option.some.inj ((PhaseCache.prepare_eq ok).symm.trans ready))
    rw [← pair.1, ← pair.2] at steps
    obtain ⟨a,c⟩ := (PhaseSchedule.run_iff ok.valid ok.placed test).mp steps
    calc
      t = Trace.mk t.setup ⟨t.reloc.writes,t.reloc.stop⟩ := rfl
      _ = result o x b z := by rw [a,c,← pair.1]; rfl
  · rintro rfl
    exact ⟨_,PhaseCache.prepare_eq ok,
      (PhaseSchedule.run_iff ok.valid ok.placed test).mpr ⟨rfl,rfl⟩⟩

theorem finite (ok : Safe x b z) (o : Order) (v : Visit) : ¬ Infinite o v x b z := by
  rintro ⟨_,_,ready,forever⟩
  cases Option.some.inj ((PhaseCache.prepare_eq ok).symm.trans ready)
  exact PhaseSchedule.finite ok.valid ok.placed (safe ok (ok.valid.fits b o) v) forever

theorem drive_eq (ok : Safe x b z) (o : Order) (v : Visit) :
    drive o v x b z = some (result o x b z) := by
  have eq := PhaseLoop.drive_iff.mpr
    ⟨PhaseLoop.run (fresh ok.valid ok.placed (safe ok (ok.valid.fits b o) v)),
      limit ok.valid o b⟩
  simp only [drive,PhaseCache.prepare_eq ok,bind,Option.some_bind,eq]
  <;> rfl

theorem drive_iff (ok : Safe x b z) : drive o v x b z = some t ↔ Run o v x b z t := by
  rw [drive_eq ok,Option.some.injEq,run_iff ok,eq_comm]

end AbiLean.PhaseMachine
