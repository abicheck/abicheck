/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfLoad
import AbiLean.ElfCall

namespace AbiLean.ElfReader
open ElfCall SysvAccessProjection ElfLoad

/-- Fetch reads individual bytes at absolute addresses. Their contiguous
image window is exactly one of the leaf encodings, including the RET. -/
theorem encoding {img : Image} {target off width : Nat} {code : Bytes}
    (mov : fetch (window img) target = some (.mov off width))
    (ret : fetch (window img) (target + width) = some .ret)
    (bytes : window img target (width + 1) = some code) : Encoding code off := by
  have last : window img (target + width) 1 = some [0xc3] := by
    unfold fetch at ret
    obtain ⟨op, first, h⟩ := Option.bind_eq_some.mp ret
    split at h <;> first | exact first | simp [bind, Option.bind_eq_some, pure] at h
    obtain ⟨mode, _, h⟩ := h
    split at h <;> simp [Option.bind_eq_some] at h
    obtain ⟨ds, _, h⟩ := h
    split at h <;> simp [Option.bind_eq_some] at h
  unfold fetch at mov
  obtain ⟨op, opcode, h⟩ := Option.bind_eq_some.mp mov
  split at h <;> simp [bind, Option.bind_eq_some, pure] at h
  obtain ⟨mode, modrm, h⟩ := h
  split at h <;> simp [Option.bind_eq_some] at h
  · obtain ⟨rfl, rfl⟩ := h
    have full := window_append (window_append opcode modrm) last
    rw [Option.some.inj (bytes.symm.trans full)]
    exact .base
  obtain ⟨ds, disp, h⟩ := h
  split at h <;> simp [guard, Option.bind_eq_some] at h
  obtain ⟨valid, rfl, rfl⟩ := h
  have full := window_append (window_append (window_append opcode modrm) disp) last
  rw [Option.some.inj (bytes.symm.trans full)]
  exact .disp _ valid

end AbiLean.ElfReader
