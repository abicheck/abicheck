/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayExecution
import AbiLean.RelayClient
import AbiLean.RelayContract

/-!
# Reflection of machine observations for supported images

An exit determines its instruction count, even when two return pairs
encode the same exit byte. The registers five instructions before exit
recover the pair. On an infinite run the persistent saved PC distinguishes
the two calls and R12 retains the first result on the second call.
-/
namespace AbiLean.RelayCPU
open GnuImage (Image)
open DsoCall (Words)
open NeededMachine (Cpu)
variable {app : Image} {words : Words} {body : Body} {s : Cpu} {n m x y : Nat}

private theorem last_step (h : run app words body n s = some (.exited x))
    (k : Nat) : run app words body (n+(k+1)) s = none := by
  rw [run_add h]
  induction k with
  | zero => rfl
  | succ k ih => rw [run,ih]; rfl

theorem exit_unique (p : run app words body n s = some (.exited x))
    (q : run app words body m s = some (.exited y)) : n = m ∧ x = y := by
  have le {i j a b} (ha : run app words body i s = some (.exited a))
      (hb : run app words body j s = some (.exited b)) : j ≤ i := by
    apply Classical.byContradiction
    intro h
    rw [show j = i+((j-i-1)+1) by omega,last_step ha] at hb
    cases hb
  have h := Nat.le_antisymm (le q p) (le p q)
  subst m
  cases Option.some.inj (p.symm.trans q)
  exact ⟨rfl,rfl⟩

theorem Forever.unique {p q a b c d : Nat}
    (h : Forever app words body s p a c) (k : Forever app words body s q b d) :
    a = b ∧ c = d := by
  obtain ⟨n,first⟩ := h
  obtain ⟨m,second⟩ := k
  obtain ⟨_,left,_,_,_,r1,s1⟩ := first m
  obtain ⟨_,right,_,_,_,r2,s2⟩ := second n
  rw [Nat.add_comm m n] at right
  cases Option.some.inj (left.symm.trans right)
  exact ⟨r1.symm.trans r2,Option.some.inj (s1.symm.trans s2)⟩

end AbiLean.RelayCPU

namespace AbiLean.RelayFiles
open GnuImage (Raw)
open NeededBinding (Biases)
open RelayPatch (Write)
open RelayLink (link store)
open RelayCalls (Result)
open RelayCPU (Forever exit_unique)

variable {raw : Raw} {fs : List File} {i : Input} {ps : List Write} {bias : Biases}
  {ptr ptr' : Nat} {r r' : Result}

theorem Executed.exit_iff (exec : Executed i ps bias ptr r) (di ax r12 z : Nat) :
    r.exitCode = some z ↔
      ∃ n, machine i ps bias n (.live ⟨i.app.entry,di,ax,r12,none⟩) = some (.exited z) := by
  constructor
  · intro code
    have obs := exec di ax r12
    cases r with
    | cycleFirst | cycleSecond => cases code
    | returned x y =>
      cases code
      obtain ⟨_,_,_,_,stop⟩ := obs
      exact ⟨_,stop⟩
  · rintro ⟨n,stop⟩
    cases h : r.exitCode with
    | none =>
      obtain ⟨_,live⟩ := (exec.diverges_iff di ax r12).mp h n
      cases Option.some.inj (stop.symm.trans live)
    | some w =>
      have obs := exec di ax r12
      cases r with
      | cycleFirst | cycleSecond => cases h
      | returned x y =>
        obtain ⟨_,_,_,_,exit⟩ := obs
        cases h
        exact congrArg some (exit_unique exit stop).2

theorem Executed.unique (left : Executed i ps bias ptr r)
    (right : Executed i ps bias ptr' r') : r = r' := by
  have eq := (left.diverges_iff 0 0 0).trans (right.diverges_iff 0 0 0).symm
  have a := left 0 0 0
  have b := right 0 0 0
  cases r <;> cases r' <;> try simp [Result.exitCode] at eq
  · rfl
  · have h := (Forever.unique a b.2).2
    omega
  · have h := (Forever.unique a.2 b).2
    omega
  · exact congrArg _ (Forever.unique a.2 b.2).1
  · obtain ⟨n,k,_,hit,stop⟩ := a
    obtain ⟨m,j,_,hit',stop'⟩ := b
    have time := Nat.add_right_cancel (exit_unique stop stop').1
    rw [time] at hit
    cases Option.some.inj (hit.symm.trans hit')
    rfl

/-- The reverse direction requires structural support, independently of
the observed value. There is no premise about the inspector's answer. -/
theorem execution_iff (dom : Domain raw fs) :
    inspect raw fs = some (.ran ps r) ↔
    ∃ i bias ptr, Loaded raw fs i ps bias ∧ Executed i ps bias ptr r := by
  constructor
  · intro ok
    obtain ⟨i,f,_,_,input,ready,_,_,_,bias,placed,exec⟩ := files_to_execution ok
    exact ⟨i,bias,f.ptr,⟨input,ready,placed⟩,exec⟩
  · rintro ⟨i,bias,ptr,loaded,exec⟩
    obtain ⟨j,input,h⟩ := dom
    cases Option.some.inj ((parseApp_iff.mpr loaded.input).symm.trans (parseApp_iff.mpr input))
    have bound := resolved loaded.input loaded.input.2.2.2.1 loaded.ready
    obtain ⟨out,run⟩ := (supported_iff bound).mp (h _ bound)
    obtain ⟨f,a,b,start,obs⟩ := (execute_iff bound).mp run
    cases (loaded.executes start obs).unique exec
    exact ran_iff.mpr ⟨_,loaded.input,loaded.ready,_,_,_,start,obs⟩

/-- Reordering relocations cannot change the complete instruction run
at fixed load addresses. The compressed client agrees on the same result. -/
theorem execution_reorder (ok : inspect raw fs = some (.ran ps r)) :
    ∃ i, ∃ f : Frame, Inputs raw fs i ∧
      ClientExecution i.app f.ptr (store ps) (step i f.ptr (store ps)) r ∧
      ∀ bias, RelayAddress.Admissible i.world.names bias →
      ∀ z, RelayLink.ScheduleOK i.world z →
      ∃ qs, link i.world z = .ready qs ∧ machine i qs bias = machine i ps bias ∧
        Executed i qs bias f.ptr r := by
  obtain ⟨i,f,_,_,input,ready,start,obs,all,_⟩ := files_to_execution ok
  refine ⟨i,f,input,execute_client start.2.1 start.2.2.1 start.2.2.2 obs,?_⟩
  intro bias placed z sched
  obtain ⟨qs,ok',eq⟩ := physical_reorder input input.2.2.2.1 sched ready placed
  have same : relocated i qs bias = relocated i ps bias := (eq _).symm
  refine ⟨qs,ok',?_,?_⟩
  · unfold machine
    rw [same]
  · unfold Executed
    rw [same]
    exact all bias placed

end AbiLean.RelayFiles
