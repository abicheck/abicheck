import AbiLean.LambdaPackConstraints

namespace AbiLean.LambdaBinaryPack

abbrev Form := Fin 4
abbrev Client := Fin 16
abbrev Row := Form × Form × Bool × Bool × Client

/-- The right conjunction fold keeps the seed as its final operand. -/
theorem foldr_and (pack : List Bool) (seed : Bool) :
    pack.foldr (· && ·) seed = (pack.all id && seed) := by
  induction pack with
  | nil => rfl
  | cons v rest ih => simp [List.all, List.foldr, ih, Bool.and_assoc]

theorem foldr_or (pack : List Bool) (seed : Bool) :
    pack.foldr (· || ·) seed = (pack.any id || seed) := by
  induction pack with
  | nil => rfl
  | cons v rest ih => simp [List.any, List.foldr, ih, Bool.or_assoc]

theorem foldl_and (pack : List Bool) (seed : Bool) :
    pack.foldl (· && ·) seed = (seed && pack.all id) := by
  induction pack generalizing seed with
  | nil => simp
  | cons v rest ih => simp [List.all, List.foldl, ih, Bool.and_assoc]

theorem foldl_or (pack : List Bool) (seed : Bool) :
    pack.foldl (· || ·) seed = (seed || pack.any id) := by
  induction pack generalizing seed with
  | nil => simp
  | cons v rest ih => simp [List.any, List.foldl, ih, Bool.or_assoc]

theorem same_and_result (pack : List Bool) (seed : Bool) :
    pack.foldl (· && ·) seed = pack.foldr (· && ·) seed := by
  rw [foldl_and, foldr_and, Bool.and_comm]

theorem same_or_result (pack : List Bool) (seed : Bool) :
    pack.foldl (· || ·) seed = pack.foldr (· || ·) seed := by
  rw [foldl_or, foldr_or, Bool.or_comm]

/-- Forms are conjunction/disjunction, each with Seed and !Seed. -/
def accepts (form : Form) (client : Client) : Bool :=
  let pack := LambdaPackConstraints.arguments
    ⟨client.val / 2, by have := client.isLt; omega⟩
  let seed := (client.val % 2 == 1) != (form.val % 2 == 1)
  if form.val < 2 then pack.all id && seed else pack.any id || seed

def outcome (old new : Form) (client : Client) : Bool × Bool :=
  (accepts old client, accepts new client)

def observed (row : Row) : Form × Form × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, outcome old new client)

def witnesses (old new : Form) : List Client :=
  (List.finRange 16).filter fun client =>
    !(List.finRange 16).any fun earlier =>
      earlier.val < client.val && outcome old new earlier == outcome old new client

def canonical : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, false, false, client)

def reference : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 16).map fun client => (old, new, a, b, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem reference_contains (row : Row) : row ∈ reference := by
  obtain ⟨old, new, a, b, client⟩ := row
  apply List.mem_flatMap_of_mem (mem_finRange old)
  apply List.mem_flatMap_of_mem (mem_finRange new)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := a) (by cases a <;> simp)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := b) (by cases b <;> simp)
  exact List.mem_map_of_mem _ (mem_finRange client)

set_option maxRecDepth 4096 in
private theorem witnesses_cover :
    (List.finRange 4).all (fun old =>
      (List.finRange 4).all (fun new =>
        (List.finRange 16).all (fun client =>
          (witnesses old new).any (fun w => outcome old new w == outcome old new client))))
      = true := by decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  obtain ⟨old, new, a, b, client⟩ := row
  have hold := List.all_eq_true.mp witnesses_cover old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp (List.all_eq_true.mp hnew client (mem_finRange client))
  have present : (old, new, false, false, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, present, congrArg (fun key => (old, new, key)) (beq_iff_eq.mp same)⟩

theorem canonical_size : canonical.length = 48 := rfl

set_option maxRecDepth 8192 in
theorem reference_size : reference.length = 1024 := rfl

set_option maxRecDepth 4096 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    48 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

end AbiLean.LambdaBinaryPack
