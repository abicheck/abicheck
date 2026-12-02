import AbiLean.PackIndexing

namespace AbiLean.LambdaLvalueQualifiers

/-- Concrete, forwarding, const, unqualified, volatile, and const volatile. -/
abbrev Form := Fin 6
abbrev Client := Fin 11
/-- Ordered forms, two source spellings, then one frozen client. -/
abbrev Row := Form × Form × Bool × Bool × Client

/-- Clients 1–6 each recognize one exact pointer form. Clients 7–10 take
explicit reference template arguments and accept all the template forms. -/
def accepts (form : Form) (client : Client) : Bool :=
  if client.val < 7 then client == 0 || client.val == form.val + 1 else !(form == 0)

def outcome (old new : Form) (client : Client) : Bool × Bool :=
  (accepts old client, accepts new client)

def observed (row : Row) : Form × Form × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, outcome old new client)

def dedicated (form : Form) : Client := ⟨form.val + 1, by have := form.isLt; omega⟩

/-- An exact pointer client for a third form always rejects both releases. -/
def rejecting (old new : Form) : Client :=
  if old != 0 && new != 0 then 1 else if old != 1 && new != 1 then 2 else 3

def witnesses (old new : Form) : List Client :=
  if old == new then [0, rejecting old new]
  else [0, dedicated old, dedicated new, rejecting old new]

def canonical : List Row :=
  (List.finRange 6).flatMap fun old => (List.finRange 6).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, false, false, client)

def reference : List Row :=
  (List.finRange 6).flatMap fun old => (List.finRange 6).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 11).map fun client => (old, new, a, b, client)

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
private theorem witness_outcomes :
    (List.finRange 6).all (fun old =>
      (List.finRange 6).all (fun new =>
        (List.finRange 11).all (fun client =>
          (witnesses old new).any (fun w => outcome old new w == outcome old new client))))
      = true := by decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  obtain ⟨old, new, a, b, client⟩ := row
  have hold := List.all_eq_true.mp witness_outcomes old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  have found := List.all_eq_true.mp hnew client (mem_finRange client)
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp found
  have row_mem : (old, new, false, false, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, row_mem, congrArg (fun key => (old, new, key)) (beq_iff_eq.mp same)⟩

theorem canonical_size : canonical.length = 132 := rfl
set_option maxRecDepth 8192 in
theorem reference_size : reference.length = 1584 := rfl

set_option maxRecDepth 4096 in
set_option maxHeartbeats 3000000 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    132 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

end AbiLean.LambdaLvalueQualifiers
