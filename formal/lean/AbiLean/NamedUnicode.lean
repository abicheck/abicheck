import AbiLean.LambdaPackConstraints

namespace AbiLean.NamedUnicode

abbrev Meaning := Fin 4
abbrev Spelling := Fin 3
abbrev Client := Fin 4

/-- Two semantic bits choose the code point and the default target independently. -/
abbrev State := Meaning × Spelling × Spelling
abbrev Row := State × State × Client
abbrev Observation := Meaning × Meaning × Bool × Bool

def accepts (state : State) (client : Client) : Bool := client == state.1

def outcome (old new : Meaning) (client : Client) : Bool × Bool :=
  (client == old, client == new)

def observe (row : Row) : Observation :=
  let (old, new, client) := row
  (old.1, new.1, accepts old client, accepts new client)

def witnesses (old new : Meaning) : List Client :=
  (List.finRange 4).filter fun client =>
    !(List.finRange 4).any fun earlier =>
      earlier.val < client.val && outcome old new earlier == outcome old new client

def canonical : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    (witnesses old new).map fun client => ((old, 0, 0), (new, 0, 0), client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

private theorem witnesses_cover :
    (List.finRange 4).all (fun old => (List.finRange 4).all (fun new =>
      (List.finRange 4).all (fun client =>
        (witnesses old new).any (fun w =>
          outcome old new w == outcome old new client)))) = true := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨⟨old, _, _⟩, ⟨new, _, _⟩, client⟩ := row
  have hold := List.all_eq_true.mp witnesses_cover old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp (List.all_eq_true.mp hnew client (mem_finRange client))
  have present : ((old, 0, 0), (new, 0, 0), w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, present, congrArg (fun key => (old, new, key)) (beq_iff_eq.mp same)⟩

theorem canonical_size : canonical.length = 44 := rfl

set_option maxRecDepth 8192 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observe row ∈ schedule.map observe) : 44 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

def clientsPerPair (old new : Meaning) : Nat := if old == new then 2 else 3

private theorem pair_certificate :
    (List.finRange 4).all (fun old => (List.finRange 4).all (fun new =>
      decide ((witnesses old new).length = clientsPerPair old new ∧
        ((witnesses old new).map (outcome old new)).Nodup))) = true := by decide

private theorem pair_facts (old new : Meaning) :
    (witnesses old new).length = clientsPerPair old new ∧
      ((witnesses old new).map (outcome old new)).Nodup :=
  of_decide_eq_true
    (List.all_eq_true.mp (List.all_eq_true.mp pair_certificate old (mem_finRange old))
      new (mem_finRange new))

theorem witnesses_size (old new : Meaning) :
    (witnesses old new).length = clientsPerPair old new := (pair_facts old new).1

theorem minimum_clients_for_pair (old new : Meaning) (schedule : List Client)
    (covered : ∀ client, outcome old new client ∈ schedule.map (outcome old new)) :
    clientsPerPair old new ≤ schedule.length := by
  have subset : (witnesses old new).map (outcome old new) ⊆ schedule.map (outcome old new) := by
    intro key member
    obtain ⟨client, _, rfl⟩ := List.mem_map.mp member
    exact covered client
  simpa [witnesses_size] using PackIndexing.required_length
    ((witnesses old new).map (outcome old new)) (schedule.map (outcome old new))
    (pair_facts old new).2 subset

end AbiLean.NamedUnicode
