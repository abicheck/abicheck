/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayAgreement

/-!
# Binding and return-pair preservation on raw ELF inputs

The binary contract asks for every eager relocation to bind. The stronger
contract fixes two return values from one successful original deployment.
Each witness identifies the first failing stage or call site. The failing
object, symbol, graph path or returned word need not be unique.
-/
namespace AbiLean.RelayContract
open GnuImage (Raw)
open RelayFiles
open SysvBoundary (Slot)

def Bindable (raw : Raw) (fs : List File) : Prop :=
  ∃ i, Inputs raw fs i ∧ RelayLink.Binds i.world

def Keeps (raw : Raw) (fs : List File) (x y : Nat) : Prop :=
  Seen raw fs (.ran (.returned x y))

inductive Cause where
  | binding (k : Slot)
  | call (c : RelayCalls.Cause)
  deriving Repr, DecidableEq

def catalog : List Cause :=
  NeededLink.mechanisms.map Cause.binding ++ RelayCalls.catalog.map Cause.call

theorem catalog_size : catalog.length = 7 ∧ catalog.Nodup := by decide

/-- An execution witness need only reach the local discrepancy. In
particular, a change in the first word requires no evidence at site two. -/
inductive Witness (raw : Raw) (fs : List File) (x y : Nat) : Cause → Prop where
  | binding {i k} (input : Inputs raw fs i) (failed : RelayLink.Failure i.world k) :
      Witness raw fs x y (.binding k)
  | call {i m f a b c} (input : Inputs raw fs i) (bound : Resolved i m)
      (start : Start i m f a b) (localDiff : RelayCalls.Witness (step i f.ptr m) a b x y c) :
      Witness raw fs x y (.call c)

def classify (x y : Nat) : Event → Option Cause
  | .rejected k => some (.binding k)
  | .ran r => (RelayCalls.diagnose x y r).map .call

def diagnose (x y : Nat) (q : Reply) := classify x y (event q)

variable {raw : Raw} {fs old : List File} {x y : Nat} {q : Reply} {e : Event}
  {k : Slot} {c : Cause}

theorem Witness.mem (w : Witness raw fs x y c) : c ∈ catalog := by
  cases w with
  | binding _ failed => cases failed <;> decide
  | @call _ _ _ _ _ site _ _ _ _ => cases site <;> decide

theorem binding_witness :
    Witness raw fs x y (.binding k) ↔ Seen raw fs (.rejected k) := by
  constructor
  · rintro ⟨input,failed⟩
    exact .rejected input failed
  · rintro ⟨input,failed⟩
    exact .binding input failed

/-- Even if execution is unsupported, binding has a complete criterion
as soon as the file inventory satisfies the structural input profile. -/
theorem binding_complete (valid : ∃ i, Inputs raw fs i) :
    ¬ Bindable raw fs ↔
      ∃ k ∈ NeededLink.mechanisms, Seen raw fs (.rejected k) ∧
        ∀ j, Seen raw fs (.rejected j) → j = k := by
  obtain ⟨i,hi⟩ := valid
  have same {d} (hd : Inputs raw fs d) : d = i :=
    Option.some.inj ((parseApp_iff.mpr hd).symm.trans (parseApp_iff.mpr hi))
  constructor
  · intro lost
    obtain ⟨k,mem,bad,only⟩ := RelayLink.complete.mp (fun ok => lost ⟨i,hi,ok⟩)
    refine ⟨k,mem,.rejected hi bad,?_⟩
    intro j seen
    cases seen with
    | rejected hd fail =>
      cases same hd
      exact only j fail
  · rintro ⟨_,_,seen,_⟩ ⟨_,hd,ok⟩
    cases same hd
    cases seen with
    | rejected hv bad =>
      cases same hv
      obtain ⟨_,ready⟩ := (RelayLink.binding_iff hi.2.2.2.1).mp ok
      have fail := (RelayLink.failure_iff hi.2.2.2.1).mp bad
      rw [ready] at fail
      cases fail

theorem Keeps.bindable (kept : Keeps raw fs x y) : Bindable raw fs := by
  cases kept with
  | ran input bound _ _ => exact ⟨_,input,bound.1⟩

private theorem from_seen (seen : Seen raw fs e) (hit : classify x y e = some c) :
    Witness raw fs x y c := by
  cases seen with
  | rejected input failed =>
    cases hit
    exact .binding input failed
  | ran input bound start obs =>
    obtain ⟨_,diagnosis,rfl⟩ := Option.map_eq_some.mp hit
    exact .call input bound start ((RelayCalls.witness_iff obs).mpr diagnosis)

theorem witness_iff (ok : inspect raw fs = some q) :
    Witness raw fs x y c ↔ diagnose x y q = some c := by
  refine ⟨?_,from_seen (observe ok)⟩
  intro w
  cases w with
  | binding input failed =>
    rw [diagnose,(seen_iff ok).mp (.rejected input failed)]
    rfl
  | call input bound start diff =>
    obtain ⟨ps,ready,rfl⟩ := (resolved_iff input input.2.2.2.1).mp bound
    rw [inspect,parseApp_iff.mpr input,Option.some_bind,evaluate,ready] at ok
    obtain ⟨r,ran,rfl⟩ := Option.map_eq_some.mp ok
    have code := decode_iff.mpr ⟨start.1,start.2.1⟩
    simp [execute,code,start.2.2.1,start.2.2.2] at ran
    have hit := (RelayCalls.witness_iff (RelayCalls.calls_sound ran)).mp diff
    simp [diagnose,event,classify,hit]

theorem keeps_iff (ok : inspect raw fs = some q) :
    Keeps raw fs x y ↔ diagnose x y q = none := by
  rw [Keeps,seen_iff ok,diagnose]
  cases event q <;> simp [classify,RelayCalls.diagnose_none_iff]

/-- Sufficiency does not require a supported suffix. Any preserved pair
would itself give an observation and hence a complete inspection. -/
theorem Witness.sufficient (w : Witness raw fs x y c) : ¬ Keeps raw fs x y := by
  intro kept
  have dom := all_inputs.mpr ⟨_,kept⟩
  obtain ⟨_,ok⟩ := domain_iff.mp dom
  cases ((keeps_iff ok).mp kept).symm.trans ((witness_iff ok).mp w)

theorem Witness.unique {d : Cause} (dom : Domain raw fs)
    (left : Witness raw fs x y c) (right : Witness raw fs x y d) : c = d := by
  obtain ⟨_,ok⟩ := domain_iff.mp dom
  exact Option.some.inj (((witness_iff ok).mp left).symm.trans ((witness_iff ok).mp right))

theorem failure_iff (dom : Domain raw fs) :
    ¬ Keeps raw fs x y ↔
      ∃ c ∈ catalog, Witness raw fs x y c ∧ ∀ d, Witness raw fs x y d → d = c := by
  constructor
  · intro bad
    obtain ⟨q,ok⟩ := domain_iff.mp dom
    cases hit : diagnose x y q with
    | none => exact False.elim (bad ((keeps_iff ok).mpr hit))
    | some c =>
      have w := (witness_iff ok).mpr hit
      exact ⟨c,w.mem,w,fun _ other => Witness.unique dom other w⟩
  · rintro ⟨_,_,w,_⟩
    exact w.sufficient

/-- Successful binding plus a behavioral loss singles out one of four
call-site discrepancies. A binding failure cannot witness this case. -/
theorem behavior_complete (dom : Domain raw fs) :
    Bindable raw fs ∧ ¬ Keeps raw fs x y ↔
      ∃ c ∈ RelayCalls.catalog, Witness raw fs x y (.call c) ∧
        ∀ d, Witness raw fs x y (.call d) → d = c := by
  constructor
  · rintro ⟨bound,bad⟩
    obtain ⟨c,mem,w,only⟩ := (failure_iff dom).mp bad
    cases c with
    | binding k =>
      obtain ⟨i,input,ok⟩ := bound
      cases w with
      | binding other failed =>
        cases Option.some.inj ((parseApp_iff.mpr input).symm.trans (parseApp_iff.mpr other))
        obtain ⟨_,ready⟩ := (RelayLink.binding_iff input.2.2.2.1).mp ok
        have h := (RelayLink.failure_iff input.2.2.2.1).mp failed
        rw [ready] at h
        cases h
    | call c => exact ⟨c,by cases c <;> decide,w,fun _ h => Cause.call.inj (only _ h)⟩
  · rintro ⟨_,_,w,_⟩
    refine ⟨?_,w.sufficient⟩
    cases w with
    | call input bound _ _ => exact ⟨_,input,bound.1⟩

theorem replacement_complete (prior : Seen raw old (.ran (.returned x y))) (dom : Domain raw fs) :
    Keeps raw old x y ∧ (¬ Keeps raw fs x y ↔
      ∃ c ∈ catalog, Witness raw fs x y c ∧ ∀ d, Witness raw fs x y d → d = c) :=
  ⟨prior,failure_iff dom⟩

end AbiLean.RelayContract
