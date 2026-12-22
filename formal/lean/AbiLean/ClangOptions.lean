import AbiLean.PackIndexing

/- Two independent driver settings. A state records the *last* explicit
   setting of each axis. The native replay checks whether this semantics
   preserves the observations for each proposed pair on one toolchain. -/
namespace AbiLean.ClangOptions

inductive History where
  | baseline | variant | cancel | reenable
  deriving DecidableEq, Repr

def switches : History → List Bool
  | .baseline => [false]
  | .variant => [true]
  | .cancel => [true, false]
  | .reenable => [false, true]

abbrev Row := History × History
def effective (h : History) : Bool := (switches h).getLast?.getD false

def single (b : Bool) : History := if b then .variant else .baseline

inductive Mode where
  | simple | macro | dual
  deriving DecidableEq

def size : Mode → Nat
  | .simple => 4
  | .macro => 6
  | .dual => 7

/-- The second switch in the macro grids also has an ordered profile.
    Undoing its variant restores the compiled ABI but can cause a refusal. -/
def representative (mode : Mode) (r : Row) : Row :=
  -- ADR-067 records a waived selector change only when comparison runs.
  if mode == .dual && r == (.cancel, .baseline) then r else
  (single (effective r.1),
   if mode != .simple && r.2 == .cancel then .cancel else single (effective r.2))

def basis (mode : Mode) : List Row :=
  [(.baseline,.baseline), (.baseline,.variant),
   (.variant,.baseline), (.variant,.variant)] ++
  (if mode == .simple then [] else [(.baseline,.cancel), (.variant,.cancel)]) ++
  if mode == .dual then [(.cancel,.baseline)] else []

theorem chosen (mode : Mode) (r : Row) :
    representative mode r ∈ basis mode := by
  obtain ⟨a,b⟩ := r
  cases mode <;> cases a <;> cases b <;> decide

theorem sameSettings (mode : Mode) (r : Row) :
    let p := representative mode r
    (effective p.1, effective p.2) = (effective r.1, effective r.2) := by
  obtain ⟨a,b⟩ := r
  cases mode <;> cases a <;> cases b <;> decide

theorem refusal_distinct :
    representative .macro (.baseline,.cancel) ≠ representative .macro (.baseline,.baseline) ∧
    representative .simple (.baseline,.cancel) = representative .simple (.baseline,.baseline) := by
  decide

theorem waiver_distinct :
    representative .dual (.cancel,.baseline) ≠ representative .dual (.baseline,.baseline) ∧
    representative .dual (.cancel,.variant) = representative .dual (.baseline,.variant) := by
  decide

theorem cardinality (mode : Mode) :
    (basis mode).length = size mode := by cases mode <;> decide

theorem minimum (mode : Mode) (s : List Row)
    (h : ∀ r, representative mode r ∈ s.map (representative mode)) :
    (size mode) ≤ s.length := by
  have unique : ((basis mode).map (representative mode)).Nodup := by
    cases mode <;> decide
  have subset : (basis mode).map (representative mode) ⊆ s.map (representative mode) := by
    intro k hk
    obtain ⟨r, _, rfl⟩ := List.mem_map.mp hk
    exact h r
  have le := PackIndexing.required_length _ _ unique subset
  simpa only [List.length_map, cardinality] using le

/-- The full replay checks this premise for the joint observation on one
    installed toolchain. It includes compiler, loader and checker outcomes. -/
theorem preserves {α : Type} (mode : Mode) (observe : Row → α)
    (checked : ∀ r, observe r = observe (representative mode r)) (r : Row) :
    observe r ∈ (basis mode).map observe :=
  List.mem_map.mpr ⟨_, chosen mode r, (checked r).symm⟩

/-- Distinct observations on distinct keys rule out a smaller cover.
    Private switches need their compiler witnesses here, since four
    identical clean verdicts cannot distinguish four keys. -/
theorem observed_minimum {α : Type} (mode : Mode) (observe : Row → α)
    (separates : ∀ x y, observe x = observe y →
        representative mode x = representative mode y)
    (s : List Row) (h : ∀ r, observe r ∈ s.map observe) :
    (size mode) ≤ s.length := by
  apply minimum mode s
  intro r
  obtain ⟨p, hp, eq⟩ := List.mem_map.mp (h r)
  exact List.mem_map.mpr ⟨_, hp, separates _ _ eq⟩

/-- Grids use different public fixtures. Count a build in the grid it
    serves, even when two grids use a common driver argument. -/
def builds (plan : List (Mode × List Row)) : Nat :=
  (plan.map fun p => p.2.length).sum

def covers (plan : List (Mode × List Row)) : Prop :=
  ∀ p ∈ plan, ∀ r, representative p.1 r ∈ p.2.map (representative p.1)

theorem total_bound (plan : List (Mode × List Row)) (h : covers plan) :
    ((plan.map Prod.fst).map size).sum ≤ builds plan := by
  induction plan with
  | nil => exact Nat.le_refl _
  | cons p ps ih =>
    have tail : covers ps := fun q hq => h q (List.mem_cons_of_mem _ hq)
    exact Nat.add_le_add (minimum p.1 p.2 (h p (by simp))) (ih tail)

def campaign : List Mode := List.replicate 14 .simple ++ [.macro, .dual]

theorem campaign_minimum (plan : List (Mode × List Row))
    (domain : plan.map Prod.fst = campaign) (h : covers plan) : 69 ≤ builds plan := by
  have le := total_bound plan h
  rw [domain] at le
  exact le

theorem campaign_achieved :
    let plan := campaign.map fun m => (m, basis m)
    covers plan ∧ builds plan = 69 := by
  refine ⟨?_, by decide⟩
  intro p hp r
  obtain ⟨m, _, rfl⟩ := List.mem_map.mp hp
  exact List.mem_map.mpr ⟨_, chosen m r, by
    obtain ⟨a,b⟩ := r
    cases m <;> cases a <;> cases b <;> decide⟩

end AbiLean.ClangOptions
