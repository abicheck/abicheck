/-!
# Two outcomes of a declaration edit

A release is judged by two clients of the old one:

* the *old client*, compiled against the old header and linked to the old
  library, started with the new library (`OldClient`);
* the *rebuilt client*, the same source compiled against the new header
  (`Rebuilt`).

This module defines both outcomes and proves the facts every family uses. A
family module computes its rows from declarations; no row states an outcome.
-/
namespace AbiLean.ApiBasis

inductive OldClient where
  | keeps | breaks
  deriving DecidableEq, Repr

inductive Rebuilt where
  | accepts | rejects | differs
  deriving DecidableEq, Repr

def OldClient.text : OldClient → String
  | .keeps => "keeps"
  | .breaks => "breaks"

def Rebuilt.text : Rebuilt → String
  | .accepts => "accepts"
  | .rejects => "rejects"
  | .differs => "differs"

/-- One exported line: the edit class, the operator that generates the edit,
and the two computed outcomes. -/
structure Row where
  cls : String
  edit : String
  old : OldClient
  rebuilt : Rebuilt

def Row.csv (r : Row) : String :=
  s!"{r.cls},{r.edit},{r.old.text},{r.rebuilt.text}"

/-! ## The dynamic linker

A library maps a symbol to the contract its definition implements: whatever
the two sides must agree on and the symbol does not say (registers, result
class, record layout, slot order). A built client is the list of the symbols
it imports, each with the contract it was compiled for. -/

section Linker
variable {σ κ : Type} [DecidableEq σ] [DecidableEq κ]

abbrev Library (σ κ : Type) := List (σ × κ)

def bind (lib : Library σ κ) (s : σ) : Option κ :=
  (lib.find? fun e => e.1 = s).map (·.2)

def serves (lib : Library σ κ) (need : σ × κ) : Bool :=
  bind lib need.1 = some need.2

/-- The old client keeps running iff the new library serves every import. -/
def oldClient (needs : List (σ × κ)) (new : Library σ κ) : OldClient :=
  if needs.all (serves new) then .keeps else .breaks

theorem keeps_iff (needs : List (σ × κ)) (new : Library σ κ) :
    oldClient needs new = .keeps ↔ ∀ n ∈ needs, bind new n.1 = some n.2 := by
  unfold oldClient
  by_cases h : needs.all (serves new) = true
  · simp only [h, if_true, true_iff]
    intro n hn
    have := List.all_eq_true.mp h n hn
    simpa [serves] using this
  · simp only [h]
    constructor
    · intro contra; cases contra
    · intro all
      exact absurd (List.all_eq_true.mpr fun n hn => by simpa [serves] using all n hn) h

theorem breaks_iff (needs : List (σ × κ)) (new : Library σ κ) :
    oldClient needs new = .breaks ↔ ∃ n ∈ needs, bind new n.1 ≠ some n.2 := by
  constructor
  · intro h
    apply Classical.byContradiction
    intro none
    have : oldClient needs new = .keeps := (keeps_iff needs new).mpr fun n hn =>
      Classical.byContradiction fun ne => none ⟨n, hn, ne⟩
    rw [this] at h; cases h
  · rintro ⟨n, hn, ne⟩
    cases h : oldClient needs new with
    | breaks => rfl
    | keeps => exact absurd ((keeps_iff needs new).mp h n hn) ne

omit [DecidableEq κ] in
/-- Exports added after the old ones cannot rebind a symbol a client imports. -/
theorem bind_append (lib more : Library σ κ) (s : σ) (k : κ)
    (h : bind lib s = some k) : bind (lib ++ more) s = some k := by
  unfold bind at *
  cases f : lib.find? (fun e => decide (e.1 = s)) with
  | none => rw [f] at h; cases h
  | some e => rw [List.find?_append, f]; rw [f] at h; exact h

theorem adding_exports_keeps (needs : List (σ × κ)) (lib more : Library σ κ)
    (linked : oldClient needs lib = .keeps) :
    oldClient needs (lib ++ more) = .keeps :=
  (keeps_iff _ _).mpr fun n hn => bind_append lib more _ _ ((keeps_iff _ _).mp linked n hn)

/-- An import the new library does not define breaks the client. -/
theorem missing_symbol_breaks (needs : List (σ × κ)) (new : Library σ κ)
    (n : σ × κ) (used : n ∈ needs) (gone : bind new n.1 = none) :
    oldClient needs new = .breaks :=
  (breaks_iff _ _).mpr ⟨n, used, by rw [gone]; simp⟩

/-- A symbol whose name does not record an edit binds, and breaks at the call. -/
theorem changed_contract_breaks (needs : List (σ × κ)) (new : Library σ κ)
    (n : σ × κ) (k : κ) (used : n ∈ needs) (binds : bind new n.1 = some k)
    (ne : k ≠ n.2) : oldClient needs new = .breaks :=
  (breaks_iff _ _).mpr ⟨n, used, by rw [binds]; intro h; exact ne (Option.some.inj h)⟩

end Linker

/-! ## The compiler

Compiling the client source gives each of its uses a result, or `none` when
the use is ill-formed. -/

section Compiler
variable {ρ : Type} [DecidableEq ρ]

def rebuilt (old new : List (Option ρ)) : Rebuilt :=
  if new.any Option.isNone then .rejects
  else if old = new then .accepts
  else .differs

theorem same_results_accept (rs : List (Option ρ)) (ok : rs.any Option.isNone = false) :
    rebuilt rs rs = .accepts := by simp [rebuilt, ok]

theorem ill_formed_rejects (old new : List (Option ρ)) (h : none ∈ new) :
    rebuilt old new = .rejects := by
  have : new.any Option.isNone = true := List.any_eq_true.mpr ⟨none, h, rfl⟩
  simp [rebuilt, this]

end Compiler

end AbiLean.ApiBasis
