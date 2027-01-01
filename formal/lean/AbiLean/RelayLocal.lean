/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayDeployment
import AbiLean.RelayAlternatives

/-!
# Finite failure evidence for placed executions

For one fixed baseline both divergent cases can be witnessed by finite
paths. The nondeterministic contract compares sets of whole runs, keeping
the first value paired with a divergent second call.
-/
namespace AbiLean.RelayContract
open GnuImage (Raw)
open RelayFiles
open RelayWalk (Terminates Cyclic)
open NeededBinding (Target)

def PathEvidence (edge : Target → Option (RelayWalk.Edge Target Nat)) (a b : Target)
    (x y : Nat) : RelayCalls.Cause → Prop
  | .firstCycle => Cyclic edge a
  | .firstValue => ∃ u, Terminates edge a u ∧ u ≠ x
  | .secondCycle => Terminates edge a x ∧ Cyclic edge b
  | .secondValue => Terminates edge a x ∧ ∃ v, Terminates edge b v ∧ v ≠ y

def Local (raw : Raw) (fs : List File) (x y : Nat) : Cause → Prop
  | .binding k => ∃ i, Inputs raw fs i ∧ RelayLink.Failure i.world k
  | .call c =>
    ∃ i m f a b, Inputs raw fs i ∧ Resolved i m ∧ Start i m f a b ∧
      PathEvidence (step i f.ptr m) a b x y c

variable {raw : Raw} {fs old : List File} {x y : Nat} {c : Cause}

theorem local_iff : Local raw fs x y c ↔ Witness raw fs x y c := by
  constructor
  · intro w
    cases c with
    | binding =>
      obtain ⟨_,input,bad⟩ := w
      exact .binding input bad
    | call site =>
      obtain ⟨_,_,_,_,_,input,bound,start,path⟩ := w
      apply Witness.call input bound start
      cases site with
      | firstCycle => exact .firstCycle (RelayWalk.Cyclic.infinite path)
      | firstValue =>
        obtain ⟨_,done,diff⟩ := path
        exact .firstValue done diff
      | secondCycle => exact .secondCycle path.1 path.2.infinite
      | secondValue =>
        obtain ⟨first,_,second,diff⟩ := path
        exact .secondValue first second diff
  · intro w
    cases w with
    | binding input bad => exact ⟨_,input,bad⟩
    | @call i m f a b site input bound start diff =>
      refine ⟨_,_,_,_,_,input,bound,start,?_⟩
      cases diff with
      | firstCycle loop =>
        exact (RelayWalk.infinite_iff_cycle
          (scope_of_start bound (bound.target start.2.2.1))).mp loop
      | firstValue done ne => exact ⟨_,done,ne⟩
      | secondCycle first loop =>
        exact ⟨first,(RelayWalk.infinite_iff_cycle
          (scope_of_start bound (bound.target start.2.2.2))).mp loop⟩
      | secondValue first second ne => exact ⟨first,_,second,ne⟩

theorem local_diagnosis {q} (hit : inspect raw fs = some q) :
    Local raw fs x y c ↔ diagnose x y q = some c := local_iff.trans (witness_iff hit)

theorem placed_replacement (before : Domain raw old) (prior : Runs raw old (.returned x y))
    (after : Domain raw fs) :
    ¬ Runs raw fs (.returned x y) ↔
      ∃ c ∈ catalog, Local raw fs x y c ∧ ∀ d, Local raw fs x y d → d = c := by
  simp only [local_iff]
  exact (replacement before prior after).2

end AbiLean.RelayContract

namespace AbiLean.RelayAlternatives
open GnuImage (Raw)
open RelayFiles
open FiniteViews (Views)

def Preserves (raw : Raw) (old new : Choices) : Prop :=
  (∀ fs, new fs → RelayContract.Bindable raw fs) ∧
    ∀ r, Views (Runs raw) new r → Views (Runs raw) old r

variable {raw : Raw} {old new : Choices}

theorem may_iff {xs : Choices} (ok : Supported raw xs) (r : RelayCalls.Result) :
    Views (Runs raw) xs r ↔ May raw xs r := by
  constructor
  · rintro ⟨s,h,exec⟩
    exact ⟨s,h,(runs_iff (ok s h)).mp exec⟩
  · rintro ⟨s,h,seen⟩
    exact ⟨s,h,(runs_iff (ok s h)).mpr seen⟩

theorem preserves_iff (left : Supported raw old) (right : Supported raw new) :
    Preserves raw old new ↔ Refines raw old new := by
  rw [refines_iff right]
  simp only [Preserves,may_iff left,may_iff right]

theorem placed_complete (left : Supported raw old) (right : Supported raw new) :
    ¬ Preserves raw old new ↔ ∃ k ∈ RelayContract.catalog, Loss raw old new k := by
  rw [preserves_iff left right,complete]

end AbiLean.RelayAlternatives
