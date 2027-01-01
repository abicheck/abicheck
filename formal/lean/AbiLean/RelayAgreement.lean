/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelaySemantics

/-!
# Domain and exact observations

The static obligations on a successful link cover every reachable
forwarder, with the second site conditional on a first return. A loop
satisfies them even though no reader is reached. A disconnected function
can be unrecognized. Its eager relocation obligations still apply.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw)
open NeededBinding (Target)
open RelayLink RelayPatch RelayWalk
open RelayCalls (Observed Result)

def Supported (i : Input) (m : Store) : Prop :=
  ∃ f a b, Start i m f a b ∧
    Defined (step i f.ptr m) a ∧
    ∀ x, Terminates (step i f.ptr m) a x → Defined (step i f.ptr m) b

def Domain (raw : Raw) (fs : List File) : Prop :=
  ∃ i, Inputs raw fs i ∧ ∀ m, Resolved i m → Supported i m

inductive Seen (raw : Raw) (fs : List File) : Event → Prop
  | rejected {i k} (input : Inputs raw fs i) (failed : Failure i.world k) :
      Seen raw fs (.rejected k)
  | ran {i m f a b r} (input : Inputs raw fs i) (bound : Resolved i m)
      (start : Start i m f a b) (obs : Observed (step i f.ptr m) a b r) :
      Seen raw fs (.ran r)

variable {raw : Raw} {fs : List File} {i : Input} {m : Store} {f : Frame}
  {a b : Target} {r : Result} {q : Reply} {e : Event} {ps : List Write}

theorem execute_iff (bound : Resolved i m) :
    execute i m = some r ↔
      ∃ f a b, Start i m f a b ∧ Observed (step i f.ptr m) a b r := by
  constructor
  · intro ok
    obtain ⟨f,code,rest⟩ := Option.bind_eq_some.mp ok
    obtain ⟨a,ha,rest⟩ := Option.bind_eq_some.mp rest
    obtain ⟨b,hb,calls⟩ := Option.bind_eq_some.mp rest
    obtain ⟨imports,shape⟩ := decode_iff.mp code
    exact ⟨f,a,b,⟨imports,shape,ha,hb⟩,RelayCalls.calls_sound calls⟩
  · rintro ⟨f,a,b,⟨imports,shape,ha,hb⟩,obs⟩
    have sa := scope_of_start (ptr := f.ptr) bound (bound.target ha)
    have sb := scope_of_start (ptr := f.ptr) bound (bound.target hb)
    have code := decode_iff.mpr ⟨imports,shape⟩
    simp [execute,code,ha,hb,(RelayCalls.calls_iff sa sb).mpr obs]

theorem supported_iff (bound : Resolved i m) :
    Supported i m ↔ ∃ r, execute i m = some r := by
  constructor
  · rintro ⟨f,a,b,start,first,second⟩
    have sa := scope_of_start (ptr := f.ptr) bound (bound.target start.2.2.1)
    have sb := scope_of_start (ptr := f.ptr) bound (bound.target start.2.2.2)
    obtain ⟨out,ok⟩ := RelayWalk.domain_iff.mpr ⟨sa,first⟩
    cases out with
    | diverges => exact ⟨_,(execute_iff bound).mpr ⟨_,_,_,start,.cycleFirst (diverges_sound ok)⟩⟩
    | done x =>
      have done := done_sound ok
      obtain ⟨out,h⟩ := RelayWalk.domain_iff.mpr ⟨sb,second x done⟩
      cases out with
      | diverges => exact ⟨_,(execute_iff bound).mpr ⟨_,_,_,start,.cycleSecond done (diverges_sound h)⟩⟩
      | done _ => exact ⟨_,(execute_iff bound).mpr ⟨_,_,_,start,.returned done (done_sound h)⟩⟩
  · rintro ⟨r,ok⟩
    obtain ⟨f,a,b,start,obs⟩ := (execute_iff bound).mp ok
    refine ⟨f,a,b,start,?_⟩
    cases obs with
    | cycleFirst inf => exact ⟨inf.defined,fun _ fin => (fin.not_infinite inf).elim⟩
    | cycleSecond fin inf => exact ⟨fin.defined,fun _ _ => inf.defined⟩
    | returned x y => exact ⟨x.defined,fun _ _ => y.defined⟩

theorem domain_iff : Domain raw fs ↔ ∃ q, inspect raw fs = some q := by
  constructor
  · rintro ⟨i,input,dom⟩
    rw [inspect,parseApp_iff.mpr input,Option.some_bind,evaluate]
    cases ok : link i.world i.schedule with
    | ready ps =>
      have bound := resolved input input.2.2.2.1 ok
      obtain ⟨r,ran⟩ := (supported_iff bound).mp (dom _ bound)
      exact ⟨.ran ps r,by simp [finish,ran]⟩
    | _ => exact ⟨_,rfl⟩
  · rintro ⟨q,h⟩
    obtain ⟨i,parsed,ok⟩ := Option.bind_eq_some.mp h
    have input := parseApp_iff.mp parsed
    refine ⟨i,input,?_⟩
    intro m bound
    obtain ⟨ps,ready,rfl⟩ := (resolved_iff input input.2.2.2.1).mp bound
    rw [evaluate,ready] at ok
    obtain ⟨r,ran,_⟩ := Option.map_eq_some.mp ok
    exact (supported_iff bound).mpr ⟨r,ran⟩

theorem ran_iff : inspect raw fs = some (.ran ps r) ↔
    ∃ i, Inputs raw fs i ∧ link i.world i.schedule = .ready ps ∧
      ∃ f a b, Start i (store ps) f a b ∧ Observed (step i f.ptr (store ps)) a b r := by
  constructor
  · intro ok
    obtain ⟨i,parsed,h⟩ := Option.bind_eq_some.mp ok
    have input := parseApp_iff.mp parsed
    cases eq : link i.world i.schedule with
    | ready qs =>
      rw [evaluate,eq] at h
      obtain ⟨_,ran,he⟩ := Option.map_eq_some.mp h
      cases he
      exact ⟨i,input,eq,(execute_iff (resolved input input.2.2.2.1 eq)).mp ran⟩
    | _ => rw [evaluate,eq] at h; cases h
  · rintro ⟨i,input,ready,h⟩
    have ran := (execute_iff (resolved input input.2.2.2.1 ready)).mpr h
    simp [inspect,parseApp_iff.mpr input,evaluate,ready,finish,ran]

theorem observe (ok : inspect raw fs = some q) : Seen raw fs (event q) := by
  obtain ⟨i,parsed,h⟩ := Option.bind_eq_some.mp ok
  have input := parseApp_iff.mp parsed
  cases eq : link i.world i.schedule with
  | ready ps =>
    rw [evaluate,eq] at h
    obtain ⟨r,ran,rfl⟩ := Option.map_eq_some.mp h
    have bound := resolved input input.2.2.2.1 eq
    obtain ⟨f,a,b,start,obs⟩ := (execute_iff bound).mp ran
    exact .ran input bound start obs
  | dependency _ | version _ | symbol _ _ =>
    rw [evaluate,eq] at h
    cases h
    exact .rejected input ((failure_iff input.2.2.2.1).mpr (by rw [eq]; rfl))

theorem seen_iff (ok : inspect raw fs = some q) : Seen raw fs e ↔ event q = e := by
  refine ⟨?_,fun eq => eq ▸ observe ok⟩
  intro h
  cases h with
  | @rejected i k input bad =>
    have stage := (failure_iff input.2.2.2.1).mp bad
    rw [inspect,parseApp_iff.mpr input,Option.some_bind,evaluate] at ok
    cases eq : link i.world i.schedule with
    | ready _ => rw [eq] at stage; cases stage
    | _ =>
      rw [eq] at stage ok
      cases stage
      cases ok
      rfl
  | ran input bound start obs =>
    obtain ⟨ps,ready,rfl⟩ := (resolved_iff input input.2.2.2.1).mp bound
    have hit := ran_iff.mpr ⟨_,input,ready,_,_,_,start,obs⟩
    cases Option.some.inj (hit.symm.trans ok)
    rfl

theorem all_inputs : Domain raw fs ↔ ∃ e, Seen raw fs e := by
  constructor
  · intro dom
    obtain ⟨q,h⟩ := domain_iff.mp dom
    exact ⟨_,observe h⟩
  · rintro ⟨_,seen⟩
    cases seen with
    | rejected input bad =>
      refine ⟨_,input,?_⟩
      intro _ bound
      obtain ⟨_,ok⟩ := (binding_iff input.2.2.2.1).mp bound.1
      have h := (failure_iff input.2.2.2.1).mp bad
      rw [ok] at h
      cases h
    | ran input bound start obs =>
      obtain ⟨_,ready,rfl⟩ := (resolved_iff input input.2.2.2.1).mp bound
      exact domain_iff.mpr ⟨_,ran_iff.mpr ⟨_,input,ready,_,_,_,start,obs⟩⟩

end AbiLean.RelayFiles
