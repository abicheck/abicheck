/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Open file descriptions over a changing namespace

A path selects an object key. Acquisition creates an open description
with a fresh identifier, even on a previously used descriptor number.
Duplication shares the description, while a hard link shares the object.
Only an unused destination is accepted for alias and dup. Calls are
serial, with no byte mutations or implicit closes in this fragment.
-/
namespace AbiLean.LifetimeHandles

structure Ref where
  id : Nat
  key : Nat
  deriving Repr, DecidableEq

structure State where
  paths : Nat → Option Nat
  fds : Nat → Option Ref
  fresh : Nat

def empty : State := ⟨fun _ => none,fun _ => none,0⟩

inductive Action where
  | publish (path key : Nat)
  | alias (src dst : Nat)
  | unlink (path : Nat)
  | acquire (path fd : Nat)
  | dup (src dst : Nat)
  | close (fd : Nat)
  deriving Repr, DecidableEq

def put {α : Type} (table : Nat → α) (index : Nat) (value : α) : Nat → α :=
  fun j => if j = index then value else table j

def step (s : State) : Action → Option State
  | .publish path key => some {s with paths := put s.paths path (some key)}
  | .alias src dst => do
    let key ← s.paths src
    if (s.paths dst).isNone then some {s with paths := put s.paths dst (some key)}
    else none
  | .unlink path =>
    if (s.paths path).isSome then some {s with paths := put s.paths path none}
    else none
  | .acquire path fd => do
    let key ← s.paths path
    if (s.fds fd).isNone then
      some {s with fds := put s.fds fd (some ⟨s.fresh,key⟩), fresh := s.fresh+1}
    else none
  | .dup src dst => do
    let ref ← s.fds src
    if (s.fds dst).isNone then some {s with fds := put s.fds dst (some ref)}
    else none
  | .close fd =>
    if (s.fds fd).isSome then some {s with fds := put s.fds fd none}
    else none

def run (s : State) : List Action → Option State
  | [] => some s
  | a :: rest => (step s a).bind fun t => run t rest

/-- Transition rules expose the path or descriptor that was looked up.
A failed lookup or an occupied destination has no derivation. -/
inductive Step (s : State) : Action → State → Prop
  | publish (path key : Nat) :
      Step s (.publish path key) {s with paths := put s.paths path (some key)}
  | alias {src dst key : Nat} (hit : s.paths src = some key) (free : s.paths dst = none) :
      Step s (.alias src dst) {s with paths := put s.paths dst (some key)}
  | unlink {path key : Nat} (hit : s.paths path = some key) :
      Step s (.unlink path) {s with paths := put s.paths path none}
  | acquire {path fd key : Nat} (hit : s.paths path = some key) (free : s.fds fd = none) :
      Step s (.acquire path fd)
        {s with fds := put s.fds fd (some ⟨s.fresh,key⟩), fresh := s.fresh+1}
  | dup {src dst : Nat} {ref : Ref} (hit : s.fds src = some ref) (free : s.fds dst = none) :
      Step s (.dup src dst) {s with fds := put s.fds dst (some ref)}
  | close {fd : Nat} {ref : Ref} (hit : s.fds fd = some ref) :
      Step s (.close fd) {s with fds := put s.fds fd none}

inductive Run : State → List Action → State → Prop
  | nil (s : State) : Run s [] s
  | cons {s t u : State} {a : Action} {rest : List Action}
      (one : Step s a t) (tail : Run t rest u) : Run s (a :: rest) u

variable {s t u : State} {a : Action} {xs ys : List Action}
  {path fd src dst key : Nat} {ref : Ref}

theorem step_iff : step s a = some t ↔ Step s a t := by
  constructor
  · cases a with
    | publish => intro ok; cases ok; exact .publish _ _
    | alias fromPath toPath =>
      cases hit : s.paths fromPath <;> cases free : s.paths toPath <;>
        simp [step,hit,free] <;> rintro rfl
      exact .alias hit free
    | unlink path =>
      cases hit : s.paths path <;> simp [step,hit] <;> rintro rfl
      exact .unlink hit
    | acquire path fd =>
      cases hit : s.paths path <;> cases free : s.fds fd <;>
        simp [step,hit,free] <;> rintro rfl
      exact .acquire hit free
    | dup src dst =>
      cases hit : s.fds src <;> cases free : s.fds dst <;>
        simp [step,hit,free] <;> rintro rfl
      exact .dup hit free
    | close fd =>
      cases hit : s.fds fd <;> simp [step,hit] <;> rintro rfl
      exact .close hit
  · intro rule
    cases rule <;> simp_all [step]

theorem run_iff : run s xs = some t ↔ Run s xs t := by
  constructor
  · induction xs generalizing s with
    | nil => intro ok; cases ok; exact .nil _
    | cons a xs ih =>
      intro ok
      obtain ⟨_,one,tail⟩ := Option.bind_eq_some.mp ok
      exact .cons (step_iff.mp one) (ih tail)
  · intro history
    induction history with
    | nil => rfl
    | cons one _ ih => rw [run,step_iff.mpr one]; exact ih

theorem Step.unique (one : Step s a t) (other : Step s a u) : t = u :=
  Option.some.inj ((step_iff.mpr one).symm.trans (step_iff.mpr other))

theorem Run.unique (left : Run s xs t) (right : Run s xs u) : t = u :=
  Option.some.inj ((run_iff.mpr left).symm.trans (run_iff.mpr right))

theorem Run.append (first : Run s xs t) (last : Run t ys u) : Run s (xs ++ ys) u := by
  induction first with
  | nil => exact last
  | cons step _ ih => exact .cons step (ih last)

theorem Step.preserve (one : Step s a t) (live : s.fds fd = some ref)
    (held : a ≠ .close fd) : t.fds fd = some ref := by
  cases one with
  | acquire _ free | dup _ free =>
    have ne : ∀ j, s.fds j = none → fd ≠ j :=
      fun _ miss eq => by subst fd; rw [miss] at live; contradiction
    simp [put,ne _ free,live]
  | close => simp only [ne_eq,Action.close.injEq] at held; simp [put,Ne.symm held,live]
  | _ => exact live

/-- Closing another descriptor, including a duplicate, cannot change
the held description. Publishing and unlinking also leave it intact. -/
theorem Run.preserve (history : Run s xs t) (live : s.fds fd = some ref)
    (held : .close fd ∉ xs) : t.fds fd = some ref := by
  induction history with
  | nil => exact live
  | cons one _ ih =>
    rw [List.mem_cons,not_or] at held
    exact ih (one.preserve live (Ne.symm held.1)) held.2

def changes (path : Nat) : Action → Bool
  | .publish p _ | .alias _ p | .unlink p => path == p
  | _ => false

theorem Run.path_unchanged (history : Run s xs t) (quiet : ∀ a ∈ xs, changes path a = false) :
    t.paths path = s.paths path := by
  induction history with
  | nil => rfl
  | cons one _ ih =>
    obtain ⟨no,rest⟩ := List.forall_mem_cons.mp quiet
    rw [ih rest]
    cases one <;> first | rfl | simp [changes] at no; simp [put,no]

theorem Step.hard_link (one : Step s (.alias src dst) t) :
    ∃ key, s.paths src = some key ∧ s.paths dst = none ∧
      t.paths src = some key ∧ t.paths dst = some key := by
  cases one with
  | alias hit free =>
    have ne : src ≠ dst := by rintro rfl; rw [free] at hit; contradiction
    exact ⟨_,hit,free,by simp [put,ne,hit],by simp [put]⟩

theorem Step.duplicated (one : Step s (.dup src dst) t) :
    ∃ ref, s.fds src = some ref ∧ s.fds dst = none ∧
      t.fds src = some ref ∧ t.fds dst = some ref := by
  cases one with
  | dup hit free =>
    have ne : src ≠ dst := by rintro rfl; rw [free] at hit; contradiction
    exact ⟨_,hit,free,by simp [put,ne,hit],by simp [put]⟩

theorem Step.opened (one : Step s (.acquire path fd) t) :
    ∃ key, s.paths path = some key ∧ s.fds fd = none ∧
      t.fds fd = some ⟨s.fresh,key⟩ := by
  cases one with
  | acquire hit free => exact ⟨_,hit,free,by simp [put]⟩

def increment : Action → Nat
  | .acquire .. => 1
  | _ => 0

def opens (xs : List Action) := (xs.map increment).sum

theorem Step.account (one : Step s a t) : t.fresh = s.fresh + increment a := by
  cases one <;> rfl

theorem Run.account (history : Run s xs t) : t.fresh = s.fresh + opens xs := by
  induction history with
  | nil => rfl
  | cons one _ ih => rw [ih,one.account,Nat.add_assoc]; simp [opens]

theorem Run.monotone (history : Run s xs t) : s.fresh ≤ t.fresh :=
  history.account.symm ▸ Nat.le_add_right _ _

def Live (s : State) (ref : Ref) : Prop := ∃ fd, s.fds fd = some ref

structure Valid (s : State) : Prop where
  bound : ∀ {r}, Live s r → r.id < s.fresh
  unique : ∀ {r q}, Live s r → Live s q → r.id = q.id → r = q

theorem empty_valid : Valid empty := by
  constructor <;> simp [Live,empty]

private theorem Step.source (one : Step s a t) (alive : Live t ref) :
    Live s ref ∨ (ref.id = s.fresh ∧ ∃ p d, a = .acquire p d ∧ s.paths p = some ref.key) := by
  obtain ⟨fd,hit⟩ := alive
  cases one with
  | @acquire p d k name free =>
    by_cases eq : fd = d
    · simp [put,eq] at hit
      subst ref
      exact .inr ⟨rfl,p,d,rfl,name⟩
    · exact .inl ⟨fd,by simpa [put,eq] using hit⟩
  | @dup src dst r h free =>
    by_cases eq : fd = dst
    · simp [put,eq] at hit
      exact .inl ⟨src,hit ▸ h⟩
    · exact .inl ⟨fd,by simpa [put,eq] using hit⟩
  | @close d r h =>
    by_cases eq : fd = d
    · simp [put,eq] at hit
    · exact .inl ⟨fd,by simpa [put,eq] using hit⟩
  | _ => exact .inl ⟨fd,hit⟩

theorem Step.valid (one : Step s a t) (ok : Valid s) : Valid t := by
  constructor
  · intro r live
    rw [one.account]
    rcases one.source live with old | ⟨num,_,_,rfl,_⟩
    · exact Nat.lt_of_lt_of_le (ok.bound old) (Nat.le_add_right _ _)
    · rw [num]; exact Nat.lt_succ_self _
  · intro r q l h same
    rcases one.source l with old | ⟨x,p,d,first,lk⟩ <;>
      rcases one.source h with prev | ⟨y,p',d',second,rk⟩
    · exact ok.unique old prev same
    · have := ok.bound old; omega
    · have := ok.bound prev; omega
    · cases first.symm.trans second
      have keys := Option.some.inj (lk.symm.trans rk)
      cases r; cases q; simp_all

theorem Run.valid (history : Run s xs t) (ok : Valid s) : Valid t := by
  induction history with
  | nil => exact ok
  | cons one _ ih => exact ih (one.valid ok)

theorem Run.reachable (history : Run empty xs t) : Valid t :=
  history.valid empty_valid

/-- An old id cannot reappear after its final description has closed.
This also rules out assigning the same id to a different key later. -/
theorem Run.earlier (history : Run s xs t) (live : Live t ref) (old : ref.id < s.fresh) :
    Live s ref := by
  induction history with
  | nil => exact live
  | cons one _ ih =>
    have bound : ref.id < _ := Nat.lt_of_lt_of_le old
      (show _ ≤ _ from one.account.symm ▸ Nat.le_add_right _ _)
    rcases one.source (ih live bound) with present | ⟨eq,_⟩
    · exact present
    · omega

theorem Run.same_id {later : Ref} (history : Run s xs t) (ok : Valid s)
    (left : Live s ref) (right : Live t later) (same : ref.id = later.id) :
    ref = later :=
  ok.unique left (history.earlier right (same ▸ ok.bound left)) same

/-- New opens always acquire a later id, also when the descriptor
number or the physical object key is reused. -/
theorem Run.reopen (history : Run s xs t) (ok : Valid s) (old : Live s ref)
    (openNow : Step t (.acquire path fd) u) :
    ∃ next, u.fds fd = some next ∧ ref.id < next.id ∧ t.paths path = some next.key := by
  obtain ⟨k,name,_,hit⟩ := openNow.opened
  exact ⟨_,hit,Nat.lt_of_lt_of_le (ok.bound old) history.monotone,name⟩

/-- Locate the acquisition that created a surviving description, even
if the descriptor where it first appeared was closed long ago. -/
theorem Run.origin (history : Run s xs t) (ok : Valid s)
    (live : Live t ref) (new : s.fresh ≤ ref.id) :
    ∃ before after p d v w,
      xs = before ++ .acquire p d :: after ∧ Run s before v ∧
      Step v (.acquire p d) w ∧ Run w after t ∧
      v.paths p = some ref.key ∧ v.fds d = none ∧ w.fds d = some ref ∧ v.fresh = ref.id := by
  induction history with
  | nil => exact (Nat.not_lt_of_ge new (ok.bound live)).elim
  | @cons s v t a rest one tail ih =>
    by_cases future : v.fresh ≤ ref.id
    · obtain ⟨pre,post,p,d,y,z,eq,steps,more⟩ := ih (one.valid ok) live future
      exact ⟨a :: pre,post,p,d,y,z,by rw [eq,List.cons_append],.cons one steps,more⟩
    · have early := tail.earlier live (Nat.lt_of_not_ge future)
      rcases one.source early with old | ⟨id,p,d,rfl,name⟩
      · exact (Nat.not_lt_of_ge new (ok.bound old)).elim
      obtain ⟨k,hit,free,created⟩ := one.opened
      have eq : k = ref.key := Option.some.inj (hit.symm.trans name)
      rw [eq,← id] at created
      exact ⟨[],rest,p,d,s,v,rfl,.nil _,one,tail,name,free,created,id.symm⟩

/-- The two aliases initially name one key. Opening each path creates
a separate description. The duplicate outlives unlink and fd reuse. -/
theorem example_run (old new : Nat) :
    ∃ t, Run empty [.publish 0 old,.alias 0 1,.acquire 0 3,.dup 3 4,.acquire 1 5,
      .unlink 0,.publish 0 new,.close 3,.acquire 0 3] t ∧
      t.paths 0 = some new ∧ t.paths 1 = some old ∧
      t.fds 3 = some ⟨2,new⟩ ∧ t.fds 4 = some ⟨0,old⟩ ∧ t.fds 5 = some ⟨1,old⟩ := by
  refine ⟨_,run_iff.mp rfl,?_⟩
  exact ⟨rfl,rfl,rfl,rfl,rfl⟩

end AbiLean.LifetimeHandles
