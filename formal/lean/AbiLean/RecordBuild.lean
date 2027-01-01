/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordSource
import AbiLean.RecordLink
import AbiLean.HeaderCheck

/-!
# Admission of a direct read and a separately compiled pair

The data relation compares all initialized bytes and the displacement
decoded from the function body. Nothing compares the source answer to
the returned EAX or takes cross-version execution as a premise.
-/
namespace AbiLean.RecordBuild
open HeaderLex (Bytes)
open RecordSource (Row Source)
open RecordLink (Build Receipt Reads)
open DsoCompleteness (Holds)
open CoverageTransfer (Compatible)
open HeaderContract (semantics keep)

structure Release where
  header : Bytes
  elf : Build
  deriving DecidableEq

structure Input where
  client : Bytes
  file : Bytes
  old : Release
  replacement : Release
  deriving DecidableEq

def Input.files (x : Input) : HeaderRaw.Files := ⟨x.client,x.old.header,x.replacement.header⟩

structure Entry where
  row : Row
  link : Receipt
  deriving Repr, DecidableEq

structure Report where
  old : Entry
  replacement : Entry
  deriving Repr, DecidableEq

structure Admitted (client file : Bytes) (release : Release) (p : Entry) : Prop where
  source : Source client release.header p.row
  link : Reads file release.elf p.link
  data : p.link.data = p.row.data
  offset : p.link.off = p.row.off

def Checks (x : Input) (r : Report) :=
  Admitted x.client x.file x.old r.old ∧ Admitted x.client x.file x.replacement r.replacement

def Domain (x : Input) := ∃ r, Checks x r

def matchFiles (client file : Bytes) (release : Release) : Option Entry := do
  let s ← RecordSource.derive client release.header
  let l ← RecordLink.scan file release.elf
  if l.data = s.data ∧ l.off = s.off then return ⟨s,l⟩ else none

def check (x : Input) : Option Report := do
  let a ← matchFiles x.client x.file x.old
  let b ← matchFiles x.client x.file x.replacement
  return ⟨a,b⟩

variable {client file : Bytes} {p : Entry} {release : Release} {x : Input} {r : Report}

theorem match_iff : matchFiles client file release = some p ↔ Admitted client file release p := by
  simp only [matchFiles,bind,Option.bind_eq_some,Option.ite_none_right_eq_some,
    pure,Option.some.injEq,RecordSource.derive_iff,RecordLink.scan_iff]
  constructor
  · rintro ⟨s,a,l,b,⟨d,o⟩,rfl⟩
    exact ⟨a,b,d,o⟩
  · intro ok
    exact ⟨_,ok.source,_,ok.link,⟨ok.data,ok.offset⟩,rfl⟩

theorem check_iff : check x = some r ↔ Checks x r := by
  simp only [check,bind,Option.bind_eq_some,pure,Option.some.injEq,match_iff]
  exact ⟨fun ⟨_,a,_,b,eq⟩ => eq ▸ And.intro a b,
    fun h => ⟨_,h.1,_,h.2,rfl⟩⟩

theorem domain_iff : Domain x ↔ ∃ r, check x = some r := by
  simp only [Domain,check_iff]

theorem Admitted.sizes (ok : Admitted client file release p) :
    p.row.cells.length = 2 ∧ p.row.pos < 2 := by
  obtain ⟨_,_,_,_,o,h,eq⟩ := ok.link
  have data : o.leaf.record = RecordBytes.encode p.row.cells :=
    (congrArg RecordLink.Receipt.data eq).trans ok.data
  have off : o.leaf.off = 4 * p.row.pos := (congrArg RecordLink.Receipt.off eq).trans ok.offset
  obtain ⟨len,bound,_⟩ := RecordBytes.typed_shape h.shape data ok.source.valid off
  exact ⟨len,bound⟩

theorem Admitted.execution (ok : Admitted client file release p) (n : Nat) :
    Holds release.elf.app file release.elf.lib n ↔ p.row.value.toNat = n := by
  rw [RecordLink.holds_iff ok.link ok.link,ok.data,ok.offset,ok.source.read]
  simp

theorem Checks.header (ok : Checks x r) :
    HeaderRaw.Domain x.files ∧
    Compatible semantics (keep .source) x.files ∧
    (Compatible semantics (keep .rebuiltBehavior) x.files ↔
      r.old.row.value = r.replacement.row.value) := by
  obtain ⟨u,a,prog,left,baseline⟩ := ok.1.source.input
  obtain ⟨v,b,prog',right,updated⟩ := ok.2.source.input
  cases prog.unique prog'
  have ready : HeaderRaw.Ready x.files u a b := ⟨prog,left,right⟩
  have obs : HeaderCheck.Checked x.files
      ⟨r.old.row.value,some r.replacement.row.value,HeaderWitness.why b u r.old.row.value⟩ :=
    ⟨u,a,b,ready,baseline,updated,HeaderCheck.reason_iff.mpr rfl⟩
  exact ⟨⟨u,a,b,_,ready,baseline⟩,(HeaderCheck.source obs).mpr (by simp),
    (HeaderCheck.behavior obs).trans (by simp [eq_comm])⟩

/-- The source contract is equivalent to comparing the separately
rebuilt programs' full return values. -/
theorem Checks.rebuilt (ok : Checks x r) :
    Compatible semantics (keep .rebuiltBehavior) x.files ↔
      Holds x.replacement.elf.app x.file x.replacement.elf.lib r.old.row.value.toNat := by
  rw [ok.header.2.2,ok.2.execution]
  have a := ok.1.source.fits.1
  have b := ok.2.source.fits.1
  omega

/-- At a fixed old executable, the cell at the *new* index is read
from the *old* bytes. Changing the new initializer cannot change it. -/
theorem Checks.frozen (ok : Checks x r) (n : Nat) :
    Holds x.old.elf.app x.file x.replacement.elf.lib n ↔
      r.old.link.version = r.replacement.link.version ∧
      r.old.link.symbol = r.replacement.link.symbol ∧
      r.old.row.cells[r.replacement.row.pos]? = some (Int.ofNat n) := by
  rw [RecordLink.holds_iff ok.1.link ok.2.link,ok.1.data,ok.2.offset,
    RecordSource.Row.data,RecordSource.Row.off,RecordBytes.read_iff ok.1.source.valid]

theorem Checks.returned (ok : Checks x r) :
    Holds x.old.elf.app x.file x.replacement.elf.lib r.old.row.value.toNat ↔
      r.old.link.version = r.replacement.link.version ∧
      r.old.link.symbol = r.replacement.link.symbol ∧
      r.old.row.cells[r.replacement.row.pos]? = some r.old.row.value := by
  rw [ok.frozen,Int.ofNat_eq_coe,Int.toNat_of_nonneg ok.1.source.fits.1]

end AbiLean.RecordBuild
