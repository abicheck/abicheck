import AbiLean.PackIndexing

/- Each release has four ways to build two settings. The profile gate
   can distinguish two deliveries even when the compiled layout agrees. -/
namespace AbiLean.ClangRoutes

inductive Mode where
  | plain | group | distinct
  deriving DecidableEq

abbrev Choice := Fin 4
abbrev Row := Choice × Choice

def profile (m : Mode) (x : Choice) : Nat :=
  match m with
  | .plain => 0
  | .group => x.val / 2
  | .distinct => if x.val < 2 then 0 else x.val

def refused (m : Mode) (r : Row) : Bool := profile m r.1 != profile m r.2

def setting (i : Choice) : Choice := ⟨i.val % 2, by omega⟩

def key (m : Mode) (r : Row) := (setting r.1, setting r.2, refused m r)

def representative (m : Mode) (r : Row) : Row :=
  (setting r.1, if refused m r then setting r.2 + 2 else setting r.2)

def basis (m : Mode) : List Row :=
  [(0,0),(0,1),(1,0),(1,1)] ++
  if m == .plain then [] else [(0,2),(0,3),(1,2),(1,3)]

theorem chosen (m : Mode) : ∀ i j : Choice,
    representative m (i,j) ∈ basis m ∧
    key m (representative m (i,j)) = key m (i,j) := by
  cases m <;> decide

theorem minimum (m : Mode) {α : Type} (observe : Row → α)
    (separates : ∀ x y, observe x = observe y → key m x = key m y)
    (s : List Row) (covers : ∀ r, observe r ∈ s.map observe) :
    (if m == .plain then 4 else 8) ≤ s.length := by
  have distinct : ((basis m).map (key m)).Nodup := by cases m <;> decide
  have subset : (basis m).map (key m) ⊆ s.map (key m) := by
    intro k hk
    obtain ⟨r, _, rfl⟩ := List.mem_map.mp hk
    obtain ⟨p, hp, eq⟩ := List.mem_map.mp (covers r)
    exact List.mem_map.mpr ⟨_, hp, separates _ _ eq⟩
  have count : (basis m).length = if m == .plain then 4 else 8 := by cases m <;> decide
  simpa only [List.length_map, count] using PackIndexing.required_length _ _ distinct subset

theorem preserves (m : Mode) {α : Type} (observe : Row → α)
    (checked : ∀ r, observe r = observe (representative m r)) (r : Row) :
    observe r ∈ (basis m).map observe :=
  List.mem_map.mpr ⟨_, (chosen m r.1 r.2).1, (checked r).symm⟩

/- For each setting, an old and a new build are necessary to reproduce
   its diagonal. A refused diagonal with the same setting also requires
   a second delivery on at least one side. Count distinct provider slots
   independently of how many comparisons use them. -/
structure Slots where
  a : Bool
  b : Bool
  c : Bool
  d : Bool

def Slots.count (s : Slots) := s.a.toNat + s.b.toNat + s.c.toNat + s.d.toNat

def Slots.has (s : Slots) (x : Choice) : Bool :=
  match x with
  | 0 => s.a
  | 1 => s.b
  | 2 => s.c
  | _ => s.d

def available (old new : Slots) (r : Row) := old.has r.1 && new.has r.2

def represented (m : Mode) (old new : Slots) (i j : Choice) : Prop :=
  ¬ ∀ a b : Choice, available old new (a,b) = true → key m (a,b) ≠ key m (i,j)

instance (m : Mode) (old new : Slots) (i j : Choice) :
    Decidable (represented m old new i j) := by unfold represented; infer_instance

set_option maxRecDepth 4096 in
set_option maxHeartbeats 4000000 in
theorem builds_minimum (m : Mode) (old new : Slots)
    (h : ∀ i j : Choice, represented m old new i j) :
    (if m == .plain then 4 else 6) ≤ old.count + new.count := by
  have bound : ∀ a b c d e f g h : Bool,
      let x : Slots := ⟨a,b,c,d⟩
      let y : Slots := ⟨e,f,g,h⟩
      represented m x y 0 0 → represented m x y 1 1 →
      represented m x y 0 2 → represented m x y 1 3 →
      (if m == .plain then 4 else 6) ≤ x.count + y.count := by
    cases m <;> decide +kernel
  exact bound old.a old.b old.c old.d new.a new.b new.c new.d
    (h 0 0) (h 1 1) (h 0 2) (h 1 3)

theorem builds_achieved (m : Mode) :
    let old : Slots := ⟨true,true,false,false⟩
    let new : Slots := ⟨true,true,m != .plain,m != .plain⟩
    old.count + new.count = (if m == .plain then 4 else 6) ∧
    ∀ r ∈ basis m, available old new r = true := by
  cases m <;> decide

end AbiLean.ClangRoutes
