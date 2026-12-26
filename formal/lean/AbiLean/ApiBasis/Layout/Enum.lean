import AbiLean.ApiBasis.Layout.Interface
import AbiLean.EnumFragment

/-!
# Enums: values, underlying type, scope

An enumerator without an initializer is one more than the one before it
(C11 6.7.2.2/3, [dcl.enum]/2). `values_fragment` identifies this with the
proved `AbiLean.EnumFragment.values`. The underlying type is the stated one,
`int` for a scoped enum without one, and otherwise the type GCC and Clang
choose: 32 bits unless a value needs more.
-/
namespace AbiLean.ApiBasis.Enum

inductive Init where
  | next
  | val (v : Int)
  /-- `= OTHER`, an enumerator declared earlier. -/
  | same (other : String)
  deriving DecidableEq, Repr

structure Enumerator where
  name : String
  init : Init := .next
  /-- What the library does when it is passed: a rename keeps it. -/
  means : String := name
  deriving DecidableEq, Repr

structure Decl where
  enumerators : List Enumerator
  isScoped : Bool := false
  /-- A stated underlying type: bytes, signed. -/
  underlying : Option (Nat × Bool) := none
  /-- `__attribute__((packed))` or `-fshort-enums`. -/
  short : Bool := false
  /-- The enumerators are in the header (`false`: an opaque declaration). -/
  defined : Bool := true
  declared : Bool := true
  deriving DecidableEq, Repr

def Init.eval (i : Init) (before : List (Enumerator × Int)) (last : Int) : Int :=
  match i with
  | .next => last + 1
  | .val v => v
  | .same n => ((before.find? fun p => p.1.name = n).map (·.2)).getD 0

def valuesFrom (before : List (Enumerator × Int)) (last : Int) :
    List Enumerator → List (Enumerator × Int)
  | [] => []
  | e :: es =>
    let v := e.init.eval before last
    (e, v) :: valuesFrom (before ++ [(e, v)]) v es

def Decl.values (d : Decl) : List (Enumerator × Int) := valuesFrom [] (-1) d.enumerators

def Decl.type (d : Decl) : Nat × Bool :=
  let vs := d.values.map (·.2)
  let signed := vs.any (· < 0)
  let fits (bytes : Nat) := vs.all fun v =>
    if signed then decide (-(2 ^ (8 * bytes - 1) : Int) ≤ v ∧ v < 2 ^ (8 * bytes - 1))
    else decide (v < (2 ^ (8 * bytes) : Int))
  match d.underlying with
  | some t => t
  | none =>
    if d.isScoped then (4, true)
    else if d.short then ((([1, 2, 4].find? fits).getD 8), signed)
    else (if fits 4 then 4 else 8, signed)

inductive Use where
  /-- Passes the enumerator that means `m`, spelled `name`, to the library,
  which acts on it; `qualified` spells it `E::name`. -/
  | pass (means name : String) (qualified : Bool := false)
  /-- Uses the enumerator's number itself. -/
  | value (name : String) (qualified : Bool := false)
  /-- Lets the enumerator convert to an integer implicitly. -/
  | toInt (name : String)
  /-- Stores an object of the type that the library reads or writes. -/
  | hold
  deriving DecidableEq, Repr

inductive Answer where
  | number (v : Int)
  /-- Its sign matters only to a reader of a number, and that is `number`. -/
  | object (bytes : Nat)
  deriving DecidableEq, Repr

def Decl.meaning (d : Decl) (m : String) : Option Int :=
  (d.values.find? fun p => p.1.means = m).map (·.2)

def Decl.named (d : Decl) (n : String) (qualified : Bool) : Option Int :=
  if d.declared && d.defined && (qualified || !d.isScoped) then
    (d.values.find? fun p => p.1.name = n).map (·.2)
  else none

def Decl.answer (d : Decl) : Use → Option Answer
  | .pass m _ _ => (d.meaning m).map .number
  | .value .. | .toInt _ => none
  | .hold => some (.object d.type.1)

/-- The library answers one number per meaning, whatever its value. -/
def Decl.run (d : Decl) : Use → Option Int
  | .pass _ n q => (d.named n q).map fun _ => 0
  | .value n q => d.named n q
  | .toInt n => if d.isScoped then none else d.named n false
  | .hold => if d.declared then some 0 else none

def compiledIn : Use → Bool
  | .value .. | .toInt _ => false
  | _ => true

def iface : Interface Decl :=
  .direct Use Answer Int Decl.answer compiledIn Decl.run

/-! ## The values are those of `AbiLean.EnumFragment` -/

def ofFragment : EnumFragment.Init → Init
  | .imp => .next | .z => .val 0 | .two => .val 2 | .neg => .val (-1)

theorem values_fragment (l : List EnumFragment.Init) (name : EnumFragment.Init → String)
    (before : List (Enumerator × Int)) (last : Int) :
    (valuesFrom before last (l.map fun i => { name := name i, init := ofFragment i })).map (·.2) =
      EnumFragment.valsFrom last l := by
  induction l generalizing before last with
  | nil => rfl
  | cons i is ih =>
    have h : (ofFragment i).eval before last = i.next last := by cases i <;> rfl
    simp only [List.map_cons, valuesFrom, h, EnumFragment.valsFrom, ih]

/-! ## Rules for every enum -/

theorem valuesFrom_append (a b : List Enumerator) (before : List (Enumerator × Int))
    (last : Int) :
    ∃ more, valuesFrom before last (a ++ b) = valuesFrom before last a ++ more := by
  induction a generalizing before last with
  | nil => exact ⟨valuesFrom before last b, rfl⟩
  | cons e es ih =>
    obtain ⟨more, h⟩ := ih (before ++ [(e, e.init.eval before last)]) (e.init.eval before last)
    exact ⟨more, by simp [valuesFrom, h]⟩

private theorem find_append {α : Type} (p : α → Bool) (a b : List α) (x : α)
    (h : a.find? p = some x) : (a ++ b).find? p = some x := by
  rw [List.find?_append, h]; rfl

/-- **Appending enumerators keeps every client that stores none**, and every
client that stores one while the underlying type stays. -/
theorem append_keeps (d : Decl) (more : List Enumerator) (uses : List Use)
    (type : ({ d with enumerators := d.enumerators ++ more } : Decl).type = d.type) :
    iface.old d { d with enumerators := d.enumerators ++ more } uses = .keeps := by
  unfold iface
  rw [direct_keeps_iff]
  intro q _ c a h
  obtain ⟨tail, e⟩ := valuesFrom_append d.enumerators more [] (-1)
  cases q with
  | pass m n b =>
    simp only [iface, Decl.answer, Decl.meaning, Decl.values] at h ⊢
    cases f : (valuesFrom [] (-1) d.enumerators).find? (fun p => decide (p.1.means = m)) with
    | none => rw [f] at h; cases h
    | some x =>
      rw [f] at h
      rw [e, find_append _ _ _ x f]
      exact h
  | value n b => cases c
  | toInt n => cases c
  | hold => simp only [iface, Decl.answer] at h ⊢; rw [type]; exact h

/-- Implicit enumerators count from the one before them: starting one later
raises every one of them, so an enumerator inserted without a value moves the
implicit ones after it. -/
theorem implicit_shift (es : List Enumerator) (implicit : ∀ e ∈ es, e.init = .next)
    (b b' : List (Enumerator × Int)) (last : Int) :
    (valuesFrom b' (last + 1) es).map (·.2) = ((valuesFrom b last es).map (·.2)).map (· + 1) := by
  induction es generalizing b b' last with
  | nil => rfl
  | cons e es ih =>
    have he := implicit e (List.mem_cons_self _ _)
    simp only [valuesFrom, he, Init.eval, List.map_cons]
    rw [ih fun x hx => implicit x (List.mem_cons_of_mem _ hx)]

/-- An enumerator the library now numbers differently, or no longer knows,
breaks every client that passes it. -/
theorem renumbered_breaks (o n : Decl) (uses : List Use) (m s : String) (q : Bool) (v : Int)
    (used : .pass m s q ∈ uses) (was : o.meaning m = some v) (ne : n.meaning m ≠ some v) :
    iface.old o n uses = .breaks := by
  apply direct_breaks _ _ _ o n uses (.pass m s q) (.number v) used rfl
  · show (o.meaning m).map _ = _; rw [was]; rfl
  · show (n.meaning m).map _ ≠ _
    cases h : n.meaning m with
    | none => simp
    | some w =>
      intro e
      simp only [Option.map_some', Option.some.injEq, Answer.number.injEq] at e
      exact ne (by rw [h, e])

/-- A client that only uses numbers has them compiled in: no edit of the enum
reaches it before it is rebuilt. -/
theorem numbers_are_compiled_in (o n : Decl) (uses : List Use)
    (only : ∀ q ∈ uses, compiledIn q = false) : iface.old o n uses = .keeps :=
  (direct_keeps_iff _ _ _ _ _ _).mpr fun q hq c => by rw [only q hq] at c; cases c

/-- Scope is not in a value, a size or a meaning: `enum` and `enum class` with
one stated underlying type are the same to every built client. -/
theorem scope_keeps (d : Decl) (s : Bool) (t : Nat × Bool) (h : d.underlying = some t)
    (uses : List Use) : iface.old d { d with isScoped := s } uses = .keeps :=
  direct_same_keeps _ _ _ _ _ (fun q => by
    cases q <;> simp [iface, Interface.direct, Decl.answer, Decl.meaning, Decl.values, Decl.type, h]) _

/-- A scoped enumerator is not named without its enum. -/
theorem scoped_rejects_plain (o n : Decl) (uses : List Use) (m s : String)
    (used : .pass m s ∈ uses) (sc : n.isScoped = true) :
    iface.new o n uses = .rejects :=
  iface.ill_formed_use_rejects o n uses _ used (by
    simp [iface, Interface.direct, Decl.run, Decl.named, sc])

/-- Withdrawing the enumerators from the header moves no value: the old client
keeps, and any source that names one is rejected. -/
theorem opaque_keeps_and_rejects (d : Decl) (uses : List Use) (m s : String) (q : Bool)
    (used : .pass m s q ∈ uses) :
    iface.old d { d with defined := false } uses = .keeps ∧
      iface.new d { d with defined := false } uses = .rejects :=
  ⟨direct_same_keeps _ _ _ _ _ (fun q => by cases q <;> rfl) _,
    iface.ill_formed_use_rejects _ _ _ _ used (by simp [iface, Interface.direct, Decl.run, Decl.named])⟩

end AbiLean.ApiBasis.Enum
