import AbiLean.ReservedSpace

/-
  Two rules on objects a client embeds or copies.

  1. An alias (`typedef T t __attribute__((aligned(N)))`) has the attribute's
     alignment when it has one, even a smaller one, else that of its target.
  2. A variable that a program without PIC uses is copied into the program at
     load time. The program reserved the size the OLD library had recorded,
     and the loader copies the smaller of that and the NEW size. Afterwards
     the library, too, uses the copy.

  The address of `tab[i]` does not depend on the declared bound:
  `RecursiveLayout.Path.same_span` states it for `T[n]`, and `T[]` has the
  same element. What `extern T tab[]` loses is `sizeof tab`, a source matter.
  Not modelled: symbols the program reaches through the GOT (no copy), and
  the loader's warning when the sizes differ.
-/
namespace AbiLean.DataObjects

open AbiLean.Layout hiding sizeOf

/-! ## Alignment of an alias -/

def effective (attr : Option Nat) (target : Nat) : Nat := attr.getD target

/-- A client's struct with one field of the alias type. -/
def embedding (pre post : List FType) (size align : Nat) : List FType :=
  pre ++ ⟨"t", size, align⟩ :: post

/-- **Only the effective alignment counts**, and every difference in it shows
in some client: `{char c; t x;}` puts `x` at the alignment itself. -/
theorem alias_alignment_exact (size : Nat) (old new : Option Nat) (target target' : Nat)
    (ho : 0 < effective old target) (hn : 0 < effective new target') :
    (∀ pre post,
        offsets (embedding pre post size (effective old target)) =
          offsets (embedding pre post size (effective new target')) ∧
        Layout.sizeOf (embedding pre post size (effective old target)) =
          Layout.sizeOf (embedding pre post size (effective new target'))) ↔
      effective old target = effective new target' := by
  constructor
  · intro h
    have first : ∀ a, 0 < a → alignUp 1 a = a := fun a ha =>
      (ReservedSpace.alignUp_eq_iff ha (Nat.dvd_refl a)).mpr ⟨ha, by omega⟩
    have moved := (h [tChar] []).1
    have start : alignUp 0 1 + 1 = 1 := by decide
    simp only [offsets, embedding, tChar, List.singleton_append, offsetsFrom, start,
      List.cons.injEq, true_and, and_true, first _ ho, first _ hn] at moved
    exact moved
  · intro h _ _
    rw [h]
    exact ⟨rfl, rfl⟩

/-- An attribute that repeats the natural alignment changes nothing. -/
theorem natural_attribute (target : Nat) : effective (some target) target = effective none target :=
  rfl

/-- `aligned(64)` on an alias of a type with alignment 8, and the lowering
`aligned(1)`: the embedded field moves both ways. -/
theorem raised_and_lowered :
    offsets (embedding [tChar] [] 16 (effective none 8)) = [0, 8] ∧
      offsets (embedding [tChar] [] 16 (effective (some 64) 8)) = [0, 64] ∧
      offsets (embedding [tChar] [] 16 (effective (some 1) 8)) = [0, 1] := by decide

/-! ## A variable copied into the program -/

/-- Element `i` lies in the first `bytes` bytes of the array. -/
def Inside (bytes stride i : Nat) : Prop := (i + 1) * stride ≤ bytes

/-- The library reads and writes its `count` elements inside the reservation. -/
def LibraryInBounds (reserved stride count : Nat) : Prop :=
  ∀ i, i < count → Inside reserved stride i

/-- Each element the program was built for received its initial value. -/
def ProgramInitialized (reserved exported stride count : Nat) : Prop :=
  ∀ i, i < count → Inside (min reserved exported) stride i

private theorem fits_of_scaled {a b s : Nat} (hs : 0 < s) (h : a * s ≤ b * s) : a ≤ b :=
  Nat.le_of_not_lt fun lt => Nat.not_lt.mpr h ((Nat.mul_lt_mul_right hs).mpr lt)

/-- **Equal object sizes are exactly what an old program needs.** With `old`
and `new` elements of one size, the copy serves both sides if and only if
the counts agree, whatever bound either header declares. -/
theorem copy_serves_both_iff {stride old new : Nat} (hs : 0 < stride) :
    (LibraryInBounds (old * stride) stride new ∧
        ProgramInitialized (old * stride) (new * stride) stride old) ↔
      old * stride = new * stride := by
  constructor
  · rintro ⟨lib, prog⟩
    have up : new ≤ old := by
      cases new with
      | zero => omega
      | succ n => exact fits_of_scaled hs (lib n (Nat.lt_succ_self n))
    have down : old ≤ new := by
      cases old with
      | zero => omega
      | succ n =>
        exact fits_of_scaled hs
          (Nat.le_trans (prog n (Nat.lt_succ_self n)) (Nat.min_le_right _ _))
    rw [Nat.le_antisymm down up]
  · intro same
    have counts := Nat.eq_of_mul_eq_mul_right hs same
    subst counts
    refine ⟨fun i hi => Nat.mul_le_mul_right _ hi, fun i hi => ?_⟩
    rw [Inside, Nat.min_self]
    exact Nat.mul_le_mul_right _ hi

/-- A grown table: the library writes past the program's copy. -/
theorem grown_table : ¬ LibraryInBounds (4 * 4) 4 5 := fun h => by
  have := h 4 (by decide)
  unfold Inside at this
  omega

end AbiLean.DataObjects
