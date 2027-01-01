/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# What justifies a total coverage claim?

The scope comes from the external specification. Membership in it must
not depend on whether the implementation can parse the example.
Profiles may overlap. Only the reporting predicate is shared.
-/
namespace Coverage
variable {X E K A : Type}

def Covers (scope : X → Prop) (cases : List K) (within : K → X → Prop) :=
  ∀ x, scope x → ∃ k ∈ cases, within k x

def Exact (scope : X → Prop) (observe : X → E) (bad : X → Prop) :=
  ∃ judge : E → Prop, ∀ x, scope x → (judge (observe x) ↔ bad x)

def Consistent (scope : X → Prop) (observe : X → E) (bad : X → Prop)
    (left right : X → Prop) :=
  ∀ x y, scope x → scope y → left x → right y → observe x = observe y → (bad x ↔ bad y)

variable {scope : X → Prop} {cases : List K} {within : K → X → Prop}
  {observe : X → E} {bad : X → Prop}

/-- The two cases need not have the same label. Thus independently
checking each diagonal entry is insufficient for a common judge. -/
theorem global_iff (cover : Covers scope cases within) :
    Exact scope observe bad ↔
    ∀ i ∈ cases, ∀ j ∈ cases, Consistent scope observe bad (within i) (within j) := by
  constructor
  · rintro ⟨judge,ok⟩ _ _ _ _ x y xok yok _ _ same
    rw [← ok x xok, ← ok y yok, same]
  · intro all
    refine ⟨fun e => ∃ x, scope x ∧ observe x = e ∧ bad x, ?_⟩
    intro y yok
    constructor
    · rintro ⟨x,xok,same,loss⟩
      obtain ⟨i,inside,first⟩ := cover x xok
      obtain ⟨j,member,last⟩ := cover y yok
      exact (all i inside j member x y xok yok first last same).mp loss
    · exact fun loss => ⟨y,yok,rfl,loss⟩

/-- A real checker also has to return a verdict. None is unsupported
and cannot count as a pass, even if the program was compatible. -/
def Checked (domain : X → Prop) (extract : X → Option E)
    (labels : List A) (reason : E → A → Prop) (loss : X → Prop) :=
  ∀ x, domain x → ∃ e, extract x = some e ∧ (loss x ↔ ∃ a ∈ labels, reason e a)

theorem checked_iff (cover : Covers scope cases within)
    (extract : X → Option E) (labels : List A) (reason : E → A → Prop) :
    Checked scope extract labels reason bad ↔
    ∀ k ∈ cases, Checked (fun x => scope x ∧ within k x) extract labels reason bad := by
  constructor
  · exact fun ok _ _ x h => ok x h.1
  · intro all x hx
    obtain ⟨k,member,inside⟩ := cover x hx
    exact all k member x ⟨hx,inside⟩

theorem blind_spot (extract : X → Option E) (labels : List A) (reason : E → A → Prop)
    {x : X} (inside : scope x) (unknown : extract x = none) :
    ¬ Checked scope extract labels reason bad := by
  intro ok
  obtain ⟨e,hit,_⟩ := ok x inside
  rw [unknown] at hit
  contradiction

/-- A certificate for each single class can still hide a disagreement
between classes, even when all inputs lie in some certified class. -/
theorem diagonal_is_insufficient :
    Covers (fun _ : Bool => True) [false,true] (fun k x => x = k) ∧
    (∀ k : Bool, Exact (fun x => x = k) (fun _ => ()) (fun x => x = true)) ∧
    ¬ Exact (fun _ : Bool => True) (fun _ => ()) (fun x => x = true) := by
  refine ⟨?_,?_,?_⟩
  · intro x _
    exact ⟨x,by cases x <;> simp,rfl⟩
  · intro k
    exact ⟨fun _ => k = true,by intro x eq; rw [eq]⟩
  · rintro ⟨judge,ok⟩
    have yes := (ok true trivial).mpr rfl
    cases (ok false trivial).mp yes

/-!
## Sharp recall interval for an independently chosen sample

h and m count known regressions with and without a positive finding.
Of the cases whose ground truth is still unknown, a have a finding,
b do not. Exactly i and j of those groups are true regressions.
No assumption that unknown labels are random is required.
-/
namespace Sample

structure Rate where
  hits : Nat
  total : Nat
  positive : 0 < total

def AtMost (p q : Rate) := p.hits * q.total ≤ q.hits * p.total

variable {h m a b i j : Nat}

def recall (positive : 0 < h+m) (i j : Nat) : Rate :=
  ⟨h+i,(h+i)+(m+j),by omega⟩

theorem compare (p : 0 < h+m) {u v : Nat} :
    AtMost (recall p i j) (recall p u v) ↔ (h+i)*(m+v) ≤ (h+u)*(m+j) := by
  simp only [AtMost,recall]
  rw [Nat.mul_add (h+i) (h+u), Nat.mul_add (h+u) (h+i), Nat.mul_comm (h+i) (h+u)]
  omega

theorem interval (p : 0 < h+m) (found : i ≤ a) (missed : j ≤ b) :
    AtMost (recall p 0 b) (recall p i j) ∧ AtMost (recall p i j) (recall p a 0) := by
  rw [compare,compare]
  exact ⟨Nat.mul_le_mul (by omega) (by omega), Nat.mul_le_mul (by omega) (by omega)⟩

/-- Tight for arbitrary assignments of unknown outcomes. -/
theorem endpoints (p : 0 < h+m) (a b : Nat) :
    (∃ i ≤ a, ∃ j ≤ b, recall p i j = recall p 0 b) ∧
    (∃ i ≤ a, ∃ j ≤ b, recall p i j = recall p a 0) :=
  ⟨⟨0,Nat.zero_le _,b,Nat.le_refl _,rfl⟩,⟨a,Nat.le_refl _,0,Nat.zero_le _,rfl⟩⟩

theorem guaranteed_full (p : 0 < h+m) :
    (∀ i ≤ a, ∀ j ≤ b, (recall p i j).hits = (recall p i j).total) ↔
      m = 0 ∧ b = 0 := by
  simp only [recall]
  constructor
  · intro ok
    have low := ok 0 (Nat.zero_le _) b (Nat.le_refl _)
    omega
  · intro ok i hi j hj
    omega

end Sample

#print axioms global_iff
#print axioms checked_iff
#print axioms blind_spot
#print axioms diagonal_is_insufficient
#print axioms Sample.interval
#print axioms Sample.endpoints
#print axioms Sample.guaranteed_full
end Coverage
