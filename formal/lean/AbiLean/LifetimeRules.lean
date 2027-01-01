/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeVM

/-!
# Successful operations, descriptor projection and observed reads

The transition rules expose the description, page and bounds needed
by each operation. A probe of a hole is an observed fault. Reading a
mapped byte past the fixed file size has no rule in this fragment.
-/
namespace AbiLean.LifetimeRules
open LifetimeVM
open LifetimeHandles (Ref put)

variable {α : Type}

inductive Step (size : Sizes) (v : Atom → α) (s : State α) : Action → State α → Prop
  | handle {op h} (ok : LifetimeHandles.Step s.handles op h) :
      Step size v s (.handle op) {s with handles := h}
  | map {fd a n off : Nat} {r : Ref} (live : s.handles.fds fd = some r)
      (region : Window a n) (aligned : off % 4096 = 0)
      (limit : off+n ≤ 2^63) (nonempty : 0 < size r.key) :
      Step size v s (.map fd a n off)
        {s with fresh := s.fresh+1, pages := fun j =>
          if a ≤ j ∧ j < a+n then some ⟨r,off+(j-a),s.fresh,none⟩ else s.pages j}
  | unmap {a n : Nat} (region : Window a n) :
      Step size v s (.unmap a n)
        {s with pages := fun j => if a ≤ j ∧ j < a+n then none else s.pages j}
  | write {fd off k : Nat} {r : Ref} (live : s.handles.fds fd = some r)
      (fit : off < size r.key) :
      Step size v s (.write fd off k)
        {s with files := put s.files r.key (put (s.files r.key) off (v (.input k)))}
  | store {a k : Nat} {p : Page α} (present : s.pages (page a) = some p)
      (fit : p.base + a % 4096 < size p.ref.key) :
      Step size v s (.store a k)
        {s with
          pages := put s.pages (page a)
            (some {p with copy := some (put (p.byte s.files) (a % 4096) (v (.input k)))})}
  | readByte {a : Nat} {p : Page α} (addr : a < 2^64)
      (present : s.pages (page a) = some p) (fit : p.base + a % 4096 < size p.ref.key) :
      Step size v s (.read a) {s with rev := some (p.byte s.files (a % 4096)) :: s.rev}
  | readFault {a : Nat} (addr : a < 2^64) (hole : s.pages (page a) = none) :
      Step size v s (.read a) {s with rev := none :: s.rev}

inductive Run (size : Sizes) (v : Atom → α) : State α → List Action → State α → Prop
  | nil (s : State α) : Run size v s [] s
  | cons {s t u a xs} (one : Step size v s a t) (tail : Run size v t xs u) :
      Run size v s (a :: xs) u

variable {size : Sizes} {v : Atom → α} {s t u : State α} {a : Action} {xs ys : List Action}

theorem step_iff : step size v s a = some t ↔ Step size v s a t := by
  constructor
  · intro ok
    cases a with
    | handle op =>
      obtain ⟨_,live,rfl⟩ := Option.map_eq_some.mp ok
      exact .handle (LifetimeHandles.step_iff.mp live)
    | map fd a n off =>
      obtain ⟨r,live,result⟩ := Option.bind_eq_some.mp ok
      obtain ⟨⟨region,aligned,limit,nonempty⟩,eq⟩ :=
        Option.ite_none_right_eq_some.mp result
      cases eq
      exact .map live region aligned limit nonempty
    | unmap a n =>
      obtain ⟨region,eq⟩ := Option.ite_none_right_eq_some.mp ok
      cases eq
      exact .unmap region
    | write fd off k =>
      obtain ⟨r,live,result⟩ := Option.bind_eq_some.mp ok
      obtain ⟨fit,eq⟩ := Option.ite_none_right_eq_some.mp result
      cases eq
      exact .write live fit
    | store a k =>
      obtain ⟨p,hit,result⟩ := Option.bind_eq_some.mp ok
      obtain ⟨fit,eq⟩ := Option.ite_none_right_eq_some.mp result
      cases eq
      exact .store hit fit
    | read a =>
      rw [step] at ok
      split at ok
      · rename_i addr
        split at ok
        · cases ok; exact .readFault addr (by assumption)
        · rename_i p hit
          obtain ⟨fit,eq⟩ := Option.ite_none_right_eq_some.mp ok
          cases eq
          exact .readByte addr hit fit
      · contradiction
  · intro rule
    cases rule with
    | handle ok => rw [step,LifetimeHandles.step_iff.mpr ok]; rfl
    | map live region aligned limit nonempty =>
      simp only [step,live,bind,Option.some_bind]
      rw [if_pos (by exact ⟨region,aligned,limit,nonempty⟩)]
      rfl
    | unmap region => exact if_pos region
    | write live fit => simp only [step,live,bind,Option.some_bind,if_pos fit]; rfl
    | store hit fit =>
      simp only [step,hit,bind,Option.some_bind,InFile,if_pos fit]
      rfl
    | readByte addr hit fit => simp only [step,if_pos addr,hit,InFile,if_pos fit]
    | readFault addr hole => simp only [step,if_pos addr,hole]

theorem run_iff : run size v s xs = some t ↔ Run size v s xs t := by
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

theorem Step.unique (left : Step size v s a t) (right : Step size v s a u) : t = u :=
  Option.some.inj ((step_iff.mpr left).symm.trans (step_iff.mpr right))

theorem Run.unique (left : Run size v s xs t) (right : Run size v s xs u) : t = u :=
  Option.some.inj ((run_iff.mpr left).symm.trans (run_iff.mpr right))

def handles (xs : List Action) : List LifetimeHandles.Action :=
  xs.filterMap fun
    | .handle op => some op
    | _ => none

theorem Run.project (history : Run size v s xs t) :
    LifetimeHandles.Run s.handles (handles xs) t.handles := by
  induction history with
  | nil => exact .nil _
  | cons one _ tail =>
    cases one with
    | handle ok => exact .cons ok tail
    | _ => exact tail

theorem Run.valid (history : Run size v (initial v) xs t) :
    LifetimeHandles.Valid t.handles :=
  history.project.reachable

def addresses (xs : List Action) : List Nat :=
  xs.filterMap fun
    | .read addr => some addr
    | _ => none

def output (s : State α) : Action → List (Option α)
  | .read addr => [peek s addr]
  | _ => []

theorem Step.record (one : Step size v s a t) : t.rev = (output s a).reverse ++ s.rev := by
  cases one with
  | readByte addr hit fit => simp [output,peek,hit]
  | readFault addr hole => simp [output,peek,hole]
  | _ => rfl

/-- A separate forward observation at each read uses the state
immediately before that operation. It never inspects the log field. -/
inductive Reads (size : Sizes) (v : Atom → α) :
    State α → List Action → State α → List (Option α) → Prop
  | nil (s : State α) : Reads size v s [] s []
  | cons {s t u a xs out} (one : Step size v s a t) (tail : Reads size v t xs u out) :
      Reads size v s (a :: xs) u (output s a ++ out)

variable {out : List (Option α)}

theorem Reads.history (r : Reads size v s xs t out) : Run size v s xs t := by
  induction r with
  | nil => exact .nil _
  | cons one _ tail => exact .cons one tail

theorem Run.reads (history : Run size v s xs t) : ∃ out, Reads size v s xs t out := by
  induction history with
  | nil => exact ⟨[],.nil _⟩
  | cons one _ tail => obtain ⟨_,ok⟩ := tail; exact ⟨_,.cons one ok⟩

theorem Reads.length (r : Reads size v s xs t out) : out.length = (addresses xs).length := by
  induction r with
  | nil => rfl
  | @cons s t u a xs out one _ ih =>
    cases a <;> simp [addresses] at ih <;> simp [addresses,output,ih]

theorem Reads.record (r : Reads size v s xs t out) : t.rev = out.reverse ++ s.rev := by
  induction r with
  | nil => rfl
  | cons one _ ih => rw [List.reverse_append,List.append_assoc,← one.record,ih]

theorem reads_iff :
    Reads size v s xs t out ↔ Run size v s xs t ∧ t.rev = out.reverse ++ s.rev := by
  constructor
  · exact fun r => ⟨r.history,r.record⟩
  · rintro ⟨history,same⟩
    obtain ⟨other,r⟩ := history.reads
    have eq : other.reverse = out.reverse := List.append_cancel_right (r.record.symm.trans same)
    have agree : other = out := by simpa using congrArg List.reverse eq
    exact agree ▸ r

theorem observe_iff :
    observe size v xs = some out ↔ ∃ t, Reads size v (initial v) xs t out := by
  constructor
  · intro ok
    obtain ⟨t,history,rfl⟩ := Option.map_eq_some.mp ok
    exact ⟨t,reads_iff.mpr ⟨run_iff.mp history,by simp [initial]⟩⟩
  · rintro ⟨t,r⟩
    rw [observe,run_iff.mpr r.history,Option.map,r.record]
    simp [initial]

theorem Reads.append_iff :
    Reads size v s (xs ++ ys) t out ↔
      ∃ mid first last, Reads size v s xs mid first ∧ Reads size v mid ys t last ∧
        out = first ++ last := by
  induction xs generalizing s out with
  | nil =>
    constructor
    · exact fun h => ⟨s,[],_,.nil _,h,rfl⟩
    · rintro ⟨_,_,_,r,last,rfl⟩
      cases r; exact last
  | cons a xs ih =>
    constructor
    · intro r
      cases r with
      | cons one tail =>
        obtain ⟨mid,first,last,r1,r2,rfl⟩ := ih.mp tail
        exact ⟨_,_,_,.cons one r1,r2,(List.append_assoc ..).symm⟩
    · rintro ⟨mid,first,last,r1,r2,rfl⟩
      cases r1 with
      | cons one tail =>
        rw [List.append_assoc]
        exact .cons one (ih.mpr ⟨mid,_,_,tail,r2,rfl⟩)

/-- A position in the action list recovers a particular result in
the observed list, including repeated probes of the same address. -/
theorem Reads.at_read {addr : Nat}
    (r : Reads size v s (xs ++ .read addr :: ys) t out) :
    ∃ before after, Run size v s xs before ∧ Step size v before (.read addr) after ∧
      Run size v after ys t ∧ out[(addresses xs).length]? = some (peek before addr) := by
  obtain ⟨mid,first,last,r1,r2,rfl⟩ := Reads.append_iff.mp r
  cases r2 with
  | cons one tail =>
    refine ⟨_,_,r1.history,one,tail.history,?_⟩
    rw [← r1.length,List.getElem?_append_right (Nat.le_refl _),Nat.sub_self]
    simp [output]

private theorem locate {i : Nat} (lt : i < (addresses xs).length) :
    ∃ pre addr post, xs = pre ++ .read addr :: post ∧ i = (addresses pre).length := by
  induction xs generalizing i with
  | nil => contradiction
  | cons a xs ih =>
    by_cases has : ∃ addr, a = .read addr
    · obtain ⟨addr,rfl⟩ := has
      cases i with
      | zero => exact ⟨[],addr,xs,rfl,rfl⟩
      | succ i =>
        have tail : i < (addresses xs).length := Nat.lt_of_succ_lt_succ lt
        obtain ⟨pre,n,post,rfl,rfl⟩ := ih tail
        exact ⟨.read addr :: pre,n,post,rfl,rfl⟩
    · have skip (rest : List Action) : addresses (a :: rest) = addresses rest := by
        cases a <;> first | rfl | exact (has ⟨_,rfl⟩).elim
      rw [skip] at lt
      obtain ⟨pre,n,post,rfl,rfl⟩ := ih lt
      exact ⟨a :: pre,n,post,rfl,by rw [skip]⟩

theorem Reads.index_iff (r : Reads size v s xs t out) {i : Nat} {answer : Option α} :
    out[i]? = some answer ↔
      ∃ pre addr post before, xs = pre ++ .read addr :: post ∧
        i = (addresses pre).length ∧ Run size v s pre before ∧ peek before addr = answer := by
  constructor
  · intro hit
    have lt : i < (addresses xs).length := by
      rw [← r.length]
      obtain ⟨bound,_⟩ := List.getElem?_eq_some_iff.mp hit
      exact bound
    obtain ⟨pre,addr,post,rfl,rfl⟩ := locate lt
    obtain ⟨before,_,exec,_,_,eq⟩ := r.at_read
    exact ⟨_,_,_,_,rfl,rfl,exec,Option.some.inj (eq.symm.trans hit)⟩
  · rintro ⟨pre,addr,post,before,rfl,rfl,exec,rfl⟩
    obtain ⟨u,_,left,_,_,eq⟩ := r.at_read
    rwa [exec.unique left]

end AbiLean.LifetimeRules
