/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiBasis.Composition

/-!
# Direct integer reads through a shared C and C++ header fragment

A client evaluates a list of expressions such as `int r = cfg.inner.n;`.
There are only initialized ordinary ints and public, non-overlapping aggregate
objects. A lexical environment lists declarations from inner to outer scope.
Member names within one aggregate are unique in the intended inputs. The
theorems allow arbitrary names, values, list lengths and nesting depths.

These are already elaborated objects. Parsing, declaration validity, integer
range checks, mutability, conversions, overloads, inheritance and user code
are outside the fragment. The observable result is the list of integers.
-/
namespace AbiLean.SourceProjection

inductive Value where
  | integer (n : Int)
  | record (members : List (String × Value))

abbrev Env := List (String × Value)

structure Use where
  name : String
  fields : List String

def lookup (env : Env) (x : String) := env.find? (fun d => d.1 == x)

def follow (v : Value) : List String → Option Int
  | [] => match v with
    | .integer n => some n
    | .record _ => none
  | f :: fs => match v with
    | .integer _ => none
    | .record fields => (lookup fields f).bind fun d => follow d.2 fs

def read (env : Env) (u : Use) : Option Int :=
  (lookup env u.name).bind fun d => follow d.2 u.fields

def verdict (old new : Env) (us : List Use) : ApiBasis.Rebuilt :=
  ApiBasis.rebuilt (us.map (read old)) (us.map (read new))

/- The declarative rules below use only membership, lexical precedence and
   object structure. In particular they do not inspect a compiler verdict. -/
def Missing (env : Env) (x : String) : Prop := ∀ d ∈ env, d.1 ≠ x

def Binds (env : Env) (x : String) (d : String × Value) : Prop :=
  d.1 = x ∧ ∃ before after, env = before ++ d :: after ∧ Missing before x

theorem lookup_none (env : Env) (x : String) : lookup env x = none ↔ Missing env x := by
  simp [lookup, Missing]

theorem lookup_some (env : Env) (x : String) (d : String × Value) :
    lookup env x = some d ↔ Binds env x d := by
  simp [lookup, List.find?_eq_some_iff_append, Binds, Missing]

inductive Mechanism where
  | missingName | nonRecord | missingField | nonInteger | changedInteger
  deriving DecidableEq, Repr

def mechanisms : List Mechanism :=
  [.missingName, .nonRecord, .missingField, .nonInteger, .changedInteger]

theorem mechanisms_complete (m : Mechanism) : m ∈ mechanisms := by cases m <;> decide

theorem mechanism_count : mechanisms.length = 5 ∧ mechanisms.Nodup := by decide

/-- Evidence for a mismatch with the previous integer at a particular use.
    `step` preserves the exact path to a fault at arbitrary depth. -/
inductive Fault (n : Int) : Value → List String → Mechanism → Prop where
  | changed (ne : i ≠ n) : Fault n (.integer i) [] .changedInteger
  | aggregate : Fault n (.record fields) [] .nonInteger
  | scalar : Fault n (.integer i) (f :: fs) .nonRecord
  | absent (h : Missing fields f) : Fault n (.record fields) (f :: fs) .missingField
  | step (h : Binds fields f d) (rest : Fault n d.2 fs m) :
      Fault n (.record fields) (f :: fs) m

theorem Fault.sound {n v fs m} (h : Fault n v fs m) :
    follow v fs ≠ some n ∧ (follow v fs = none ↔ m ≠ .changedInteger) := by
  induction h with
  | changed ne => simp [follow, ne]
  | aggregate | scalar => simp [follow]
  | absent h => simp [follow, (lookup_none _ _).mpr h]
  | step h _ ih => simpa [follow, (lookup_some _ _ _).mpr h] using ih

theorem fault_complete (n : Int) (v : Value) (fs : List String)
    (ne : follow v fs ≠ some n) : ∃ m, Fault n v fs m := by
  induction fs generalizing v with
  | nil =>
    cases v with
    | integer i => exact ⟨_, .changed (fun eq => ne (congrArg some eq))⟩
    | record => exact ⟨_, .aggregate⟩
  | cons f fs ih =>
    cases v with
    | integer => exact ⟨_, .scalar⟩
    | record fields =>
      cases h : lookup fields f with
      | none => exact ⟨_, .absent ((lookup_none _ _).mp h)⟩
      | some d =>
        obtain ⟨m, rest⟩ := ih d.2 (by simpa [follow, h] using ne)
        exact ⟨m, .step ((lookup_some _ _ _).mp h) rest⟩

def Explains (env : Env) (u : Use) (n : Int) (m : Mechanism) : Prop :=
  (Missing env u.name ∧ m = .missingName) ∨
  ∃ d, Binds env u.name d ∧ Fault n d.2 u.fields m

theorem Explains.sound {env u n m} (h : Explains env u n m) :
    read env u ≠ some n ∧ (read env u = none ↔ m ≠ .changedInteger) := by
  rcases h with ⟨gone, rfl⟩ | ⟨d, found, fault⟩
  · simp [read, (lookup_none _ _).mpr gone]
  · simpa [read, (lookup_some _ _ _).mpr found] using fault.sound

theorem read_mismatch_iff (env : Env) (u : Use) (n : Int) :
    read env u ≠ some n ↔ ∃ m ∈ mechanisms, Explains env u n m := by
  constructor
  · intro ne
    cases h : lookup env u.name with
    | none =>
      exact ⟨.missingName, mechanisms_complete _, .inl ⟨(lookup_none _ _).mp h, rfl⟩⟩
    | some d =>
      obtain ⟨m, fault⟩ := fault_complete n d.2 u.fields (by simpa [read, h] using ne)
      exact ⟨m, mechanisms_complete _, .inr ⟨d, (lookup_some _ _ _).mp h, fault⟩⟩
  · rintro ⟨_, _, h⟩
    exact h.sound.1

/-- Exactly the clients that cease to compile or compute different values
    have a concrete old use explained by one of the five mechanisms. -/
theorem break_iff_witness (old new : Env) (us : List Use)
    (valid : ∀ u ∈ us, read old u ≠ none) :
    verdict old new us ≠ .accepts ↔
    ∃ u ∈ us, ∃ n, read old u = some n ∧ ∃ m ∈ mechanisms, Explains new u n m := by
  rw [verdict, Ne, ApiBasis.rebuilt_accepts_iff us _ _ valid]
  constructor
  · intro changed
    obtain ⟨u, h⟩ := Classical.not_forall.mp changed
    obtain ⟨mem, ne⟩ := Classical.not_forall.mp h
    cases eq : read old u with
    | none => exact absurd eq (valid u mem)
    | some n => exact ⟨u, mem, n, eq, (read_mismatch_iff _ _ _).mp (eq ▸ ne)⟩
  · rintro ⟨u, mem, n, eq, m, _, h⟩ same
    exact h.sound.1 ((same u mem).trans eq)

theorem rejects_iff_witness (old new : Env) (us : List Use)
    (valid : ∀ u ∈ us, read old u ≠ none) :
    verdict old new us = .rejects ↔ ∃ u ∈ us, ∃ n, read old u = some n ∧
      ∃ m ∈ mechanisms, m ≠ .changedInteger ∧ Explains new u n m := by
  rw [verdict, ApiBasis.rebuilt_rejects_iff]
  constructor
  · rintro ⟨u, mem, gone⟩
    cases eq : read old u with
    | none => exact absurd eq (valid u mem)
    | some n =>
      obtain ⟨m, hm, h⟩ := (read_mismatch_iff new u n).mp (by simp [gone])
      exact ⟨u, mem, n, eq, m, hm, h.sound.2.mp gone, h⟩
  · rintro ⟨u, mem, _, _, _, _, ne, h⟩
    exact ⟨u, mem, h.sound.2.mpr ne⟩

/-- Rejection has priority even if another expression changes its value. -/
theorem differs_iff_witness (old new : Env) (us : List Use)
    (valid : ∀ u ∈ us, read old u ≠ none) :
    verdict old new us = .differs ↔ (∀ u ∈ us, read new u ≠ none) ∧
      ∃ u ∈ us, ∃ n, read old u = some n ∧ Explains new u n .changedInteger := by
  have reject : verdict old new us = .rejects ↔ ∃ u ∈ us, read new u = none :=
    ApiBasis.rebuilt_rejects_iff us _ _
  have broken := break_iff_witness old new us valid
  constructor
  · intro changed
    have ok : ∀ u ∈ us, read new u ≠ none :=
      fun u mem gone => (show verdict old new us ≠ .rejects by simp [changed])
        (reject.mpr ⟨u, mem, gone⟩)
    obtain ⟨u, mem, n, eq, m, _, h⟩ := broken.mp (by simp [changed])
    have hm : m = .changedInteger :=
      Classical.byContradiction fun ne => ok u mem (h.sound.2.mpr ne)
    exact ⟨ok, u, mem, n, eq, hm ▸ h⟩
  · rintro ⟨ok, u, mem, n, eq, h⟩
    have ne := broken.mpr ⟨u, mem, n, eq, _, mechanisms_complete _, h⟩
    cases e : verdict old new us with
    | accepts => exact absurd e ne
    | differs => rfl
    | rejects =>
      obtain ⟨v, hv, gone⟩ := reject.mp e
      exact absurd gone (ok v hv)

/-- No fixed finite suite of direct reads is complete across all environments.
Even the exact results of every test can be preserved by both extensions.
A client choosing a new name distinguishes the extensions. -/
theorem no_uniform_suite (env : Env) (tests : List Use) :
    ∃ old new : Env, (∀ u ∈ tests, read old u = read env u ∧ read new u = read env u) ∧
      ∃ u, read old u = some 0 ∧ read new u = some 1 := by
  let lengths := tests.map (fun u => u.name.length)
  have bound : ∀ ns : List Nat, ∀ n ∈ ns, n ≤ ns.sum := by
    intro ns
    induction ns with
    | nil => simp
    | cons a ns ih =>
      intro n mem
      rw [List.sum_cons]
      rcases List.mem_cons.mp mem with rfl | tail
      · omega
      · exact Nat.le_trans (ih n tail) (Nat.le_add_left _ _)
  let name := String.mk (List.replicate (lengths.sum + 1) 'x')
  refine ⟨(name,.integer 0) :: env, (name,.integer 1) :: env, ?_, ?_⟩
  · intro u mem
    have smaller := bound lengths _ (List.mem_map_of_mem (fun u : Use => u.name.length) mem)
    have fresh : name ≠ u.name := by
      intro eq
      have lens := congrArg String.length eq
      simp only [name, String.length_mk, List.length_replicate] at lens
      change u.name.length ≤ lengths.sum at smaller
      omega
    simp [read,lookup,fresh]
  · exact ⟨⟨name,[]⟩, by simp [read,lookup,follow]⟩

def cfgUse : Use := ⟨"cfg", ["inner", "n"]⟩
private def cfg (inner : Env) (other : Int := 11) : Env :=
  [("cfg", .record [("inner", .record inner), ("other", .integer other)])]

def cfgOld := cfg [("n", .integer 7)]
def cfgAbsent : Env := []
def cfgScalar : Env := [("cfg", .integer 7)]
def cfgMissing := cfg [("absent", .integer 7)]
def cfgAggregate := cfg [("n", .record [("x", .integer 7)])]
def cfgChanged := cfg [("n", .integer 8)]
def cfgControl := cfg [("n", .integer 7)] 19
def cfgShadow := cfgChanged ++ cfgOld

theorem cfg_examples :
    [cfgOld, cfgAbsent, cfgScalar, cfgMissing, cfgAggregate, cfgChanged, cfgControl, cfgShadow].map
      (fun env => verdict cfgOld env [cfgUse]) =
    [.accepts, .rejects, .rejects, .rejects, .rejects, .differs, .accepts, .differs] := by
  decide

/-- Even the multiset of entire declarations forgets which one is visible. -/
theorem unordered_declarations_insufficient :
    (cfgOld ++ cfgChanged).Perm cfgShadow ∧
    verdict (cfgOld ++ cfgChanged) cfgShadow [cfgUse] = .differs := by
  exact ⟨List.perm_append_comm, by decide⟩

end AbiLean.SourceProjection
