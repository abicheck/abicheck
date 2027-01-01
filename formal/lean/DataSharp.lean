/- SPDX-License-Identifier: Apache-2.0 -/
import DataWitness
import AbiLean.DataCover
import AbiLean.DataEdit
import AbiLean.DataRun

/-!
# Sharp bounds by writing four bytes of one pinned ELF file

The closed check verifies the edit interval. DataEdit.every_word then
handles the arbitrary new value, including zero. The list existence
results are proofs, with no enumeration of the 32-bit input space.
-/
namespace AbiLean.DataWitness
open DataFiles DataAgreement
open RelayFiles (File)
set_option maxHeartbeats 10000000
set_option maxRecDepth 20000

private theorem writable : DataEdit.editable baselineRaw 4096 = true := by decide +kernel

def seed : File :=
  ([108,105,98,115,104,97,114,101,100,46,115,111,46,49],baselineRaw)

theorem all_values (v : Nat) (fit : v < 2^32) :
    Seen host (some (DataEdit.edit seed 4096 v)) (.returned v 11) :=
  DataEdit.every_word (f := seed) (x := 7) (inspect_iff.mp baseline_ok) writable fit

theorem all_executions (v : Nat) (fit : v < 2^32) (b : DataPlacement.Bases)
    (placed : DataPlacement.Placed b) :
    DataRun.Runs host (some (DataEdit.edit seed 4096 v)) b v 11
      (NeededMachine.result v 11 % 256) :=
  (DataRun.runs_iff placed).mpr ⟨(all_values v fit).checked,rfl⟩

theorem attainedWord (v : Nat) (fit : v < 2^32) : DataBound.Attained host (.returned v 11) :=
  ⟨_,all_values v fit⟩

#print axioms writable
#print axioms all_executions

open DataCover DataBound
open FiniteViews (Views)

private theorem initial_codes (enc : Event → Nat)
    (a : ∀ s, enc (.dependency s) = 0)
    (b : ∀ r o v, enc (.version r o v) = 1)
    (c : ∀ r n v, enc (.symbol r n v) = 2)
    (j : Nat) (lt : j < 3) : Views (Emits host enc) (Domain host) j := by
  have supply {f e} (ok : inspect host f = some e) :
      Views (Emits host enc) (Domain host) (enc e) :=
    ⟨f,domain_iff.mpr ⟨_,ok⟩,e,inspect_iff.mp ok,rfl⟩
  have dep := supply missingDependency_ok
  have ver := supply wrongVersion_ok
  have sym := supply missingSymbol_ok
  rw [a] at dep
  rw [b] at ver
  rw [c] at sym
  rcases (show j = 0 ∨ j = 1 ∨ j = 2 by omega) with rfl | rfl | rfl
  · exact dep
  · exact ver
  · exact sym

theorem full_codes (j : Nat) (lt : j < 2^32 + 3) :
    Views (Emits host code) (Domain host) j := by
  by_cases small : j < 3
  · exact initial_codes code (fun _ => rfl) (fun _ _ _ => rfl) (fun _ _ _ => rfl) j small
  obtain ⟨c,seen⟩ := attainedWord (j-3) (by omega)
  exact ⟨c,domain_iff.mpr ⟨_,seen.checked⟩,_,seen,Nat.sub_add_cancel (by omega)⟩

theorem status_codes (j : Nat) (lt : j < 19) :
    Views (Emits host statusCode) (Domain host) j := by
  by_cases small : j < 3
  · exact initial_codes statusCode (fun _ => rfl) (fun _ _ _ => rfl) (fun _ _ _ => rfl) j small
  obtain ⟨c,seen⟩ := attainedWord (j-3) (by omega)
  refine ⟨c,domain_iff.mpr ⟨_,seen.checked⟩,_,seen,?_⟩
  change (j-3) % 16 + 3 = j
  omega

/-- Tight sizes of representative families for the same three frozen
files. The lower bounds apply to any family covering all the observations,
with no restriction on how the representatives are generated. -/
theorem full_minimum :
    (∃ ss, Covers host (Domain host) code ss ∧ ss.length = 2^32+3) ∧
    ∀ ss, Covers host (Domain host) code ss → 2^32+3 ≤ ss.length := by
  obtain ⟨ss,le,cover⟩ := choose_full host (Domain host)
  exact ⟨⟨ss,cover,Nat.le_antisymm le (lower full_codes cover)⟩,fun _ => lower full_codes⟩

theorem status_minimum :
    (∃ ss, Covers host (Domain host) statusCode ss ∧ ss.length = 19) ∧
    ∀ ss, Covers host (Domain host) statusCode ss → 19 ≤ ss.length := by
  obtain ⟨ss,le,cover⟩ := choose_status host (Domain host)
  exact ⟨⟨ss,cover,Nat.le_antisymm le (lower status_codes cover)⟩,fun _ => lower status_codes⟩

#print axioms full_minimum
#print axioms status_minimum
end AbiLean.DataWitness
