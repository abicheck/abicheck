import AbiLean.PackIndexing

/- Linux SysV AMD64. The producer builds an array of two Leaf records,
   each containing byte, enum, byte. Batch adds a byte on either side.
   The checker receives no options. The compiler measures all quantities. -/
namespace AbiLean.NestedUpgrades

structure Profile where
  opt : Bool
  cap : Nat
  short : Bool
  deriving DecidableEq

def full : List Profile :=
  [true, false].flatMap fun opt =>
    [0, 1, 2, 4].flatMap fun cap =>
      [false, true].map fun short => ⟨opt, cap, short⟩

structure Layout where
  width : Nat
  align : Nat
  stride : Nat
  secondMode : Nat
  marker : Nat
  size : Nat
  deriving DecidableEq

def roundUp (n a : Nat) := (n + a - 1) / a * a

def layout (p : Profile) : Layout :=
  let w := if p.short then 1 else 4
  let a := if p.cap = 0 then w else min p.cap w
  let leaf := roundUp (a + w + 1) a
  let marker := a + 2 * leaf
  ⟨w, a, leaf, a + leaf + a, marker, roundUp (marker + 1) a⟩

def rep (opt : Bool) (p : Profile) : Profile :=
  ⟨opt, if p.short ∨ p.cap = 4 then 0 else p.cap, p.short⟩

def side (opt : Bool) := full.filter fun p => decide (rep opt p = p)
def builds := side true ++ side false

abbrev Pair := Profile × Profile
def cart (old new : List Profile) : List Pair :=
  old.flatMap fun a => new.map fun b => (a,b)

/-- Exclude self comparisons. A compatible control must use two builds. -/
def domain := (cart full full).filter fun t => decide (t.1 ≠ t.2)
def schedule := cart (side true) (side false)
def representative (t : Pair) : Pair := (rep true t.1, rep false t.2)
def key (t : Pair) := ((layout t.1).size, (layout t.2).size)

theorem counts : full.length = 16 ∧ full.Nodup ∧ domain.length = 240 ∧
    builds.length = 8 ∧ builds.Nodup ∧ schedule.length = 16 := by
  decide +kernel

theorem profile_domain (p : Profile) : p ∈ full ↔ p.cap ∈ [0,1,2,4] := by
  obtain ⟨o,c,s⟩ := p
  simp only [full, List.mem_flatMap, List.mem_map, Profile.mk.injEq]
  constructor
  · rintro ⟨_, _, _, hc, _, _, rfl, rfl, rfl⟩
    exact hc
  · intro hc
    exact ⟨o, by cases o <;> decide, c, hc, s, by cases s <;> decide, rfl, rfl, rfl⟩

theorem in_cart (a b : List Profile) (t : Pair) :
    t ∈ cart a b ↔ t.1 ∈ a ∧ t.2 ∈ b := by
  cases t; simp [cart]

theorem in_domain (t : Pair) :
    t ∈ domain ↔ (t.1 ∈ full ∧ t.2 ∈ full) ∧ t.1 ≠ t.2 := by
  simp only [domain, List.mem_filter, in_cart, decide_eq_true_eq]

theorem canonical (opt : Bool) (p : Profile) (h : p ∈ full) :
    rep opt p ∈ side opt ∧ layout (rep opt p) = layout p := by
  have all : full.all (fun q => decide
    (rep opt q ∈ side opt ∧ layout (rep opt q) = layout q)) = true := by
    cases opt <;> decide +kernel
  exact of_decide_eq_true (List.all_eq_true.mp all p h)

theorem projected (t : Pair) (h : t ∈ domain) :
    representative t ∈ schedule ∧ key (representative t) = key t := by
  obtain ⟨⟨ha,hb⟩,_⟩ := (in_domain _).mp h
  have l := canonical true t.1 ha
  have r := canonical false t.2 hb
  exact ⟨(in_cart _ _ _).mpr ⟨l.1,r.1⟩, by simp [key,representative,l.2,r.2]⟩

theorem feasible (t : Pair) (h : t ∈ schedule) :
    t ∈ domain ∧ t.1 ∈ builds ∧ t.2 ∈ builds := by
  obtain ⟨l,r⟩ := (in_cart _ _ _).mp h
  have optL := congrArg Profile.opt (of_decide_eq_true (List.mem_filter.mp l).2)
  have optR := congrArg Profile.opt (of_decide_eq_true (List.mem_filter.mp r).2)
  refine ⟨(in_domain t).mpr ⟨⟨(List.mem_filter.mp l).1, (List.mem_filter.mp r).1⟩, ?_⟩,
    List.mem_append_left _ l, List.mem_append_right _ r⟩
  intro eq
  have bad : true = false := optL.trans ((congrArg Profile.opt eq).trans optR.symm)
  contradiction

/-- A frozen client reads the sole nonzero byte at the old marker offset.
    In this family its displacement and the ELF size both distinguish layouts. -/
theorem observable (t : Pair) (h : t ∈ domain) :
    ((layout t.1).marker = (layout t.2).marker ↔ layout t.1 = layout t.2) ∧
    ((key t).1 = (key t).2 ↔ layout t.1 = layout t.2) := by
  have all : full.all (fun p => full.all (fun q => decide (
      ((layout p).marker = (layout q).marker ↔ layout p = layout q) ∧
      ((layout p).size = (layout q).size ↔ layout p = layout q)))) = true := by
    decide +kernel
  obtain ⟨⟨a,b⟩,_⟩ := (in_domain _).mp h
  exact of_decide_eq_true (List.all_eq_true.mp (List.all_eq_true.mp all _ a) _ b)

/-- The only nonzero byte is the marker. The scalar accessor checks bounds. -/
def sample (t : Pair) : Nat :=
  let pos := (layout t.1).marker
  let provider := layout t.2
  if pos ≥ provider.size then 255 else if pos = provider.marker then 119 else 0

theorem client (t : Pair) (h : t ∈ domain) :
    sample t = 119 ↔ layout t.1 = layout t.2 := by
  obtain ⟨⟨_,b⟩,_⟩ := (in_domain _).mp h
  have bounded : full.all (fun p => decide ((layout p).marker < (layout p).size)) = true := by
    decide +kernel
  have lt := of_decide_eq_true (List.all_eq_true.mp bounded _ b)
  rw [← (observable t h).1]
  unfold sample
  by_cases eq : (layout t.1).marker = (layout t.2).marker
  · simp [eq, Nat.not_le.mpr lt]
  · simp [eq]; split <;> decide

def Covers (pairs : List Pair) := ∀ t ∈ domain, key t ∈ pairs.map key

theorem sufficient : Covers schedule :=
  fun t h => List.mem_map.mpr ⟨_, projected t h⟩

theorem pair_minimum (pairs : List Pair) (all : Covers pairs) : 16 ≤ pairs.length := by
  have distinct : (schedule.map key).Nodup := by decide +kernel
  have subset : schedule.map key ⊆ pairs.map key := by
    intro k h
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp h
    exact all t (feasible _ ht).1
  simpa [show schedule.length = 16 by decide] using
    PackIndexing.required_length _ _ distinct subset

/-- Covering the diagonal requires *two distinct* builds of each size.
    Colour one witness per size true, every other build false. -/
theorem build_minimum (providers : List Profile) (pairs : List Pair)
    (used : ∀ t ∈ pairs, t ∈ domain ∧ t.1 ∈ providers ∧ t.2 ∈ providers)
    (all : Covers pairs) : 8 ≤ providers.length := by
  classical
  let labels := builds.map fun p => ((layout p).size, p.opt)
  have distinct : labels.Nodup := by decide +kernel
  have diagonal : ∀ p ∈ builds, ((layout p).size,(layout p).size) ∈ schedule.map key := by
    have tab : builds.all (fun p => decide
      (((layout p).size,(layout p).size) ∈ schedule.map key)) = true := by decide +kernel
    exact fun p h => of_decide_eq_true (List.all_eq_true.mp tab p h)
  let first := fun n => providers.find? fun p => (layout p).size == n
  let color := fun p => ((layout p).size, decide (first (layout p).size = some p))
  have subset : labels ⊆ providers.map color := by
    intro label h
    obtain ⟨p,hp,rfl⟩ := List.mem_map.mp h
    obtain ⟨q,hq,eq⟩ := List.mem_map.mp (diagonal p hp)
    obtain ⟨t,ht,k⟩ := List.mem_map.mp (all q (feasible _ hq).1)
    obtain ⟨hd,ha,hb⟩ := used t ht
    have ne := ((in_domain _).mp hd).2
    obtain ⟨ka,kb⟩ := Prod.mk.inj (k.trans eq)
    have found : first (layout p).size ≠ none := by
      intro empty
      have bad := List.find?_eq_none.mp empty _ ha
      simp [ka] at bad
    cases val : first (layout p).size with
    | none => contradiction
    | some a =>
      have mem := List.mem_of_find?_eq_some val
      have yes := List.find?_some val
      have size : (layout a).size = (layout p).size := eq_of_beq yes
      cases ho : p.opt with
      | true => exact List.mem_map.mpr ⟨a,mem, by simp [color,size,val]⟩
      | false =>
        by_cases ha' : a = t.1
        · have other : a ≠ t.2 := ha' ▸ ne
          exact List.mem_map.mpr ⟨t.2,hb, by simp [color,kb,val,other]⟩
        · exact List.mem_map.mpr ⟨t.1,ha, by simp [color,ka,val,ha']⟩
  simpa [labels,show builds.length = 8 by decide] using
    PackIndexing.required_length _ _ distinct subset

def Stable {α : Type} (obs : Pair → α) :=
  ∀ t ∈ domain, obs (representative t) = obs t

theorem transfer {α : Type} (obs : Pair → α) (stable : Stable obs) (k : Nat × Nat) (a : α) :
    (∃ t ∈ domain, key t = k ∧ obs t = a) ↔
    (∃ t ∈ schedule, key t = k ∧ obs t = a) := by
  constructor
  · rintro ⟨t,h,rfl,rfl⟩
    exact ⟨_, (projected t h).1, (projected t h).2, stable t h⟩
  · rintro ⟨t,h,hk,ha⟩
    exact ⟨t,(feasible _ h).1,hk,ha⟩

/-- Equal sets of (key, answer) force every omitted observation to agree
    with its own unique representative. -/
theorem necessary {α : Type} (obs : Pair → α)
    (kept : ∀ k a, (∃ t ∈ domain, key t = k ∧ obs t = a) →
                    (∃ t ∈ schedule, key t = k ∧ obs t = a)) : Stable obs := by
  intro t h
  obtain ⟨u,hu,eq,ans⟩ := kept (key t) (obs t) ⟨t,h,rfl,rfl⟩
  have unique : schedule.all (fun x => schedule.all (fun y =>
      decide (key x = key y → x = y))) = true := by decide +kernel
  have same := of_decide_eq_true (List.all_eq_true.mp
    (List.all_eq_true.mp unique _ (projected t h).1) _ hu)
  rw [same ((projected t h).2.trans eq.symm), ans]

def detects {α : Type} (obs mutant : Pair → α) (pairs : List Pair) :=
  ∃ t ∈ pairs, obs t ≠ mutant t

theorem preserves_detection {α : Type} (obs mutant : Pair → α)
    (stable : Stable obs) (stableMutant : Stable mutant) :
    detects obs mutant domain ↔ detects obs mutant schedule := by
  constructor
  · rintro ⟨t,h,ne⟩
    exact ⟨_,(projected t h).1,by rw [stable t h, stableMutant t h]; exact ne⟩
  · rintro ⟨t,h,ne⟩
    exact ⟨t,(feasible _ h).1,ne⟩

/-- A fault specific to one ordered size transition is stable. Retaining
    every such fault requires all sixteen transitions. -/
theorem fault_minimum (pairs : List Pair)
    (keeps : ∀ f : Pair → Bool, Stable f →
      detects (fun _ => false) f domain → detects (fun _ => false) f pairs) :
    16 ≤ pairs.length := by
  apply pair_minimum pairs
  intro t ht
  let f := fun u => decide (key u = key t)
  have stable : Stable f := by
    intro u hu
    dsimp [f]
    rw [(projected u hu).2]
  obtain ⟨p,h,ne⟩ := keeps f stable ⟨t,ht,by simp [f]⟩
  exact List.mem_map.mpr ⟨p,h,by simpa [f] using ne⟩

/-- The reduction is unsafe for a fault confined to old -O0 builds. -/
theorem counterexample :
    detects (fun _ => true) (fun t => t.1.opt) domain ∧
    ¬ detects (fun _ => true) (fun t => t.1.opt) schedule := by
  constructor
  · exact ⟨(⟨false,0,false⟩,⟨true,0,false⟩), by decide +kernel, by decide⟩
  · rintro ⟨t,h,ne⟩
    have mem := ((in_cart _ _ _).mp h).1
    exact ne (congrArg Profile.opt (of_decide_eq_true (List.mem_filter.mp mem).2))

end AbiLean.NestedUpgrades
