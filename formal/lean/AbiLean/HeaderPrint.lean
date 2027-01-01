/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderClient

/-!
# A concrete client for every legal access path

Separate each token by an ASCII space so the longest word recognized by
the lexer is exactly the intended one. The fixed include occupies the first
line. The whole function occupies the second line, terminated by LF.
-/
namespace AbiLean.HeaderPrint
open HeaderClient HeaderLex HeaderText
open SourceProjection (Use)

def bytes (s : String) : Bytes := s.toList.map (·.toNat.toUInt8)

def spell (ts : Tokens) : Bytes := ts.flatMap fun s => bytes s ++ [32]

def render (u : Use) : Bytes := includeLine ++ (spell (body u) ++ [10])

/-- Tokens that survive both scanning and newline removal. -/
def printable (s : String) : Bool :=
  s != "\n" && text (bytes s) == s &&
    match bytes s with
    | [] => false
    | b :: bs => (group b == .word && bs.all letter) || (group b == .special && bs.isEmpty)

private theorem segment {bs : Bytes} (ok : bs.all letter = true) (rest : Bytes) :
    Segment letter (bs ++ 32 :: rest) bs (32 :: rest) := by
  induction bs with
  | nil => exact .boundary (by decide +kernel)
  | cons b bs ih =>
    obtain ⟨bOk,bsOk⟩ := Bool.and_eq_true_iff.mp ok
    exact .more bOk (ih bsOk)

theorem token {s : String} {rest ts} (ok : printable s = true) (tail : Lexed rest ts) :
    Lexed (bytes s ++ 32 :: rest) (s :: ts) := by
  have space : Lexed (32 :: rest) ts := .space (by decide +kernel) tail
  rw [printable,Bool.and_eq_true,Bool.and_eq_true,beq_iff_eq] at ok
  obtain ⟨⟨_,same⟩,shape⟩ := ok
  cases h : bytes s with
  | nil => simp [h] at shape
  | cons b bs =>
    rw [h] at shape same
    rw [← same]
    simp only [Bool.or_eq_true,Bool.and_eq_true,beq_iff_eq,List.isEmpty_iff] at shape
    rcases shape with ⟨word,others⟩ | ⟨special,rfl⟩
    · exact .word word (segment others rest) space
    · exact .special special space

theorem lexed {ts : Tokens} (ok : ts.all printable = true) :
    Lexed (spell ts ++ [10]) (ts ++ ["\n"]) := by
  induction ts with
  | nil => exact .special (b := 10) (by decide +kernel) .nil
  | cons s ts ih =>
    obtain ⟨first,more⟩ := Bool.and_eq_true_iff.mp ok
    simpa [spell] using token first (ih more)

theorem erase {ts : Tokens} (ok : ts.all printable = true) : eraseLines (ts ++ ["\n"]) = ts := by
  simp only [eraseLines,List.filter_append,show ["\n"].filter (· != "\n") = [] by decide,
    List.append_nil]
  apply List.filter_eq_self.mpr
  intro s mem
  exact (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp (List.all_eq_true.mp ok s mem)).1).1

private def alphaNum (c : Char) := lower c || upper c || digit c

private theorem ascii {c : Char} (ok : alphaNum c = true) :
    Char.ofNat c.toNat.toUInt8.toNat = c ∧ group c.toNat.toUInt8 = .word := by
  simp only [alphaNum,lower,upper,digit,Bool.or_eq_true,Bool.and_eq_true,decide_eq_true_eq,
    Char.le_def,UInt32.le_iff_toNat_le] at ok
  change (97 ≤ c.toNat ∧ c.toNat ≤ 122 ∨ 65 ≤ c.toNat ∧ c.toNat ≤ 90) ∨
    48 ≤ c.toNat ∧ c.toNat ≤ 57 at ok
  have small : c.toNat.toUInt8.toNat = c.toNat := Nat.mod_eq_of_lt (by omega : c.toNat < 256)
  constructor
  · rw [small,Char.ofNat_toNat]
  · unfold group
    apply if_pos
    simp only [Bool.or_eq_true,Bool.and_eq_true,decide_eq_true_eq,UInt8.le_iff_toNat_le,small]
    change (48 ≤ c.toNat ∧ c.toNat ≤ 57 ∨ 65 ≤ c.toNat ∧ c.toNat ≤ 90) ∨
      97 ≤ c.toNat ∧ c.toNat ≤ 122
    omega

theorem ordinary_printable {s : String} (ok : ordinary s = true) : printable s = true := by
  have namedOk := (Bool.and_eq_true_iff.mp ok).1
  have noLF : s ≠ "\n" := by
    rintro rfl
    exact absurd namedOk (by decide +kernel)
  unfold named at namedOk
  cases chars : s.toList with
  | nil => rw [chars] at namedOk; contradiction
  | cons first rest =>
    rw [chars] at namedOk
    obtain ⟨start,others⟩ := Bool.and_eq_true_iff.mp namedOk
    have head : alphaNum first = true := by simp [alphaNum,start]
    have every : ∀ c ∈ s.toList, alphaNum c = true := by
      rw [chars]
      intro c mem
      rcases List.mem_cons.mp mem with rfl | tail
      · exact head
      · exact List.all_eq_true.mp others c tail
    have decode : text (bytes s) = s := by
      unfold text bytes
      rw [List.map_map]
      have charsOk : s.toList.map (fun c => Char.ofNat c.toNat.toUInt8.toNat) =
          s.toList.map id := List.map_congr_left fun c mem => (ascii (every c mem)).1
      rw [show (fun b : UInt8 => Char.ofNat b.toNat) ∘ (fun c : Char => c.toNat.toUInt8) =
          (fun c => Char.ofNat c.toNat.toUInt8.toNat) by rfl,charsOk,List.map_id]
      rfl
    have letters : (rest.map (·.toNat.toUInt8)).all letter = true := by
      apply List.all_eq_true.mpr
      intro b mem
      obtain ⟨c,hc,rfl⟩ := List.mem_map.mp mem
      simp [letter,(ascii (List.all_eq_true.mp others c hc)).2]
    rw [printable,decode,bytes,chars,List.map_cons]
    simp [noLF,(ascii head).2,letters]

theorem body_printable {u : Use} (h : legal u = true) : (body u).all printable = true := by
  obtain ⟨first,others⟩ := Bool.and_eq_true_iff.mp h
  have suffix {fs : Tokens} (ok : fs.all ordinary = true) : (chain fs).all printable = true := by
    induction fs with
    | nil => decide +kernel
    | cons f fs ih =>
      obtain ⟨yes,tail⟩ := Bool.and_eq_true_iff.mp ok
      rw [chain,List.all_cons,List.all_cons,ordinary_printable yes,ih tail]
      decide +kernel
  rw [body,List.all_append,List.all_cons,ordinary_printable first,suffix others]
  decide +kernel

theorem program {u : Use} (h : legal u = true) : Program (render u) u := by
  have ok := body_printable h
  exact ⟨⟨_,rfl,by rw [List.getLast?_append]; rfl,_,lexed ok,erase ok⟩,h⟩

theorem roundtrip {u : Use} (h : legal u = true) : parse (render u) = some u :=
  parse_iff.mpr (program h)

theorem unique {u v : Use} (hu : legal u = true) (hv : legal v = true) (eq : render u = render v) :
    u = v :=
  (program hu).unique (eq.symm ▸ program hv)

end AbiLean.HeaderPrint
