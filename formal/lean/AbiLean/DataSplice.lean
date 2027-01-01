/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataImage

/-! Replace an in-bounds four-byte word in the raw file. -/
namespace AbiLean.DataSplice
open GnuImage (Raw slice slice_eq)
open DataMemory (encode encode_length)

def put (x : Raw) (cut v : Nat) : Raw :=
  ⟨x.toList.take cut ++ encode v 4 ++ x.toList.drop (cut+4)⟩

variable {x : Raw} {cut v p n : Nat}

private theorem prefix_length (fit : cut+4 ≤ x.size) : (x.toList.take cut).length = cut :=
  List.length_take_of_le (by rw [Array.length_toList]; omega)

theorem size (fit : cut+4 ≤ x.size) : (put x cut v).size = x.size := by
  rw [put, Array.size_mk, List.length_append, List.length_append, prefix_length fit,
    encode_length, List.length_drop, Array.length_toList]
  omega

theorem before (fit : cut+4 ≤ x.size) (early : p+n ≤ cut) :
    slice (put x cut v) p n = slice x p n := by
  have bound : p+n ≤ (x.toList.take cut).length := (prefix_length fit).symm ▸ early
  rw [slice_eq, slice_eq, List.take_drop, List.take_drop, put]
  simp only [List.append_assoc, List.take_append_of_le_length bound, List.take_take,
    Nat.min_eq_left early]

theorem at_cut (fit : cut+4 ≤ x.size) : slice (put x cut v) cut 4 = encode v 4 := by
  have drop := List.drop_left (x.toList.take cut) (encode v 4 ++ x.toList.drop (cut+4))
  have take := List.take_left (encode v 4) (x.toList.drop (cut+4))
  rw [prefix_length fit] at drop
  rw [encode_length] at take
  rw [slice_eq, put]
  simp only [List.append_assoc, drop, take]

theorem outside (fit : cut+4 ≤ x.size) (far : p < cut ∨ cut+4 ≤ p) :
    (put x cut v)[p]? = x[p]? := by
  change (x.toList.take cut ++ encode v 4 ++ x.toList.drop (cut+4))[p]? = x.toList[p]?
  rcases far with low | high
  · rw [List.append_assoc, List.getElem?_append_left (by rw [prefix_length fit]; exact low),
      List.getElem?_take_of_lt low]
  · have len : (x.toList.take cut ++ encode v 4).length = cut+4 := by
      rw [List.length_append, prefix_length fit, encode_length]
    rw [List.getElem?_append_right (by rw [len]; exact high), len, List.getElem?_drop,
      Nat.add_sub_of_le high]

theorem word (mem : ElfCall.Memory) (get : mem p 4 = some (encode v 4))
    (bound : v < 2^32) : ElfCall.word mem p = some v := by
  rw [ElfCall.word, get]
  change some (DsoLoad.littleEndian (encode v 4)) = some v
  rw [DataMemory.encode_value (show v < 256^4 from bound)]

end AbiLean.DataSplice
