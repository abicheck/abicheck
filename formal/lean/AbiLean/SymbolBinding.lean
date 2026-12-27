/-
  Which definition an old program reaches in a new library.

  The linker looks a declaration's symbol up in the OLD library and records
  the name and its default version. The loader later looks that pair up in the
  NEW library. Neither the new header nor the new default version takes part.
  `safe_iff` turns this into a condition on the two libraries alone.

  A definition stands for everything a caller depends on: address, calling
  convention and behaviour. Two versions made by an alias are one definition.
  Modelled: ELF libraries whose symbols have versions, and symbol names given
  by a header, including `asm` labels.
  Not modelled: libraries without versions, the special rules for a request
  without a version, interposition by another library, `dlsym`, weak
  references, and copy relocation of variables (`DataObjects.lean`).
-/
namespace AbiLean.SymbolBinding

/-- One entry of the export table, with the definition of type `δ` behind it. -/
structure Entry (δ : Type) where
  name : String
  version : String
  /-- Written `name@@version`: new programs get this one. -/
  default : Bool
  definition : δ
  deriving DecidableEq, Repr

variable {δ : Type}

abbrev Library (δ : Type) := List (Entry δ)

/-- A header gives each declaration its symbol name. -/
abbrev Header := String → String

structure Request where
  name : String
  version : String
  deriving DecidableEq, Repr

/-- The loader takes the entry with the recorded name and version. -/
def load (lib : Library δ) (r : Request) : Option δ :=
  (lib.find? fun e => e.name == r.name && e.version == r.version).map Entry.definition

/-- The linker records the default version of the symbol. -/
def link (header : Header) (lib : Library δ) (declaration : String) : Option Request :=
  (lib.find? fun e => e.name == header declaration && e.default).map
    fun e => ⟨e.name, e.version⟩

/-- A program built with one release and run with another. -/
def run (header : Header) (built used : Library δ) (declaration : String) : Option δ :=
  (link header built declaration).bind (load used)

/-- What a linker accepts: one definition for each name and version. -/
def WellFormed (lib : Library δ) : Prop :=
  ∀ a ∈ lib, ∀ b ∈ lib, a.name = b.name → a.version = b.version → a = b

theorem load_member {lib : Library δ} (wf : WellFormed lib) {e : Entry δ} (he : e ∈ lib) :
    load lib ⟨e.name, e.version⟩ = some e.definition := by
  unfold load
  cases found : lib.find? fun a => a.name == e.name && a.version == e.version with
  | none => simpa using List.find?_eq_none.mp found e he
  | some a =>
    have mem := List.mem_of_find?_eq_some found
    have eq := List.find?_some found
    simp only [Bool.and_eq_true, beq_iff_eq] at eq
    rw [wf a mem e he eq.1 eq.2]
    rfl

theorem link_member {header : Header} {lib : Library δ} {d : String} {r : Request}
    (h : link header lib d = some r) :
    ∃ e ∈ lib, e.name = header d ∧ e.default = true ∧ r = ⟨e.name, e.version⟩ := by
  unfold link at h
  cases found : lib.find? fun e => e.name == header d && e.default with
  | none => simp [found] at h
  | some e =>
    have eq := List.find?_some found
    simp only [Bool.and_eq_true, beq_iff_eq] at eq
    simp only [found, Option.map_some', Option.some.injEq] at h
    exact ⟨e, List.mem_of_find?_eq_some found, eq.1, eq.2, h.symm⟩

/-- The new library still gives an old request the definition it had. -/
def Retained (old new : Library δ) (r : Request) : Prop := load new r = load old r

/-- **What keeps every old program working.** All declarations reach their old
definitions exactly when each default entry they were linked to is still
served by the same definition under the same name and version. -/
theorem safe_iff (header : Header) (old new : Library δ) (wf : WellFormed old) :
    (∀ d, run header old new d = run header old old d) ↔
      ∀ d, ∀ e ∈ old, link header old d = some ⟨e.name, e.version⟩ →
        load new ⟨e.name, e.version⟩ = some e.definition := by
  constructor
  · intro same d e he linked
    have := same d
    simp only [run, linked, Option.some_bind] at this
    rw [this, load_member wf he]
  · intro kept d
    unfold run
    cases linked : link header old d with
    | none => rfl
    | some r =>
      obtain ⟨e, he, _, _, rfl⟩ := link_member linked
      simp only [Option.some_bind]
      rw [kept d e he linked, load_member wf he]

/-- Take the default mark from every version of `name`. -/
def demote (name : String) (lib : Library δ) : Library δ :=
  lib.map fun e => if e.name = name then { e with default := false } else e

theorem load_demote (name : String) (lib : Library δ) (r : Request) :
    load (demote name lib) r = load lib r := by
  induction lib with
  | nil => rfl
  | cons e lib ih =>
    unfold load demote at *
    simp only [List.map_cons, List.find?_cons]
    have same : ∀ x : Entry δ, x = (if e.name = name then { e with default := false } else e) →
        x.name = e.name ∧ x.version = e.version ∧ x.definition = e.definition := by
      rintro x rfl; split <;> simp
    obtain ⟨hn, hv, hd⟩ := same _ rfl
    rw [hn, hv]
    split
    · simp [hd]
    · exact ih

theorem load_append_kept {old extra : Library δ} {r : Request} {d : δ}
    (h : load old r = some d) : load (old ++ extra) r = some d := by
  unfold load at *
  rw [List.find?_append]
  cases found : old.find? fun e => e.name == r.name && e.version == r.version with
  | none => simp [found] at h
  | some e => simpa [found] using h

/-- **A new default version is safe when the old entries stay.** Any new
entries, with any signature and behaviour, may follow the demoted ones. -/
theorem new_default_version_is_safe (header : Header) (old extra : Library δ)
    (wf : WellFormed old) (name : String) (d : String) :
    run header old (demote name old ++ extra) d = run header old old d := by
  refine (safe_iff header old _ wf).mpr (fun d e he _ => ?_) d
  apply load_append_kept
  rw [load_demote]
  exact load_member wf he

/-! ## Three ways to lose the old definition -/

private def one (version : String) (default : Bool) (n : Nat) : Entry Nat := ⟨"f", version, default, n⟩
private def old : Library Nat := [one "V1" true 1]

/-- The old version is kept as a name, but it is an alias of the new
function: the export table looks the same as in the safe case. -/
theorem rebound_version :
    run id old [one "V1" false 2, one "V2" true 2] "f" = some 2 ∧
      run id old [one "V1" false 1, one "V2" true 2] "f" = some 1 := by decide

/-- The old version is gone, though the function keeps its definition. -/
theorem dropped_version : run id old [one "V2" true 1] "f" = none := by decide

/-- Two labels change places. Every old name and version is still exported and
the new header is consistent with the new library, yet old programs call the
wrong function. So comparing the sets of exported names cannot establish
safety. -/
theorem swapped_labels :
    let before : Library Nat := [⟨"a", "V1", true, 1⟩, ⟨"b", "V1", true, 2⟩]
    let after : Library Nat := [⟨"a", "V1", true, 2⟩, ⟨"b", "V1", true, 1⟩]
    let swapped : Header := fun d => if d = "a" then "b" else "a"
    after.map (fun e => (e.name, e.version)) = before.map (fun e => (e.name, e.version)) ∧
      run swapped after after "a" = run id before before "a" ∧
      run id before after "a" ≠ run id before before "a" := by decide

end AbiLean.SymbolBinding
