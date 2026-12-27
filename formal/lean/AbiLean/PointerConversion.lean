import AbiLean.ByValueReach

/-
  A pointer type replaced by another one: `T *` and `void *`, or `const`
  behind the pointer. Three questions, three answers:

  * layout does not depend on the pointee (`Outside.layout_from_outside`);
  * the C++ symbol does (`symbol_follows_the_type`), a C symbol does not;
  * whether source still compiles is directional, and C and C++ differ.

  `PointerCall.lean` treats one level of `const` on `int *`. Here a type has
  any number of levels and `void`. A conversion is implicit and unqualified:
  no cast, no diagnostic in strict mode.
  Not modelled: volatile and restrict, function pointers, derived-to-base
  conversions, arrays, null pointer constants and references.
-/
namespace AbiLean.PointerConversion

/-! ## The value and the symbol -/

namespace Outside
open TypeSpelling ByValueReach

/-- A type without what is behind its pointers and without `const`. -/
def outside : Ty → Ty
  | .const t => outside t
  | .ptr _ => .ptr (.scalar "void")
  | .array n t => .array n (outside t)
  | .fn _ _ => .fn (.scalar "void") (.scalar "void")
  | t => t

def aliases (Γ : Aliases) : Aliases := Γ.map fun d => (d.1, outside d.2)
def records (Δ : Records) : Records := Δ.map fun d => (d.1, d.2.map outside)

theorem at_outside (T : Target) (k : Name → Option RecursiveLayout.Summary)
    (names : Name → Option RecursiveLayout.Summary) (t : Ty) :
    (layoutReading T k).at names (outside t) = (layoutReading T k).at names t := by
  induction t with
  | scalar | record | alias | ptr | fn => rfl
  | const t ih => exact ih
  | array n t ih => simp only [outside, Reading.at, ih]

theorem of_outside (T : Target) (k : Name → Option RecursiveLayout.Summary) (Γ : Aliases)
    (t : Ty) : (layoutReading T k).of (aliases Γ) (outside t) = (layoutReading T k).of Γ t := by
  have names : (layoutReading T k).names (aliases Γ) = (layoutReading T k).names Γ := by
    induction Γ with
    | nil => rfl
    | cons d older ih =>
      funext n
      simp only [aliases, List.map_cons, Reading.names] at ih ⊢
      rw [ih, at_outside]
  unfold Reading.of
  rw [names, at_outside]

theorem known_outside (T : Target) (Γ : Aliases) (Δ : Records) :
    known T (aliases Γ) (records Δ) = known T Γ Δ := by
  induction Δ with
  | nil => rfl
  | cons d older ih =>
    funext n
    simp only [records, List.map_cons, known, List.map_map] at ih ⊢
    rw [ih]
    have same : ((layoutReading T (known T Γ older)).of (aliases Γ)) ∘ outside =
        (layoutReading T (known T Γ older)).of Γ := funext (of_outside T _ Γ)
    rw [same]

/-- **Size, alignment and so every offset depend only on the outside.**
Two releases may differ in anything behind a pointer, in every typedef,
field, array and nested record at once: `H *` may become `void *`, and a
callback may take `const T *` for `T *`. Pointers share one passing class. -/
theorem layout_from_outside (T : Target) {Γ Γ' : Aliases} {Δ Δ' : Records} {t u : Ty}
    (typedefs : aliases Γ = aliases Γ') (bodies : records Δ = records Δ')
    (type : outside t = outside u) : layout T Γ Δ t = layout T Γ' Δ' u := by
  unfold layout
  rw [← of_outside T _ Γ t, ← of_outside T _ Γ' u, ← known_outside T Γ Δ,
    ← known_outside T Γ' Δ', typedefs, bodies, type]

/-- The breaking sibling: one indirection less is another outside, and here
another size. -/
theorem lost_indirection :
    let T : Target := ⟨fun s => if s = "int" then some ⟨4, 4, by decide, by decide⟩ else none,
      ⟨8, 8, by decide, by decide⟩⟩
    (layout T [] [] (.ptr (.scalar "int"))).map (·.size) = some 8 ∧
      (layout T [] [] (.scalar "int")).map (·.size) = some 4 := by decide

end Outside

open TypeSpelling in
/-- **In C++ the old caller asks for the old symbol**, so a change behind the
pointer keeps the import only when both spell one type. -/
theorem symbol_follows_the_type (Γ Δ : Aliases) (t u : Ty) :
    symbol.of Γ (.ptr t) = symbol.of Δ (.ptr u) ↔ resolve Γ t = resolve Δ u := by
  have inner : ∀ (Γ : Aliases) (t : Ty), expand Γ (.ptr t) = .ptr (expand Γ t) := by
    intro Γ
    induction Γ with
    | nil => intro _; rfl
    | cons d older ih => intro t; exact ih _
  rw [symbol_eq_iff]
  simp only [resolve, inner, settle, Ty.ptr.injEq]

/-! ## Implicit conversions -/

inductive Base where
  | void
  | object (n : Nat)
  deriving DecidableEq, Repr

/-- `const` of what the pointer points to, then of each deeper pointee.
`H *const *` is `⟨H, true, [false]⟩`. -/
structure Pointer where
  base : Base
  first : Bool
  deeper : List Bool
  deriving DecidableEq, Repr

def Pointer.isVoid (p : Pointer) : Bool := p.base == .void && p.deeper.isEmpty

/-- May `const` be added? `true` stands for `const`. -/
def adds (a b : Bool) : Bool := !a || b

/-- C++ [conv.qual]: `const` may be added at a level when every level outside
it is `const` in the target. `outer` says whether that holds so far. -/
def qualifies : Bool → List Bool → List Bool → Bool
  | _, [], [] => true
  | outer, a :: as, b :: bs => (a == b || (!a && b && outer)) && qualifies (outer && b) as bs
  | _, _, _ => false

def cpp (p q : Pointer) : Bool :=
  (p.base == q.base && qualifies true (p.first :: p.deeper) (q.first :: q.deeper)) ||
    (q.isVoid && adds p.first q.first)

/-- C17 6.3.2.3 and 6.5.16.1: `const` may be added to the pointee itself, and
`void *` converts to and from every object pointer. -/
def c (p q : Pointer) : Bool :=
  adds p.first q.first &&
    (p.isVoid || q.isVoid || (p.base == q.base && p.deeper == q.deeper))

/-! ## What an old call or use still accepts -/

/-- For a reflexive and transitive conversion, one test decides all clients. -/
theorem parameter_exact {α : Type} (conv : α → α → Bool) (refl : ∀ a, conv a a = true)
    (trans : ∀ a b d, conv a b = true → conv b d = true → conv a d = true) (old new : α) :
    (∀ argument, conv argument old = true → conv argument new = true) ↔ conv old new = true :=
  ⟨fun h => h old (refl old), fun h a ha => trans a old new ha h⟩

theorem result_exact {α : Type} (conv : α → α → Bool) (refl : ∀ a, conv a a = true)
    (trans : ∀ a b d, conv a b = true → conv b d = true → conv a d = true) (old new : α) :
    (∀ use, conv old use = true → conv new use = true) ↔ conv new old = true :=
  ⟨fun h => h old (refl old), fun h u hu => trans new old u h hu⟩

theorem qualifies_refl (outer : Bool) (l : List Bool) : qualifies outer l l = true := by
  induction l generalizing outer with
  | nil => rfl
  | cons a l ih => simp [qualifies, ih]

theorem qualifies_trans {x y : Bool} {a b d : List Bool} (hxy : x = true → y = true)
    (hab : qualifies x a b = true) (hbd : qualifies y b d = true) : qualifies y a d = true := by
  induction a generalizing x y b d with
  | nil => cases b <;> cases d <;> simp_all [qualifies]
  | cons p a ih =>
    cases b with
    | nil => simp [qualifies] at hab
    | cons q b =>
      cases d with
      | nil => simp [qualifies] at hbd
      | cons r d =>
        simp only [qualifies, Bool.and_eq_true] at hab hbd ⊢
        refine ⟨?_, ih (x := x && q) (y := y && r) ?_ hab.2 hbd.2⟩
        · have h1 := hab.1
          have h2 := hbd.1
          cases x <;> cases y <;> cases p <;> cases q <;> cases r <;> simp_all
        · have h2 := hbd.1
          cases x <;> cases y <;> cases q <;> cases r <;> simp_all

theorem qualifies_first {x a b : Bool} {as bs : List Bool}
    (h : qualifies x (a :: as) (b :: bs) = true) : adds a b = true := by
  simp only [qualifies, Bool.and_eq_true] at h
  have := h.1
  cases a <;> cases b <;> simp_all [adds]

theorem cpp_refl (p : Pointer) : cpp p p = true := by simp [cpp, qualifies_refl]

theorem cpp_trans (p q r : Pointer) (hpq : cpp p q = true) (hqr : cpp q r = true) :
    cpp p r = true := by
  have adds_trans : ∀ a b d, adds a b = true → adds b d = true → adds a d = true := by decide
  simp only [cpp, Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at *
  rcases hqr with ⟨base, qual⟩ | ⟨void, add⟩
  · rcases hpq with ⟨base', qual'⟩ | ⟨void', add'⟩
    · exact .inl ⟨base'.trans base, qualifies_trans (fun h => h) qual' qual⟩
    · refine .inr ⟨?_, adds_trans _ _ _ add' (qualifies_first qual)⟩
      obtain ⟨qb, qf, qd⟩ := q
      obtain ⟨rb, rf, rd⟩ := r
      cases qd <;> cases rd <;> simp_all [Pointer.isVoid, qualifies]
  · refine .inr ⟨void, ?_⟩
    rcases hpq with ⟨_, qual'⟩ | ⟨_, add'⟩
    · exact adds_trans _ _ _ (qualifies_first qual') add
    · exact adds_trans _ _ _ add' add

/-- **C++: a parameter may only widen**, whatever the caller passes. -/
theorem cpp_parameter (old new : Pointer) :
    (∀ argument, cpp argument old = true → cpp argument new = true) ↔ cpp old new = true :=
  parameter_exact cpp cpp_refl cpp_trans old new

/-- **C++: a result may only narrow**, whatever the caller does with it. -/
theorem cpp_result (old new : Pointer) :
    (∀ use, cpp old use = true → cpp new use = true) ↔ cpp new old = true :=
  result_exact cpp cpp_refl cpp_trans old new

/-! ## `H *` and `void *` -/

def H : Pointer := ⟨.object 0, false, []⟩
def G : Pointer := ⟨.object 1, false, []⟩
def voidPtr : Pointer := ⟨.void, false, []⟩

/-- In C an object pointer may become `void *` as a parameter and as a result:
each caller converts silently in both directions. -/
theorem c_to_void (old : Pointer) :
    (∀ argument, c argument old = true → c argument ⟨.void, old.first, []⟩ = true) ∧
      (∀ use, c old use = true → c ⟨.void, old.first, []⟩ use = true) := by
  constructor <;> intro p h <;> simp_all [c, Pointer.isVoid]

/-- The other direction loses the callers that passed something else. The
conversion `void *` to `H *` exists in C, yet it does not decide the question:
C conversions do not compose. -/
theorem c_from_void :
    c voidPtr H = true ∧ c G voidPtr = true ∧ c G H = false := by decide

/-- In C++ `void *` accepts more arguments and serves fewer uses. -/
theorem cpp_void_is_directional :
    cpp H voidPtr = true ∧ cpp voidPtr H = false := by decide

/-! ## `const` behind the pointer -/

/-- One level is directional in both languages. -/
theorem one_level :
    (cpp H ⟨.object 0, true, []⟩ = true ∧ cpp ⟨.object 0, true, []⟩ H = false) ∧
      (c H ⟨.object 0, true, []⟩ = true ∧ c ⟨.object 0, true, []⟩ H = false) := by decide

/-- Two levels: `H **` converts to `const H **` in neither language, and to
`const H *const *` only in C++. -/
theorem two_levels :
    let from' : Pointer := ⟨.object 0, false, [false]⟩
    cpp from' ⟨.object 0, false, [true]⟩ = false ∧ c from' ⟨.object 0, false, [true]⟩ = false ∧
      cpp from' ⟨.object 0, true, [true]⟩ = true ∧ c from' ⟨.object 0, true, [true]⟩ = false := by
  decide

end AbiLean.PointerConversion
