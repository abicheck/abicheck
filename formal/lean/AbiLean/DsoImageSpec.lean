/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoLoad

/-!
# ELF file bytes and the two logical mappings

The header grammar fixes the layout parameters on disk. The equations below
relate them to a proposed image without running the parser or constructing
its output. Each file interval must fit in one segment to be readable in a
single operation. The virtual gap has no corresponding file bytes.
-/
namespace AbiLean.DsoImageSpec
open DsoLoad (Bytes Image base)

structure Layout (raw : Bytes) (client : Bool) (img : Image) : Prop where
  header : DsoLoad.Layout raw client img.rx.entry img.rx.bytes.length img.dynSize
  contents : raw = img.rx.bytes ++ img.rw.bytes
  rxBase : img.rx.base = base client
  rwBase : img.rw.base = img.rx.base + 4096 + img.rx.bytes.length
  rwEntry : img.rw.entry = 0
  dynamic : img.dyn = img.rw.base

variable {raw : Bytes} {client : Bool} {img : Image}

theorem parse_iff : DsoLoad.parse raw client = some img ↔ Layout raw client img := by
  constructor
  · intro ok
    obtain ⟨rw, dyn, _⟩ := DsoLoad.regions ok
    refine ⟨DsoLoad.header ok, (DsoLoad.file_identity ok).symm,
      (DsoLoad.small ok).2.1, rw, ?_, dyn⟩
    obtain ⟨_, _, _, _, rfl⟩ := (DsoLoad.parse_iff _ _ _).mp ok
    rfl
  · intro h
    refine (DsoLoad.parse_iff _ _ _).mpr ⟨_, _, _, h.header, ?_⟩
    rcases img with ⟨⟨b, entry, rx⟩, ⟨r, e, rw⟩, dyn, size⟩
    obtain ⟨_, bytes, rxBase, rwBase, zero, dynamic⟩ := h
    simp only at bytes rxBase rwBase zero dynamic
    simp [DsoLoad.mapped, bytes, dynamic, rwBase, rxBase, zero]

/-- File offset and address of a span in RX or RW. An empty span can also
start at the end of its segment, as in `ElfLoad.window`. -/
def Span (raw : Bytes) (client : Bool) (splitAt va n off : Nat) : Prop :=
  (va = base client + off ∧ off + n ≤ splitAt) ∨
  (va = base client + 4096 + off ∧ splitAt ≤ off ∧ off + n ≤ raw.length)

theorem Layout.read_iff (h : Layout raw client img) {va n : Nat} {out : Bytes} :
    DsoLoad.read img va n = some out ↔
      ∃ off, Span raw client img.rx.bytes.length va n off ∧
        out = (raw.drop off).take n := by
  have ok := parse_iff.mpr h
  have rx := h.rxBase
  have rw := h.rwBase
  have size := congrArg List.length h.contents
  rw [List.length_append] at size
  constructor
  · intro got
    refine ⟨_, ?_, DsoLoad.mapped_slice ok got⟩
    rcases (DsoLoad.read_iff ok).mp got with left | right
    · obtain ⟨lo, hi, _⟩ := (ElfLoad.window_iff _ _ _ _).mp left
      rw [DsoLoad.fileOffset, if_pos (by omega)]
      left
      omega
    · obtain ⟨lo, hi, _⟩ := (ElfLoad.window_iff _ _ _ _).mp right
      rw [DsoLoad.fileOffset, if_neg (by omega)]
      right
      omega
  · rintro ⟨off, span, rfl⟩
    unfold Span at span
    have offset : DsoLoad.fileOffset img va = off := by
      unfold DsoLoad.fileOffset
      split <;> omega
    have existsRead : ∃ bytes, DsoLoad.read img va n = some bytes := by
      rcases span with left | right
      · exact ⟨_, (DsoLoad.read_iff ok).mpr (.inl
          ((ElfLoad.window_iff _ _ _ _).mpr ⟨by omega, by omega, rfl⟩))⟩
      · exact ⟨_, (DsoLoad.read_iff ok).mpr (.inr
          ((ElfLoad.window_iff _ _ _ _).mpr ⟨by omega, by omega, rfl⟩))⟩
    obtain ⟨bytes, got⟩ := existsRead
    rw [got, DsoLoad.mapped_slice ok got, offset]

/-- Every byte of the file can be recovered at its link-time address.
The split byte is the first byte of RW, one page beyond the end of RX. -/
theorem Layout.file_byte (h : Layout raw client img) (i : Nat) (inside : i < raw.length) :
    DsoLoad.read img (base client + i + (if i < img.rx.bytes.length then 0 else 4096)) 1 =
      some [raw[i]] := by
  refine h.read_iff.mpr ⟨i, ?_, ?_⟩
  · unfold Span
    split <;> omega
  · rw [List.drop_eq_getElem_cons inside]
    rfl

end AbiLean.DsoImageSpec
