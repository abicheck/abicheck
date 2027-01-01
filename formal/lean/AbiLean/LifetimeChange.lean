/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimePage
import AbiLean.LifetimeRules

/-!
# The last effective change of one byte in a successful history

The monitor is LifetimeVM.peek at a fixed address. A hole has value
none. A mapped byte has the model's total file or private value, even
at intermediate positions beyond the file extent. Only successful
read steps are observations. The probes theorem compares two such
reads without claiming each intermediate state admits a legal read.

A final change can follow many earlier ones. An equal-valued remap or
a store to a neighboring byte can change the source of later reads
without being an effective byte change at that instant.
-/
namespace AbiLean.LifetimeChange
open LifetimeVM
open LifetimeRules (Step Run Reads addresses)
open LifetimePage (Follows follows private_byte installed removed away)
open LifetimeHandles (put)

inductive Cause where
  | fill
  | replace
  | unmap
  | fileWrite
  | privateStore
  deriving DecidableEq, Repr

def catalog : List Cause := [.fill,.replace,.unmap,.fileWrite,.privateStore]

theorem size_five : catalog.length = 5 ∧ catalog.Nodup := by decide

theorem complete (k : Cause) : k ∈ catalog := by cases k <;> decide

variable {α : Type}

def mapKind (s : State α) (x : Nat) :=
  if (s.pages (page x)).isSome then Cause.replace else Cause.fill

/-- Local evidence uses only the pre-state and the action. A file
write must reach the very same offset through a still clean alias.
The map source uses the description currently held in that fd. -/
def Effect (v : Atom → α) (s : State α) (x : Nat) (op : Action)
    (k : Cause) (next : Option α) : Prop :=
  next ≠ peek s x ∧ match op with
  | .map fd a n off => k = mapKind s x ∧ a ≤ x ∧ x < a+n ∧
      ∃ r, s.handles.fds fd = some r ∧ next = some (s.files r.key (off+(x-a)))
  | .unmap a n => k = .unmap ∧ a ≤ x ∧ x < a+n ∧ next = none
  | .write fd off i => k = .fileWrite ∧ next = some (v (.input i)) ∧
      ∃ r, s.handles.fds fd = some r ∧ Follows s x r.key off
  | .store a i => k = .privateStore ∧ x = a ∧ next = some (v (.input i))
  | .handle _ | .read _ => False

variable {size : Sizes} {v : Atom → α} {s t u : State α} {x i j : Nat} {op : Action}
  {xs ys : List Action} {k l : Cause} {a b : Option α}

theorem Effect.unique (p : Effect v s x op k a) (q : Effect v s x op l b) : k = l := by
  cases op <;> simp only [Effect] at p q <;>
    first | exact p.2.elim | exact p.2.1.trans q.2.1.symm

private theorem written {key off : Nat} (shared : Follows s x key off) (val : α) :
    peek (write s key off val) x = some val := by
  have still : Follows (write s key off val) x key off := shared
  simpa [write,put] using follows still

theorem Effect.result (hit : Effect v s x op k a) (one : Step size v s op t) :
    peek t x = a := by
  cases one with
  | handle | readByte | readFault => exact hit.2.elim
  | @map fd start len off r live ok _ _ _ =>
    obtain ⟨_,_,lo,hi,w,name,eq⟩ := hit
    cases Option.some.inj (live.symm.trans name)
    exact (installed ok ⟨lo,hi⟩ s r off).2.trans eq.symm
  | unmap ok =>
    obtain ⟨_,_,lo,hi,rfl⟩ := hit
    exact (removed ok ⟨lo,hi⟩ s).2
  | write live fit =>
    obtain ⟨_,_,rfl,_,name,shared⟩ := hit
    cases Option.some.inj (live.symm.trans name)
    exact written shared _
  | store found _ =>
    obtain ⟨_,_,rfl,rfl⟩ := hit
    exact (private_byte found _ _).trans (if_pos rfl)

theorem effective (one : Step size v s op t) :
    peek t x ≠ peek s x ↔ ∃ k a, Effect v s x op k a := by
  constructor
  · intro ne
    cases one with
    | handle | readByte | readFault => exact (ne rfl).elim
    | @map fd start len off r live ok _ _ _ =>
      by_cases inRange : start ≤ x ∧ x < start+len
      · exact ⟨mapKind s x,_,ne,rfl,inRange.1,inRange.2,r,live,(installed ok inRange s r off).2⟩
      · exact (ne (away ok inRange s r off).2.1).elim
    | @unmap start len ok =>
      by_cases inRange : start ≤ x ∧ x < start+len
      · exact ⟨.unmap,_,ne,rfl,inRange.1,inRange.2,(removed ok inRange s).2⟩
      · exact (ne (away ok inRange s ⟨0,0⟩ 0).2.2.2).elim
    | @write fd off i r live _ =>
      have shared := (LifetimePage.change_iff (s := s) (a := x) (k := r.key)
        (i := off) (x := v (.input i)) |>.mp ne).1
      exact ⟨.fileWrite,_,ne,rfl,written shared _,r,live,shared⟩
    | @store addr i p found _ =>
      have eq := private_byte found x (v (.input i))
      by_cases same : x = addr
      · exact ⟨.privateStore,_,ne,rfl,same,eq.trans (if_pos same)⟩
      · exact (ne (eq.trans (if_neg same))).elim
  · rintro ⟨k,a,hit⟩ eq
    exact hit.1 ((hit.result one).symm.trans eq)

/-- Every step has no local change, stronger than equal endpoints. -/
inductive Stable (size : Sizes) (v : Atom → α) (x : Nat) :
    State α → List Action → State α → Prop
  | nil (s : State α) : Stable size v x s [] s
  | cons {s t u op xs} (one : Step size v s op t)
      (quiet : ∀ k a, ¬ Effect v s x op k a) (tail : Stable size v x t xs u) :
      Stable size v x s (op :: xs) u

/-- Zero-based action index, local cause and new value. The suffix
may contain writes or reads but cannot change the monitored byte. -/
inductive Last (size : Sizes) (v : Atom → α) (x : Nat) :
    State α → List Action → State α → Nat → Cause → Option α → Prop
  | here {s t u op xs k a} (one : Step size v s op t) (hit : Effect v s x op k a)
      (tail : Stable size v x t xs u) :
      Last size v x s (op :: xs) u 0 k a
  | later {s t u op xs i k a} (one : Step size v s op t)
      (tail : Last size v x t xs u i k a) :
      Last size v x s (op :: xs) u (i+1) k a

theorem Stable.same (tail : Stable size v x s xs t) : peek t x = peek s x := by
  induction tail with
  | nil => rfl
  | cons one quiet _ ih =>
    refine ih.trans (Classical.byContradiction fun ne => ?_)
    obtain ⟨_,_,hit⟩ := (effective one).mp ne
    exact quiet _ _ hit

theorem Last.result (last : Last size v x s xs t i k a) : peek t x = a := by
  induction last with
  | here one hit tail => exact tail.same.trans (hit.result one)
  | later _ _ ih => exact ih

theorem Last.position (last : Last size v x s xs t i k a) :
    ∃ pre op post before after, xs = pre ++ op :: post ∧ pre.length = i ∧
      Run size v s pre before ∧ Step size v before op after ∧
      Effect v before x op k a ∧ Stable size v x after post t := by
  induction last with
  | here one hit tail => exact ⟨[],_,_,_,_,rfl,rfl,.nil _,one,hit,tail⟩
  | @later s t u op xs i k a one _ ih =>
    obtain ⟨pre,p,post,first,next,rfl,len,steps,rest⟩ := ih
    exact ⟨op :: pre,p,post,first,next,rfl,congrArg Nat.succ len,.cons one steps,rest⟩

theorem Last.excludes (last : Last size v x s xs t i k a) :
    ¬ Stable size v x s xs t := by
  induction last with
  | here _ hit _ =>
    intro steady
    cases steady with
    | cons _ quiet _ => exact quiet _ _ hit
  | later one _ ih =>
    intro steady
    cases steady with
    | cons first _ tail =>
      cases one.unique first
      exact ih tail

theorem Last.unique (left : Last size v x s xs t i k a)
    (right : Last size v x s xs t j l b) : i = j ∧ k = l ∧ a = b := by
  induction left generalizing j with
  | here one hit fixed =>
    cases right with
    | here _ other tail =>
      exact ⟨rfl,hit.unique other,(fixed.same.trans (hit.result one)).symm.trans
        (tail.same.trans (other.result (by assumption)))⟩
    | later first rest =>
      cases one.unique first
      exact (rest.excludes fixed).elim
  | later one prev ih =>
    cases right with
    | here first _ fixed =>
      cases one.unique first
      exact (prev.excludes fixed).elim
    | later first rest =>
      cases one.unique first
      obtain ⟨rfl,eq⟩ := ih rest
      exact ⟨rfl,eq⟩

theorem classify (history : Run size v s xs t) (x : Nat) :
    Stable size v x s xs t ∨ ∃ i k a, Last size v x s xs t i k a := by
  induction history with
  | nil => exact .inl (.nil _)
  | @cons s t u op xs one _ ih =>
    rcases ih with fixed | ⟨i,k,a,rest⟩
    · by_cases hit : ∃ k a, Effect v s x op k a
      · obtain ⟨k,a,h⟩ := hit
        exact .inr ⟨0,k,a,.here one h fixed⟩
      · exact .inl (.cons one (fun k a h => hit ⟨k,a,h⟩) fixed)
    · exact .inr ⟨i+1,k,a,.later one rest⟩

/-- The local result must still differ from the history's initial
value. A later restoration of that value cancels earlier changes. -/
def Witness (size : Sizes) (v : Atom → α) (x : Nat) (s : State α) (xs : List Action)
    (t : State α) (i : Nat) (k : Cause) :=
  ∃ a, Last size v x s xs t i k a ∧ a ≠ peek s x

theorem Witness.changed (w : Witness size v x s xs t i k) : peek t x ≠ peek s x := by
  obtain ⟨a,last,diff⟩ := w
  rw [last.result]
  exact diff

theorem Witness.unique (p : Witness size v x s xs t i k) (q : Witness size v x s xs t j l) :
    i = j ∧ k = l := by
  obtain ⟨_,left,_⟩ := p
  obtain ⟨_,right,_⟩ := q
  have same := left.unique right
  exact ⟨same.1,same.2.1⟩

theorem change_iff (history : Run size v s xs t) :
    peek t x ≠ peek s x ↔
      ∃ i k, k ∈ catalog ∧ Witness size v x s xs t i k ∧
        ∀ j l, Witness size v x s xs t j l → i = j ∧ k = l := by
  constructor
  · intro diff
    rcases classify history x with quiet | ⟨i,k,a,last⟩
    · exact (diff quiet.same).elim
    · have w : Witness size v x s xs t i k :=
        ⟨a,last,fun eq => diff (last.result.trans eq)⟩
      exact ⟨i,k,complete _,w,fun _ _ => w.unique⟩
  · rintro ⟨_,_,_,w,_⟩
    exact w.changed

theorem same_iff (history : Run size v s xs t) :
    peek t x = peek s x ↔ Stable size v x s xs t ∨
      ∃ i k, Last size v x s xs t i k (peek s x) := by
  constructor
  · intro eq
    rcases classify history x with quiet | ⟨i,k,a,last⟩
    · exact .inl quiet
    · exact .inr ⟨i,k,(last.result.symm.trans eq) ▸ last⟩
  · rintro (quiet | ⟨_,_,last⟩)
    · exact quiet.same
    · exact last.result

/-- Compare a leading and a trailing successful probe of the same
address. Other probes may occur in between. The index counts all
actions starting at zero, including the leading read. -/
theorem probes {out : List (Option α)}
    (r : Reads size v s (.read x :: (xs ++ [.read x])) t out) :
    out[(addresses xs).length + 1]? ≠ out[0]? ↔
      ∃ i k, k ∈ catalog ∧
        Witness size v x s (.read x :: (xs ++ [.read x])) t i k ∧
        ∀ j l, Witness size v x s (.read x :: (xs ++ [.read x])) t j l → i = j ∧ k = l := by
  obtain ⟨start,_,init,_,_,left⟩ :=
    Reads.at_read (xs := []) (ys := xs ++ [.read x]) (addr := x) r
  cases init
  obtain ⟨before,after,_,probe,tail,right⟩ :=
    Reads.at_read (xs := .read x :: xs) (ys := []) (addr := x) r
  cases tail
  have final : peek t x = peek before x := by cases probe <;> rfl
  change out[0]? = some (peek s x) at left
  change out[(addresses xs).length+1]? = some (peek before x) at right
  rw [left,right,← change_iff r.history,final,ne_eq,Option.some.injEq]

section Examples

def Example.sizes : Sizes := fun _ => 8192

def Example.values : Atom → UInt8
  | .initial _ i => if i = 0 then 7 else 11
  | .input _ => 13

open Example (sizes values)

private def openLog : List Action := [.handle (.publish 1 0),.handle (.acquire 1 3)]

private def opened : State UInt8 :=
  (run sizes values (initial values) openLog).getD (initial values)

def Example.mapping (off : Nat) := Action.map 3 4096 4096 off

open Example (mapping)

private def base : Cause → State UInt8
  | .fill => opened
  | _ => install opened ⟨0,0⟩ 4096 4096 0

private def action : Cause → Action
  | .fill => mapping 0
  | .replace => mapping 4096
  | .unmap => .unmap 4096 4096
  | .fileWrite => .write 3 0 0
  | .privateStore => .store 4096 0

private def result (k : Cause) :=
  (step sizes values (base k) (action k)).getD (base k)

private theorem example_hit (k : Cause) :
    Effect values (base k) 4096 (action k) k (peek (result k) 4096) := by
  cases k with
  | fill | replace =>
    exact ⟨by decide +kernel,rfl,by decide,by decide,⟨0,0⟩,rfl,rfl⟩
  | unmap => exact ⟨by decide +kernel,rfl,by decide,by decide,rfl⟩
  | fileWrite =>
    exact ⟨by decide +kernel,rfl,rfl,⟨0,0⟩,rfl,⟨⟨0,0⟩,0,0,none⟩,rfl,rfl,rfl,rfl⟩
  | privateStore => exact ⟨by decide +kernel,rfl,rfl,rfl⟩

/-- Each label is possible in a reachable state. Both endpoints allow
an actual probe of the monitored byte. -/
theorem realized (k : Cause) :
    ∃ pre op s t before after,
      Run sizes values (initial values) pre s ∧ Step sizes values s op t ∧
      Step sizes values s (.read 4096) before ∧ Step sizes values t (.read 4096) after ∧
      Witness sizes values 4096 s [op] t 0 k := by
  have one : Step sizes values (base k) (action k) (result k) := by
    apply LifetimeRules.step_iff.mp
    cases k <;> rfl
  refine ⟨if k = .fill then openLog else openLog ++ [mapping 0],action k,base k,result k,
    (step sizes values (base k) (.read 4096)).getD opened,
    (step sizes values (result k) (.read 4096)).getD opened,?_,one,?_,?_,
    _,.here one (example_hit k) (.nil _),(example_hit k).1⟩
  · apply LifetimeRules.run_iff.mp
    cases k <;> rfl
  · apply LifetimeRules.step_iff.mp
    cases k <;> rfl
  · apply LifetimeRules.step_iff.mp
    cases k <;> rfl

theorem necessary {labels : List Cause}
    (all : ∀ pre op s t, Run sizes values (initial values) pre s → Step sizes values s op t →
      peek t 4096 ≠ peek s 4096 →
      ∃ i k, k ∈ labels ∧ Witness sizes values 4096 s [op] t i k) :
    catalog ⊆ labels := by
  intro k _
  obtain ⟨pre,op,s,t,_,_,reachable,one,_,_,hit⟩ := realized k
  obtain ⟨i,l,mem,w⟩ := all pre op s t reachable one hit.changed
  exact (hit.unique w).2.symm ▸ mem

/-- Replacing the mapping twice can restore the very same byte.
The intermediate action is effective, but there is no net witness. -/
theorem restored :
    ∃ s t u, Step sizes values s (mapping 4096) t ∧ Step sizes values t (mapping 0) u ∧
      peek t 4096 ≠ peek s 4096 ∧ peek u 4096 = peek s 4096 ∧ s.fresh + 2 = u.fresh ∧
      ∀ i k, ¬ Witness sizes values 4096 s [mapping 4096,mapping 0] u i k := by
  refine ⟨base .replace,result .replace,install (result .replace) ⟨0,0⟩ 4096 4096 0,
    LifetimeRules.step_iff.mp rfl,LifetimeRules.step_iff.mp rfl,by decide +kernel,rfl,rfl,?_⟩
  exact fun _ _ w => w.changed rfl

end Examples

end AbiLean.LifetimeChange
