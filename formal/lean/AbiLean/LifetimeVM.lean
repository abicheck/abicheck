/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeHandles

/-!
# Ordinary files and private pages in a serialized execution

A page initially reads the current file. Its first private store copies
the entire page. Later file writes can affect clean aliases, including a
second mapping of that same file page. An installation replaces every
covered page and starts with a new mapping identity. Byte probes are
separate observations, so a probe of a hole can be recorded and the
supervising process can continue. Bytes past the fixed file length are
outside this contract, including padding in the last page.
-/
namespace AbiLean.LifetimeVM
open LifetimeHandles (Ref put)

abbrev Sizes := Nat → Nat
abbrev Files (α : Type) := Nat → Nat → α

/-- The producer chooses an input name for every write. Reusing one
name imposes equality. The Linux importer uses unique event numbers. -/
inductive Atom where
  | initial (key offset : Nat)
  | input (index : Nat)
  deriving Repr, DecidableEq

inductive Action where
  | handle (op : LifetimeHandles.Action)
  | map (fd start len offset : Nat)
  | unmap (start len : Nat)
  | write (fd offset input : Nat)
  | store (address input : Nat)
  | read (address : Nat)
  deriving Repr, DecidableEq

structure Page (α : Type) where
  ref : Ref
  base : Nat
  serial : Nat
  copy : Option (Nat → α)

structure State (α : Type) where
  handles : LifetimeHandles.State
  files : Files α
  pages : Nat → Option (Page α)
  fresh : Nat
  rev : List (Option α)

variable {α : Type}

def initial (v : Atom → α) : State α :=
  ⟨LifetimeHandles.empty,fun key off => v (.initial key off),fun _ => none,0,[]⟩

def page (a : Nat) := a - a % 4096

def Window (start len : Nat) :=
  start % 4096 = 0 ∧ len % 4096 = 0 ∧ 0 < len ∧ start + len ≤ 2^64

instance (start len : Nat) : Decidable (Window start len) := by unfold Window; infer_instance

def Page.byte (p : Page α) (fs : Files α) (i : Nat) :=
  match p.copy with
  | some privatePage => privatePage i
  | none => fs p.ref.key (p.base + i)

def Page.freeze (p : Page α) (fs : Files α) (i : Nat) (x : α) :=
  {p with copy := some (put (p.byte fs) i x)}

def peek (s : State α) (a : Nat) :=
  (s.pages (page a)).map (fun p => p.byte s.files (a % 4096))

def install (s : State α) (r : Ref) (start len off : Nat) : State α :=
  {s with fresh := s.fresh+1, pages := fun j =>
    if start ≤ j ∧ j < start + len then some ⟨r,off + (j-start),s.fresh,none⟩
    else s.pages j}

def remove (s : State α) (start len : Nat) : State α :=
  {s with pages := fun j => if start ≤ j ∧ j < start + len then none else s.pages j}

def write (s : State α) (key off : Nat) (x : α) : State α :=
  {s with files := put s.files key (put (s.files key) off x)}

def store (s : State α) (p : Page α) (a : Nat) (x : α) : State α :=
  {s with pages := put s.pages (page a) (some (p.freeze s.files (a % 4096) x))}

def InFile (size : Sizes) (p : Page α) (a : Nat) :=
  p.base + a % 4096 < size p.ref.key

instance (size : Sizes) (p : Page α) (a : Nat) : Decidable (InFile size p a) := by
  unfold InFile
  infer_instance

/-- A failed operation is outside the successful operation log. A
successful probe of an unmapped address records a distinct fault. -/
def step (size : Sizes) (v : Atom → α) (s : State α) : Action → Option (State α)
  | .handle op => (LifetimeHandles.step s.handles op).map (fun h => {s with handles := h})
  | .map fd a n off => do
    let r ← s.handles.fds fd
    if Window a n ∧ off % 4096 = 0 ∧ off + n ≤ 2^63 ∧ 0 < size r.key then
      some (install s r a n off)
    else none
  | .unmap a n => if Window a n then some (remove s a n) else none
  | .write fd off k => do
    let r ← s.handles.fds fd
    if off < size r.key then some (write s r.key off (v (.input k))) else none
  | .store a k => do
    let p ← s.pages (page a)
    if InFile size p a then some (store s p a (v (.input k))) else none
  | .read a =>
    if a < 2^64 then
      match s.pages (page a) with
      | none => some {s with rev := none :: s.rev}
      | some p => if InFile size p a then
          some {s with rev := some (p.byte s.files (a % 4096)) :: s.rev}
        else none
    else none

def run (size : Sizes) (v : Atom → α) (s : State α) : List Action → Option (State α)
  | [] => some s
  | a :: rest => (step size v s a).bind fun t => run size v t rest

def observe (size : Sizes) (v : Atom → α) (xs : List Action) :=
  (run size v (initial v) xs).map fun s => s.rev.reverse

theorem append (size : Sizes) (v : Atom → α) (s : State α) (xs ys : List Action) :
    run size v s (xs ++ ys) = (run size v s xs).bind (fun u => run size v u ys) := by
  induction xs generalizing s with
  | nil => rfl
  | cons a xs ih =>
    change run size v s (a :: (xs ++ ys)) = _
    simp only [run,ih,Option.bind_assoc]

end AbiLean.LifetimeVM
