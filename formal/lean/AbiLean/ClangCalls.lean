import AbiLean.PackIndexing

/- Finite release-call schedules. A key includes the direction of the
   upgrade, even when the checker is silent on both diagonal cells. -/
namespace AbiLean.ClangCalls

inductive Arity where | one | two | three | four
  deriving DecidableEq

def words : Arity → Nat
  | .one => 1 | .two => 2 | .three => 3 | .four => 4

/-- Four register limits, two stack conventions, with and without prior overrides. -/
abbrev Choice := Fin 16

def registers (a : Arity) (i : Choice) := min (words a) (i.val % 4)

def cleanup (a : Arity) (i : Choice) : Bool :=
  decide (i.val % 8 ≥ 4 ∧ registers a i < words a)

def shape (a : Arity) (i : Choice) := (registers a i, cleanup a i)

def representative (a : Arity) (i : Choice) : Choice :=
  ⟨registers a i + (if cleanup a i then 4 else 0), by
    unfold registers
    split <;> omega⟩

def basis : Arity → List Choice
  | .one => [0,1,4]
  | .two => [0,1,2,4,5]
  | .three => [0,1,2,3,4,5,6]
  | .four => [0,1,2,3,4,5,6,7]

theorem projection (a : Arity) : ∀ i,
    representative a i ∈ basis a ∧
    shape a (representative a i) = shape a i := by
  cases a <;> decide

/-- The four-argument export separates all effective flag combinations.
    Shorter exports can only reduce the set, never refine it. -/
theorem joint (a : Arity) : ∀ i,
    shape a (representative .four i) = shape a i := by
  cases a <;> decide

def directed {ι : Type} (s : List ι) := s.flatMap fun i => s.map fun j => (i,j)

def project {ι : Type} (repr : ι → ι) (p : ι × ι) := (repr p.1, repr p.2)

theorem preserves {ι α : Type} (s : List ι) (repr : ι → ι) (observe : ι × ι → α)
    (selected : ∀ i, repr i ∈ s)
    (checked : ∀ p, observe (project repr p) = observe p) (p : ι × ι) :
    observe p ∈ (directed s).map observe := by
  refine List.mem_map.mpr ⟨project repr p, ?_, checked p⟩
  exact List.mem_flatMap.mpr ⟨_, selected p.1, List.mem_map.mpr ⟨_, selected p.2, rfl⟩⟩

/-- Every retained observation is necessary when the two endpoint
    measurements together separate the retained directed cells. -/
theorem minimum {ι α : Type} [DecidableEq ι] (s : List ι)
    (unique : (directed s).Nodup) (repr : ι → ι)
    (fixed : ∀ i ∈ s, repr i = i)
    (observe : ι × ι → α)
    (separates : ∀ p q, observe p = observe q → project repr p = project repr q)
    (other : List (ι × ι)) (covers : ∀ p, observe p ∈ other.map observe) :
    s.length * s.length ≤ other.length := by
  have subset : directed s ⊆ other.map (project repr) := by
    intro p hp
    obtain ⟨i, hi, hmap⟩ := List.mem_flatMap.mp hp
    obtain ⟨j, hj, rfl⟩ := List.mem_map.mp hmap
    obtain ⟨q,hq,e⟩ := List.mem_map.mp (covers (i,j))
    exact List.mem_map.mpr ⟨q,hq, (separates _ _ e).trans (by simp [project,fixed i hi,fixed j hj])⟩
  have card : ∀ l : List ι, (l.flatMap fun i => s.map fun j => (i,j)).length = l.length*s.length := by
    intro l
    induction l with
    | nil => simp
    | cons _ _ ih => simp [ih, Nat.add_mul, Nat.add_comm]
  have bound := PackIndexing.required_length _ _ unique subset
  simpa only [directed, card, List.length_map] using bound

set_option maxRecDepth 8192 in
set_option maxHeartbeats 1500000 in
theorem register_basis (a : Arity) :
    (directed (basis a)).Nodup ∧ (∀ i ∈ basis a, representative a i = i) ∧
    (basis a).length = (match a with | .one => 3 | .two => 5 | .three => 7 | .four => 8) := by
  cases a <;> decide

/-- The ABI mode replay checks 4.0, 5, 3.8 and latest in this order. -/
def mode (i : Fin 4) : Fin 4 := ⟨i.val % 2, by omega⟩

def modes : List (Fin 4) := [0,1]

theorem mode_basis :
    (directed modes).Nodup ∧ (∀ i ∈ modes, mode i = i) ∧
    (∀ i, mode i ∈ modes) ∧ modes.length = 2 := by decide



/-- With the four-argument export present, the joint C fixture needs all
    eight profiles in both roles whenever observations separate their keys. -/
theorem register_minimum {α : Type} (observe : Choice × Choice → α)
    (separates : ∀ p q, observe p = observe q →
        project (representative .four) p = project (representative .four) q)
    (other : List (Choice × Choice)) (covers : ∀ p, observe p ∈ other.map observe) :
    64 ≤ other.length := by
  obtain ⟨unique, fixed, size⟩ := register_basis .four
  have h := minimum _ unique _ fixed observe separates other covers
  rw [size] at h
  exact h

theorem deleted_minimum {α : Type} (observe : Fin 4 × Fin 4 → α)
    (separates : ∀ p q, observe p = observe q → project mode p = project mode q)
    (other : List (Fin 4 × Fin 4)) (covers : ∀ p, observe p ∈ other.map observe) :
    4 ≤ other.length := by
  obtain ⟨unique, fixed, _, size⟩ := mode_basis
  have h := minimum _ unique _ fixed observe separates other covers
  rw [size] at h
  exact h

end AbiLean.ClangCalls
