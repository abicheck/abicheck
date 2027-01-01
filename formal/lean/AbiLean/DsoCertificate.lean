/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoProjection

/-! A returned value has a complete binding and execution witness. -/
namespace AbiLean.DsoProjection
open DsoLoad DsoTables DsoCall

/-- Separate the single-directory search from admission of the candidate.
In particular a different filename cannot be used as a provider. -/
theorem inspect_iff (client filename provider : Bytes) (out : Outcome) :
    inspect client filename provider = some out ↔
    ∃ c n, request client = some (c,n) ∧
      ((n.library ≠ filename ∧ out = .absent) ∨
        (n.library = filename ∧ ∃ d e, offer provider = some (d,e) ∧
          resolve c n d e = some out)) := by
  unfold inspect
  rw [Option.bind_eq_some]
  constructor
  · rintro ⟨⟨c,n⟩,req,h⟩
    refine ⟨c,n,req,?_⟩
    by_cases eq : n.library = filename
    · simp only [eq,ne_eq,not_true_eq_false,if_false] at h
      obtain ⟨⟨d,e⟩,lib,hit⟩ := Option.bind_eq_some.mp h
      exact .inr ⟨eq,d,e,lib,hit⟩
    · exact .inl ⟨eq,by simpa [eq] using (Eq.symm h)⟩
  · rintro ⟨c,n,req,rest⟩
    refine ⟨(c,n),req,?_⟩
    rcases rest with ⟨ne,rfl⟩ | ⟨eq,d,e,lib,hit⟩
    · exact if_pos ne
    · simpa only [eq,ne_eq,not_true_eq_false,if_false,lib,Option.bind] using hit

/-- All addresses used by the checker are derived from the two files.
GOT selects a word in the caller's RW mapping, the PLT and leaf are RX. -/
structure Bound (client filename provider : Bytes) (slot : Nat) (o : Observation)
    (c d : Image) (n : Need) (e : Export) : Prop where
  executable : parse client true = some c
  library : parse provider false = some d
  imported : need c = some n
  exported : provide d = some e
  selected : n.library = filename
  soname : n.library = e.library
  version : n.version = e.version
  symbol : n.name = e.name
  location : n.got = slot
  initial : words c slot = some 0
  shape : Shape c.rx d.rx slot e.value e.size o

theorem returned_iff (client filename provider : Bytes) (slot : Nat) (o : Observation) :
    inspect client filename provider = some (.returned slot o) ↔
      ∃ c d n e, Bound client filename provider slot o c d n e := by
  rw [inspect_iff]
  constructor
  · rintro ⟨c,n,req,⟨_,impossible⟩ | ⟨eq,d,e,lib,ok⟩⟩
    · cases impossible
    obtain ⟨exe,imp,initial⟩ := (request_iff _ _ _).mp req
    obtain ⟨obj,exp⟩ := (offer_iff _ _ _).mp lib
    obtain ⟨a,b,f,loc,shape⟩ := (resolved_iff _ _ _ _ _ _).mp ok
    exact ⟨c,d,n,e,exe,obj,imp,exp,eq,a,b,f,loc,loc ▸ initial,shape⟩
  · rintro ⟨c,d,n,e,h⟩
    exact ⟨c,n,(request_iff _ _ _).mpr ⟨h.executable,h.imported,h.location.symm ▸ h.initial⟩,
      .inr ⟨h.selected,d,e,(offer_iff _ _ _).mpr ⟨h.library,h.exported⟩,
        (resolved_iff _ _ _ _ _ _).mpr ⟨h.soname,h.version,h.symbol,h.location,h.shape⟩⟩⟩

variable {client filename provider : Bytes} {slot : Nat} {o : Observation}
  {c d : Image} {n : Need} {e : Export}

/-- The patched memory is an update of the original GOT, independent
of the caller's PLT bytes. A mismatched PLT displacement is unsupported. -/
theorem Bound.dispatch (h : Bound client filename provider slot o c d n e)
    (bias : Nat) (addr : Bias bias) :
    let patched := relocate (words c) slot bias e.value
    patched slot = some (bias + o.leaf.target) ∧
    (∀ a, a ≠ slot → patched a = words c a) ∧
    Execution c.rx d.rx patched bias o := by
  obtain ⟨hit,others⟩ := relocation (words c) slot bias e.value
  have target : o.leaf.target = e.value := h.shape.2.2.2.1
  rw [target]
  exact ⟨hit,others,execute h.shape addr _⟩

/-- A single theorem from files to the relocated call, return and model.
There is no input for a binding address, expected field offset or result. -/
theorem files_to_model (ok : inspect client filename provider = some (.returned slot o)) :
    (∃ c d n e, Bound client filename provider slot o c d n e ∧
      ∀ bias, Bias bias →
        let patched := relocate (words c) slot bias e.value
        patched slot = some (bias + o.leaf.target) ∧
        (∀ a, a ≠ slot → patched a = words c a) ∧ Execution c.rx d.rx patched bias o) ∧
    SysvAccessProjection.checkRead o.leaf.code o.leaf.record o.leaf.off o.leaf.value = true ∧
    SysvBoundary.run (SysvAccessProjection.provider o.leaf.record) [] 1
      (SysvAccessProjection.client o.leaf.off) = some o.leaf.value := by
  obtain ⟨c,d,n,e,h⟩ := (returned_iff _ _ _ _ _).mp ok
  have read := model h.shape
  obtain ⟨init,path,_⟩ := SysvAccessProjection.certified read
  have path' := SysvProjection.project (SysvAccessProjection.simulation _) init path
  exact ⟨⟨c,d,n,e,h,h.dispatch⟩,read,SysvProjection.reproduced path' (Nat.le_refl 1)⟩

/-- Connect the call's slot, version and exact leaf to the two input
files. Import and definition version indices are deliberately local. -/
theorem Bound.file_evidence (h : Bound client filename provider slot o c d n e) :
    ∃ t u, clientTables c = some t ∧ exportTables d = some u ∧
      Imports c t (fileTables client c t.toTables 32) n ∧
      Exports d u (fileTables provider d u 28) e ∧
      ElfLoad.word client (fileOffset c t.jmprel) 8 = slot ∧
      ElfLoad.word client (fileOffset c (t.jmprel+8)) 8 = 2^32 + 7 ∧
      ElfLoad.word client (fileOffset c (t.jmprel+16)) 8 = 0 ∧
      o.leaf.code = (provider.drop e.value).take e.size ∧
      o.leaf.record = (client.drop (o.leaf.ptr-0x400000)).take 8 := by
  obtain ⟨t,tc,entries,loc,kind,addend⟩ := need_bytes h.executable h.imported
  obtain ⟨u,ud,defs⟩ := provide_bytes h.library h.exported
  refine ⟨t,u,tc,ud,entries,defs,loc.trans h.location,kind,addend,?_⟩
  obtain ⟨_,_,_,_,_,_,_,_,_,_,code,data,size,_⟩ := h.shape
  have fromRX : ∀ (file : Bytes) (cli : Bool) (img : Image) (a len : Nat) (out : Bytes),
      parse file cli = some img → ElfLoad.window img.rx a len = some out →
      out = (file.drop (a - img.rx.base)).take len := by
    intro file cli img a len out parsed bytes
    obtain ⟨lo,hi,eq⟩ := (ElfLoad.window_iff _ _ _ _).mp bytes
    rw [eq,← file_identity parsed, List.drop_append_of_le_length (by omega),
      List.take_append_of_le_length (by rw [List.length_drop]; omega)]
  have src := fromRX _ _ _ _ _ _ h.library code
  have obj := fromRX _ _ _ _ _ _ h.executable data
  have zero : d.rx.base = 0 := (small h.library).2.1
  have baseVA : c.rx.base = 0x400000 := (small h.executable).2.1
  rw [zero,Nat.sub_zero,← size] at src
  rw [baseVA] at obj
  exact ⟨src,obj⟩

/-- Same client in both premises. Both the record and the PLT/GOT
locations are recovered from it. Distinct results imply distinct offsets,
irrespective of the two DSO load addresses and st_value fields. -/
theorem frozen_client {other : Bytes} {slot' : Nat} {p : Observation}
    (left : inspect client filename provider = some (.returned slot o))
    (right : inspect client filename other = some (.returned slot' p)) :
    slot = slot' ∧ o.plt = p.plt ∧ o.leaf.ptr = p.leaf.ptr ∧
    o.leaf.record = p.leaf.record ∧
    (o.leaf.value ≠ p.leaf.value → o.leaf.off ≠ p.leaf.off) := by
  obtain ⟨c,d,n,e,a⟩ := (returned_iff _ _ _ _ _).mp left
  obtain ⟨c',d',n',e',b⟩ := (returned_iff _ _ _ _ _).mp right
  cases Option.some.inj (a.executable.symm.trans b.executable)
  cases Option.some.inj (a.imported.symm.trans b.imported)
  obtain ⟨lea,call,_,_,_,v,_,_,_,_,_,data,_⟩ := a.shape
  obtain ⟨lea',call',_,_,_,v',_,_,_,_,_,data',_⟩ := b.shape
  have ptr := ElfCall.Inst.lea.inj (Option.some.inj (lea.symm.trans lea'))
  have plt := ElfCall.Inst.call.inj (Option.some.inj (call.symm.trans call'))
  rw [ptr] at data v
  refine ⟨a.location.symm.trans b.location,plt,ptr,Option.some.inj (data.symm.trans data'),?_⟩
  intro diff same
  rw [same] at v
  exact diff (Option.some.inj (v.symm.trans v'))

/-- The application requests a result on a record. The displacement
belongs to the callee, not to this frozen application. -/
def application (record : Bytes) : SysvBoundary.Consumer Bytes (Option Nat) (Option Nat) :=
  .next ⟨.result,record⟩ .done

def implementation (code : Bytes) : SysvBoundary.Boundary Bytes (Option Nat) :=
  fun _ q => (SysvAccessProjection.decode code).bind (SysvAccessProjection.load32 q.input)

theorem response (ok : inspect client filename provider = some (.returned slot o)) :
    implementation o.leaf.code [] ⟨.result,o.leaf.record⟩ = some o.leaf.value := by
  have read := (files_to_model ok).2.1
  obtain ⟨encoding,load⟩ := (SysvAccessProjection.checked _ _ _ _).mp read
  simp [implementation,(SysvAccessProjection.decode_iff _ _).mpr encoding,load]

theorem replacement_iff {other : Bytes} {slot' : Nat} {p : Observation}
    (left : inspect client filename provider = some (.returned slot o))
    (right : inspect client filename other = some (.returned slot' p)) :
    o.leaf.value ≠ p.leaf.value ↔
      SysvBoundary.FirstMismatch (implementation o.leaf.code) (implementation p.leaf.code)
        [] 1 (application o.leaf.record) .result := by
  have same := (frozen_client left right).2.2.2.1
  have answer := response right
  rw [← same] at answer
  have compare : implementation o.leaf.code [] ⟨.result,o.leaf.record⟩ ≠
        implementation p.leaf.code [] ⟨.result,o.leaf.record⟩ ↔ o.leaf.value ≠ p.leaf.value := by
    rw [response left,answer]
    simp
  constructor
  · intro ne
    exact .here (compare.mpr ne)
  · intro mismatch
    cases mismatch with
    | here ne => exact compare.mp ne
    | later _ rest => cases rest

end AbiLean.DsoProjection
