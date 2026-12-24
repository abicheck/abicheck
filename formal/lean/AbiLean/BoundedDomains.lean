import AbiLean.Layout

/- Two finite domains that Python, two C compilers and this file enumerate
   separately: argument lists of INTEGER and SSE eightbytes, and records of up
   to three scalars. The premises are the SysV AMD64 register order and natural
   scalar alignment. Vectors, x87, aggregates in registers, bit-fields and
   over-alignment are not modelled. -/
namespace AbiLean.BoundedDomains

inductive Bank where
  | integer | sse
  deriving DecidableEq, Repr

/-- Where each argument travels, after g general and f vector registers and s
    stack words are taken. 1-6 are RDI to R9, 11-18 are XMM0 to XMM7 and 21
    onwards are stack words. -/
def assign : Nat → Nat → Nat → List Bank → List Nat
  | _, _, _, [] => []
  | g, f, s, .integer :: rest =>
    if g < 6 then (g + 1) :: assign (g + 1) f s rest
    else (21 + s) :: assign g f (s + 1) rest
  | g, f, s, .sse :: rest =>
    if f < 8 then (f + 11) :: assign g (f + 1) s rest
    else (21 + s) :: assign g f (s + 1) rest

/-- Dropping trailing parameters moves none of the remaining ones, for lists of
    any length. An old caller therefore still fills every slot that is read. -/
theorem assign_take (xs : List Bank) :
    ∀ g f s k, assign g f s (xs.take k) = (assign g f s xs).take k := by
  induction xs with
  | nil => intros; simp [assign]
  | cons b rest ih =>
    intro g f s k
    cases k with
    | zero => simp [assign]
    | succ k => cases b <;> simp only [List.take_succ_cons, assign] <;> split <;> simp [ih]

/-- Every argument list of length n. -/
def words : Nat → List (List Bank)
  | 0 => [[]]
  | n + 1 => (words n).flatMap fun w => [.integer :: w, .sse :: w]

theorem words_complete (xs : List Bank) : xs ∈ words xs.length := by
  induction xs with
  | nil => simp [words]
  | cons b rest ih =>
    simp only [List.length_cons, words, List.mem_flatMap]
    exact ⟨rest, ih, by cases b <;> simp⟩

theorem words_length (n : Nat) : (words n).length = 2 ^ n := by
  induction n with
  | zero => rfl
  | succ n ih =>
    have double : ∀ ws : List (List Bank),
        (ws.flatMap fun w => [Bank.integer :: w, Bank.sse :: w]).length = ws.length * 2 := by
      intro ws
      induction ws with
      | nil => rfl
      | cons w rest h => simp only [List.flatMap_cons, List.length_append, h,
          List.length_cons, List.length_nil]; omega
    rw [words, double, ih, Nat.pow_succ]

open AbiLean.Layout (FType offsets sizeOf maxAlign)

def scalars : List FType :=
  [⟨"char", 1, 1⟩, ⟨"short", 2, 2⟩, ⟨"int", 4, 4⟩, ⟨"double", 8, 8⟩]

def records : Nat → List (List FType)
  | 0 => [[]]
  | n + 1 => (records n).flatMap fun r => scalars.map (· :: r)

/-- `packed` lowers every member alignment to one byte. -/
def pack (fields : List FType) : List FType := fields.map ({ · with align := 1 })

end AbiLean.BoundedDomains
