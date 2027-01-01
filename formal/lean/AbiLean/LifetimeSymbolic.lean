/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeVM

/-!
# Executing a history once for every byte assignment

The symbolic carrier consists of input names. The concrete interpreter
uses only byte-valued files and private snapshots. Invalid histories
and all probe results are preserved under arbitrary substitution.
-/
namespace AbiLean.LifetimeSymbolic
open LifetimeVM
open LifetimeHandles (put)

variable {α β : Type} (f : α → β)

def liftPage (p : Page α) : Page β :=
  ⟨p.ref,p.base,p.serial,p.copy.map (fun read => f ∘ read)⟩

def liftState (s : State α) : State β :=
  ⟨s.handles,fun k i => f (s.files k i),fun j => (s.pages j).map (liftPage f),
    s.fresh,s.rev.map (Option.map f)⟩

theorem byte (p : Page α) (fs : Files α) (i : Nat) :
    (liftPage f p).byte (fun k j => f (fs k j)) i = f (p.byte fs i) := by
  cases eq : p.copy <;> simp [liftPage,Page.byte,eq]

theorem freeze (p : Page α) (fs : Files α) (i : Nat) (x : α) :
    (liftPage f p).freeze (fun k j => f (fs k j)) i (f x) =
      liftPage f (p.freeze fs i x) := by
  have eq : put ((liftPage f p).byte (fun k j => f (fs k j))) i (f x) =
      f ∘ put (p.byte fs) i x := by
    funext j
    by_cases h : j = i <;> simp [put,h,byte]
  simp only [Page.freeze,eq]
  rfl

theorem mapped (s : State α) (r : LifetimeHandles.Ref) (a n off : Nat) :
    install (liftState f s) r a n off = liftState f (install s r a n off) := by
  simp only [install,liftState,State.mk.injEq,true_and,and_true]
  funext j
  split <;> rfl

theorem unmapped (s : State α) (a n : Nat) :
    remove (liftState f s) a n = liftState f (remove s a n) := by
  simp only [remove,liftState,State.mk.injEq,true_and,and_true]
  funext j
  split <;> rfl

theorem written (s : State α) (k off : Nat) (x : α) :
    write (liftState f s) k off (f x) = liftState f (write s k off x) := by
  simp only [write,liftState,State.mk.injEq,true_and,and_true]
  funext j i
  by_cases h : j = k <;> by_cases g : i = off <;> simp [put,h,g]

theorem stored (s : State α) (p : Page α) (a : Nat) (x : α) :
    store (liftState f s) (liftPage f p) a (f x) = liftState f (store s p a x) := by
  simp only [store,liftState,State.mk.injEq,true_and,and_true]
  funext j
  by_cases h : j = page a <;> simp [put,h,freeze]

theorem step_map (size : Sizes) (v : Atom → α) (s : State α) (a : Action) :
    step size (f ∘ v) (liftState f s) a = (step size v s a).map (liftState f) := by
  have h : (liftState f s).handles = s.handles := rfl
  have q (j : Nat) : (liftState f s).pages j = (s.pages j).map (liftPage f) := rfl
  cases a with
  | handle op =>
    rw [step,step,h]
    cases LifetimeHandles.step s.handles op <;> rfl
  | map fd a n off =>
    simp only [step,h]
    cases s.handles.fds fd with
    | none => rfl
    | some r =>
      simp only [bind,Option.some_bind]
      split <;> simp [mapped]
  | unmap a n =>
    rw [step,step]
    split <;> simp [unmapped]
  | write fd off input =>
    simp only [step,h]
    cases s.handles.fds fd with
    | none => rfl
    | some r =>
      simp only [bind,Option.some_bind,Function.comp_apply]
      split <;> simp [written]
  | store a k =>
    simp only [step,q]
    cases s.pages (page a) with
    | none => rfl
    | some p =>
      have eq : InFile size (liftPage f p) a = InFile size p a := rfl
      simp only [Option.map_some,bind,Option.some_bind,eq,Function.comp_apply]
      by_cases inside : InFile size p a <;> simp [eq,inside,stored]
  | read a =>
    rw [step,step]
    split
    · rw [q]
      cases s.pages (page a) with
      | none => rfl
      | some p =>
        have eq : InFile size (liftPage f p) a = InFile size p a := rfl
        have fs : (liftState f s).files = fun k j => f (s.files k j) := rfl
        by_cases inside : InFile size p a
        · simp [eq,inside,fs,byte]
          rfl
        · simp [eq,inside]
    · rfl

theorem run_map (size : Sizes) (v : Atom → α) (s : State α) (xs : List Action) :
    run size (f ∘ v) (liftState f s) xs = (run size v s xs).map (liftState f) := by
  induction xs generalizing s with
  | nil => rfl
  | cons a xs ih =>
    rw [run,run,step_map]
    cases step size v s a with
    | none => rfl
    | some t => exact ih t

def sources (size : Sizes) (xs : List Action) := observe size id xs

theorem substitute (size : Sizes) (v : Atom → α) (xs : List Action) :
    observe size v xs = (sources size xs).map (List.map (Option.map v)) := by
  have sim : run size v (initial v) xs =
      (run size id (initial id) xs).map (liftState v) := run_map v size id (initial id) xs
  simp only [sources,observe,sim]
  cases run size id (initial id) xs <;> simp [liftState,List.map_reverse]

end AbiLean.LifetimeSymbolic
