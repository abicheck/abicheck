import AbiLean.PackIndexing

namespace AbiLean.LambdaConstraints

/-- Two requirement bits, two source spellings and a client's two matching facts. -/
abbrev Mask := Fin 4
abbrev Row := Mask × Mask × Bool × Bool × Mask

def accepts (required available : Mask) : Bool :=
  (required.val &&& available.val) == required.val

/-- Put the receiver requirement first and the ordinary argument requirement second. -/
def roleMask (receiver argument : Bool) : Mask :=
  ⟨receiver.toNat + 2 * argument.toNat, by cases receiver <;> cases argument <;> decide⟩

theorem role_mask_recovers_both (receiver argument : Bool) :
    ((roleMask receiver argument).val % 2 == 1, (roleMask receiver argument).val / 2 == 1) =
      (receiver, argument) := by
  cases receiver <;> cases argument <;> decide

theorem role_acceptance (needReceiver needArgument hasReceiver hasArgument : Bool) :
    accepts (roleMask needReceiver needArgument) (roleMask hasReceiver hasArgument) =
      ((!needReceiver || hasReceiver) && (!needArgument || hasArgument)) := by
  cases needReceiver <;> cases needArgument <;> cases hasReceiver <;> cases hasArgument <;> decide

/-- In the mixed fixture the second fact is whether the integer argument is one. -/
theorem mixed_acceptance (needReceiver needEnabled hasReceiver : Bool) (value : Fin 2) :
    accepts (roleMask needReceiver needEnabled) (roleMask hasReceiver (value.val == 1)) =
      ((!needReceiver || hasReceiver) && (!needEnabled || (value.val == 1))) :=
  role_acceptance needReceiver needEnabled hasReceiver (value.val == 1)

def outcome (old new client : Mask) : Bool × Bool :=
  (accepts old client, accepts new client)

def observed (row : Row) : Mask × Mask × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, outcome old new client)

/-- Keep the first client for each outcome on this ordered requirement pair. -/
def witnesses (old new : Mask) : List Mask :=
  (List.finRange 4).filter fun client =>
    !(List.finRange 4).any fun earlier =>
      earlier.val < client.val && outcome old new earlier == outcome old new client

def canonical : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, false, false, client)

def reference : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 4).map fun client => (old, new, a, b, client)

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

private theorem covers_masks :
    (List.finRange 4).all (fun old =>
      (List.finRange 4).all (fun new =>
        (List.finRange 4).all (fun client =>
          (witnesses old new).any (fun w => outcome old new w == outcome old new client))))
      = true := by decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  obtain ⟨old, new, a, b, client⟩ := row
  have hold := List.all_eq_true.mp covers_masks old (mem_finRange old)
  have hnew := List.all_eq_true.mp hold new (mem_finRange new)
  have found := List.all_eq_true.mp hnew client (mem_finRange client)
  obtain ⟨w, member, same⟩ := List.any_eq_true.mp found
  have present : (old, new, false, false, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  exact List.mem_map.mpr ⟨_, present, congrArg (fun key => (old, new, key)) (beq_iff_eq.mp same)⟩

theorem canonical_size : canonical.length = 39 := rfl

set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 256 := rfl

set_option maxRecDepth 4096 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    39 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

end AbiLean.LambdaConstraints
