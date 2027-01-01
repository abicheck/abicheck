/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasBytes
import AbiLean.FiniteViews

/-!
# Exact number of pairs of successful reads

Remove the gap between disjoint ranges and translate the union to
address zero. This preserves precisely the coincidences between byte
positions. The resulting contiguous block is in bijection with the
attainable pairs, including zero widths and either address order.
-/
namespace AbiLean.AliasCount
open AliasBytes (Joint)
open DataMemory (Memory load Contains encode encode_length)
open DsoLoad (littleEndian)

/-- Offset of the range starting at `p` after compaction. The other
range starts at `q` and has length `m`. -/
def offset (p q m : Nat) : Nat := min m (p-q)

def width (p n q m : Nat) : Nat := max (offset p q m + n) (offset q p n + m)

def limit (p n q m : Nat) : Nat := 256 ^ width p n q m

def slice (z w p n : Nat) : Nat :=
  littleEndian (((encode z w).drop p).take n)

def decode (p n q m z : Nat) : Nat × Nat :=
  let w := width p n q m
  (slice z w (offset p q m) n,slice z w (offset q p n) m)

variable {p n q m x y i j w z z' : Nat} {mem : Memory}

theorem compact : Joint p n q m x y ↔ Joint (offset p q m) n (offset q p n) m x y := by
  apply AliasBytes.relocate
  intro i hi j hj
  unfold offset
  constructor <;> intro eq <;> omega

theorem covered (lt : i < width p n q m) :
    (∃ j < n, i = offset p q m + j) ∨ (∃ j < m, i = offset q p n + j) := by
  unfold width offset at lt
  unfold offset
  by_cases lo : min m (p-q) ≤ i
  · by_cases hi : i < min m (p-q) + n
    · exact .inl ⟨i - min m (p-q),by omega,by omega⟩
    · exact .inr ⟨i - min n (q-p),by omega,by omega⟩
  · exact .inr ⟨i - min n (q-p),by omega,by omega⟩

theorem load_slice (src : load mem 0 w = some z) (fit : p+n ≤ w) :
    load mem p n = some (slice z w p n) := by
  have length : (((encode z w).drop p).take n).length = n := by
    rw [List.length_take,List.length_drop,encode_length,Nat.min_eq_left (by omega)]
  have bytes : Contains mem p (((encode z w).drop p).take n) := by
    intro i lt
    rw [length] at lt
    rw [List.getElem?_take,if_pos lt,List.getElem?_drop]
    simpa using AliasBytes.byte_at src (i := p+i) (by omega)
  have val := bytes.load_eq
  rw [length] at val
  exact val

theorem parts (src : load mem 0 (width p n q m) = some z) :
    load mem (offset p q m) n = some (decode p n q m z).1 ∧
    load mem (offset q p n) m = some (decode p n q m z).2 :=
  ⟨load_slice src (Nat.le_max_left _ _),load_slice src (Nat.le_max_right _ _)⟩

private def block (z w : Nat) : Memory := fun i => (encode z w)[i]?

private theorem block_ok (lt : z < 256^w) : load (block z w) 0 w = some z :=
  AliasBytes.from_bytes lt (by intro i _; simp [block])

theorem realized (lt : z < limit p n q m) :
    Joint p n q m (decode p n q m z).1 (decode p n q m z).2 :=
  compact.mpr ⟨_,parts (p := p) (q := q) (n := n) (m := m) (block_ok lt)⟩

/-- Encode a pair by the compacted union of its two ranges. The inverse
laws only concern jointly realizable pairs. -/
def code (p n q m x y : Nat) : Nat :=
  let mem := AliasBytes.place (fun _ => none) (offset p q m) n (offset q p n) m x y
  (load mem 0 (width p n q m)).getD 0

theorem recover (joint : Joint p n q m x y) :
    code p n q m x y < limit p n q m ∧ decode p n q m (code p n q m x y) = (x,y) := by
  let empty : Memory := fun _ => none
  let mem := AliasBytes.place empty (offset p q m) n (offset q p n) m x y
  obtain ⟨fx,fy,agree⟩ := AliasBytes.joint_iff.mp (compact.mp joint)
  have left : load mem (offset p q m) n = some x := AliasBytes.place_left empty fx _ _ _
  have right : load mem (offset q p n) m = some y := AliasBytes.place_right empty fy agree
  have complete : ∀ i < width p n q m, mem (0+i) ≠ none := by
    intro i lt
    rw [Nat.zero_add]
    rcases covered lt with ⟨j,hj,rfl⟩ | ⟨j,hj,rfl⟩
    · exact AliasBytes.present left hj
    · exact AliasBytes.present right hj
  obtain ⟨z,src⟩ := PageRead.load_exists complete
  have code_eq : code p n q m x y = z := by
    change (load mem 0 _).getD 0 = z
    rw [src]; rfl
  rw [code_eq]
  obtain ⟨a,b⟩ := parts src
  exact ⟨AliasBytes.fits src,Prod.ext (Option.some.inj (a.symm.trans left))
    (Option.some.inj (b.symm.trans right))⟩

theorem joint_iff :
    Joint p n q m x y ↔ ∃ z < limit p n q m, decode p n q m z = (x,y) := by
  constructor
  · exact fun joint => ⟨_,recover joint⟩
  · rintro ⟨z,lt,eq⟩
    have pair := realized lt
    rw [eq] at pair
    exact pair

theorem injective (a : z < limit p n q m) (b : z' < limit p n q m)
    (eq : decode p n q m z = decode p n q m z') : z = z' := by
  have l := block_ok (w := width p n q m) a
  have r := block_ok (w := width p n q m) b
  obtain ⟨la,lb⟩ := parts l
  obtain ⟨ra,rb⟩ := parts r
  apply (DataBytes.load_eq_iff l r).mpr
  intro i lt
  rw [Nat.zero_add]
  rcases covered lt with ⟨j,hj,rfl⟩ | ⟨j,hj,rfl⟩
  · exact (DataBytes.load_eq_iff la ra).mp (congrArg Prod.fst eq) j hj
  · exact (DataBytes.load_eq_iff lb rb).mp (congrArg Prod.snd eq) j hj

theorem code_decode (lt : z < limit p n q m) :
    code p n q m (decode p n q m z).1 (decode p n q m z).2 = z := by
  obtain ⟨fit,eq⟩ := recover (realized lt)
  exact injective fit lt eq

theorem code_injective {x' y' : Nat}
    (a : Joint p n q m x y) (b : Joint p n q m x' y')
    (eq : code p n q m x y = code p n q m x' y') : x = x' ∧ y = y' := by
  have left := (recover a).2
  rw [eq,(recover b).2] at left
  exact Prod.mk.inj left.symm

/-- One representative per distinct pair, in increasing order of the
little-endian integer formed by the distinct physical bytes. -/
def catalog (p n q m : Nat) : List (Nat × Nat) :=
  (List.range (limit p n q m)).map (decode p n q m)

theorem length (p n q m : Nat) : (catalog p n q m).length = limit p n q m := by
  simp [catalog]

theorem distinct (p n q m : Nat) : (catalog p n q m).Nodup := by
  apply List.pairwise_map.mpr
  exact List.Pairwise.imp_of_mem
    (fun a b ne eq => ne (injective (List.mem_range.mp a) (List.mem_range.mp b) eq))
    (List.nodup_range _)

theorem mem_iff : (x,y) ∈ catalog p n q m ↔ Joint p n q m x y := by
  simp only [catalog,List.mem_map,List.mem_range,joint_iff]

theorem upper {pairs : List (Nat × Nat)}
    (ok : ∀ v ∈ pairs, Joint p n q m v.1 v.2) (fresh : pairs.Nodup) :
    pairs.length ≤ limit p n q m := by
  rw [← length]
  exact FiniteViews.cardinality fresh (fun v h => mem_iff.mpr (ok v h))

theorem lower {pairs : List (Nat × Nat)}
    (full : ∀ x y, Joint p n q m x y → (x,y) ∈ pairs) :
    limit p n q m ≤ pairs.length := by
  rw [← length]
  exact FiniteViews.cardinality (distinct p n q m) (fun v h => full v.1 v.2 (mem_iff.mp h))

def distance (p q : Nat) := p-q + (q-p)

theorem equal_width (p q n : Nat) : width p n q n = n + min n (distance p q) := by
  unfold width offset distance
  omega

theorem equal_limit (p q n : Nat) :
    limit p n q n = 2^(8 * (n + min n (distance p q))) := by
  rw [limit,equal_width,Nat.pow_mul]

theorem word_count (p q : Nat) :
    (catalog p 4 q 4).length = 2^(8 * (4 + min 4 (distance p q))) := by
  rw [length,equal_limit]

end AbiLean.AliasCount
