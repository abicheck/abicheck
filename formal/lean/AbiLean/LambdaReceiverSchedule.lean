import AbiLean.PackIndexing

namespace AbiLean.LambdaReceiverSchedule

/-- At least three receiver forms, the first being the concrete receiver. -/
abbrev Form (extra : Nat) := Fin (extra + 3)
/-- A stable client, one dedicated client per form, and four shared clients. -/
abbrev Client (extra : Nat) := Fin (extra + 8)
abbrev Row (extra : Nat) := Form extra × Form extra × Bool × Bool × Client extra

def accepts {extra : Nat} (form : Form extra) (client : Client extra) : Bool :=
  if client.val < extra + 4 then client == 0 || client.val == form.val + 1 else !(form == 0)

def outcome {extra : Nat} (old new : Form extra) (client : Client extra) : Bool × Bool :=
  (accepts old client, accepts new client)

def observed {extra : Nat} (row : Row extra) : Form extra × Form extra × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, outcome old new client)

def dedicated {extra : Nat} (form : Form extra) : Client extra :=
  ⟨form.val + 1, by have := form.isLt; omega⟩

/-- A client dedicated to a third form rejects both releases. -/
def rejecting {extra : Nat} (old new : Form extra) : Client extra :=
  if old != 0 && new != 0 then 1 else if old != 1 && new != 1 then 2 else 3

def witnesses {extra : Nat} (old new : Form extra) : List (Client extra) :=
  if old == new then [0, rejecting old new]
  else [0, dedicated old, dedicated new, rejecting old new]

def canonical (extra : Nat) : List (Row extra) :=
  (List.finRange (extra + 3)).flatMap fun old => (List.finRange (extra + 3)).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, false, false, client)

def reference (extra : Nat) : List (Row extra) :=
  (List.finRange (extra + 3)).flatMap fun old => (List.finRange (extra + 3)).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange (extra + 8)).map fun client => (old, new, a, b, client)

/-- Verify the representatives on each ordered form pair against every client. -/
def outcomesCovered (extra : Nat) : Bool :=
  (List.finRange (extra + 3)).all (fun old =>
    (List.finRange (extra + 3)).all (fun new =>
      (List.finRange (extra + 8)).all (fun client =>
        (witnesses old new).any (fun w => outcome old new w == outcome old new client))))

def observedWitnesses {extra : Nat} (old new : Form extra) : List (Form extra × Form extra × Bool × Bool) :=
  (witnesses old new).map fun client => (old, new, outcome old new client)

/-- Only outcomes within the same ordered form pair need a duplicate check. -/
def outcomesDistinct (extra : Nat) : Bool :=
  (List.finRange (extra + 3)).all (fun old =>
    (List.finRange (extra + 3)).all (fun new => decide (observedWitnesses old new).Nodup))

private theorem nodup_groups {α ι : Type} (key : α → ι) (groups : List ι)
    (unique : groups.Nodup) (rows : ι → List α)
    (distinct : ∀ g ∈ groups, (rows g).Nodup)
    (group_key : ∀ g x, x ∈ rows g → key x = g) : (groups.flatMap rows).Nodup := by
  induction groups with
  | nil => simp
  | cons g tail ih =>
    obtain ⟨absent, tail_unique⟩ := List.nodup_cons.mp unique
    rw [List.flatMap_cons, List.Nodup, List.pairwise_append]
    refine ⟨distinct g (by simp), ih tail_unique (fun k hk => distinct k (by simp [hk])), ?_⟩
    intro left hl right hr equal
    obtain ⟨k, member, row_mem⟩ := List.mem_flatMap.mp hr
    have same : g = k := by rw [← group_key g left hl, equal, group_key k right row_mem]
    exact absent (same ▸ member)

theorem canonical_distinct {extra : Nat}
    (forms : (List.finRange (extra + 3)).Nodup)
    (checked : outcomesDistinct extra = true) : ((canonical extra).map observed).Nodup := by
  simp only [canonical, List.map_flatMap, List.map_map, Function.comp_def]
  change ((List.finRange (extra + 3)).flatMap fun old =>
    (List.finRange (extra + 3)).flatMap (observedWitnesses old)).Nodup
  apply nodup_groups Prod.fst _ forms
  · intro old old_mem
    apply nodup_groups (fun row => row.2.1) _ forms
    · intro new new_mem
      exact of_decide_eq_true (List.all_eq_true.mp (List.all_eq_true.mp checked old old_mem) new new_mem)
    · intro new row member
      obtain ⟨_, _, rfl⟩ := List.mem_map.mp member
      rfl
  · intro old row member
    obtain ⟨_, _, source⟩ := List.mem_flatMap.mp member
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp source
    rfl

private theorem flatMap_length {α β : Type} (rows : List α) (f : α → List β) (n : Nat)
    (fixed : ∀ row, (f row).length = n) : (rows.flatMap f).length = rows.length * n := by
  induction rows with
  | nil => simp
  | cons row tail ih => simp [fixed, ih, Nat.succ_mul, Nat.add_comm]

theorem reference_length (extra : Nat) :
    (reference extra).length = (extra + 3) * ((extra + 3) * (2 * (2 * (extra + 8)))) := by
  unfold reference
  rw [flatMap_length _ _ ((extra + 3) * (2 * (2 * (extra + 8))))]
  · simp
  intro old
  rw [flatMap_length _ _ (2 * (2 * (extra + 8)))]
  · simp
  intro new
  rw [flatMap_length _ _ (2 * (extra + 8))]
  · rfl
  intro a
  rw [flatMap_length _ _ (extra + 8)]
  · rfl
  intro b
  simp

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem reference_contains {extra : Nat} (row : Row extra) : row ∈ reference extra := by
  obtain ⟨old, new, a, b, client⟩ := row
  apply List.mem_flatMap_of_mem (mem_finRange old)
  apply List.mem_flatMap_of_mem (mem_finRange new)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := a) (by cases a <;> simp)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := b) (by cases b <;> simp)
  exact List.mem_map_of_mem _ (mem_finRange client)

theorem canonical_covers {extra : Nat} (checked : outcomesCovered extra = true)
    (row : Row extra) : observed row ∈ (canonical extra).map observed := by
  obtain ⟨old, new, a, b, client⟩ := row
  have hold := List.all_eq_true.mp checked old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  have found := List.all_eq_true.mp hnew client (mem_finRange client)
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp found
  have row_mem : (old, new, false, false, w) ∈ canonical extra :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, row_mem, congrArg (fun key => (old, new, key)) (beq_iff_eq.mp same)⟩

theorem minimum_rows {extra : Nat} (unique : ((canonical extra).map observed).Nodup)
    (schedule : List (Row extra))
    (covered : ∀ row : Row extra, observed row ∈ schedule.map observed) :
    (canonical extra).length ≤ schedule.length := by
  have subset : (canonical extra).map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa using PackIndexing.required_length
    ((canonical extra).map observed) (schedule.map observed) unique subset

end AbiLean.LambdaReceiverSchedule
