/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoLoad

/-!
# One versioned SysV export and one bind-now PLT relocation

All addresses are link-time VAs. Metadata is in RX, the dynamic vector
and PLT GOT are in RW. The two files assign version numbers locally.
Only the names and their hashes cross this boundary.
-/
namespace AbiLean.DsoTables
open DsoLoad
open ElfLoad (word)

structure Need where
  library : Bytes
  name : Bytes
  version : Bytes
  got : Nat
  deriving Repr, DecidableEq

structure Export where
  library : Bytes
  name : Bytes
  version : Bytes
  value : Nat
  size : Nat
  deriving Repr, DecidableEq

/-- ELF hash used by both GNU version records. The high nibble folds
back into bits 4 to 7, then only the bottom 28 bits remain. -/
def elfHash (s : Bytes) : Nat :=
  s.foldl (fun h b =>
    let x := h * 16 + b.toNat
    (x ^^^ ((x &&& 0xf0000000) >>> 24)) &&& 0x0fffffff) 0

structure Tables where
  hash : Nat
  strings : Nat
  symbols : Nat
  strsz : Nat
  indices : Nat
  versions : Nat
  deriving Repr, DecidableEq

structure ImportTables extends Tables where
  pltgot : Nat
  jmprel : Nat
  deriving Repr, DecidableEq

def entries : Nat → Bytes → List (Nat × Nat)
  | 0, _ => []
  | n+1, bs => (word bs 0 8, word bs 8 8) :: entries n (bs.drop 16)

/-- Require an exact number of Elf64_Dyn entries, including terminal DT_NULL.
The tag patterns below reject extra flags, duplicates and other relocations. -/
def dynamic (img : Image) (count : Nat) : Option (List (Nat × Nat)) := do
  guard (img.dynSize = count * 16)
  let raw ← read img img.dyn img.dynSize
  return entries count raw

/-- DT_NEEDED, HASH, STRTAB, SYMTAB, STRSZ, SYMENT, VERSYM, VERNEED,
VERNEEDNUM, PLTGOT, JMPREL, PLTRELSZ, PLTREL (RELA), FLAGS (BIND_NOW), NULL. -/
def clientTags (t : ImportTables) : List (Nat × Nat) :=
  [(1,1),(4,t.hash),(5,t.strings),(6,t.symbols),(10,t.strsz),(11,24),
   (0x6ffffff0,t.indices),(0x6ffffffe,t.versions),(0x6fffffff,1),
   (3,t.pltgot),(23,t.jmprel),(2,24),(20,7),(30,8),(0,0)]

/-- One DT_SONAME followed by the common tables, VERDEF and VERDEFNUM. -/
def exportTags (t : Tables) : List (Nat × Nat) :=
  [(14,1),(4,t.hash),(5,t.strings),(6,t.symbols),(10,t.strsz),(11,24),
   (0x6ffffff0,t.indices),(0x6ffffffc,t.versions),(0x6ffffffd,1),(0,0)]

/-- Extract candidates positionally. Both decoders subsequently check the
entire vector, including every tag, flag, count and terminator. -/
def tableValues (v : List (Nat × Nat)) : Option Tables := do
  return ⟨(← v[1]?).2,(← v[2]?).2,(← v[3]?).2,(← v[4]?).2,(← v[6]?).2,(← v[7]?).2⟩

def importValues (v : List (Nat × Nat)) : Option ImportTables := do
  return ⟨← tableValues v,(← v[9]?).2,(← v[10]?).2⟩

def clientTables (img : Image) : Option ImportTables := do
  let v ← dynamic img 15
  let t ← importValues v
  if v = clientTags t then some t else none

def exportTables (img : Image) : Option Tables := do
  let v ← dynamic img 10
  let t ← tableValues v
  if v = exportTags t then some t else none

structure Names where
  library : Bytes
  name : Bytes
  version : Bytes

def Names.symbolIndex (x : Names) : Nat := x.library.length + 2
def Names.versionIndex (x : Names) : Nat := x.symbolIndex + x.name.length + 1
def Names.encoded (x : Names) : Bytes :=
  [0] ++ x.library ++ [0] ++ x.name ++ [0] ++ x.version ++ [0]

def namesOf (s : Bytes) : Names :=
  let part := fun (off : Nat) => (s.drop off).takeWhile (· != 0)
  let lib := part 1
  let sym := part (lib.length + 2)
  ⟨lib,sym,part (lib.length + sym.length + 3)⟩

/-- Read the full strings and both symbol entries. The first version index
belongs to the null symbol, the second to the sole function. -/
structure Raw where
  strings : Bytes
  symbols : Bytes
  index : Nat
  version : Bytes

def tables (img : Image) (t : Tables) (n : Nat) : Option Raw := do
  let strings ← read img t.strings t.strsz
  let symbols ← read img t.symbols 48
  let index ← uint img (t.indices+2) 2
  let version ← read img t.versions n
  return ⟨strings,symbols,index,version⟩

theorem tables_iff (img : Image) (t : Tables) (n : Nat) (r : Raw) :
    tables img t n = some r ↔
      read img t.strings t.strsz = some r.strings ∧
      read img t.symbols 48 = some r.symbols ∧
      uint img (t.indices+2) 2 = some r.index ∧
      read img t.versions n = some r.version := by
  cases r
  simp [tables, bind, Option.bind_eq_some, pure, Raw.mk.injEq]
  constructor
  · rintro ⟨_,hs,_,hy,_,hi,_,hv,rfl,rfl,rfl,rfl⟩
    exact ⟨hs,hy,hi,hv⟩
  · rintro ⟨hs,hy,hi,hv⟩
    exact ⟨_,hs,_,hy,_,hi,_,hv,rfl,rfl,rfl,rfl⟩

/-- A literal basename in the closed lookup scope. Exclude path separators
and dynamic string tokens such as $ORIGIN. -/
def PlainName (xs : Bytes) : Prop :=
  xs ≠ [] ∧ 0 ∉ xs ∧ 47 ∉ xs ∧ 36 ∉ xs ∧ xs ≠ [46] ∧ xs ≠ [46,46]

instance (xs : Bytes) : Decidable (PlainName xs) := by
  unfold PlainName
  infer_instance

/-- SysV DT_HASH with one bucket and two symbol entries. Every lookup
starts at index one and the next index is zero. The symbol is global,
STT_FUNC, with default visibility. The second version index is neither
local nor global and its hidden bit must be clear. -/
abbrev Common (img : Image) (t : Tables) (r : Raw) (x : Names) : Prop :=
  t.hash < img.rw.base ∧ t.strings < img.rw.base ∧ t.symbols < img.rw.base ∧
  t.indices + 2 < img.rw.base ∧ t.versions < img.rw.base ∧
  read img t.hash 20 = some [1,0,0,0, 2,0,0,0, 1,0,0,0, 0,0,0,0, 0,0,0,0] ∧
  r.strings = x.encoded ∧
  PlainName x.library ∧ x.name ≠ [] ∧ 0 ∉ x.name ∧
  x.version ≠ [] ∧ 0 ∉ x.version ∧
  r.symbols.take 24 = List.replicate 24 0 ∧
  word r.symbols 24 4 = x.symbolIndex ∧ word r.symbols 28 2 = 0x12 ∧
  uint img t.indices 2 = some 0 ∧ 1 < r.index ∧ r.index < 0x8000

/-- Elf64_Verneed and its single Vernaux. vn_file names the DT_NEEDED
string at offset one. The import is strong and the chain ends here. -/
abbrev Requires (r : Raw) (x : Names) : Prop :=
  word r.version 0 2 = 1 ∧ word r.version 2 2 = 1 ∧ word r.version 4 4 = 1 ∧
  word r.version 8 4 = 16 ∧ word r.version 12 4 = 0 ∧
  word r.version 16 4 = elfHash x.version ∧ word r.version 20 2 = 0 ∧
  word r.version 22 2 = r.index ∧ word r.version 24 4 = x.versionIndex ∧
  word r.version 28 4 = 0

/-- Elf64_Verdef and one Verdaux. No base, weak or parent version. -/
abbrev Defines (r : Raw) (x : Names) : Prop :=
  word r.version 0 2 = 1 ∧ word r.version 2 2 = 0 ∧ word r.version 4 2 = r.index ∧
  word r.version 6 2 = 1 ∧ word r.version 8 4 = elfHash x.version ∧
  word r.version 12 4 = 20 ∧ word r.version 16 4 = 0 ∧
  word r.version 20 4 = x.versionIndex ∧ word r.version 24 4 = 0

/-- One Elf64_Rela for symbol 1, R_X86_64_JUMP_SLOT (7), no addend.
The slot follows the three reserved PLT GOT words. -/
abbrev Relocates (img : Image) (t : ImportTables) (got : Nat) : Prop :=
  t.jmprel < img.rw.base ∧ t.jmprel + 16 < img.rw.base ∧
  uint img t.jmprel 8 = some got ∧
  uint img (t.jmprel+8) 8 = some (2^32 + 7) ∧ uint img (t.jmprel+16) 8 = some 0 ∧
  t.pltgot = img.dyn + img.dynSize ∧ got = t.pltgot + 24 ∧
  uint img t.pltgot 8 = some img.dyn ∧ uint img (t.pltgot+8) 16 = some 0

abbrev Imports (img : Image) (t : ImportTables) (r : Raw) (n : Need) : Prop :=
  Common img t.toTables r ⟨n.library,n.name,n.version⟩ ∧
  word r.symbols 30 2 = 0 ∧ word r.symbols 32 8 = 0 ∧ word r.symbols 40 8 = 0 ∧
  Requires r ⟨n.library,n.name,n.version⟩ ∧ Relocates img t n.got

abbrev Exports (img : Image) (t : Tables) (r : Raw) (e : Export) : Prop :=
  Common img t r ⟨e.library,e.name,e.version⟩ ∧
  word r.symbols 30 2 = 1 ∧ word r.symbols 32 8 = e.value ∧
  word r.symbols 40 8 = e.size ∧ 0 < e.size ∧ Defines r ⟨e.library,e.name,e.version⟩

def need (img : Image) : Option Need := do
  let t ← clientTables img
  let r ← tables img t.toTables 32
  let x := namesOf r.strings
  let n : Need := ⟨x.library,x.name,x.version,t.pltgot+24⟩
  if Imports img t r n then some n else none

def provide (img : Image) : Option Export := do
  let t ← exportTables img
  let r ← tables img t 28
  let x := namesOf r.strings
  let e : Export := ⟨x.library,x.name,x.version,word r.symbols 32 8,word r.symbols 40 8⟩
  if Exports img t r e then some e else none

theorem need_facts {img : Image} {n : Need} (ok : need img = some n) :
    ∃ t r, clientTables img = some t ∧ tables img t.toTables 32 = some r ∧
      Imports img t r n := by
  unfold need at ok
  obtain ⟨t,ht,h⟩ := Option.bind_eq_some.mp ok
  obtain ⟨r,hr,h⟩ := Option.bind_eq_some.mp h
  obtain ⟨valid,same⟩ := Option.ite_none_right_eq_some.mp h
  cases same
  exact ⟨t,r,ht,hr,valid⟩

theorem provide_facts {img : Image} {e : Export} (ok : provide img = some e) :
    ∃ t r, exportTables img = some t ∧ tables img t 28 = some r ∧
      Exports img t r e := by
  unfold provide at ok
  obtain ⟨t,ht,h⟩ := Option.bind_eq_some.mp ok
  obtain ⟨r,hr,h⟩ := Option.bind_eq_some.mp h
  obtain ⟨valid,same⟩ := Option.ite_none_right_eq_some.mp h
  cases same
  exact ⟨t,r,ht,hr,valid⟩

/-- Reconstruct the raw tables directly from slices of the input file.
The version record is 32 bytes for VERNEED or 28 bytes for VERDEF. -/
def fileTables (file : Bytes) (img : Image) (t : Tables) (n : Nat) : Raw :=
  ⟨(file.drop (fileOffset img t.strings)).take t.strsz,
   (file.drop (fileOffset img t.symbols)).take 48,
   word file (fileOffset img (t.indices+2)) 2,
   (file.drop (fileOffset img t.versions)).take n⟩

variable {file : Bytes} {img : Image}

theorem tables_mapped {client : Bool} {t : Tables} {n : Nat} {r : Raw}
    (parsed : parse file client = some img) (ok : tables img t n = some r) :
    r = fileTables file img t n := by
  obtain ⟨strings,symbols,index,version⟩ := (tables_iff _ _ _ _).mp ok
  unfold fileTables
  rw [← mapped_slice parsed strings, ← mapped_slice parsed symbols,
      ← uint_mapped parsed index, ← mapped_slice parsed version]

/-- The GOT destination, symbol index, relocation kind and addend are
read from the client file. The import checks hold on the file slices. -/
theorem need_bytes {n : Need}
    (parsed : parse file true = some img) (ok : need img = some n) :
    ∃ t, clientTables img = some t ∧
      Imports img t (fileTables file img t.toTables 32) n ∧
      word file (fileOffset img t.jmprel) 8 = n.got ∧
      word file (fileOffset img (t.jmprel+8)) 8 = 2^32 + 7 ∧
      word file (fileOffset img (t.jmprel+16)) 8 = 0 := by
  obtain ⟨t,r,owner,raw,valid⟩ := need_facts ok
  rw [tables_mapped parsed raw] at valid
  refine ⟨t,owner,valid,?_⟩
  obtain ⟨_,_,_,_,_,_,_,dest,info,addend,_⟩ := valid
  exact ⟨(uint_mapped parsed dest).symm,
    (uint_mapped parsed info).symm,(uint_mapped parsed addend).symm⟩

/-- The symbol's value, size and version definition are justified by
the provider's own bytes, independently of all client inputs. -/
theorem provide_bytes {e : Export}
    (parsed : parse file false = some img) (ok : provide img = some e) :
    ∃ t, exportTables img = some t ∧ Exports img t (fileTables file img t 28) e := by
  obtain ⟨t,r,owner,raw,valid⟩ := provide_facts ok
  rw [tables_mapped parsed raw] at valid
  exact ⟨t,owner,valid⟩

end AbiLean.DsoTables
