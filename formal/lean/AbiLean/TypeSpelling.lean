/-
  C and C++ types as they are written, with typedef names, and what a compiler
  reads from them: a layout, a passing class, a mangled name.

  A compiler meets `size_type *`, looks `size_type` up, and goes on with what
  it finds. `Reading` is any such recursive computation. The main theorem says
  that looking names up on the way gives the same answer as replacing every
  name first (`resolve`). So two spellings of one type agree in every reading.
  The converse goes through the C++ symbol: `symbol_eq_iff`.

  Modelled: scalars, records known by a scoped name, const, pointers, arrays
  with and without a bound, function types, typedef names that shadow older
  ones. A `const` applied twice is one `const`, and on an array it belongs to
  the elements, as the language says.
  Not modelled: volatile, restrict, references, member pointers, templates,
  and the substitutions (`S_`, `St`) that shorten a real mangled name. A
  top-level `const` of a parameter is part of the type here, while a function
  signature drops it. A C symbol does not contain a type at all.
-/
namespace AbiLean.TypeSpelling

/-- Scopes, then the name: `a::b::x` is `["a", "b", "x"]`. -/
abbrev Name := List String

inductive Ty where
  | scalar (name : String)
  | record (name : Name)
  | alias (name : Name)
  | const (t : Ty)
  | ptr (to : Ty)
  | array (bound : Option Nat) (element : Ty)
  /-- One parameter and what follows; the last `rest` is the result type. -/
  | fn (param rest : Ty)
  deriving DecidableEq, Repr

/-- A computation on types that treats each construct in the same way
wherever it occurs. The two laws are the language rules for `const`. -/
structure Reading (α : Type) where
  scalar : String → α
  record : Name → α
  undeclared : Name → α
  const : α → α
  ptr : α → α
  array : Option Nat → α → α
  fn : α → α → α
  const_const : ∀ a, const (const a) = const a
  const_array : ∀ n a, const (array n a) = array n (const a)

/-- Typedefs in scope, newest first. A body sees only the older ones. -/
abbrev Aliases := List (Name × Ty)

variable {α : Type}

/-- Read a type; `names` says what each typedef name was found to be. -/
def Reading.at (R : Reading α) (names : Name → α) : Ty → α
  | .scalar s => R.scalar s
  | .record n => R.record n
  | .alias n => names n
  | .const t => R.const (R.at names t)
  | .ptr t => R.ptr (R.at names t)
  | .array n t => R.array n (R.at names t)
  | .fn p r => R.fn (R.at names p) (R.at names r)

/-- What the compiler remembers for each typedef name of a scope. -/
def Reading.names (R : Reading α) : Aliases → Name → α
  | [], n => R.undeclared n
  | (x, t) :: older, n => if n = x then R.at (R.names older) t else R.names older n

/-- The type `t` as the compiler reads it in the scope `Γ`. -/
def Reading.of (R : Reading α) (Γ : Aliases) (t : Ty) : α := R.at (R.names Γ) t

/-- Replace one typedef name by the type it stands for. -/
def subst (x : Name) (body : Ty) : Ty → Ty
  | .scalar s => .scalar s
  | .record n => .record n
  | .alias n => if n = x then body else .alias n
  | .const t => .const (subst x body t)
  | .ptr t => .ptr (subst x body t)
  | .array n t => .array n (subst x body t)
  | .fn p r => .fn (subst x body p) (subst x body r)

/-- Put `const` where it belongs: once, and on the elements of an array. -/
def addConst : Ty → Ty
  | .const t => .const t
  | .array n t => .array n (addConst t)
  | t => .const t

def settle : Ty → Ty
  | .const t => addConst (settle t)
  | .ptr t => .ptr (settle t)
  | .array n t => .array n (settle t)
  | .fn p r => .fn (settle p) (settle r)
  | t => t

def expand : Aliases → Ty → Ty
  | [], t => t
  | (x, body) :: older, t => expand older (subst x body t)

/-- The type itself, without its spelling. -/
def resolve (Γ : Aliases) (t : Ty) : Ty := settle (expand Γ t)

/-! ## One type, any spelling -/

theorem at_subst (R : Reading α) (names : Name → α) (x : Name) (body t : Ty) :
    R.at names (subst x body t) =
      R.at (fun n => if n = x then R.at names body else names n) t := by
  induction t with
  | scalar | record => rfl
  | alias n => by_cases h : n = x <;> simp [subst, Reading.at, h]
  | const t ih | ptr t ih | array _ t ih => simp [subst, Reading.at, ih]
  | fn p r ihp ihr => simp [subst, Reading.at, ihp, ihr]

theorem of_expand (R : Reading α) (Γ : Aliases) (t : Ty) :
    R.of [] (expand Γ t) = R.of Γ t := by
  induction Γ generalizing t with
  | nil => rfl
  | cons d older ih =>
    obtain ⟨x, body⟩ := d
    exact (ih _).trans (at_subst R _ x body t)

theorem at_addConst (R : Reading α) (names : Name → α) (t : Ty) :
    R.at names (addConst t) = R.const (R.at names t) := by
  induction t with
  | const t _ => simp [addConst, Reading.at, R.const_const]
  | array n t ih => simp [addConst, Reading.at, R.const_array, ih]
  | scalar | record | alias | ptr | fn => rfl

theorem at_settle (R : Reading α) (names : Name → α) (t : Ty) :
    R.at names (settle t) = R.at names t := by
  induction t with
  | const t ih => simp [settle, Reading.at, at_addConst, ih]
  | ptr t ih | array _ t ih => simp [settle, Reading.at, ih]
  | fn p r ihp ihr => simp [settle, Reading.at, ihp, ihr]
  | scalar | record | alias => rfl

/-- Looking names up on the way equals replacing them all first. -/
theorem reads_the_type (R : Reading α) (Γ : Aliases) (t : Ty) :
    R.of [] (resolve Γ t) = R.of Γ t :=
  (at_settle R _ _).trans (of_expand R Γ t)

/-- **A new spelling of the same type changes nothing** that a compiler
computes from it, on any target, whatever the typedefs of either release are. -/
theorem respelling_changes_nothing (R : Reading α) {Γ Δ : Aliases} {t u : Ty}
    (same : resolve Γ t = resolve Δ u) : R.of Γ t = R.of Δ u := by
  rw [← reads_the_type R Γ t, ← reads_the_type R Δ u, same]

/-! ## The C++ symbol tells types apart -/

/-- The letters of an Itanium type encoding. A scoped name is `N` ... `E`. -/
inductive Tok where
  | scalar (name : String)
  | nested | component (name : String) | close
  | undeclared
  | K | P | F
  | A (bound : Option Nat)
  deriving DecidableEq, Repr

def nameToks (n : Name) : List Tok := n.map .component ++ [.close]

/-- `const` in front of an encoding, following the two language rules. -/
def constToks : List Tok → List Tok
  | .K :: r => .K :: r
  | .A n :: r => .A n :: constToks r
  | r => .K :: r

theorem constToks_idem (l : List Tok) : constToks (constToks l) = constToks l := by
  induction l with
  | nil => rfl
  | cons a r ih => cases a <;> simp [constToks, ih]

def symbol : Reading (List Tok) where
  scalar s := [.scalar s]
  record n := .nested :: nameToks n
  undeclared n := .undeclared :: nameToks n
  const := constToks
  ptr r := .P :: r
  array n r := .A n :: r
  fn p r := .F :: p ++ r
  const_const := constToks_idem
  const_array _ _ := rfl

theorem nameToks_inj {n m : Name} {r s : List Tok}
    (h : nameToks n ++ r = nameToks m ++ s) : n = m ∧ r = s := by
  induction n generalizing m with
  | nil => cases m <;> simp_all [nameToks]
  | cons a n ih =>
    cases m with
    | nil => simp [nameToks] at h
    | cons b m =>
      simp only [nameToks, List.map_cons, List.cons_append, List.cons.injEq,
        Tok.component.injEq] at h
      obtain ⟨rfl, h⟩ := h
      obtain ⟨rfl, rfl⟩ := ih h
      exact ⟨rfl, rfl⟩

/-- `const` stands only where `settle` leaves it. -/
def Settled : Ty → Prop
  | .const (.const _) | .const (.array _ _) => False
  | .const t => Settled t
  | .ptr t | .array _ t => Settled t
  | .fn p r => Settled p ∧ Settled r
  | _ => True

theorem settled_addConst {t : Ty} (h : Settled t) : Settled (addConst t) := by
  induction t with
  | const t _ => exact h
  | array _ _ ih => exact ih h
  | scalar | record | alias | ptr | fn => exact h

theorem settled_settle (t : Ty) : Settled (settle t) := by
  induction t with
  | const t ih => exact settled_addConst ih
  | ptr _ ih | array _ _ ih => exact ih
  | fn _ _ ihp ihr => exact ⟨ihp, ihr⟩
  | scalar | record | alias => trivial

/-- The encoding of a settled type, spelled out. -/
def encode : Ty → List Tok
  | .scalar s => [.scalar s]
  | .record n => .nested :: nameToks n
  | .alias n => .undeclared :: nameToks n
  | .const t => .K :: encode t
  | .ptr t => .P :: encode t
  | .array n t => .A n :: encode t
  | .fn p r => .F :: encode p ++ encode r

theorem symbol_settled {t : Ty} (h : Settled t) : symbol.of [] t = encode t := by
  unfold Reading.of
  induction t with
  | scalar | record | alias => rfl
  | ptr t ih => simpa [Reading.at, symbol, encode] using ih h
  | array _ t ih => simpa [Reading.at, symbol, encode] using ih h
  | fn p r ihp ihr =>
    have hp := ihp h.1
    have hr := ihr h.2
    simp only [Reading.at, encode] at *
    rw [hp, hr]; rfl
  | const t ih =>
    cases t with
    | const | array => exact h.elim
    | scalar | record | alias | ptr | fn =>
      have := ih h
      simp only [Reading.at, encode] at *
      rw [this]; rfl

/-- No encoding is the beginning of another one. -/
theorem encode_prefix {t u : Ty} {r s : List Tok} (h : encode t ++ r = encode u ++ s) :
    t = u ∧ r = s := by
  induction t generalizing u r s with
  | scalar | record | alias =>
    cases u <;> simp [encode] at h ⊢
    all_goals first
      | exact h
      | exact nameToks_inj h
  | const t ih | ptr t ih =>
    cases u <;> simp [encode] at h ⊢
    all_goals exact ih h
  | array n t ih =>
    cases u <;> simp [encode] at h ⊢
    exact ⟨⟨h.1, (ih h.2).1⟩, (ih h.2).2⟩
  | fn p q ihp ihq =>
    cases u <;> simp [encode] at h ⊢
    have first := ihp h
    have second := ihq first.2
    exact ⟨⟨first.1, second.1⟩, second.2⟩

/-- **Equal symbols, equal types.** Together with
`respelling_changes_nothing` this makes resolution the exact notion: two
spellings share the C++ symbol if and only if they name one type. -/
theorem symbol_eq_iff (Γ Δ : Aliases) (t u : Ty) :
    symbol.of Γ t = symbol.of Δ u ↔ resolve Γ t = resolve Δ u := by
  refine ⟨fun h => ?_, respelling_changes_nothing symbol⟩
  have spelled := fun Γ t => symbol_settled (settled_settle (expand Γ t))
  rw [← reads_the_type symbol Γ t, ← reads_the_type symbol Δ u] at h
  have equal := (spelled Γ t).symm.trans (h.trans (spelled Δ u))
  exact (encode_prefix (r := []) (s := []) (by simpa using equal)).1

/-- **The last component does not identify a type.** For any two scopes
that differ, `x` in one and `x` in the other have different symbols. -/
theorem same_last_component_differs {a b : Name} (x : String) (h : a ≠ b)
    (Γ Δ : Aliases) :
    symbol.of Γ (.record (a ++ [x])) ≠ symbol.of Δ (.record (b ++ [x])) := by
  rw [Ne, ← reads_the_type symbol Γ, ← reads_the_type symbol Δ]
  have keep : ∀ (Γ : Aliases) (n : Name), resolve Γ (.record n) = .record n := by
    intro Γ n
    induction Γ with
    | nil => rfl
    | cons _ _ ih => exact ih
  rw [keep, keep]
  intro same
  have := (symbol_eq_iff [] [] _ _).mp same
  simp [resolve, expand, settle] at this
  exact h this

/-! ## Examples -/

private def int := Ty.scalar "int"

/-- `typedef const int ci; const ci *` is `const int *`. -/
example : resolve [(["ci"], .const int)] (.ptr (.const (.alias ["ci"]))) =
    .ptr (.const int) := by decide
/-- `typedef int row[4]; const row` is an array of four `const int`. -/
example : resolve [(["row"], .array (some 4) int)] (.const (.alias ["row"])) =
    .array (some 4) (.const int) := by decide
/-- The breaking sibling: the alias kept its name and got another target. -/
theorem retargeted_alias_is_another_type :
    symbol.of [(["id"], int)] (.ptr (.alias ["id"])) ≠
      symbol.of [(["id"], .scalar "long")] (.ptr (.alias ["id"])) := by decide

end AbiLean.TypeSpelling
