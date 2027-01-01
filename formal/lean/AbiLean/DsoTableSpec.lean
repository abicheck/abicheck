/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoTables

/-!
# Exact table coverage in the one-provider ELF profile

The grammar constrains the bytes at the mapped addresses and the symbol,
version and relocation facts. Neither direction assumes a successful
lookup, a match to the other file or a valid function body.
-/
namespace AbiLean.DsoTableSpec
open DsoLoad DsoTables
open ElfLoad (word)

/-- Each Elf64_Dyn entry has two little-endian eight-byte words. The
terminal entry in the schema consumes the last bytes of PT_DYNAMIC. -/
def Records : Bytes → List (Nat × Nat) → Prop
  | raw, [] => raw = []
  | raw, (tag,value) :: rest =>
    word raw 0 8 = tag ∧ word raw 8 8 = value ∧ Records (raw.drop 16) rest

def VectorSpec (img : Image) (tags : List (Nat × Nat)) : Prop :=
  img.dynSize = tags.length * 16 ∧
    ∃ raw, read img img.dyn img.dynSize = some raw ∧ Records raw tags

private theorem entries_iff (raw : Bytes) (tags : List (Nat × Nat))
    (size : raw.length = tags.length * 16) :
    entries tags.length raw = tags ↔ Records raw tags := by
  induction tags generalizing raw with
  | nil =>
    have empty : raw = [] := List.eq_nil_of_length_eq_zero size
    simp [empty, entries, Records]
  | cons pair tags ih =>
    obtain ⟨tag,value⟩ := pair
    have rest : (raw.drop 16).length = tags.length * 16 := by
      simp only [List.length_cons] at size
      rw [List.length_drop]
      omega
    simp only [List.length_cons, entries, List.cons.injEq, Prod.mk.injEq,
      ih _ rest, Records, and_assoc]

theorem dynamic_iff (img : Image) (tags : List (Nat × Nat)) :
    dynamic img tags.length = some tags ↔ VectorSpec img tags := by
  simp only [VectorSpec]
  simp [dynamic, guard, bind, Option.bind_eq_some, pure, Alternative.failure]
  intro size
  constructor
  · rintro ⟨raw, rd, parsed⟩
    exact ⟨raw,rd,(entries_iff raw tags ((read_length rd).trans size)).mp parsed⟩
  · rintro ⟨raw, rd, records⟩
    exact ⟨raw,rd,(entries_iff raw tags ((read_length rd).trans size)).mpr records⟩

/-- Addresses and sizes of the four slices used alongside the hash table. -/
def Slices (img : Image) (t : Tables) (n : Nat) (r : Raw) : Prop :=
  read img t.strings t.strsz = some r.strings ∧
  read img t.symbols 48 = some r.symbols ∧
  uint img (t.indices+2) 2 = some r.index ∧
  read img t.versions n = some r.version

private theorem part (xs tail : Bytes) (noZero : 0 ∉ xs) :
    (xs ++ 0 :: tail).takeWhile (· != 0) = xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    simp only [List.mem_cons, not_or] at noZero
    rw [List.cons_append, List.takeWhile_cons_of_pos (by simpa using Ne.symm noZero.1),
      ih noZero.2]

/-- Arbitrary non-NUL names round-trip, even at different lengths. The
string offsets are computed from the preceding names and separators. -/
theorem names_exact {img : Image} {t : Tables} {r : Raw} {x : Names}
    (ok : Common img t r x) : namesOf r.strings = x := by
  obtain ⟨_,_,_,_,_,_,same,lib,_,sym,_,ver,_⟩ := ok
  have first : x.encoded.drop 1 = x.library ++ 0 :: (x.name ++ 0 :: (x.version ++ [0])) := by
    simp only [Names.encoded, List.append_assoc, List.singleton_append]
    rfl
  have second : x.encoded.drop (x.library.length + 2) = x.name ++ 0 :: (x.version ++ [0]) := by
    rw [show x.library.length + 2 = 1 + (x.library.length + 1) by omega,
      ← List.drop_drop, first, List.drop_append]
    rfl
  have third : x.encoded.drop (x.library.length + x.name.length + 3) = x.version ++ [0] := by
    rw [show x.library.length + x.name.length + 3 =
      x.library.length + 2 + (x.name.length + 1) by omega, ← List.drop_drop,
      second, List.drop_append]
    rfl
  simp only [same, namesOf, first, part _ _ lib.2.1, second, part _ _ sym, third, part _ _ ver]

/-- The requested symbol, version requirement and relocation must all
refer to the same tables. Describing a client needs no provider. -/
def ImportSpec (img : Image) (n : Need) : Prop :=
  ∃ t r, VectorSpec img (clientTags t) ∧ Slices img t.toTables 32 r ∧ Imports img t r n

/-- A provider has its own version index and definition. -/
def ExportSpec (img : Image) (e : Export) : Prop :=
  ∃ t r, VectorSpec img (exportTags t) ∧ Slices img t 28 r ∧ Exports img t r e

theorem clientTables_iff (img : Image) (t : ImportTables) :
    clientTables img = some t ↔ VectorSpec img (clientTags t) := by
  rw [← dynamic_iff]
  constructor
  · intro h
    obtain ⟨v,hd,accepted⟩ := Option.bind_eq_some.mp h
    obtain ⟨candidate,_,check⟩ := Option.bind_eq_some.mp accepted
    obtain ⟨rfl,eq⟩ := Option.ite_none_right_eq_some.mp check
    cases eq
    exact hd
  · intro h
    change dynamic img 15 = some (clientTags t) at h
    have values : importValues (clientTags t) = some t := rfl
    simp only [clientTables,h,bind,Option.bind,values,if_true]

theorem exportTables_iff (img : Image) (t : Tables) :
    exportTables img = some t ↔ VectorSpec img (exportTags t) := by
  rw [← dynamic_iff]
  constructor
  · intro h
    obtain ⟨v,hd,accepted⟩ := Option.bind_eq_some.mp h
    obtain ⟨candidate,_,check⟩ := Option.bind_eq_some.mp accepted
    obtain ⟨rfl,eq⟩ := Option.ite_none_right_eq_some.mp check
    cases eq
    exact hd
  · intro h
    change dynamic img 10 = some (exportTags t) at h
    have values : tableValues (exportTags t) = some t := rfl
    simp only [exportTables,h,bind,Option.bind,values,if_true]

theorem need_iff {img : Image} {n : Need} : need img = some n ↔ ImportSpec img n := by
  constructor
  · intro h
    obtain ⟨t,r,tags,raw,ok⟩ := need_facts h
    exact ⟨t,r,(clientTables_iff _ _).mp tags,(tables_iff _ _ _ _).mp raw,ok⟩
  · rintro ⟨t,r,tags,raw,ok⟩
    have head := (clientTables_iff _ _).mpr tags
    have body := (tables_iff img t.toTables 32 r).mpr raw
    have strings := names_exact ok.1
    have relocation : Relocates img t n.got := ok.2.2.2.2.2
    obtain ⟨_,_,_,_,_,_,slot,_⟩ := relocation
    simp only [need,head,bind,Option.bind,body,strings,← slot]
    exact if_pos ok

theorem provide_iff {img : Image} {e : Export} :
    provide img = some e ↔ ExportSpec img e := by
  constructor
  · intro h
    obtain ⟨t,r,tags,raw,ok⟩ := provide_facts h
    exact ⟨t,r,(exportTables_iff _ _).mp tags,(tables_iff _ _ _ _).mp raw,ok⟩
  · rintro ⟨t,r,tags,raw,ok⟩
    have head := (exportTables_iff _ _).mpr tags
    have body := (tables_iff img t 28 r).mpr raw
    have strings := names_exact ok.1
    have value := ok.2.2.1
    have size := ok.2.2.2.1
    simp only [provide,head,bind,Option.bind,body,strings,value,size]
    exact if_pos ok

end AbiLean.DsoTableSpec
