import AbiLean.Fragment
import AbiLean.StructRetFragment

/-
  Reserved fields of a C struct put into use.

  `pre ++ old ++ post` becomes `pre ++ new ++ post`, where `old` is the
  reserved space. All four parts are any field lists, laid out one after the
  other as in `Layout.lean`.

  1. Where the fields after the region are: `region_kept_iff` gives the exact
     bound on the bytes the new fields may use.
  2. How the struct is passed by value on x86-64 System V: `passing_kept`.
     Each field contributes its class to the eightbytes it touches, and
     INTEGER wins over SSE. A struct over 16 bytes is passed in memory.

  Not modelled: bit-fields, packing, unions, x87 and vector members, C++
  classes that are not trivially copyable, the use of up all argument
  registers by earlier arguments, and what an old client wrote into the
  reserved bytes.
-/
namespace AbiLean.ReservedSpace

open AbiLean.Layout hiding sizeOf
open AbiLean.Fragment (offsetsFrom_append offsetsFrom_sync)
open AbiLean.StructRetFragment (Cls)

/-! ## Offsets -/

/-- `alignUp e a` is the only multiple of `a` from `e` up to `e + a`. -/
theorem alignUp_eq_iff {e a o : Nat} (ha : 0 < a) (ho : a ∣ o) :
    alignUp e a = o ↔ e ≤ o ∧ o < e + a := by
  constructor
  · rintro rfl
    exact ⟨le_alignUp e a ha, alignUp_lt e a ha⟩
  · rintro ⟨low, high⟩
    obtain ⟨k, rfl⟩ := ho
    unfold alignUp
    rw [Nat.mul_comm a k] at low high ⊢
    congr 1
    apply Nat.div_eq_of_lt_le
    · omega
    · rw [Nat.succ_mul]; omega

theorem dvd_alignUp (e a : Nat) : a ∣ alignUp e a := Nat.dvd_mul_left _ _

/-- The offset of the first field after the region. -/
def nextOffset (before : List FType) (next : FType) : Nat :=
  alignUp (endFrom 0 before) next.align

/-- **The exact room for new fields.** All fields after the region keep their
offsets if and only if the new fields end at or before the old offset of the
next field, and closer to it than its alignment. -/
theorem region_kept_iff (pre old new : List FType) (next : FType) (post : List FType)
    (ha : 0 < next.align) :
    offsetsFrom (endFrom 0 (pre ++ new)) (next :: post) =
        offsetsFrom (endFrom 0 (pre ++ old)) (next :: post) ↔
      endFrom 0 (pre ++ new) ≤ nextOffset (pre ++ old) next ∧
        nextOffset (pre ++ old) next < endFrom 0 (pre ++ new) + next.align := by
  refine Iff.trans ⟨fun h => (List.cons.inj h).1, offsetsFrom_sync _ _ next post⟩
    (alignUp_eq_iff ha (dvd_alignUp _ _))

/-- **An overrun moves the next field.** One byte past the extent is enough. -/
theorem overrun_moves_next (pre old new : List FType) (next : FType) (ha : 0 < next.align)
    (over : nextOffset (pre ++ old) next < endFrom 0 (pre ++ new)) :
    nextOffset (pre ++ old) next < nextOffset (pre ++ new) next :=
  Nat.lt_of_lt_of_le over (le_alignUp _ _ ha)

/-- Fields before the region never move, and the others are placed from the
end of the region. This ties the parts to the offsets of the whole struct. -/
theorem offsets_split (pre region post : List FType) :
    offsets (pre ++ region ++ post) =
      offsetsFrom 0 pre ++ offsetsFrom (endFrom 0 pre) region ++
        offsetsFrom (endFrom 0 (pre ++ region)) post := by
  simp only [offsets, offsetsFrom_append]

theorem endFrom_split (e : Nat) (xs ys : List FType) :
    endFrom e (xs ++ ys) = endFrom (endFrom e xs) ys := by
  induction xs generalizing e with
  | nil => rfl
  | cons x xs ih => exact ih _

theorem size_kept (pre old new : List FType) (next : FType) (post : List FType)
    (kept : nextOffset (pre ++ new) next = nextOffset (pre ++ old) next)
    (align : maxAlign (pre ++ new ++ next :: post) = maxAlign (pre ++ old ++ next :: post)) :
    Layout.sizeOf (pre ++ new ++ next :: post) = Layout.sizeOf (pre ++ old ++ next :: post) := by
  unfold Layout.sizeOf
  rw [align, endFrom_split _ (pre ++ new), endFrom_split _ (pre ++ old)]
  exact congrArg (fun o => alignUp (endFrom (o + next.size) post) _) kept

/-- A region at the end of the struct is bounded by the size of the struct. -/
theorem size_kept_at_end_iff (pre old new : List FType)
    (align : maxAlign (pre ++ new) = maxAlign (pre ++ old)) :
    Layout.sizeOf (pre ++ new) = Layout.sizeOf (pre ++ old) ↔
      endFrom 0 (pre ++ new) ≤ Layout.sizeOf (pre ++ old) ∧
        Layout.sizeOf (pre ++ old) < endFrom 0 (pre ++ new) + maxAlign (pre ++ old) := by
  have pos : 0 < maxAlign (pre ++ old) := foldl_max_ge _ _
  unfold Layout.sizeOf
  rw [align]
  exact alignUp_eq_iff pos (dvd_alignUp _ _)

/-! ## Passing by value -/

structure Field where
  type : FType
  cls : Cls
  deriving DecidableEq, Repr

/-- A field at its place. -/
structure Piece where
  off : Nat
  size : Nat
  cls : Cls
  deriving DecidableEq, Repr

def pieces : Nat → List Field → List Piece
  | _, [] => []
  | e, f :: fs =>
    let o := alignUp e f.type.align
    ⟨o, f.type.size, f.cls⟩ :: pieces (o + f.type.size) fs

abbrev types (fs : List Field) : List FType := fs.map Field.type

theorem pieces_offsets (e : Nat) (fs : List Field) :
    (pieces e fs).map Piece.off = offsetsFrom e (types fs) := by
  induction fs generalizing e with
  | nil => rfl
  | cons f fs ih => simp [pieces, types, offsetsFrom, ih]

theorem pieces_append (e : Nat) (xs ys : List Field) :
    pieces e (xs ++ ys) = pieces e xs ++ pieces (endFrom e (types xs)) ys := by
  induction xs generalizing e with
  | nil => rfl
  | cons x xs ih => simp [pieces, types, endFrom, ih]

def Piece.meets (k : Nat) (p : Piece) : Bool := p.off < 8 * k + 8 && 8 * k < p.off + p.size

/-- The class of eightbyte `k`; `none` when it holds only padding. -/
def eightbyte (ps : List Piece) (k : Nat) : Option Cls :=
  if ps.any (fun p => p.meets k && p.cls == .int) then some .int
  else if ps.any (·.meets k) then some .sse else none

/-- Where an argument of `size` bytes carries the byte at `off`: memory, or
the n-th register of a class and the byte inside it. -/
inductive Carrier where
  | memory (off : Nat)
  | register (cls : Option Cls) (index byte : Nat)
  deriving DecidableEq, Repr

def carrier (ps : List Piece) (size off : Nat) : Carrier :=
  if 16 < size then .memory off
  else
    let c := eightbyte ps (off / 8)
    .register c ((List.range (off / 8)).countP fun j => eightbyte ps j == c) (off % 8)

/-- The new fields touch the same eightbytes as the reserved ones did. -/
def SameEightbytes (old new : List Piece) : Prop :=
  ∀ k, old.any (·.meets k) = new.any (·.meets k)

theorem one_class {ps : List Piece} {c : Cls} (h : ∀ p ∈ ps, p.cls = c) (k : Nat) :
    ps.any (fun p => p.meets k && p.cls == .int) = (ps.any (·.meets k) && c == .int) := by
  induction ps with
  | nil => simp
  | cons p ps ih =>
    simp only [List.any_cons, ih fun q hq => h q (List.mem_cons_of_mem _ hq),
      h p (List.mem_cons_self _ _)]
    cases p.meets k <;> cases ps.any (·.meets k) <;> cases c <;> rfl

/-- **One class, same eightbytes: every other field stays in its register.** -/
theorem eightbyte_kept (pre old new post : List Piece) (c : Cls)
    (hold : ∀ p ∈ old, p.cls = c) (hnew : ∀ p ∈ new, p.cls = c)
    (same : SameEightbytes old new) (k : Nat) :
    eightbyte (pre ++ old ++ post) k = eightbyte (pre ++ new ++ post) k := by
  simp only [eightbyte, List.any_append, one_class hold, one_class hnew, same k]

theorem pieces_cls {fs : List Field} {c : Cls} (h : ∀ f ∈ fs, f.cls = c) (e : Nat) :
    ∀ p ∈ pieces e fs, p.cls = c := by
  induction fs generalizing e with
  | nil => simp [pieces]
  | cons f fs ih =>
    simp only [pieces, List.mem_cons, forall_eq_or_imp]
    exact ⟨h f (List.mem_cons_self _ _),
      ih (fun g hg => h g (List.mem_cons_of_mem _ hg)) _⟩

def passed (fs : List Field) (off : Nat) : Carrier :=
  carrier (pieces 0 fs) (Layout.sizeOf (types fs)) off

/-- **Reserved space put into use.** When the new fields fit exactly in the
extent, keep the alignment, have the register class of the reserved fields
and touch the same eightbytes, then all fields that are not reserved keep
their pieces, the struct keeps its size, and an argument passed by value
carries every byte where it did before. -/
theorem passing_kept (pre old new : List Field) (next : Field) (post : List Field) (c : Cls)
    (ha : 0 < next.type.align)
    (fits : endFrom 0 (types (pre ++ new)) ≤ nextOffset (types (pre ++ old)) next.type ∧
      nextOffset (types (pre ++ old)) next.type
        < endFrom 0 (types (pre ++ new)) + next.type.align)
    (align : maxAlign (types (pre ++ new ++ next :: post)) =
      maxAlign (types (pre ++ old ++ next :: post)))
    (hold : ∀ f ∈ old, f.cls = c) (hnew : ∀ f ∈ new, f.cls = c)
    (same : SameEightbytes (pieces (endFrom 0 (types pre)) old)
      (pieces (endFrom 0 (types pre)) new)) :
    pieces (endFrom 0 (types (pre ++ new))) (next :: post) =
        pieces (endFrom 0 (types (pre ++ old))) (next :: post) ∧
      Layout.sizeOf (types (pre ++ new ++ next :: post)) = Layout.sizeOf (types (pre ++ old ++ next :: post)) ∧
      ∀ off, passed (pre ++ new ++ next :: post) off = passed (pre ++ old ++ next :: post) off := by
  have kept : nextOffset (types (pre ++ new)) next.type =
      nextOffset (types (pre ++ old)) next.type :=
    (alignUp_eq_iff ha (dvd_alignUp _ _)).mpr fits
  have rest : pieces (endFrom 0 (types (pre ++ new))) (next :: post) =
      pieces (endFrom 0 (types (pre ++ old))) (next :: post) := by
    have := kept
    unfold nextOffset at this
    simp only [pieces, this]
  have size : Layout.sizeOf (types (pre ++ new ++ next :: post)) =
      Layout.sizeOf (types (pre ++ old ++ next :: post)) := by
    simp only [types, List.map_append, List.map_cons] at align kept ⊢
    exact size_kept _ _ _ _ _ kept align
  refine ⟨rest, size, fun off => ?_⟩
  have classes : eightbyte (pieces 0 (pre ++ new ++ next :: post)) =
      eightbyte (pieces 0 (pre ++ old ++ next :: post)) := by
    funext k
    rw [pieces_append _ (pre ++ new), pieces_append _ (pre ++ old), rest,
      pieces_append _ pre new, pieces_append _ pre old]
    exact (eightbyte_kept _ _ _ _ c (pieces_cls hold _) (pieces_cls hnew _) same k).symm
  unfold passed carrier
  rw [size, classes]

/-! ## Each condition is needed -/

def fInt : Field := ⟨tInt, .int⟩
def fLong : Field := ⟨tLong, .int⟩
def fFloat : Field := ⟨⟨"float", 4, 4⟩, .sse⟩
def fDouble : Field := ⟨tDouble, .sse⟩
def ints (n : Nat) : Field := ⟨⟨s!"int[{n}]", 4 * n, 4⟩, .int⟩

/-- `int a; int reserved[4]; int z` with `int limit; int reserved[3]`. -/
theorem reserved_consumed :
    nextOffset (types [fInt, ints 4]) tInt = 20 ∧
      nextOffset (types [fInt, fInt, ints 3]) tInt = 20 := by decide

/-- The overrun: `int reserved[1]` cannot hold `int limit[2]`. -/
theorem reserved_overrun :
    nextOffset (types [fInt, ints 1]) tInt = 8 ∧
      nextOffset (types [fInt, ints 2]) tInt = 12 := by decide

/-- Equal size is not enough. `int reserved[2]` becomes `long used`: the size
stays 8, but the alignment doubles and an embedding `{char c; S s;}` moves `s`. -/
theorem alignment_is_needed :
    Layout.sizeOf (types [ints 2]) = Layout.sizeOf (types [fLong]) ∧
      offsets [tChar, ⟨"S", Layout.sizeOf (types [ints 2]), maxAlign (types [ints 2])⟩] = [0, 4] ∧
      offsets [tChar, ⟨"S", Layout.sizeOf (types [fLong]), maxAlign (types [fLong])⟩] = [0, 8] := by
  decide

/-- Equal offsets are not enough. `{long reserved; double a;}` becomes
`{double b; double a;}`: `a` stays at byte 8 and leaves `xmm0` for `xmm1`. -/
theorem class_is_needed :
    offsets (types [fLong, fDouble]) = offsets (types [fDouble, fDouble]) ∧
      passed [fLong, fDouble] 8 = .register (some .sse) 0 0 ∧
      passed [fDouble, fDouble] 8 = .register (some .sse) 1 0 := by decide

/-- One class is not enough either. `{float a; int reserved; double z;}`
becomes `{float a; double z;}`: size, alignment and all offsets stay, but the
reserved field alone had put `a` into a general register. -/
theorem dropped_reserved_field_changes_class :
    offsets (types [fFloat, fInt, fDouble]) = [0, 4, 8] ∧
      offsets (types [fFloat, fDouble]) = [0, 8] ∧
      Layout.sizeOf (types [fFloat, fInt, fDouble]) = Layout.sizeOf (types [fFloat, fDouble]) ∧
      passed [fFloat, fInt, fDouble] 0 = .register (some .int) 0 0 ∧
      passed [fFloat, fDouble] 0 = .register (some .sse) 0 0 := by decide

end AbiLean.ReservedSpace
