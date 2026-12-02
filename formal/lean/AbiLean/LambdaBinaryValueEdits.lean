import AbiLean.LambdaBinaryValuePack

namespace AbiLean.LambdaBinaryValueEdits

open LambdaBinaryValuePack (Form Client)

abbrev Outcome := Bool × Bool
abbrev Observation := Form × Form × Bool × Bool
abbrev Row := Form × Form × Client

private def other (value : Int) : Bool := value != 0 && value != 1

def presence (pack : List Int) : Bool × Bool × Bool :=
  (pack.any (· == 0), pack.any (· == 1), pack.any other)

private theorem any_or (pack : List Int) (p q : Int → Bool) :
    pack.any (fun n => p n || q n) = (pack.any p || pack.any q) := by
  induction pack with
  | nil => rfl
  | cons n rest ih =>
    simp only [List.any_cons, ih]
    ac_rfl

private theorem all_zero (pack : List Int) :
    pack.all (· == 0) = !(pack.any (· == 1) || pack.any other) := by
  rw [List.all_eq_not_any_not, ← any_or]
  congr 1
  apply congrArg (List.any pack)
  funext n
  cases h0 : n == 0 <;> cases h1 : n == 1 <;> simp_all [other, bne, beq_iff_eq]

private theorem all_one (pack : List Int) :
    pack.all (· == 1) = !(pack.any (· == 0) || pack.any other) := by
  rw [List.all_eq_not_any_not, ← any_or]
  congr 1
  apply congrArg (List.any pack)
  funext n
  cases h0 : n == 0 <;> cases h1 : n == 1 <;> simp_all [other, bne, beq_iff_eq]

def acceptsPack (form : Form) (pack : List Int) (seed : Bool) : Bool :=
  let target : Int := if form.val % 2 == 1 then 1 else 0
  let equalsTarget := pack.map (· == target)
  let initial := seed != (form.val / 2 % 2 == 1)
  if form.val < 4 then equalsTarget.foldr (· && ·) initial
  else equalsTarget.foldr (· || ·) initial

/-- Two integer packs with the same value classes present have the same acceptance for all forms. -/
theorem presence_preserves (form : Form) (seed : Bool) (pack representative : List Int)
    (same : presence pack = presence representative) :
    acceptsPack form pack seed = acceptsPack form representative seed := by
  have zero := congrArg Prod.fst same
  have one := congrArg (fun p => p.2.1) same
  have others := congrArg (fun p => p.2.2) same
  change pack.any (· == 0) = representative.any (· == 0) at zero
  change pack.any (· == 1) = representative.any (· == 1) at one
  change pack.any other = representative.any other at others
  unfold acceptsPack
  split <;> split <;>
    simp [LambdaBinaryPack.foldr_and, LambdaBinaryPack.foldr_or, List.all_map,
      List.any_map, Function.comp_def, all_zero, all_one, zero, one, others, *]

/-- Bits encode the seed first, then the presence of zero, one and other integers. -/
def arguments (client : Client) : List Int :=
  (if client.val / 2 % 2 == 1 then [0] else []) ++
  (if client.val / 4 % 2 == 1 then [1] else []) ++
  (if client.val / 8 == 1 then [2] else [])

def seedAt (client : Client) : Bool := client.val % 2 == 1

private def clientFor (zero one others seed : Bool) : Client :=
  ⟨(if zero then 2 else 0) + (if one then 4 else 0) +
    (if others then 8 else 0) + (if seed then 1 else 0), by
    cases zero <;> cases one <;> cases others <;> cases seed <;> decide⟩

private theorem clientFor_fields (zero one others seed : Bool) :
    presence (arguments (clientFor zero one others seed)) = (zero, one, others) ∧
      seedAt (clientFor zero one others seed) = seed := by
  cases zero <;> cases one <;> cases others <;> cases seed <;> decide

theorem representative_exists (pack : List Int) (seed : Bool) :
    ∃ client : Client, ∀ form : Form, acceptsPack form pack seed =
      acceptsPack form (arguments client) (seedAt client) := by
  let sig := presence pack
  let client := clientFor sig.1 sig.2.1 sig.2.2 seed
  have fields := clientFor_fields sig.1 sig.2.1 sig.2.2 seed
  refine ⟨client, fun form => ?_⟩
  change acceptsPack form pack seed = acceptsPack form (arguments client) (seedAt client)
  rw [show seedAt client = seed from fields.2]
  exact presence_preserves form seed pack (arguments client) fields.1.symm

def observePack (old new : Form) (pack : List Int) (seed : Bool) : Observation :=
  (old, new, acceptsPack old pack seed, acceptsPack new pack seed)

def observe (row : Row) : Observation :=
  let (old, new, client) := row
  observePack old new (arguments client) (seedAt client)

def outcome (old new : Form) (client : Client) : Outcome :=
  (observe (old, new, client)).2.2

def witnesses (old new : Form) : List Client :=
  [(false, false), (false, true), (true, false), (true, true)].filterMap fun key =>
    (List.finRange 16).find? (fun client => outcome old new client == key)

def canonical : List Row :=
  (List.finRange 8).flatMap fun old => (List.finRange 8).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

private theorem witnesses_cover (old new : Form) (client : Client) :
    ∃ witness ∈ witnesses old new, outcome old new witness = outcome old new client := by
  let key := outcome old new client
  have key_mem : key ∈ [(false, false), (false, true), (true, false), (true, true)] := by
    obtain ⟨a, b⟩ := key
    cases a <;> cases b <;> decide
  let matchesKey := fun w => outcome old new w == key
  have found : ((List.finRange 16).find? matchesKey).isSome = true :=
    List.find?_isSome.mpr ⟨client, mem_finRange client, by simp [matchesKey, key]⟩
  cases h : (List.finRange 16).find? matchesKey with
  | none => simp [h] at found
  | some witness =>
    have same : matchesKey witness = true := List.find?_some h
    exact ⟨witness, List.mem_filterMap.mpr ⟨key, key_mem, h⟩,
      beq_iff_eq.mp same⟩

theorem canonical_covers (old new : Form) (pack : List Int) (seed : Bool) :
    observePack old new pack seed ∈ canonical.map observe := by
  obtain ⟨client, equal⟩ := representative_exists pack seed
  obtain ⟨w, member, same⟩ := witnesses_cover old new client
  have present : (old, new, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  have h : observe (old, new, client) = observePack old new pack seed := by
    simp only [observe, observePack, equal old, equal new]
  exact List.mem_map.mpr ⟨_, present, (congrArg (fun k => (old, new, k)) same).trans h⟩

set_option maxRecDepth 8192 in
theorem canonical_size : canonical.length = 200 := rfl

set_option maxRecDepth 8192 in
set_option maxHeartbeats 5000000 in
theorem minimum_rows (schedule : List Observation)
    (covered : ∀ old new pack seed, observePack old new pack seed ∈ schedule) :
    200 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule := by
    intro key member
    obtain ⟨⟨old, new, client⟩, _, rfl⟩ := List.mem_map.mp member
    exact covered old new (arguments client) (seedAt client)
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) schedule unique subset

/-- The minimum for a directed pair depends on the components that change. -/
def clientsPerPair (old new : Form) : Nat :=
  match old.val ^^^ new.val with
  | 0 => 2
  | 1 | 6 => 4
  | _ => 3

set_option maxRecDepth 8192 in
set_option maxHeartbeats 5000000 in
private theorem pair_certificate :
    (List.finRange 8).all (fun old => (List.finRange 8).all (fun new =>
      decide ((witnesses old new).length = clientsPerPair old new ∧
        ((witnesses old new).map (outcome old new)).Nodup))) = true := by decide

private theorem pair_facts (old new : Form) :
    (witnesses old new).length = clientsPerPair old new ∧
      ((witnesses old new).map (outcome old new)).Nodup :=
  of_decide_eq_true
    (List.all_eq_true.mp (List.all_eq_true.mp pair_certificate old (mem_finRange old))
      new (mem_finRange new))

theorem witnesses_size (old new : Form) : (witnesses old new).length = clientsPerPair old new :=
  (pair_facts old new).1

theorem minimum_clients_for_pair (old new : Form) (schedule : List Outcome)
    (covered : ∀ pack seed, (observePack old new pack seed).2.2 ∈ schedule) :
    clientsPerPair old new ≤ schedule.length := by
  have subset : (witnesses old new).map (outcome old new) ⊆ schedule := by
    intro key member
    obtain ⟨client, _, rfl⟩ := List.mem_map.mp member
    exact covered (arguments client) (seedAt client)
  simpa [witnesses_size] using PackIndexing.required_length
    ((witnesses old new).map (outcome old new)) schedule (pair_facts old new).2 subset

private def binaryClients : List Client :=
  (List.finRange 8).map (fun i => i.castLE (by decide))

/-- Clients without the third class use one of the first eight representatives. -/
def seenWithBits (old new : Form) (key : Outcome) : Bool :=
  binaryClients.any (fun client => outcome old new client == key)

theorem binary_clients_cover_pack (old new : Form) (pack : List Int) (seed : Bool)
    (onlyBits : ∀ n ∈ pack, n = 0 ∨ n = 1) :
    seenWithBits old new (observePack old new pack seed).2.2 = true := by
  let sig := presence pack
  have noOther : sig.2.2 = false := by
    apply List.any_eq_false.mpr
    intro x hx
    rcases onlyBits x hx with rfl | rfl <;> decide
  let client := clientFor sig.1 sig.2.1 false seed
  have fields := clientFor_fields sig.1 sig.2.1 false seed
  have same : presence pack = presence (arguments client) := by
    rw [fields.1]
    exact Prod.ext rfl (Prod.ext rfl noOther)
  have low : client.val < 8 := by
    change (clientFor sig.1 sig.2.1 false seed).val < 8
    cases sig.1 <;> cases sig.2.1 <;> cases seed <;> decide
  apply List.any_eq_true.mpr
  refine ⟨client, List.mem_map.mpr ⟨⟨client.val, low⟩, mem_finRange _, rfl⟩, ?_⟩
  exact beq_iff_eq.mpr (by
    simp only [outcome, observe, observePack, show seedAt client = seed from fields.2,
      presence_preserves old seed pack (arguments client) same,
      presence_preserves new seed pack (arguments client) same])

set_option maxRecDepth 8192 in
set_option maxHeartbeats 5000000 in
private theorem binary_certificate :
    (List.finRange 8).all (fun old => (List.finRange 8).all (fun new =>
      (List.finRange 16).all (fun client =>
        seenWithBits old new (outcome old new client) ==
          !((old.val ^^^ new.val) == 7 && outcome old new client == (false, false))))) = true := by
  decide

/-- Among attainable outcomes, binary inputs miss only joint rejection on three simultaneous edits. -/
theorem binary_clients_exact (old new : Form) (pack : List Int) (seed : Bool) :
    seenWithBits old new (observePack old new pack seed).2.2 =
      !((old.val ^^^ new.val) == 7 && (observePack old new pack seed).2.2 == (false, false)) := by
  obtain ⟨client, equal⟩ := representative_exists pack seed
  have h : outcome old new client = (observePack old new pack seed).2.2 := by
    simp only [outcome, observe, observePack, equal old, equal new]
  rw [← h]
  have hold := List.all_eq_true.mp binary_certificate old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  exact beq_iff_eq.mp (List.all_eq_true.mp hnew client (mem_finRange client))

set_option maxRecDepth 8192 in
theorem extra_rows :
    (canonical.filter (fun (old, new, client) =>
      !(seenWithBits old new (outcome old new client)))).length = 8 := rfl

end AbiLean.LambdaBinaryValueEdits
