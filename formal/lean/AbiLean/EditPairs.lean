import AbiLean.Assurance

namespace AbiLean.EditPairs

inductive Field where
  | a | b | x
  deriving DecidableEq, Repr

structure State where
  fields : List Field := [.a, .b]
  packed : Bool := false
  wide : Bool := false
  deriving DecidableEq, Repr

inductive Op where
  | swap | pack | widen | insert
  deriving DecidableEq, Repr

def exchange : List Field → List Field
  | u :: v :: tail => v :: u :: tail
  | xs => xs

def act : Op → State → State
  | .swap, s => {s with fields := exchange s.fields}
  | .pack, s => {s with packed := !s.packed}
  | .widen, s => {s with wide := !s.wide}
  | .insert, s => {s with fields := s.fields.take 1 ++ [.x] ++ s.fields.drop 1}

def edit (op : Op) : Assurance.Edit State :=
  ⟨fun s => op = .insert → Field.x ∉ s.fields, act op⟩

theorem swap_twice (s : State) :
    (Assurance.compose (edit .swap) (edit .swap)).run s = s := by
  cases s with
  | mk fields packed wide =>
    cases fields with
    | nil => rfl
    | cons first rest => cases rest <;> rfl

def width (s : State) : Field → Nat
  | .a => if s.wide then 8 else 1
  | .b => 4
  | .x => 1

def align (n k : Nat) := (n + k - 1) / k * k

def start (s : State) (n : Nat) (f : Field) :=
  if s.packed then n else align n (width s f)

def extent (s : State) (fs : List Field) :=
  fs.foldl (fun n f => start s n f + width s f) 0

def offset (s : State) (f : Field) :=
  start s (extent s (s.fields.takeWhile (· != f))) f

def alignment (s : State) := if s.packed then 1 else if s.wide then 8 else 4

def stride (s : State) := align (extent s s.fields) (alignment s)

def address (s : State) (i : Nat) := stride s * i + offset s .b

-- Equality at the first two elements suffices for every array index.
theorem all_indices (s t : State) :
    (∀ i, address s i = address t i) ↔
    address s 0 = address t 0 ∧ address s 1 = address t 1 := by
  constructor
  · intro h
    exact ⟨h 0, h 1⟩
  · rintro ⟨h0, h1⟩ i
    simp only [address, Nat.mul_zero, Nat.zero_add, Nat.mul_one] at h0 h1
    have hs : stride s = stride t := by omega
    simp only [address, hs, h0]

def base : State := {}

example : offset (act .insert base) .b = offset base .b := by decide
example : offset (act .insert (act .pack base)) .b ≠ offset (act .pack base) .b := by decide
example : offset (act .insert (act .swap base)) .a ≠
    offset (act .swap (act .insert base)) .a := by decide

end AbiLean.EditPairs
