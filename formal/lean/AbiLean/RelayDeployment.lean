/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayReflection
import AbiLean.RelayBounds
import AbiLean.RelayCover

/-!
# A replacement contract on placed instruction executions

A deployment picks any admissible placement and permutation of the
reachable DSOs. Its writes must satisfy per-request lookup in the global
scope. The execution observation uses only the absolute instruction
machine, with no walk, cycle detector, or inspector in its definition.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw)
open NeededBinding (Biases)
open RelayLink (Schedule ScheduleOK Versions link ready_iff)
open RelayPatch (Plan Write)
open RelayCalls (Result)

def RunsAt (i : Input) (s : Schedule) (bias : Biases) (r : Result) : Prop :=
  NeededLink.AllFiles i.world.app i.world.libs ∧ Versions i.world ∧
  ∃ ps ptr, Plan i.world.targets (i.world.requests s) ps ∧ Executed i ps bias ptr r

def Runs (raw : Raw) (fs : List File) (r : Result) : Prop :=
  ∃ i s bias, Inputs raw fs i ∧ ScheduleOK i.world s ∧ RelayAddress.Admissible i.world.names bias ∧
    RunsAt i s bias r

def Physical (raw : Raw) (fs : List File) : Event → Prop
  | .rejected k => ∃ i, Inputs raw fs i ∧ RelayLink.Failure i.world k
  | .ran r => Runs raw fs r

variable {raw : Raw} {fs old : List File} {i : Input} {s : Schedule} {bias : Biases}
  {r : Result} {e : Event} {x y : Nat}

theorem runs_at_iff (dom : Domain raw fs) (input : Inputs raw fs i)
    (sched : ScheduleOK i.world s) (placed : RelayAddress.Admissible i.world.names bias) :
    RunsAt i s bias r ↔ Seen raw fs (.ran r) := by
  constructor
  · rintro ⟨files,versions,ps,ptr,plan,exec⟩
    have ready := ready_iff.mpr ⟨files,versions,plan⟩
    obtain ⟨qs,ok,eq⟩ := physical_reorder input sched input.2.2.2.1 ready placed
    have same : relocated i ps bias = relocated i qs bias := eq _
    unfold Executed at exec
    rw [same] at exec
    exact observe ((execution_iff dom).mpr ⟨_,_,_,⟨input,ok,placed⟩,exec⟩)
  · intro seen
    cases seen with
    | ran other bound start obs =>
      cases Option.some.inj ((parseApp_iff.mpr input).symm.trans (parseApp_iff.mpr other))
      obtain ⟨ps,ready,rfl⟩ := (resolved_iff input input.2.2.2.1).mp bound
      have hit := ran_iff.mpr ⟨_,input,ready,_,_,_,start,obs⟩
      obtain ⟨j,f,parsed,_,all⟩ := execution_reorder hit
      cases Option.some.inj ((parseApp_iff.mpr input).symm.trans (parseApp_iff.mpr parsed))
      obtain ⟨qs,ok,_,exec⟩ := all bias placed s sched
      obtain ⟨files,versions,plan⟩ := ready_iff.mp ok
      exact ⟨files,versions,_,_,plan,exec⟩

theorem runs_iff (dom : Domain raw fs) :
    Runs raw fs r ↔ Seen raw fs (.ran r) := by
  constructor
  · rintro ⟨_,_,_,input,sched,placed,exec⟩
    exact (runs_at_iff dom input sched placed).mp exec
  · intro seen
    obtain ⟨i,input,p⟩ := dom
    have placed := RelayAddress.packed_admissible input.2.2.2.2.2.2
    exact ⟨_,_,_,input,input.2.2.2.1,placed,
      (runs_at_iff ⟨i,input,p⟩ input input.2.2.2.1 placed).mpr seen⟩

theorem physical_iff (dom : Domain raw fs) :
    Physical raw fs e ↔ Seen raw fs e := by
  cases e with
  | ran => exact runs_iff dom
  | rejected =>
    constructor
    · rintro ⟨_,input,failed⟩
      exact .rejected input failed
    · rintro ⟨input,failed⟩
      exact ⟨_,input,failed⟩

theorem physical_inspection (dom : Domain raw fs) :
    Physical raw fs e ↔ ∃ q, inspect raw fs = some q ∧ event q = e := by
  rw [physical_iff dom]
  constructor
  · intro seen
    obtain ⟨q,h⟩ := domain_iff.mp dom
    exact ⟨q,h,(seen_iff h).mp seen⟩
  · rintro ⟨_,ok,rfl⟩
    exact observe ok

/-- For supported artifacts a missing previous pair in the placed machine
has a necessary and sufficient local witness, unique up to its category. -/
theorem replacement (before : Domain raw old) (prior : Runs raw old (.returned x y))
    (after : Domain raw fs) :
    RelayContract.Keeps raw old x y ∧ (¬ Runs raw fs (.returned x y) ↔
      ∃ c ∈ RelayContract.catalog, RelayContract.Witness raw fs x y c ∧
        ∀ d, RelayContract.Witness raw fs x y d → d = c) := by
  rw [runs_iff after]
  exact RelayContract.replacement_complete ((runs_iff before).mp prior) after

theorem physical_cover (dom : Domain raw fs) (run : Physical raw fs e) :
    e ∈ cover raw := covers ((physical_iff dom).mp run)

end AbiLean.RelayFiles
