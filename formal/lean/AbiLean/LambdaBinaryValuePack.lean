import AbiLean.LambdaBinaryPack

namespace AbiLean.LambdaBinaryValuePack

abbrev Form := Fin 8
abbrev Client := Fin 16
abbrev Row := Form × Form × Bool × Bool × Client

/-- The bits encode the equality target, seed polarity and operator, respectively. -/
def oneEdit (old new : Form) : Bool :=
  let delta := old.val ^^^ new.val
  delta == 0 || delta == 1 || delta == 2 || delta == 4

def admitted (row : Row) : Bool := oneEdit row.1 row.2.1

/-- The frozen integers zero and one are represented by their Boolean bits. -/
def accepts (form : Form) (client : Client) : Bool :=
  let pack := LambdaPackConstraints.arguments ⟨client.val / 2, by have := client.isLt; omega⟩
  let equals_target := pack.map (· == (form.val % 2 == 1))
  let seed := (client.val % 2 == 1) != (form.val / 2 % 2 == 1)
  if form.val < 4 then equals_target.foldr (· && ·) seed else equals_target.foldr (· || ·) seed

def outcome (old new : Form) (client : Client) : Bool × Bool :=
  (accepts old client, accepts new client)

def observed (row : Row) : Form × Form × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, outcome old new client)

def witnesses (old new : Form) : List Client :=
  (List.finRange 16).filter fun client =>
    !(List.finRange 16).any fun earlier =>
      earlier.val < client.val && outcome old new earlier == outcome old new client

def successors (old : Form) : List Form := (List.finRange 8).filter (oneEdit old)

def canonical : List Row :=
  (List.finRange 8).flatMap fun old => (successors old).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, false, false, client)

def reference : List Row :=
  (List.finRange 8).flatMap fun old => (successors old).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 16).map fun client => (old, new, a, b, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem reference_contains (row : Row) (eligible : admitted row) : row ∈ reference := by
  obtain ⟨old, new, a, b, client⟩ := row
  apply List.mem_flatMap_of_mem (mem_finRange old)
  apply List.mem_flatMap_of_mem (List.mem_filter.mpr ⟨mem_finRange new, eligible⟩)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := a) (by cases a <;> simp)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := b) (by cases b <;> simp)
  exact List.mem_map_of_mem _ (mem_finRange client)

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
private theorem witnesses_cover :
    (List.finRange 8).all (fun old => (successors old).all (fun new =>
      (List.finRange 16).all (fun client =>
        (witnesses old new).any (fun w => outcome old new w == outcome old new client))))
      = true := by decide

theorem witnesses_cover_pair (old new : Form) (eligible : oneEdit old new) (client : Client) :
    outcome old new client ∈ (witnesses old new).map (outcome old new) := by
  have new_mem : new ∈ successors old := List.mem_filter.mpr ⟨mem_finRange new, eligible⟩
  have hold := List.all_eq_true.mp witnesses_cover old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new new_mem
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp (List.all_eq_true.mp hnew client (mem_finRange client))
  exact List.mem_map.mpr ⟨w, member, beq_iff_eq.mp same⟩

theorem canonical_covers (row : Row) (eligible : admitted row) :
    observed row ∈ canonical.map observed := by
  obtain ⟨old, new, a, b, client⟩ := row
  have new_mem : new ∈ successors old := List.mem_filter.mpr ⟨mem_finRange new, eligible⟩
  obtain ⟨w, member, same⟩ := List.mem_map.mp (witnesses_cover_pair old new eligible client)
  have present : (old, new, false, false, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem new_mem (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, present, congrArg (fun key => (old, new, key)) same⟩

private theorem canonical_admitted (row : Row) (member : row ∈ canonical) : admitted row := by
  obtain ⟨old, _, old_mem⟩ := List.mem_flatMap.mp member
  obtain ⟨new, new_mem, client_mem⟩ := List.mem_flatMap.mp old_mem
  obtain ⟨client, _, rfl⟩ := List.mem_map.mp client_mem
  exact (List.mem_filter.mp new_mem).2

set_option maxRecDepth 8192 in
theorem canonical_size : canonical.length = 96 := rfl

set_option maxRecDepth 16000 in
theorem reference_size : reference.length = 2048 := rfl

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, admitted row → observed row ∈ schedule.map observed) :
    96 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, selected, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row (canonical_admitted row selected)
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

/-- The attainable old/new acceptance pairs vary with the kind of edit. -/
def clientsPerPair (old new : Form) : Nat :=
  let delta := old.val ^^^ new.val
  if delta == 0 then 2 else if delta == 1 then 4 else 3

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
private theorem pair_certificate :
    (List.finRange 8).all (fun old => (successors old).all (fun new =>
      decide ((witnesses old new).length = clientsPerPair old new ∧
        ((witnesses old new).map (outcome old new)).Nodup))) = true := by decide

private theorem pair_facts (old new : Form) (eligible : oneEdit old new) :
    (witnesses old new).length = clientsPerPair old new ∧
      ((witnesses old new).map (outcome old new)).Nodup := by
  have hold := List.all_eq_true.mp pair_certificate old (mem_finRange old)
  exact of_decide_eq_true
    (List.all_eq_true.mp hold new (List.mem_filter.mpr ⟨mem_finRange new, eligible⟩))

theorem witnesses_size (old new : Form) (eligible : oneEdit old new) :
    (witnesses old new).length = clientsPerPair old new := (pair_facts old new eligible).1

theorem minimum_clients_for_pair (old new : Form) (eligible : oneEdit old new)
    (schedule : List Client)
    (covered : ∀ client : Client, outcome old new client ∈ schedule.map (outcome old new)) :
    clientsPerPair old new ≤ schedule.length := by
  have unique := (pair_facts old new eligible).2
  have subset : (witnesses old new).map (outcome old new) ⊆ schedule.map (outcome old new) := by
    intro key member
    obtain ⟨client, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered client
  simpa [witnesses_size old new eligible] using PackIndexing.required_length
    ((witnesses old new).map (outcome old new)) (schedule.map (outcome old new)) unique subset

end AbiLean.LambdaBinaryValuePack
