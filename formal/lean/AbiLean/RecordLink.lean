/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoCompleteness
import AbiLean.RecordBytes

/-!
# Independently admitted pairs suffice for cross-version loading

A build contains a main executable and its own library. Admission
examines the two files in each build independently. The cross theorem
derives support and the outcome of the previously unexamined pair.
It requires the same dependency filename and retains strong versions.
-/
namespace AbiLean.RecordLink
open DsoProjection DsoCall DsoTables DsoLoad

structure Build where
  app : Bytes
  lib : Bytes
  deriving DecidableEq

/-- All values here come from the files. The return value is omitted. -/
structure Receipt where
  version : Bytes
  symbol : Bytes
  data : Bytes
  off : Nat
  deriving DecidableEq, Repr

def extract (n : Need) (o : Observation) : Receipt :=
  ⟨n.version,n.name,o.leaf.record,o.leaf.off⟩

def Reads (file : Bytes) (b : Build) (r : Receipt) : Prop :=
  ∃ c d n e o, Bound b.app file b.lib n.got o c d n e ∧ extract n o = r

def scan (file : Bytes) (b : Build) : Option Receipt := do
  let (c,n) ← request b.app
  guard (n.library = file)
  let (d,e) ← offer b.lib
  let .returned _ o ← resolve c n d e | none
  return extract n o

variable {file : Bytes} {a b : Build} {r s : Receipt}

theorem scan_iff : scan file a = some r ↔ Reads file a r := by
  constructor
  · intro h
    obtain ⟨⟨c,n⟩,req,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨exe,imp,ini⟩ := (request_iff ..).mp req
    by_cases same : n.library = file
    · simp only [guard,same,if_true,pure,bind,Option.bind_eq_some] at h
      obtain ⟨_,_,⟨d,e⟩,lib,out,res,found⟩ := h
      obtain ⟨obj,exp⟩ := (offer_iff ..).mp lib
      cases out with
      | returned slot o =>
        obtain ⟨so,ver,sym,rfl,shape⟩ := (resolved_iff ..).mp res
        exact ⟨c,d,n,e,o,⟨exe,obj,imp,exp,same,so,ver,sym,rfl,ini,shape⟩,
          Option.some.inj found⟩
      | _ => contradiction
    · simp [guard,same,Alternative.failure] at h
  · rintro ⟨c,d,n,e,o,h,rfl⟩
    have req := (request_iff ..).mpr ⟨h.executable,h.imported,h.initial⟩
    have lib := (offer_iff ..).mpr ⟨h.library,h.exported⟩
    have res := (resolved_iff ..).mpr ⟨h.soname,h.version,h.symbol,rfl,h.shape⟩
    simp [scan,req,guard,h.selected,lib,res]

/-- A mixed reader uses the old PLT and the old data. The new MOV
provides only the displacement, the instruction length and the target. -/
def mix (l r : Observation) (value : Nat) : Observation :=
  ⟨l.plt,l.leaf.ptr,r.leaf.target,r.leaf.width,r.leaf.code,
    l.leaf.record,r.leaf.off,value⟩

theorem mix_shape {c d c' d' : ElfLoad.Image} {slot sym size slot' sym' size'}
    {l r : Observation}
    (left : Shape c d slot sym size l) (right : Shape c' d' slot' sym' size' r) :
    ∃ x, RecordBytes.load l.leaf.record r.leaf.off = some x ∧
      Shape c d' slot sym' size' (mix l r x) := by
  obtain ⟨lea,call,jump,_,_,_,_,arg,num,sys,_,data,_,align,_,lo,hi,_⟩ := left
  obtain ⟨_,_,_,target,mov,_,ret,_,_,_,code,_,width,_,fit,_,_,top⟩ := right
  have inRange : r.leaf.off + 4 ≤ l.leaf.record.length := by
    rw [ElfLoad.window_length data]; exact fit
  have got : ∃ x, RecordBytes.load l.leaf.record r.leaf.off = some x := by
    rw [RecordBytes.load,if_pos inRange]
    exact ⟨_,rfl⟩
  obtain ⟨x,read⟩ := got
  exact ⟨x,read,lea,call,jump,target,mov,(RecordBytes.word data fit).trans read,
    ret,arg,num,sys,code,data,width,align,fit,lo,hi,top⟩

inductive Result where
  | version
  | symbol
  | value (n : Nat)
  deriving Repr, DecidableEq

/-- An absent filename is impossible when both installed builds
have bound the same requested filename. -/
def observe : Outcome → Option Result
  | .absent => none
  | .version => some .version
  | .symbol => some .symbol
  | .returned _ o => some (.value o.leaf.value)

def predict (l r : Receipt) : Option Result :=
  if l.version ≠ r.version then some .version
  else if l.symbol ≠ r.symbol then some .symbol
  else (RecordBytes.load l.data r.off).map .value

theorem cross (old : Reads file a r) (new : Reads file b s) :
    ∃ out result, inspect a.app file b.lib = some out ∧
      observe out = some result ∧ predict r s = some result := by
  obtain ⟨c,d,n,e,l,h,rfl⟩ := old
  obtain ⟨c',d',n',e',q,k,rfl⟩ := new
  have req := (request_iff ..).mpr ⟨h.executable,h.imported,h.initial⟩
  have lib := (offer_iff ..).mpr ⟨k.library,k.exported⟩
  have same := h.selected.trans (k.selected.symm.trans k.soname)
  have go : ∀ out, resolve c n d' e' = some out → inspect a.app file b.lib = some out :=
    fun out eq => (inspect_iff ..).mpr ⟨c,n,req,.inr ⟨h.selected,d',e',lib,eq⟩⟩
  by_cases ver : n.version = n'.version
  · have version := ver.trans k.version
    by_cases sym : n.name = n'.name
    · obtain ⟨x,read,shape⟩ := mix_shape h.shape k.shape
      exact ⟨.returned n.got (mix l q x),.value x,
        go _ ((resolved_iff ..).mpr ⟨same,version,sym.trans k.symbol,rfl,shape⟩),
        rfl,by simp [predict,extract,ver,sym,read]⟩
    · exact ⟨.symbol,.symbol,
        go _ ((symbol_iff ..).mpr ⟨same,version,fun eq => sym (eq.trans k.symbol.symm)⟩),
        rfl,by simp [predict,extract,ver,sym]⟩
  · exact ⟨.version,.version,
      go _ ((version_iff ..).mpr ⟨same,fun eq => ver (eq.trans k.version.symm)⟩),
      rfl,by simp [predict,extract,ver]⟩

theorem supported (old : Reads file a r) (new : Reads file b s) :
    DsoCompleteness.Domain a.app file b.lib := by
  obtain ⟨out,_,run,_⟩ := cross old new
  exact DsoCompleteness.domain_iff.mpr ⟨out,run⟩

theorem holds_iff (old : Reads file a r) (new : Reads file b s) (n : Nat) :
    DsoCompleteness.Holds a.app file b.lib n ↔
      r.version = s.version ∧ r.symbol = s.symbol ∧ RecordBytes.load r.data s.off = some n := by
  obtain ⟨out,result,run,obs,eq⟩ := cross old new
  have claim : DsoCompleteness.Holds a.app file b.lib n ↔ predict r s = some (.value n) := by
    rw [DsoCompleteness.holds_iff,run,eq,← obs]
    cases out <;> simp [observe,and_assoc]
  rw [claim]
  by_cases v : r.version = s.version
  · by_cases f : r.symbol = s.symbol <;> simp [predict,v,f,Option.map_eq_some]
  · simp [predict,v]

theorem runs_iff (old : Reads file a r) (new : Reads file b s) :
    (∃ n, DsoCompleteness.Holds a.app file b.lib n) ↔
      r.version = s.version ∧ r.symbol = s.symbol := by
  constructor
  · rintro ⟨n,holds⟩
    obtain ⟨v,f,_⟩ := (holds_iff old new n).mp holds
    exact ⟨v,f⟩
  · rintro ⟨v,f⟩
    obtain ⟨_,res,_,_,eq⟩ := cross old new
    simp [predict,v,f,Option.map_eq_some] at eq
    obtain ⟨n,h,_⟩ := eq
    exact ⟨n,(holds_iff old new n).mpr ⟨v,f,h⟩⟩

end AbiLean.RecordLink
