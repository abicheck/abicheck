import AbiLean.LambdaBinaryValueEdits

namespace AbiLean.FoldExpandedSubsumption

open LambdaBinaryValueEdits (presence acceptsPack presence_preserves)

abbrev Form := Fin 4
abbrev Client := Fin 8
abbrev Resolution := Fin 4
abbrev Outcome := Resolution × Resolution
abbrev Observation := Form × Form × Resolution × Resolution
abbrev Row := Form × Form × Client

/-- Codes represent no viable call, the short overload, the long overload and ambiguity. -/
def resolve (expanded : Bool) (form : Form) (pack : List Int) : Resolution :=
  let base := !(acceptsPack 4 pack false)
  let preferred := acceptsPack (if form.val % 2 == 0 then 3 else 5) pack false
  if base && preferred then (if expanded && form.val == 0 then 2 else 3)
  else if preferred then 2 else if base then 1 else 0

/-- The class codes describe no base concept, both concepts and the base concept alone. -/
def arguments (client : Client) : List Int :=
  LambdaBinaryValueEdits.arguments ⟨client.val * 2, by have := client.isLt; omega⟩

private def clientFor (absent strict baseOnly : Bool) : Client :=
  ⟨(if absent then 1 else 0) + (if strict then 2 else 0) + (if baseOnly then 4 else 0),
    by cases absent <;> cases strict <;> cases baseOnly <;> decide⟩

private theorem client_presence (absent strict baseOnly : Bool) :
    presence (arguments (clientFor absent strict baseOnly)) = (absent, strict, baseOnly) := by
  cases absent <;> cases strict <;> cases baseOnly <;> decide

/-- The three presence bits jointly preserve both candidates for packs of any length. -/
theorem representative_exists (pack : List Int) :
    ∃ client : Client, ∀ expanded form,
      resolve expanded form pack = resolve expanded form (arguments client) := by
  let sig := presence pack
  let client := clientFor sig.1 sig.2.1 sig.2.2
  have same : presence pack = presence (arguments client) := by
    rw [show presence (arguments client) = (sig.1, sig.2.1, sig.2.2)
      from client_presence sig.1 sig.2.1 sig.2.2]
  refine ⟨client, fun expanded form => ?_⟩
  unfold resolve
  rw [presence_preserves 4 false pack (arguments client) same,
    presence_preserves (if form.val % 2 == 0 then 3 else 5) false pack (arguments client) same]

def observePack (expanded : Bool) (old new : Form) (pack : List Int) : Observation :=
  (old, new, resolve expanded old pack, resolve expanded new pack)

def observe (expanded : Bool) (row : Row) : Observation :=
  let (old, new, client) := row
  observePack expanded old new (arguments client)

def outcome (expanded : Bool) (old new : Form) (client : Client) : Outcome :=
  (observe expanded (old, new, client)).2.2

def witnesses (expanded : Bool) (old new : Form) : List Client :=
  (List.finRange 8).filter fun client =>
    !(List.finRange 8).any fun earlier =>
      earlier.val < client.val && outcome expanded old new earlier == outcome expanded old new client

def canonical (expanded : Bool) : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    (witnesses expanded old new).map fun client => (old, new, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
private theorem witnesses_cover (expanded : Bool) :
    (List.finRange 4).all (fun old => (List.finRange 4).all (fun new =>
      (List.finRange 8).all (fun client =>
        (witnesses expanded old new).any (fun w =>
          outcome expanded old new w == outcome expanded old new client)))) = true := by
  cases expanded <;> decide

theorem canonical_covers (expanded : Bool) (old new : Form) (pack : List Int) :
    observePack expanded old new pack ∈ (canonical expanded).map (observe expanded) := by
  obtain ⟨client, equal⟩ := representative_exists pack
  have hold := List.all_eq_true.mp (witnesses_cover expanded) old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  obtain ⟨w, member, same⟩ :=
    List.any_eq_true.mp (List.all_eq_true.mp hnew client (mem_finRange client))
  have present : (old, new, w) ∈ canonical expanded :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  have h : observe expanded (old, new, client) = observePack expanded old new pack := by
    simp only [observe, observePack, equal expanded old, equal expanded new]
  exact List.mem_map.mpr ⟨_, present, (congrArg (fun k => (old, new, k)) (beq_iff_eq.mp same)).trans h⟩

set_option maxRecDepth 8192 in
theorem canonical_size (expanded : Bool) : (canonical expanded).length = 76 := by
  cases expanded <;> rfl

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
theorem minimum_rows (expanded : Bool) (schedule : List Observation)
    (covered : ∀ old new pack, observePack expanded old new pack ∈ schedule) :
    76 ≤ schedule.length := by
  have unique : ((canonical expanded).map (observe expanded)).Nodup := by
    cases expanded <;> decide
  have subset : (canonical expanded).map (observe expanded) ⊆ schedule := by
    intro key member
    obtain ⟨⟨old, new, client⟩, _, rfl⟩ := List.mem_map.mp member
    exact covered old new (arguments client)
  simpa [canonical_size] using PackIndexing.required_length
    ((canonical expanded).map (observe expanded)) schedule unique subset

def clientsPerPair (old new : Form) : Nat :=
  if old.val % 2 != new.val % 2 then 6 else if old.val % 2 == 0 then 3 else 4

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
private theorem pair_certificate (expanded : Bool) :
    (List.finRange 4).all (fun old => (List.finRange 4).all (fun new =>
      decide ((witnesses expanded old new).length = clientsPerPair old new ∧
        ((witnesses expanded old new).map (outcome expanded old new)).Nodup))) = true := by
  cases expanded <;> decide

private theorem pair_facts (expanded : Bool) (old new : Form) :
    (witnesses expanded old new).length = clientsPerPair old new ∧
      ((witnesses expanded old new).map (outcome expanded old new)).Nodup :=
  of_decide_eq_true
    (List.all_eq_true.mp (List.all_eq_true.mp (pair_certificate expanded) old (mem_finRange old))
      new (mem_finRange new))

theorem witnesses_size (expanded : Bool) (old new : Form) :
    (witnesses expanded old new).length = clientsPerPair old new :=
  (pair_facts expanded old new).1

theorem minimum_clients_for_pair (expanded : Bool) (old new : Form) (schedule : List Outcome)
    (covered : ∀ pack, (observePack expanded old new pack).2.2 ∈ schedule) :
    clientsPerPair old new ≤ schedule.length := by
  have subset : (witnesses expanded old new).map (outcome expanded old new) ⊆ schedule := by
    intro key member
    obtain ⟨client, _, rfl⟩ := List.mem_map.mp member
    exact covered (arguments client)
  simpa [witnesses_size] using PackIndexing.required_length
    ((witnesses expanded old new).map (outcome expanded old new)) schedule
    (pair_facts expanded old new).2 subset

end AbiLean.FoldExpandedSubsumption
