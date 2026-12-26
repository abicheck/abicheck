import AbiLean.ApiBasis.Core

/-!
# What a built client holds and what a library provides

A client built from a header holds answers the compiler took from it: a member
offset, a `sizeof`, "slot 2 is `f`", an argument register. The library was
compiled with its own answers. The old client keeps running iff the new
library still provides each answer it holds: the linker rule of `Core`, whose
symbols and contracts are here any key and answer.

`Interface` is what one kind of declaration (record, class, enum, function)
supplies; every row of this family is `Edit.row` of one of its instances.
-/
namespace AbiLean.ApiBasis

structure Interface (δ : Type) where
  Use : Type
  Key : Type
  Answer : Type
  Result : Type
  [decK : DecidableEq Key]
  [decA : DecidableEq Answer]
  [decR : DecidableEq Result]
  /-- What compiling the use against the header leaves in the binary. -/
  holds : δ → Use → List (Key × Answer)
  /-- What a library built from the declarations answers. -/
  provides : δ → Key → Option Answer
  /-- What the client source yields against the header; `none`: ill-formed. -/
  run : δ → Use → Option Result
  /-- The declarations are ones the three functions above are right about. -/
  admitted : δ → Bool := fun _ => true

attribute [instance] Interface.decK Interface.decA Interface.decR

structure Edit {δ : Type} (I : Interface δ) where
  cls : String
  edit : String
  old : δ
  new : δ
  uses : List I.Use

namespace Interface
variable {δ : Type} (I : Interface δ)

def held (d : δ) (us : List I.Use) : List (I.Key × I.Answer) := us.flatMap (I.holds d)

/-- The part of *d*'s library that answers the keys *ks* asks for. -/
def library (d : δ) (ks : List (I.Key × I.Answer)) : Library I.Key I.Answer :=
  ks.filterMap fun k => (I.provides d k.1).map (k.1, ·)

def old (o n : δ) (us : List I.Use) : OldClient :=
  oldClient (I.held o us) (I.library n (I.held o us))

def new (o n : δ) (us : List I.Use) : Rebuilt :=
  rebuilt (us.map (I.run o)) (us.map (I.run n))

/-- Looking a key up gives what the library provides for it. -/
theorem bind_library (d : δ) (ks : List (I.Key × I.Answer)) (k : I.Key × I.Answer)
    (h : k ∈ ks) : bind (I.library d ks) k.1 = I.provides d k.1 := by
  have key : ∀ (ks : List (I.Key × I.Answer)) (x : I.Key × I.Answer),
      x ∈ I.library d ks → I.provides d x.1 = some x.2 := by
    intro ks x hx
    simp only [library, List.mem_filterMap] at hx
    obtain ⟨r, -, hr⟩ := hx
    cases b : I.provides d r.1 with
    | none => simp [b] at hr
    | some w =>
      simp only [b, Option.map_some', Option.some.injEq] at hr
      rw [← hr]
      exact b
  cases f : (I.library d ks).find? (fun e => decide (e.1 = k.1)) with
  | some e =>
    have eq : e.1 = k.1 := by simpa using List.find?_some f
    have := key ks e (List.mem_of_find?_eq_some f)
    rw [eq] at this
    simp [bind, f, this]
  | none =>
    cases a : I.provides d k.1 with
    | none => simp [bind, f]
    | some v =>
      have mem : (k.1, v) ∈ I.library d ks :=
        List.mem_filterMap.mpr ⟨k, h, by simp [a]⟩
      have := List.find?_eq_none.mp f _ mem
      simp at this

/-- **The old client keeps iff the library provides every answer it holds.** -/
theorem old_keeps_iff (o n : δ) (us : List I.Use) :
    I.old o n us = .keeps ↔
      ∀ u ∈ us, ∀ k ∈ I.holds o u, I.provides n k.1 = some k.2 := by
  unfold old
  rw [keeps_iff]
  constructor
  · intro h u hu k hk
    have m : k ∈ I.held o us := List.mem_flatMap.mpr ⟨u, hu, hk⟩
    rw [← I.bind_library n _ k m]
    exact h k m
  · intro h k hk
    obtain ⟨u, hu, hk'⟩ := List.mem_flatMap.mp hk
    rw [I.bind_library n _ k hk]
    exact h u hu k hk'

/-- One answer the library changed or withdrew is enough to break a client. -/
theorem old_breaks_of (o n : δ) (us : List I.Use) (u : I.Use) (k : I.Key × I.Answer)
    (used : u ∈ us) (held : k ∈ I.holds o u) (changed : I.provides n k.1 ≠ some k.2) :
    I.old o n us = .breaks := by
  cases h : I.old o n us with
  | breaks => rfl
  | keeps => exact absurd ((I.old_keeps_iff o n us).mp h u used k held) changed

/-- The old side is sound: a library provides what clients of its own header
hold. -/
def Sound (d : δ) (us : List I.Use) : Prop :=
  ∀ u ∈ us, ∀ k ∈ I.holds d u, I.provides d k.1 = some k.2

/-- An edit that changes nothing the library provides keeps every client,
whatever it uses. -/
theorem same_library_keeps (o n : δ) (same : ∀ k, I.provides n k = I.provides o k)
    (us : List I.Use) (sound : I.Sound o us) : I.old o n us = .keeps :=
  (I.old_keeps_iff o n us).mpr fun u hu k hk => (same k.1).trans (sound u hu k hk)

/-- An edit that changes no result leaves every valid source as it was. -/
theorem same_results_accept (o n : δ) (us : List I.Use)
    (same : ∀ u ∈ us, I.run n u = I.run o u) (valid : ∀ u ∈ us, (I.run o u).isSome) :
    I.new o n us = .accepts := by
  have e : us.map (I.run n) = us.map (I.run o) := List.map_congr_left same
  unfold new
  rw [e]
  apply AbiLean.ApiBasis.same_results_accept
  rw [List.any_eq_false]
  intro x hx
  obtain ⟨q, hq, rfl⟩ := List.mem_map.mp hx
  have := valid q hq
  cases h : I.run o q <;> simp_all

/-- One use the new header does not accept rejects the client source. -/
theorem ill_formed_use_rejects (o n : δ) (us : List I.Use) (u : I.Use)
    (used : u ∈ us) (bad : I.run n u = none) : I.new o n us = .rejects :=
  ill_formed_rejects _ _ (List.mem_map.mpr ⟨u, used, bad⟩)

end Interface

/-- An interface whose client holds, for a use, the header's one answer to it. -/
def Interface.direct {δ : Type} (Use Answer Result : Type) [DecidableEq Use]
    [DecidableEq Answer] [DecidableEq Result] (answer : δ → Use → Option Answer)
    (compiledIn : Use → Bool) (run : δ → Use → Option Result) : Interface δ where
  Use := Use
  Key := Use
  Answer := Answer
  Result := Result
  holds := fun d u => if compiledIn u then ((answer d u).map (u, ·)).toList else []
  provides := answer
  run := run

section Direct
variable {δ Use Answer Result : Type} [DecidableEq Use] [DecidableEq Answer]
  [DecidableEq Result] (answer : δ → Use → Option Answer) (compiledIn : Use → Bool)
  (run : δ → Use → Option Result)

theorem direct_keeps_iff (o n : δ) (us : List Use) :
    (Interface.direct Use Answer Result answer compiledIn run).old o n us = .keeps ↔
      ∀ u ∈ us, compiledIn u = true → ∀ a, answer o u = some a → answer n u = some a := by
  rw [Interface.old_keeps_iff]
  constructor
  · intro h u hu c a ha
    exact h u hu (u, a) (by simp [Interface.direct, c, ha])
  · intro h u hu k hk
    simp only [Interface.direct] at hk ⊢
    split at hk
    · next c =>
      cases b : answer o u with
      | none => simp [b] at hk
      | some v =>
        simp only [b, Option.map_some', Option.toList_some, List.mem_singleton] at hk
        rw [hk]
        exact h u hu c v b
    · cases hk

theorem direct_breaks (o n : δ) (us : List Use) (u : Use) (a : Answer) (used : u ∈ us)
    (c : compiledIn u = true) (held : answer o u = some a) (changed : answer n u ≠ some a) :
    (Interface.direct Use Answer Result answer compiledIn run).old o n us = .breaks := by
  cases h : (Interface.direct Use Answer Result answer compiledIn run).old o n us with
  | breaks => rfl
  | keeps =>
    exact absurd ((direct_keeps_iff answer compiledIn run o n us).mp h u used c a held) changed

theorem direct_same_keeps (o n : δ) (same : ∀ u, answer n u = answer o u) (us : List Use) :
    (Interface.direct Use Answer Result answer compiledIn run).old o n us = .keeps :=
  (direct_keeps_iff answer compiledIn run o n us).mpr fun u _ _ _ h => (same u).trans h

end Direct

namespace Edit
variable {δ : Type} {I : Interface δ}

def row (e : Edit I) : Row :=
  { cls := e.cls, edit := e.edit
    old := I.old e.old e.new e.uses, rebuilt := I.new e.old e.new e.uses }

/-- The client compiles against the old header, runs on the old library, and
uses it: one without uses keeps and is accepted whatever the edit. Both sides
are declarations the model covers. -/
def wellFormed (e : Edit I) : Bool :=
  I.admitted e.old && I.admitted e.new && !e.uses.isEmpty && (e.uses.all fun u => (I.run e.old u).isSome) &&
    e.uses.all fun u => (I.holds e.old u).all fun k => I.provides e.old k.1 = some k.2

theorem old_side_runs (e : Edit I) (h : e.wellFormed = true) :
    I.old e.old e.old e.uses = .keeps := by
  rw [I.old_keeps_iff]
  intro u hu k hk
  simp only [wellFormed, Bool.and_eq_true, List.all_eq_true] at h
  simpa using h.2 u hu k hk

end Edit

/-! ## A release of several declarations

An edit that adds a declaration has no old client of it. Its client uses a
neighbour, and the row says that the neighbour is served and compiled as it
was. -/

/-- The declarations of a release by name; a use names the one it is of. -/
def Interface.named {δ : Type} (I : Interface δ) : Interface (List (String × δ)) where
  Use := String × I.Use
  Key := String × I.Key
  Answer := I.Answer
  Result := I.Result
  holds := fun r u => ((r.lookup u.1).map fun d =>
    (I.holds d u.2).map fun k => ((u.1, k.1), k.2)).getD []
  provides := fun r k => (r.lookup k.1).bind fun d => I.provides d k.2
  run := fun r u => (r.lookup u.1).bind fun d => I.run d u.2
  admitted := fun r => r.all fun d => I.admitted d.2

theorem lookup_append {δ : Type} (r more : List (String × δ)) (n : String) (d : δ)
    (h : r.lookup n = some d) : (r ++ more).lookup n = some d := by
  induction r with
  | nil => cases h
  | cons x r ih =>
    simp only [List.cons_append, List.lookup] at h ⊢
    split at h
    · exact h
    · exact ih h

/-- **For every kind of declaration: one added beside the old ones keeps every
client and leaves its source as it was.** -/
theorem added_declarations {δ : Type} (I : Interface δ) (r more : List (String × δ))
    (us : List I.named.Use) (sound : I.named.Sound r us)
    (valid : ∀ u ∈ us, (I.named.run r u).isSome) :
    I.named.old r (r ++ more) us = .keeps ∧ I.named.new r (r ++ more) us = .accepts := by
  constructor
  · rw [Interface.old_keeps_iff]
    intro u hu k hk
    have h := sound u hu k hk
    simp only [Interface.named] at h ⊢
    cases f : r.lookup k.1.1 with
    | none => simp [f] at h
    | some d => rw [f] at h; rw [lookup_append r more _ d f]; exact h
  · refine I.named.same_results_accept _ _ _ (fun u hu => ?_) valid
    have h := valid u hu
    simp only [Interface.named] at h ⊢
    cases f : r.lookup u.1 with
    | none => simp [f] at h
    | some d => rw [lookup_append r more _ d f]

end AbiLean.ApiBasis
