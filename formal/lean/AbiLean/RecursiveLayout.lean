import AbiLean.Layout

/- Sequential, disjoint members with tail padding. The ABI supplies valid
scalar sizes and alignments, including divisibility of each size by its
alignment. Effective alignments are powers of two, hence max suffices.
The proofs use only positivity. No overlap, bit-fields, packing, inheritance,
object lifetime, machine arithmetic or calling convention is modelled. -/
namespace AbiLean.RecursiveLayout

open AbiLean.Layout (alignUp le_alignUp)

/-- Bytes. A scalar or complete object occupies at least one byte. -/
structure Summary where
  size : Nat
  alignment : Nat
  size_pos : 0 < size
  alignment_pos : 0 < alignment

/-- Each field has an optional alignment request (zero for none). Raising
field alignment leaves the extent of the field itself unchanged. -/
inductive Ty where
  | scalar (abi : Summary)
  | array (count : Nat) (nonempty : 0 < count) (element : Ty)
  | record (first : Nat × Ty) (rest : List (Nat × Ty))

def member (requested : Nat) (s : Summary) : Summary :=
  { s with alignment := max requested s.alignment,
           alignment_pos := Nat.lt_of_lt_of_le s.alignment_pos (Nat.le_max_right _ _) }

def endFrom : Nat → List Summary → Nat
  | start, [] => start
  | start, s :: rest => endFrom (alignUp start s.alignment + s.size) rest

theorem end_ge (start : Nat) (fields : List Summary) : start ≤ endFrom start fields := by
  induction fields generalizing start with
  | nil => exact Nat.le_refl _
  | cons s rest ih =>
    exact Nat.le_trans (le_alignUp start _ s.alignment_pos)
      (Nat.le_trans (Nat.le_add_right _ s.size) (ih _))

def recordSummary (fields : List Summary) (nonempty : fields ≠ []) : Summary :=
  let alignment := fields.foldr (fun s a => max s.alignment a) 1
  have pos : 0 < alignment := by
    unfold alignment
    cases fields with
    | nil => exact Nat.zero_lt_one
    | cons s rest => exact Nat.lt_of_lt_of_le s.alignment_pos (Nat.le_max_left _ _)
  have data_pos : 0 < endFrom 0 fields := by
    cases fields with
    | nil => contradiction
    | cons s rest =>
      exact Nat.lt_of_lt_of_le (Nat.add_pos_right _ s.size_pos) (end_ge _ rest)
  ⟨alignUp (endFrom 0 fields) alignment, alignment,
    Nat.lt_of_lt_of_le data_pos (le_alignUp _ _ pos), pos⟩

mutual
  def summary : Ty → Summary
    | .scalar abi => abi
    | .array n hn t =>
      let s := summary t
      ⟨n * s.size, s.alignment, Nat.mul_pos hn s.size_pos, s.alignment_pos⟩
    | .record (a, t) fs =>
      recordSummary (member a (summary t) :: members fs) (by simp)

  def members : List (Nat × Ty) → List Summary
    | [] => []
    | (a, t) :: rest => member a (summary t) :: members rest
end

def record (fields : List (Nat × Ty)) (nonempty : fields ≠ []) : Ty :=
  .record (fields.head nonempty) fields.tail

/-- A path names a field by its position and an array element by a checked
index. Endpoints are types, so stopping at a whole aggregate is allowed. -/
inductive Path : Ty → Ty → Type where
  | here (t : Ty) : Path t t
  | index {child leaf : Ty} (n i : Nat) (hi : i < n) (rest : Path child leaf) :
    Path (.array n (by omega) child) leaf
  | field {child leaf : Ty} (before : List (Nat × Ty)) (requested : Nat)
      (after : List (Nat × Ty)) (rest : Path child leaf) :
    Path (record (before ++ (requested, child) :: after) (by simp)) leaf

def Path.offset {root leaf : Ty} : Path root leaf → Nat
  | .here _ => 0
  | @Path.index child _ _ i _ rest => i * (summary child).size + rest.offset
  | @Path.field child _ before requested _ rest =>
    alignUp (endFrom 0 (members before)) (member requested (summary child)).alignment
      + rest.offset

theorem members_append (xs ys : List (Nat × Ty)) :
    members (xs ++ ys) = members xs ++ members ys := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    obtain ⟨_, _⟩ := x
    exact congrArg (List.cons _) ih

theorem end_append (e : Nat) (xs ys : List Summary) :
    endFrom e (xs ++ ys) = endFrom (endFrom e xs) ys := by
  induction xs generalizing e with
  | nil => rfl
  | cons x xs ih => exact ih _

theorem data_fits (fields : List (Nat × Ty)) (h : fields ≠ []) :
    endFrom 0 (members fields) ≤ (summary (record fields h)).size := by
  cases fields with
  | nil => contradiction
  | cons x xs =>
    obtain ⟨a,t⟩ := x
    let s := summary (record ((a,t) :: xs) h)
    exact le_alignUp _ s.alignment s.alignment_pos

theorem Path.in_bounds {root leaf : Ty} (p : Path root leaf) :
    p.offset + (summary leaf).size ≤ (summary root).size := by
  induction p with
  | here => simp [offset]
  | @index child leaf n i hi rest ih =>
    have upper := Nat.mul_le_mul_right (summary child).size hi
    rw [Nat.succ_mul] at upper
    simp only [offset, summary]
    omega
  | @field child leaf before requested after rest ih =>
    apply Nat.le_trans _ (data_fits _ _)
    rw [members_append, end_append, members, endFrom]
    apply Nat.le_trans _ (end_ge _ _)
    rw [offset, Nat.add_assoc]
    exact Nat.add_le_add_left ih _

/-- The field step forgets all following members and the internal structure
of earlier members. An array step keeps the padded element size. The array
bound is needed to construct a valid path, but drops out of the address. -/
inductive Step where
  | field (precedingEnd requiredAlignment : Nat)
  | element (index stride : Nat)

def Step.displacement : Step → Nat
  | .field e a => alignUp e a
  | .element i s => i * s

def Path.steps {root leaf : Ty} : Path root leaf → List Step
  | .here _ => []
  | @Path.index child _ _ i _ rest => .element i (summary child).size :: rest.steps
  | @Path.field child _ before requested _ rest =>
    .field (endFrom 0 (members before)) (member requested (summary child)).alignment
      :: rest.steps

theorem Path.offset_from_steps {root leaf : Ty} (p : Path root leaf) :
    p.offset = (p.steps.map Step.displacement).sum := by
  induction p with
  | here => rfl
  | index _ _ _ _ ih | field _ _ _ _ ih =>
    simp only [offset, steps, List.map_cons, List.sum_cons, Step.displacement, ih]

/-- The conclusion concerns a selected byte interval. It does not imply
the same encoding, object representation or access permissions. -/
theorem Path.same_span {r₁ t₁ r₂ t₂ : Ty} (p : Path r₁ t₁) (q : Path r₂ t₂)
    (sameSteps : p.steps = q.steps) (sameExtent : (summary t₁).size = (summary t₂).size) :
    (p.offset, p.offset + (summary t₁).size) = (q.offset, q.offset + (summary t₂).size) := by
  rw [p.offset_from_steps, q.offset_from_steps, sameSteps, sameExtent]

/-- A byte-offset table in declaration order for a sequential record. -/
def fieldOffsets (start : Nat) : List Summary → List Nat
  | [] => []
  | field :: rest =>
    let offset := alignUp start field.alignment
    offset :: fieldOffsets (offset + field.size) rest

theorem fieldOffset_lookup (start : Nat) (before after : List Summary) (field : Summary) :
    (fieldOffsets start (before ++ field :: after))[before.length]? =
      some (alignUp (endFrom start before) field.alignment) := by
  induction before generalizing start with
  | nil => simp [fieldOffsets, endFrom]
  | cons head rest ih =>
    simpa [fieldOffsets, endFrom] using ih (alignUp start head.alignment + head.size)

/-- Compose offsets from the complete observed record tables. Bounds still
    come from the typed path; a failed lookup is never an offset of zero. -/
def Path.replay {root leaf : Ty} : Path root leaf → Option Nat
  | .here _ => some 0
  | @Path.index child _ _ i _ rest => rest.replay.map ((i * (summary child).size) + ·)
  | @Path.field child _ before requested after rest => do
    let field := member requested (summary child)
    let start ← (fieldOffsets 0 (members before ++ field :: members after))[(members before).length]?
    let suffix ← rest.replay
    return start + suffix

theorem Path.replay_exact {root leaf : Ty} (p : Path root leaf) :
    p.replay = some p.offset := by
  induction p with
  | here => rfl
  | index _ _ _ _ ih => simp [replay, offset, ih]
  | field _ _ _ _ ih => simp [replay, offset, fieldOffset_lookup, ih]

/- C17 and C++17 share this instance when unsigned char has size/alignment
1/1 and unsigned int 4/4. Use _Alignas in C and alignas in C++ on value.
The caller checks each frontend independently. -/
namespace Example

def byteTy := Ty.scalar ⟨1, 1, by decide, by decide⟩
def wordTy := Ty.scalar ⟨4, 4, by decide, by decide⟩

structure Request where
  alignment : Nat
  count : Nat
  index : Nat
  valid : index < count

def inner (a : Nat) : Ty := .record (0, byteTy) [(a, wordTy), (0, byteTy)]

def outer (r : Request) : Ty :=
  let rows := Ty.array r.count (Nat.lt_of_le_of_lt (Nat.zero_le _) r.valid) (inner r.alignment)
  .record (0, byteTy) [(0, rows), (0, byteTy)]

def selected (r : Request) : Path (outer r) wordTy :=
  .field [(0, byteTy)] 0 [(0, byteTy)]
    (.index r.count r.index r.valid
      (.field [(0, byteTy)] r.alignment [(0, byteTy)] (.here wordTy)))

-- Equal outer size and alignment alone miss a moved field.
example :
    let left := Ty.record (0, byteTy) [(0, wordTy)]
    let right := Ty.record (0, wordTy) [(0, byteTy)]
    let p : Path left wordTy := .field [(0, byteTy)] 0 [] (.here wordTy)
    let q : Path right wordTy := .field [] 0 [(0, byteTy)] (.here wordTy)
    (summary left).size = (summary right).size ∧
    (summary left).alignment = (summary right).alignment ∧ p.offset ≠ q.offset := by
  decide

def requests : List Request :=
  [⟨4, 1, 0, by decide⟩, ⟨4, 3, 2, by decide⟩,
   ⟨8, 3, 0, by decide⟩, ⟨8, 3, 1, by decide⟩, ⟨8, 3, 2, by decide⟩,
   ⟨16, 3, 2, by decide⟩, ⟨32, 4097, 4096, by decide⟩]

end Example
end AbiLean.RecursiveLayout
