/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededAgreement

/-!
# Binary binding and the ordered pair of observed returns

Define the observation relation without the inspector or the call-shape
test. A run supplies a FIFO traversal, first matching definitions, relocated
words and register states. The exit byte is a third, coarser observation.
-/
namespace AbiLean.NeededFiles
open GnuImage (Raw read)
open NeededMachine (Observation)
open NeededBinding NeededLink
open SysvBoundary (Slot)

inductive Event where
  | rejected (stage : Slot)
  | returned (first second status : Nat)
  deriving DecidableEq, Repr

def event : Reply → Event
  | .dependency _ => .rejected .dependency
  | .version _ => .rejected .versionAdmission
  | .symbol _ => .rejected .name
  | .returned _ _ o => .returned o.first o.second o.status

def Routing (i : Input) (ps : List Patch) : Prop :=
  AllFiles i.client i.catalog ∧ AllVersions i.client i.catalog ∧
  ∃ names, NeededGraph.Traversal (graph i.catalog) i.client.needed names ∧
    Plan (scope (chosen i.catalog names)) i.client.imports ps

/-- A concrete run of the instruction semantics with a relocated memory.
Only the selected GOT words are prescribed. No oracle supplies the two
field displacements or the expected register contents. -/
def Machine (i : Input) (a b : Patch) (u v : Mapped) (x y status : Nat) : Prop :=
  ∃ (bias : Biases) (w : DsoCall.Words) (di ax r12 : Nat) (r : NeededMachine.Regs),
    Placement a b u v bias ∧
    w a.request.got = some (address bias a.target) ∧
    w b.request.got = some (address bias b.target) ∧
    let start := NeededMachine.Cpu.live ⟨i.app.entry,di,ax,r12,none⟩
    let run := NeededMachine.run (read i.app) (read u.img) (read v.img)
      (bias a.target.owner) (bias b.target.owner) w
    run 11 start = some (.live r) ∧ r.r12 = x ∧ r.ax = y ∧ run 16 start = some (.exited status)

inductive Seen (raw : Raw) (fs : List File) : Event → Prop
  | rejected {i k} (input : Inputs raw fs i) (evidence : Failure i.client i.catalog k) :
      Seen raw fs (.rejected k)
  | returned {i a b u v x y status} (input : Inputs raw fs i) (route : Routing i [a,b])
      (left : DsoScope.First (isOwner a.target.owner) i.libs u)
      (right : DsoScope.First (isOwner b.target.owner) i.libs v)
      (ran : Machine i a b u v x y status) : Seen raw fs (.returned x y status)

variable {raw : Raw} {fs old : List File} {i : Input} {ps : List Patch}
  {a b : Patch} {o : Observation} {q : Reply} {e : Event}

theorem routing_iff : Routing i ps ↔ Ready i ps := by
  simp only [Routing,← NeededGraph.order_iff,exists_eq_left',Ready,loaded]

theorem observe (ok : inspect raw fs = some q) : Seen raw fs (event q) := by
  obtain ⟨i,valid,answer⟩ := Option.bind_eq_some.mp ok
  have h := unpack_iff.mp valid
  unfold evaluate at answer
  cases eq : link i.client i.catalog with
  | ready ps =>
    obtain ⟨j,hj,supported⟩ := domain_iff.mpr ⟨_,ok⟩
    cases Option.some.inj (valid.symm.trans (unpack_iff.mpr hj))
    obtain ⟨a,b,o,rfl,calls⟩ := supported ps (ready_iff.mp eq)
    have ret := evaluate_returned.mpr ⟨ready_iff.mp eq,calls⟩
    cases Option.some.inj (ret.symm.trans answer)
    obtain ⟨u,v,hu,hv,⟨bias,placement⟩,run⟩ := execute_calls h (ready_iff.mp eq) calls
    have exec := run bias placement (fun _ => none)
    exact .returned h (routing_iff.mpr (ready_iff.mp eq)) (owner_iff.mp hu.1) (owner_iff.mp hv.1)
      ⟨bias,_,0,0,0,_,placement,exec.slots.1,exec.slots.2,exec.returnedB 0 0 0,rfl,rfl,
        exec.exited 0 0 0⟩
  | dependency _ | version _ | symbol _ =>
    rw [eq] at answer
    cases answer
    exact .rejected h (failure_iff.mpr (by rw [eq]; rfl))

theorem seen_iff (ok : inspect raw fs = some q) :
    Seen raw fs e ↔ event q = e := by
  refine ⟨?_,fun eq => eq ▸ observe ok⟩
  intro h
  cases h with
  | @rejected input_i k input evidence =>
    have bad := failure_iff.mp evidence
    rw [inspect,unpack_iff.mpr input,Option.some_bind,evaluate] at ok
    cases eq : link input_i.client input_i.catalog with
    | ready _ => rw [eq] at bad; cases bad
    | _ =>
      rw [eq] at bad ok
      cases bad
      cases ok
      rfl
  | @returned i a b u v x y status input route left right ran =>
    have ready := routing_iff.mp route
    obtain ⟨j,hj,supported⟩ := domain_iff.mpr ⟨_,ok⟩
    cases Option.some.inj ((unpack_iff.mpr input).symm.trans (unpack_iff.mpr hj))
    obtain ⟨p,t,o,eq,calls⟩ := supported [a,b] ready
    cases eq
    cases Option.some.inj ((returned_iff.mpr ⟨i,input,ready,calls⟩).symm.trans ok)
    obtain ⟨u',v',l,r,shape,_⟩ := calls
    cases Option.some.inj ((owner_iff.mpr left).symm.trans (owner_iff.mpr l))
    cases Option.some.inj ((owner_iff.mpr right).symm.trans (owner_iff.mpr r))
    obtain ⟨bias,w,di,ax,r12,s,placed,wa,wb,reg,r12eq,axeq,exit⟩ := ran
    have exec := NeededMachine.execute (NeededMachine.check_iff.mpr shape) placed wa wb
    cases NeededMachine.Cpu.live.inj (Option.some.inj (reg.symm.trans (exec.returnedB di ax r12)))
    have stop := NeededMachine.Cpu.exited.inj (Option.some.inj (exit.symm.trans (exec.exited di ax r12)))
    rw [← r12eq,← axeq,stop]
    rfl

/-- The binary contract concerns resolution alone. -/
def Bindable (raw : Raw) (fs : List File) : Prop :=
  ∃ i, Inputs raw fs i ∧ Binds i.client i.catalog

theorem returned_binds (ok : inspect raw fs = some (.returned a b o)) :
    Bindable raw fs := by
  obtain ⟨i,input,ready,_⟩ := returned_iff.mp ok
  exact ⟨i,input,binding_iff.mpr ⟨[a,b],ready_iff.mpr ready⟩⟩

theorem binding_complete (valid : ∃ i, Inputs raw fs i) :
    ¬ Bindable raw fs ↔
      ∃ k ∈ mechanisms, Seen raw fs (.rejected k) ∧
        ∀ j, Seen raw fs (.rejected j) → j = k := by
  obtain ⟨i,hi⟩ := valid
  have unique {d} (hd : Inputs raw fs d) : d = i :=
    Option.some.inj ((unpack_iff.mpr hd).symm.trans (unpack_iff.mpr hi))
  constructor
  · intro lost
    obtain ⟨k,mem,cause,only⟩ := complete.mp (fun h => lost ⟨i,hi,h⟩)
    refine ⟨k,mem,.rejected hi cause,?_⟩
    intro j seen
    cases seen with
    | rejected hd failed =>
      cases unique hd
      exact only j failed
  · rintro ⟨k,_,seen,_⟩ ⟨d,hd,ok⟩
    cases seen with
    | rejected hv bad =>
      cases unique hd
      cases unique hv
      obtain ⟨ps,bound⟩ := binding_iff.mp ok
      have contradiction := failure_iff.mp bad
      rw [bound] at contradiction
      cases contradiction

/-- A behavioral contract at the two return sites. It requires a run and
preservation of both registers in every admissible run. -/
def Keeps (raw : Raw) (fs : List File) (x y : Nat) : Prop :=
  (∃ e, Seen raw fs e) ∧ ∀ e, Seen raw fs e → ∃ status, e = .returned x y status

theorem keeps_iff {x y : Nat} (ok : inspect raw fs = some q) :
    Keeps raw fs x y ↔ ∃ status, event q = .returned x y status := by
  constructor
  · exact fun h => h.2 _ (observe ok)
  · exact fun h => ⟨⟨_,observe ok⟩,fun _ seen => (seen_iff ok).mp seen ▸ h⟩

/-- First observable disagreement. The two return sites are separate
local witnesses for the result mechanism. -/
inductive Cause where
  | binding (stage : Slot)
  | first | second
  deriving DecidableEq, Repr

def catalog : List Cause := mechanisms.map Cause.binding ++ [.first,.second]

inductive Witness (raw : Raw) (fs : List File) (x y : Nat) : Cause → Prop
  | binding {i k} (input : Inputs raw fs i) (bad : Failure i.client i.catalog k) :
      Witness raw fs x y (.binding k)
  | first {a b s} (ran : Seen raw fs (.returned a b s)) (diff : a ≠ x) :
      Witness raw fs x y .first
  | second {b s} (ran : Seen raw fs (.returned x b s)) (diff : b ≠ y) :
      Witness raw fs x y .second

def diagnose (x y : Nat) : Event → Option Cause
  | .rejected k => some (.binding k)
  | .returned a b _ => if a ≠ x then some .first else if b ≠ y then some .second else none

variable {x y : Nat} {k : Cause}

theorem witness_iff (ok : inspect raw fs = some q) :
    Witness raw fs x y k ↔ diagnose x y (event q) = some k := by
  constructor
  · intro h
    cases h with
    | binding input bad => rw [(seen_iff ok).mp (.rejected input bad)]; rfl
    | first ran diff => simp only [(seen_iff ok).mp ran,diagnose,if_pos diff]
    | second ran diff => simp [(seen_iff ok).mp ran,diagnose,diff]
  · intro h
    have seen := observe ok
    cases eq : event q with
    | rejected stage =>
      rw [eq] at seen h
      cases h
      cases seen with
      | rejected input bad => exact .binding input bad
    | returned a b s =>
      rw [eq] at seen h
      by_cases same : a = x
      · subst a
        by_cases second : b = y
        · simp [diagnose,second] at h
        · simp [diagnose,second] at h
          exact h ▸ Witness.second seen second
      · simp [diagnose,same] at h
        exact h ▸ Witness.first seen same

theorem failure_iff (valid : Domain raw fs) :
    ¬ Keeps raw fs x y ↔
      ∃ k ∈ catalog, Witness raw fs x y k ∧ ∀ j, Witness raw fs x y j → j = k := by
  obtain ⟨q,ok⟩ := domain_iff.mp valid
  rw [keeps_iff ok]
  constructor
  · intro lost
    have cause : ∃ k ∈ catalog, diagnose x y (event q) = some k := by
      cases q with
      | dependency _ => exact ⟨.binding .dependency,by decide,rfl⟩
      | version _ => exact ⟨.binding .versionAdmission,by decide,rfl⟩
      | symbol _ => exact ⟨.binding .name,by decide,rfl⟩
      | returned a b o =>
        by_cases fst : o.first = x
        · have snd : o.second ≠ y := fun h => lost ⟨o.status,by simp [event,fst,h]⟩
          exact ⟨.second,by decide,by simp [event,diagnose,fst,snd]⟩
        · exact ⟨.first,by decide,by simp [event,diagnose,fst]⟩
    obtain ⟨k,mem,h⟩ := cause
    exact ⟨k,mem,(witness_iff ok).mpr h,fun j hj =>
      Option.some.inj (((witness_iff ok).mp hj).symm.trans h)⟩
  · rintro ⟨k,_,bad,_⟩ ⟨_,eq⟩
    have h := (witness_iff ok).mp bad
    simp [eq,diagnose] at h

theorem replacement_complete {s : Nat} (before : Domain raw old)
    (prior : Seen raw old (.returned x y s)) (valid : Domain raw fs) :
    Keeps raw old x y ∧ (¬ Keeps raw fs x y ↔
      ∃ k ∈ catalog, Witness raw fs x y k ∧ ∀ j, Witness raw fs x y j → j = k) := by
  obtain ⟨q,ok⟩ := domain_iff.mp before
  have keeps : Keeps raw old x y := (keeps_iff ok).mpr ⟨s,(seen_iff ok).mp prior⟩
  exact ⟨keeps,failure_iff valid⟩

end AbiLean.NeededFiles
