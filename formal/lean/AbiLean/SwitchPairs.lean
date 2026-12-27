import AbiLean.SwitchOptions

/- Smallest set of builds in which every two popular Linux switches meet.

   The thirteen builds of `SwitchOptions` show each switch, but a checker can
   also go wrong only where two switches are on one command line. Two switches
   that hide each other cannot be shown together. For every other two, one of
   the 93 builds below shows both, and 92 builds are not enough.

   A computer search found the builds. Lean checks them, not the search. -/
namespace AbiLean.SwitchPairs

open SwitchOptions

/-- Bit `i` of a build is switch `i` of `SwitchOptions.table`. -/
def masks : List Nat :=
  [
   0xffffffbcf5fa93f4bd4109f800023, 0xffffffbcf5faa3f8bc6881f800007,
   0xffffffbcf9fb23f17cd2406104003, 0xffffffbcfafa99f17d4181f800013,
   0xffffffbcfafac5f2be8241f800043, 0xffffffbcfafb13f87e8141f800203,
   0xffffffbd75fa99f1bcd203f80000b, 0xffffffbd75fac3f47d4103fe00403,
   0xffffffbd76fa93f27cd105f800103, 0xffffffbd76faa5f27d4841fe00403,
   0xffffffbd76faa9f27c6421f800203, 0xffffffbd76fac5f27cd209e808803,
   0xffffffbd79faa3f27c6841f80000b, 0xffffffbd7afaa3f47e8205f800083,
   0xffffffbd7afb19f2be81206112003, 0xffffffbef5fc93f2bd4805f800013,
   0xffffffbef5fca3f17cd841e8e9003, 0xffffffbef5fca5f4be88026112003,
   0xffffffbef5fd23f17cd4046112003, 0xffffffbef5fd49f87c6441f800083,
   0xffffffbef6fc93f8bcd805f800007, 0xffffffbef6fc99f47cd803f800103,
   0xffffffbef6fd45f17e81106112003, 0xffffffbef9fc95f17cd211fe00403,
   0xffffffbef9fc99f4bcd141f800803, 0xffffffbef9fca9f8bcd209f8e1003,
   0xffffffbef9fd13f87cd481fe00403, 0xffffffbef9fd25f2bcd281f800023,
   0xffffffbef9fd49f87d48206104003, 0xffffffbefafc95f27d4103e8e9003,
   0xffffffbefafcc3f17d4805f800043, 0xffffffbefafcc9f1bcd241f800023,
   0xffffffbefafd45f8be8181f80000b, 0xffffffbf75fd29f1bd4441f800103,
   0xffffffbf76fc95f2bcd409f800043, 0xffffffbf76fc95f2be81106104003,
   0xffffffbf76fd15f4bc6403f800023, 0xffffffbf79fc95f4bc61086104003,
   0xffffffbf79fca9f4bc6181f800043, 0xffffffbf79fcc5f4bcd821f800083,
   0xffffffbf7afd19f17e8221f800023, 0xffffffbf7afd19f87e8881f8e1003,
   0xffffffbf7afd25f2be8111f800013, 0xffffffbf7afd29f1be8111f800043,
   0xffffffbf7afd45f87d4821f800803, 0xffffffdcf5fac3f1bc6105fe00403,
   0xffffffdcf5fb29f87e8805e808803, 0xffffffdcf6fa93f17cd409f800007,
   0xffffffdcf6fb43f47e8221f80000b, 0xffffffdcf9faa3f8bd4805f80000b,
   0xffffffdcf9fac3f2bcd203f800203, 0xffffffdcf9fac9f8bd4405e8e9003,
   0xffffffdcf9fb13f1bc6481f800803, 0xffffffdcf9fb43f1bd4103f800083,
   0xffffffdcfafb19f17d4105f800023, 0xffffffdd75fb15f8bcd403f800043,
   0xffffffdd76faa9f4bcd281f800203, 0xffffffdd76fac3f87cd811f800023,
   0xffffffdd76fb13f4bc6821e8e9003, 0xffffffdd76fb43f17e8481e9ea003,
   0xffffffdd79fa93f87cd111f800007, 0xffffffdd79fb25f8bcd881f800103,
   0xffffffdd79fb29f2be8411f800203, 0xffffffdd79fb49f87d42406112003,
   0xffffffdef5fca3f47d4821f800103, 0xffffffdef5fcc5f87cd241f800013,
   0xffffffdef5fd15f1bcd181f800083, 0xffffffdef5fd43f27d4809f800083,
   0xffffffdef6fc93f2bc61086112003, 0xffffffdef6fca5f27c6421f800013,
   0xffffffdef6fca5f4bc62806112003, 0xffffffdef6fd43f87cd221fe00403,
   0xffffffdef9fcc5f8be8809f80000b, 0xffffffdef9fd19f2bc61806104003,
   0xffffffdef9fd19f4be8409fe00403, 0xffffffdef9fd25f1bc6211f800103,
   0xffffffdef9fd45f1bd4809f800203, 0xffffffdefafca9f1bcd8026104003,
   0xffffffdefafd13f47d4411f80000b, 0xffffffdefafd29f17cd111f9e2003,
   0xffffffdefafd45f8be8803e808803, 0xffffffdf75fc95f17cd105f800203,
   0xffffffdf75fcc5f17cd421f800043, 0xffffffdf75fd43f4bc6803f800013,
   0xffffffdf76fcc5f4bc64046104003, 0xffffffdf79fc93f47cd411f800083,
   0xffffffdf79fd45f2be8121f800007, 0xffffffdf79fd49f87e8209f800013,
   0xffffffdf7afca3f2be8241f800007, 0xffffffdf7afca9f47d4203f800007,
   0xffffffdf7afcc9f17e8411e8e9003, 0xffffffdf7afcc9f87e8409f800103,
   0xffffffdf7afd23f2be8811e808803]

def pick (m : Nat) (l : List (Nat × Switch)) : Build :=
  (l.filter fun p => m.testBit p.1).map Prod.snd

def build (m : Nat) : Build := pick m table.enum

def schedule : List Build := masks.map build

/-- Some build shows both switches, whenever that is possible at all. -/
def ShowsPairs (builds : List Build) : Prop :=
  ∀ a ∈ table, ∀ c ∈ table, a ≠ c → ¬ Hides a c → ∃ b ∈ builds, Shows b a ∧ Shows b c

/-! ## Enough -/

/-- `Shows` for a whole build, in an order that is fast to check. -/
def Clean (b : Build) : Prop :=
  ∀ s ∈ b, (s.slots = [] ∨ ∀ o ∈ b, SameSlot o s → o = s) ∧
    (s.gates = [] ∨ ∃ g ∈ s.gates.reverse, ∀ o ∈ b, g ∈ o.gates → o = s)

instance (b : Build) : Decidable (Clean b) := inferInstanceAs (Decidable (∀ s ∈ b, _))

theorem shows_of_clean {b : Build} (clean : Clean b) {s : Switch} (hs : s ∈ b) :
    Shows b s := by
  obtain ⟨slot, gate⟩ := clean s hs
  refine ⟨hs, ?_, ?_⟩
  · rintro ⟨o, ho, ne, same⟩
    rcases slot with none_ | own
    · obtain ⟨x, _, hx⟩ := same
      simp [none_] at hx
    · exact ne (own o ho same)
  · rcases gate with none_ | ⟨g, hg, own⟩
    · exact Or.inl none_
    · exact Or.inr ⟨g, List.mem_reverse.mp hg, fun o ho ne h => ne (own o ho h)⟩

theorem all_clean : ∀ m ∈ masks, Clean (build m) := by decide +kernel

theorem all_meet : ∀ p ∈ table.enum, ∀ q ∈ table.enum,
    (∃ m ∈ masks, (m.testBit p.1 && m.testBit q.1) = true) ∨ p.1 = q.1 ∨ Hides p.2 q.2 := by
  decide +kernel

theorem mem_build {m : Nat} {p : Nat × Switch} (hp : p ∈ table.enum)
    (on : m.testBit p.1 = true) : p.2 ∈ build m :=
  List.mem_map.mpr ⟨p, List.mem_filter.mpr ⟨hp, on⟩, rfl⟩

theorem indexed {s : Switch} (hs : s ∈ table) : ∃ i, (i, s) ∈ table.enum := by
  obtain ⟨i, lt, rfl⟩ := List.getElem_of_mem hs
  exact ⟨i, List.mem_iff_getElem.mpr ⟨i, by simpa using lt, by simp⟩⟩

theorem same_index {i : Nat} {a c : Switch} (ha : (i, a) ∈ table.enum)
    (hc : (i, c) ∈ table.enum) : a = c := by
  have one := List.mem_enum_iff_getElem?.mp ha
  have two := List.mem_enum_iff_getElem?.mp hc
  simp only at one two
  exact Option.some.inj (one.symm.trans two)

theorem schedule_shows : schedule.length = 93 ∧ ShowsPairs schedule := by
  refine ⟨by simp [schedule, masks], ?_⟩
  intro a ha c hc ne free
  obtain ⟨i, hi⟩ := indexed ha
  obtain ⟨j, hj⟩ := indexed hc
  rcases all_meet _ hi _ hj with ⟨m, hm, both⟩ | same | hides
  · have ⟨one, two⟩ := Bool.and_eq_true_iff.mp both
    have clean := all_clean m hm
    exact ⟨build m, List.mem_map.mpr ⟨m, hm, rfl⟩,
      shows_of_clean clean (mem_build hi one), shows_of_clean clean (mem_build hj two)⟩
  · have same : i = j := same
    subst same
    exact (ne (same_index hi hj)).elim
  · exact (free hides).elim

/-! ## Necessary -/

abbrev Pair := Switch × Switch

def Both (b : Build) (p : Pair) : Prop := Shows b p.1 ∧ Shows b p.2

instance (b : Build) (p : Pair) : Decidable (Both b p) := inferInstanceAs (Decidable (_ ∧ _))

/-- A switch of one pair and a switch of the other hide each other. -/
def Apart (p q : Pair) : Prop :=
  ∃ a ∈ [p.1, p.2], ∃ c ∈ [q.1, q.2], a ≠ c ∧ Hides a c

instance (p q : Pair) : Decidable (Apart p q) := inferInstanceAs (Decidable (∃ a ∈ _, _))

theorem not_both_pairs {p q : Pair} (apart : Apart p q) (b : Build)
    (hp : Both b p) (hq : Both b q) : False := by
  obtain ⟨a, ha, c, hc, ne, hides⟩ := apart
  have sa : Shows b a := by
    simp only [List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl
    · exact hp.1
    · exact hp.2
  have sc : Shows b c := by
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hc
    rcases hc with rfl | rfl
    · exact hq.1
    · exact hq.2
  exact not_both ne hides b sa sc

theorem pairs_need_one_each (pairs : List Pair) (distinct : pairs.Nodup)
    (apart : ∀ p ∈ pairs, ∀ q ∈ pairs, p ≠ q → Apart p q)
    (builds : List Build) (all : ∀ p ∈ pairs, ∃ b ∈ builds, Both b p) :
    pairs.length ≤ builds.length := by
  let shown (b : Build) : Option Pair := pairs.find? fun p => Both b p
  have found : ∀ p ∈ pairs.map some, p ∈ builds.map shown := by
    intro x hx
    obtain ⟨p, hp, rfl⟩ := List.mem_map.mp hx
    obtain ⟨b, hb, sees⟩ := all p hp
    refine List.mem_map.mpr ⟨b, hb, ?_⟩
    show pairs.find? (fun p => Both b p) = some p
    cases e : pairs.find? (fun p => Both b p) with
    | none => exact absurd (List.find?_eq_none.mp e p hp) (by simpa using sees)
    | some q =>
      have hq := List.mem_of_find?_eq_some e
      have st : Both b q := by simpa using List.find?_some e
      by_cases eq : q = p
      · rw [eq]
      · exact (not_both_pairs (apart q hq p hp eq) b st sees).elim
  have distinct' : (pairs.map some).Nodup :=
    List.pairwise_map.mpr (distinct.imp fun ne eq => ne (Option.some.inj eq))
  simpa using PackIndexing.required_length _ _ distinct' found

/-- 93 pairs of switches, no two of which fit into one build. -/
def apartIndices : List (Nat × Nat) :=
  [
   (2, 29), (2, 30), (2, 31), (2, 32), (2, 33), (2, 34), (2, 35),
   (3, 29), (3, 30), (3, 31), (3, 32), (3, 33), (3, 34), (3, 35),
   (4, 29), (4, 30), (4, 31), (4, 32), (4, 33), (4, 34), (4, 35),
   (5, 29), (5, 30), (5, 31), (5, 32), (5, 33), (5, 34), (5, 35),
   (6, 29), (6, 30), (6, 31), (6, 32), (6, 33), (6, 34), (6, 35),
   (7, 29), (7, 30), (7, 31), (7, 32), (7, 33), (7, 34), (7, 35),
   (8, 29), (8, 30), (8, 31), (8, 32), (8, 33), (8, 34), (8, 35),
   (9, 29), (9, 30), (9, 31), (9, 32), (9, 33), (9, 34), (9, 35),
   (10, 30), (10, 32), (10, 33), (10, 34), (11, 29), (11, 30), (11, 31),
   (11, 32), (11, 33), (11, 34), (11, 35), (12, 29), (12, 30), (12, 31),
   (12, 32), (12, 33), (12, 34), (12, 35), (13, 24), (14, 29), (14, 30),
   (14, 31), (14, 32), (14, 33), (14, 34), (14, 35), (15, 20), (16, 29),
   (16, 30), (16, 31), (16, 32), (16, 33), (16, 34), (16, 35), (21, 31),
   (21, 35), (22, 29)]

def switch (i : Nat) : Switch := table[i]?.getD ⟨"", 0, [], []⟩

def apartPairs : List Pair := apartIndices.map fun p => (switch p.1, switch p.2)

theorem apart_pairs : apartPairs.length = 93 ∧ apartPairs.Nodup ∧
    (∀ p ∈ apartPairs, p.1 ∈ table ∧ p.2 ∈ table ∧ p.1 ≠ p.2 ∧ ¬ Hides p.1 p.2) ∧
    ∀ p ∈ apartPairs, ∀ q ∈ apartPairs, p ≠ q → Apart p q := by
  decide +kernel

/-- 93 is the minimum. -/
theorem minimum :
    (∀ builds, ShowsPairs builds → 93 ≤ builds.length) ∧
      schedule.length = 93 ∧ ShowsPairs schedule := by
  refine ⟨fun builds all => ?_, schedule_shows⟩
  obtain ⟨count, distinct, known, apart⟩ := apart_pairs
  have le := pairs_need_one_each apartPairs distinct apart builds fun p hp =>
    have ⟨one, two, ne, free⟩ := known p hp
    all p.1 one p.2 two ne free
  rwa [count] at le

/-! ## What the builds find -/

/-- A checker that loses the macros of `a` only when `c` is on the command
    line gives the wrong fields for one of the builds. -/
theorem schedule_finds (a c : Switch) (ha : a ∈ table) (hc : c ∈ table) (ne : a ≠ c)
    (free : ¬ Hides a c) (gated : a.gates ≠ []) :
    ∃ b ∈ schedule, c ∈ b ∧ ¬ SameFields (fields (seen [a] b)) (fields b) := by
  obtain ⟨b, hb, sa, sc⟩ := schedule_shows.2 a ha c hc ne free
  exact ⟨b, hb, sc.1, lost_macros_found [a] a (List.mem_singleton.mpr rfl) gated b sa⟩

def csv : List String :=
  "build,options" :: masks.enum.map fun p => s!"{p.1},{p.2}"

end AbiLean.SwitchPairs
