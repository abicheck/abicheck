import AbiLean.Layout
import AbiLean.PackIndexing
import AbiLean.UnnamedRecords

namespace AbiLean.SysvCxxVirtualSubobjects

open AbiLean.Layout (alignUp)

structure Arm where
  payload : Nat
  virtuals : List Nat

structure Leaf where
  data : Nat
  alignment : Nat

/-- Virtual leaves are allocated in order of first encounter. The incoming
    list holds the identities already visited in the inheritance traversal. -/
def firstVisits (seen : List Nat) : List Nat → List Nat
  | [] => []
  | id :: rest =>
    if id ∈ seen then firstVisits seen rest else id :: firstVisits (id :: seen) rest

theorem firstVisits_membership (seen requests : List Nat) (id : Nat) :
    id ∈ firstVisits seen requests ↔ id ∈ requests ∧ id ∉ seen := by
  induction requests generalizing seen with
  | nil => simp [firstVisits]
  | cons head rest ih =>
    by_cases h : head ∈ seen <;> by_cases same : id = head <;>
      simp_all [firstVisits, List.mem_cons, ih]

theorem firstVisits_unique (seen requests : List Nat) : (firstVisits seen requests).Nodup := by
  induction requests generalizing seen with
  | nil => simp [firstVisits]
  | cons head rest ih =>
    by_cases h : head ∈ seen
    · simp [firstVisits, h, ih]
    · simp [firstVisits, h, firstVisits_membership, ih]

theorem firstVisits_already_allocated (seen : List Nat) (id : Nat) (rest : List Nat)
    (h : id ∈ seen) : firstVisits seen (id :: rest) = firstVisits seen rest := by
  simp [firstVisits, h]

/-- Each dynamic nonvirtual arm contributes its pointer-sized vptr and
    its nonempty byte payload. Its standalone virtual tail is deferred. -/
def placeArms (cursor : Nat) : List Arm → List Nat × Nat
  | [] => ([], cursor)
  | arm :: rest =>
    let head := alignUp cursor 8
    let (offsets, endOfArms) := placeArms (head + 8 + arm.payload) rest
    (head :: offsets, endOfArms)

def placeVirtuals (leaves : Nat → Leaf) (cursor : Nat) : List Nat → List (Nat × Nat) × Nat
  | [] => ([], cursor)
  | id :: rest =>
    let leaf := leaves id
    let atByte := alignUp cursor leaf.alignment
    let (offsets, endOfVirtuals) := placeVirtuals leaves (atByte + leaf.data) rest
    ((id, atByte) :: offsets, endOfVirtuals)

theorem placeVirtuals_keys (leaves : Nat → Leaf) (cursor : Nat) (ids : List Nat) :
    (placeVirtuals leaves cursor ids).1.map Prod.fst = ids := by
  induction ids generalizing cursor with
  | nil => rfl
  | cons id rest ih => simp [placeVirtuals, ih]

theorem placeVirtuals_after_prefix (leaves : Nat → Leaf) (cursor : Nat) (ids : List Nat)
    (aligned : ∀ id ∈ ids, 0 < (leaves id).alignment) :
    ∀ row ∈ (placeVirtuals leaves cursor ids).1, cursor ≤ row.2 := by
  induction ids generalizing cursor with
  | nil => simp [placeVirtuals]
  | cons id rest ih =>
    intro row member
    have low := Layout.le_alignUp cursor (leaves id).alignment (aligned id (by simp))
    simp only [placeVirtuals, List.mem_cons] at member
    rcases member with rfl | tail
    · exact low
    · have beyond := ih _ (fun other mem => aligned other (by simp [mem])) row tail
      omega

/-- A later virtual leaf starts beyond the preceding leaf's live data.
    Positive data extents thus give different addresses to different leaves. -/
theorem placed_virtual_leaves_disjoint (leaves : Nat → Leaf) (cursor : Nat) (ids : List Nat)
    (aligned : ∀ id ∈ ids, 0 < (leaves id).alignment) :
    ((placeVirtuals leaves cursor ids).1).Pairwise
      (fun first later => first.2 + (leaves first.1).data ≤ later.2) := by
  induction ids generalizing cursor with
  | nil => simp [placeVirtuals]
  | cons id rest ih =>
    have tailAlign : ∀ other ∈ rest, 0 < (leaves other).alignment :=
      fun other mem => aligned other (by simp [mem])
    simp only [placeVirtuals, List.pairwise_cons]
    exact ⟨placeVirtuals_after_prefix _ _ _ tailAlign, ih _ tailAlign⟩

theorem placeVirtuals_shift (leaves : Nat → Leaf) (cursor delta : Nat) (ids : List Nat)
    (aligned : ∀ id ∈ ids, 0 < (leaves id).alignment ∧ (leaves id).alignment ∣ delta) :
    placeVirtuals leaves (delta + cursor) ids =
      ((placeVirtuals leaves cursor ids).1.map (fun (id, off) => (id, delta + off)),
        delta + (placeVirtuals leaves cursor ids).2) := by
  induction ids generalizing cursor with
  | nil => rfl
  | cons id rest ih =>
    obtain ⟨pos, multiple⟩ := aligned id (by simp)
    simp only [placeVirtuals, UnnamedRecords.alignUp_shift pos multiple, Nat.add_assoc]
    rw [ih _ (fun other mem => aligned other (by simp [mem]))]
    rfl

def virtualOrder (arms : List Arm) : List Nat := firstVisits [] (arms.flatMap Arm.virtuals)

theorem virtualOrder_unique (arms : List Arm) : (virtualOrder arms).Nodup :=
  firstVisits_unique [] _

theorem virtualOrder_membership (arms : List Arm) (id : Nat) :
    id ∈ virtualOrder arms ↔ ∃ arm ∈ arms, id ∈ arm.virtuals := by
  simp [virtualOrder, firstVisits_membership, List.mem_flatMap]

structure Layout where
  armOffsets : List Nat
  nonvirtualEnd : Nat
  virtualOffsets : List (Nat × Nat)
  size : Nat
  alignment : Nat

/-- `suffixBytes` accounts for nonvirtual byte fields of the most-derived
    class and of successive nonvirtual wrappers. All virtual leaves follow
    that prefix and are allocated once for the whole object. -/
def layout (leaves : Nat → Leaf) (arms : List Arm) (suffixBytes : Nat) : Layout :=
  let armPlacement := placeArms 0 arms
  let data := armPlacement.2 + suffixBytes
  let order := virtualOrder arms
  let virtualPlacement := placeVirtuals leaves data order
  let alignment := order.foldl (fun a id => max a (leaves id).alignment) 8
  ⟨armPlacement.1, data, virtualPlacement.1, alignUp virtualPlacement.2 alignment, alignment⟩

theorem layout_virtuals_complete (leaves : Nat → Leaf) (arms : List Arm) (suffixBytes id : Nat) :
    id ∈ (layout leaves arms suffixBytes).virtualOffsets.map Prod.fst ↔
      ∃ arm ∈ arms, id ∈ arm.virtuals := by
  simp [layout, placeVirtuals_keys, virtualOrder_membership]

theorem layout_virtuals_unique (leaves : Nat → Leaf) (arms : List Arm) (suffixBytes : Nat) :
    ((layout leaves arms suffixBytes).virtualOffsets.map Prod.fst).Nodup := by
  simp [layout, placeVirtuals_keys, virtualOrder_unique]

def displacement (owner root : Nat) : Int := (root : Int) - (owner : Int)

def applyWord (owner : Int) (word : Int) : Int := owner + word

theorem apply_displacement (owner root : Nat) :
    applyWord owner (displacement owner root) = root := by
  simp [applyWord, displacement]
  omega

theorem shared_target (left right root : Nat) :
    applyWord left (displacement left root) = applyWord right (displacement right root) := by
  simp [apply_displacement]

/-- Ordered forest of virtual-base requests. A repeated identity denotes a
    request for the same subobject; its children describe its inherited bases. -/
inductive Requests where
  | empty
  | base (id : Nat) (children siblings : Requests)

def Requests.preorder : Requests → List Nat
  | .empty => []
  | .base id children siblings => id :: (children.preorder ++ siblings.preorder)

inductive Requests.Reaches (target : Nat) : Requests → Prop where
  | here {children siblings : Requests} : Reaches target (.base target children siblings)
  | childPath {id : Nat} {children siblings : Requests} :
    Reaches target children → Reaches target (.base id children siblings)
  | later {id : Nat} {children siblings : Requests} :
    Reaches target siblings → Reaches target (.base id children siblings)

theorem Requests.preorder_exact (forest : Requests) (target : Nat) :
    target ∈ forest.preorder ↔ forest.Reaches target := by
  induction forest with
  | empty => exact ⟨by simp [preorder], by intro h; cases h⟩
  | base id children siblings childIH siblingIH =>
    simp only [preorder, List.mem_cons, List.mem_append, childIH, siblingIH]
    constructor
    · rintro (rfl | child | sibling)
      · exact .here
      · exact .childPath child
      · exact .later sibling
    · intro h
      cases h with
      | here => exact .inl rfl
      | childPath child => exact .inr (.inl child)
      | later sibling => exact .inr (.inr sibling)

def nestedLayout (subobjects : Nat → Leaf) (arms : List (Nat × Requests)) (suffixBytes : Nat) :
    Layout := layout subobjects (arms.map fun (payload, forest) => ⟨payload, forest.preorder⟩)
      suffixBytes

theorem nested_virtuals_complete (subobjects : Nat → Leaf) (arms : List (Nat × Requests))
    (suffixBytes id : Nat) :
    id ∈ (nestedLayout subobjects arms suffixBytes).virtualOffsets.map Prod.fst ↔
      ∃ arm ∈ arms, arm.2.Reaches id := by
  unfold nestedLayout
  rw [layout_virtuals_complete]
  constructor
  · rintro ⟨_, mapped, contains⟩
    obtain ⟨source, member, rfl⟩ := List.mem_map.mp mapped
    exact ⟨source, member, (Requests.preorder_exact _ _).mp contains⟩
  · rintro ⟨source, member, reaches⟩
    exact ⟨_, List.mem_map.mpr ⟨source, member, rfl⟩, (Requests.preorder_exact _ _).mpr reaches⟩

theorem nested_virtuals_unique (subobjects : Nat → Leaf) (arms : List (Nat × Requests))
    (suffixBytes : Nat) :
    ((nestedLayout subobjects arms suffixBytes).virtualOffsets.map Prod.fst).Nodup :=
  layout_virtuals_unique _ _ _

/-- Each conversion loads its own signed word using the current subobject's
    address point, including the case that the destination precedes it. -/
def conversionWords (owner : Nat) : List Nat → List Int
  | [] => []
  | base :: rest => displacement owner base :: conversionWords base rest

theorem conversion_path (owner : Nat) (path : List Nat) :
    (conversionWords owner path).foldl applyWord owner = path.getLastD owner := by
  induction path generalizing owner with
  | nil => rfl
  | cons base rest ih =>
    simp only [conversionWords, List.foldl_cons, apply_displacement, ih]
    cases rest <;> rfl

/-- For a flat virtual leaf list, this address point has offset-to-top and
    RTTI words at -16 and -8. Each virtual conversion loads its own word.
    The first two leaves use the two adjacent backward distances below. -/
def slotDistance (index : Nat) : Nat := 24 + index * 8

theorem swapped_slot_misdirects (owner a b : Nat) (distinct : a ≠ b) :
    applyWord owner (displacement owner b) ≠ applyWord owner (displacement owner a) := by
  intro eq
  simp only [apply_displacement] at eq
  omega

def testLeaves : Nat → Leaf
  | 0 => ⟨3, 16⟩
  | 1 => ⟨5, 8⟩
  | _ => ⟨2, 4⟩

theorem testLeaves_period (cursor blocks : Nat) (ids : List Nat) :
    placeVirtuals testLeaves (16 * blocks + cursor) ids =
      ((placeVirtuals testLeaves cursor ids).1.map (fun (id, off) => (id, 16 * blocks + off)),
        16 * blocks + (placeVirtuals testLeaves cursor ids).2) := by
  have align (id : Nat) : 0 < (testLeaves id).alignment ∧ (testLeaves id).alignment ∣ 16 := by
    cases id with
    | zero => decide
    | succ id =>
      cases id with
      | zero => decide
      | succ n => change 0 < 4 ∧ 4 ∣ 16; decide
  exact placeVirtuals_shift _ _ _ _ fun id _ =>
    ⟨(align id).1, Nat.dvd_trans (align id).2 (Nat.dvd_mul_right _ _)⟩

theorem virtual_phase_distinct (a b : Nat) (ha : 1 ≤ a ∧ a ≤ 16) (hb : 1 ≤ b ∧ b ≤ 16)
    (same : alignUp a 16 - a = alignUp b 16 - b) : a = b := by
  unfold alignUp at same
  omega

def orders : List (List Nat) :=
  [[0], [1], [2], [0, 1], [0, 2], [1, 0], [1, 2], [2, 0], [2, 1],
    [0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]]

theorem order_count : orders.length = 15 := by decide

theorem orders_complete (ids : List Nat) (nonempty : ids ≠ []) (unique : ids.Nodup)
    (known : ∀ id ∈ ids, id < 3) : ids ∈ orders := by
  have size : ids.length ≤ 3 := PackIndexing.required_length ids (List.range 3) unique
    (fun _ mem => List.mem_range.mpr (known _ mem))
  have choices (id : Nat) (member : id ∈ ids) : id = 0 ∨ id = 1 ∨ id = 2 := by
    have := known id member
    omega
  cases ids with
  | nil => exact False.elim (nonempty rfl)
  | cons a rest =>
    have aChoice := choices a (by simp)
    cases rest with
    | nil => rcases aChoice with rfl | rfl | rfl <;> decide
    | cons b rest =>
      have bChoice := choices b (by simp)
      cases rest with
      | nil =>
        rcases aChoice with rfl | rfl | rfl <;> rcases bChoice with rfl | rfl | rfl <;>
          first | decide | simp at unique
      | cons c rest =>
        have cChoice := choices c (by simp)
        cases rest with
        | nil =>
          rcases aChoice with rfl | rfl | rfl <;> rcases bChoice with rfl | rfl | rfl <;>
            rcases cChoice with rfl | rfl | rfl <;> first | decide | simp at unique
        | cons d rest => simp at size

theorem three_leaf_order (arms : List Arm) (nonempty : virtualOrder arms ≠ [])
    (known : ∀ arm ∈ arms, ∀ id ∈ arm.virtuals, id < 3) : virtualOrder arms ∈ orders := by
  apply orders_complete _ nonempty (virtualOrder_unique _)
  intro id mem
  obtain ⟨arm, armMember, baseMember⟩ := (virtualOrder_membership arms id).mp mem
  exact known arm armMember id baseMember

theorem order_basis_minimum (selected : List (List Nat)) (covers : orders ⊆ selected) :
    15 ≤ selected.length :=
  PackIndexing.required_length orders selected (by decide) covers

abbrev Fixture := List Arm × Nat

def fixtures : List Fixture :=
  orders.flatMap fun a => orders.map fun b => ([⟨1, a⟩, ⟨5, b⟩], 1)

def sharedShape : List Arm := [⟨1, [1, 0]⟩, ⟨5, [2, 0]⟩, ⟨8, [1, 2, 0]⟩]

def composedFixtures : List Fixture :=
  (List.range 16).map (fun i => (sharedShape, i + 1)) ++
    [ (List.replicate 9 ⟨3, [0, 1, 2]⟩, 49)
    , ([⟨7, [2]⟩, ⟨17, [1, 2]⟩, ⟨3, [0, 2]⟩, ⟨32, [0, 1, 2]⟩], 83) ]

def nestedChildren : Nat → List Nat
  | 3 => [1, 0]
  | 4 => [0, 2]
  | 5 => [4, 3]
  | 6 => [3, 5]
  | 7 => [6, 2]
  | _ => []

def nestedSubobjects (id : Nat) : Leaf :=
  if id < 3 then testLeaves id else ⟨8 + id, 8⟩

theorem nested_offsets_period (arms : List (Nat × Requests)) (suffix blocks : Nat) :
    (nestedLayout nestedSubobjects arms (16 * blocks + suffix)).virtualOffsets =
      (nestedLayout nestedSubobjects arms suffix).virtualOffsets.map
        (fun (id, off) => (id, 16 * blocks + off)) := by
  have alignment (id : Nat) : 0 < (nestedSubobjects id).alignment ∧
      (nestedSubobjects id).alignment ∣ 16 := by
    unfold nestedSubobjects
    split
    · cases id with
      | zero => decide
      | succ id =>
        cases id with
        | zero => decide
        | succ id => change 0 < 4 ∧ 4 ∣ 16; decide
    · change 0 < 8 ∧ 8 ∣ 16; decide
  unfold nestedLayout layout
  let armEnd := (placeArms 0 (arms.map fun (payload, forest) => ⟨payload, forest.preorder⟩)).2
  let order := virtualOrder (arms.map fun (payload, forest) => ⟨payload, forest.preorder⟩)
  change (placeVirtuals nestedSubobjects (armEnd + (16 * blocks + suffix)) order).1 =
    (placeVirtuals nestedSubobjects (armEnd + suffix) order).1.map
      (fun (id, off) => (id, 16 * blocks + off))
  rw [show armEnd + (16 * blocks + suffix) = 16 * blocks + (armEnd + suffix) by omega]
  rw [placeVirtuals_shift _ _ _ _ fun id _ =>
    ⟨(alignment id).1, Nat.dvd_trans (alignment id).2 (Nat.dvd_mul_right _ _)⟩]

def nestedRequests : Nat → List Nat → Requests
  | 0, _ => .empty
  | _ + 1, [] => .empty
  | fuel + 1, id :: rest =>
    .base id (nestedRequests fuel (nestedChildren id)) (nestedRequests (fuel + 1) rest)
termination_by fuel roots => (fuel, roots.length)

def nestedFixtures : List Fixture :=
  let schedules : List (List Arm) :=
    [[⟨1, [3, 4]⟩, ⟨5, [5]⟩], [⟨5, [4, 3]⟩, ⟨1, [6]⟩],
      [⟨1, [7]⟩], [⟨2, [0, 7]⟩, ⟨9, [5, 6]⟩, ⟨3, [1, 3]⟩]]
  schedules.flatMap fun arms => (List.range 16).map fun i => (arms, i + 1)

def slotLeaves (id : Nat) : Leaf := ⟨if id = 0 then 3 else 5, 8⟩

def slotProfile (swapped wide : Bool) : List Nat :=
  let (offsets, endOfVirtuals) := placeVirtuals slotLeaves (if wide then 17 else 9)
    (if swapped then [1, 0] else [0, 1])
  [alignUp endOfVirtuals 8, 8, (offsets.lookup 0).getD 0, (offsets.lookup 1).getD 0,
    (offsets.map Prod.snd).headD 0, (offsets.map Prod.snd)[1]?.getD 0]

def nestedSlotProfile (swapped : Bool) : Option (List Int) := do
  let roots := if swapped then [0, 2, 1, 3] else [0, 1, 2, 3]
  let (offsets, dataEnd) := placeVirtuals
    (fun id => if id = 0 ∨ id = 3 then ⟨12, 8⟩ else ⟨4, 4⟩) 12 roots
  let inner ← offsets.lookup 0
  let a ← offsets.lookup 1
  let b ← offsets.lookup 2
  return [alignUp dataEnd 8, 8, displacement inner a, displacement inner b, 1, 71, 93]

theorem nested_slot_pair : nestedSlotProfile false = some [56, 8, 12, 16, 1, 71, 93] ∧
    nestedSlotProfile true = some [56, 8, 16, 12, 1, 71, 93] := by decide

/-- A slot reorder of distinct roots can leave the complete object's
    alignment, size and numerical words unchanged. The slot identities
    distinguish the old conversions from the replacement conversions. -/
theorem identity_required :
    (slotProfile false false).take 2 = (slotProfile true false).take 2 ∧
    (slotProfile false false).drop 4 = (slotProfile true false).drop 4 ∧
    (slotProfile false false)[2]? ≠ (slotProfile true false)[2]? := by decide

end AbiLean.SysvCxxVirtualSubobjects
