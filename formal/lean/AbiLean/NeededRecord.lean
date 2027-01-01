/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededCover

/-!
# One record behind both return values

Every positive subrange of an initialized read uses the same segment.
Both operand reads therefore come from one eight-byte interval, even for
unaligned or overlapping operands. Changing only the catalog preserves
the address and every byte of this interval.
-/
namespace AbiLean.GnuImage
open DsoLoad (Bytes)
open SysvAccessProjection (load32)

variable {raw : Raw} {client : Bool} {app : Image} {addr n : Nat} {bs : Bytes}

theorem read_subrange (valid : Profile raw client app)
    (whole : read app addr n = some bs) (i k : Nat) (pos : 0 < k) (fit : i + k ≤ n) :
    read app (addr + i) k = some ((bs.drop i).take k) := by
  obtain ⟨s,mem,⟨lo,_,hi,inFile⟩,rfl⟩ := (read_iff valid _ _ _).mp whole
  refine (read_iff valid _ _ _).mpr ⟨s,mem,⟨by omega,by omega,by omega,inFile⟩,?_⟩
  rw [List.drop_take,List.take_take,List.drop_drop,Nat.min_eq_left (by omega),
    show offsetOf s addr + i = offsetOf s (addr+i) by unfold offsetOf; omega]

theorem executable_bytes (valid : Profile raw client app)
    (perm : executable app addr n = true) :
    ∃ bs, bs.length = n ∧ read app addr n = some bs := by
  obtain ⟨s,mem,covered,_⟩ := (executable_iff valid _ _).mp perm
  have whole := (read_iff valid _ _ _).mpr ⟨s,mem,covered,rfl⟩
  exact ⟨_,(read_bytes valid whole).1,whole⟩

theorem word_subrange (valid : Profile raw client app)
    (whole : read app addr n = some bs) (off : Nat) (fit : off + 4 ≤ n) :
    ElfCall.word (read app) (addr + off) = load32 bs off := by
  rw [ElfCall.word,read_subrange valid whole off 4 (by decide) fit,← ElfProjection.take_load]
  rfl

end AbiLean.GnuImage

namespace AbiLean.NeededFiles
open GnuImage (Raw Image read)
open DsoLoad (Bytes)
open NeededBinding (Patch)
open NeededMachine (Observation caller)
open SysvAccessProjection (load32)

variable {raw : Raw} {fs gs : List File} {a b c d : Patch} {o p : Observation}

theorem returned_record (ok : inspect raw fs = some (.returned a b o)) :
    ∃ app, GnuImage.parse raw true = some app ∧
      caller (read app) app.entry = some (.lea o.ptr) ∧
      ∃ record : Bytes, record.length = 8 ∧ read app o.ptr 8 = some record ∧
        load32 record o.offA = some o.first ∧ load32 record o.offB = some o.second := by
  obtain ⟨i,input,_,_,_,_,_,shape,code⟩ := returned_iff.mp ok
  obtain ⟨⟨lea,_⟩,_,⟨_,_,va,_,_,ba⟩,⟨_,_,vb,_,_,bb⟩,_⟩ := shape
  obtain ⟨record,len,whole⟩ := GnuImage.executable_bytes input.1 code.2.2.2
  rw [GnuImage.word_subrange input.1 whole _ ba] at va
  rw [GnuImage.word_subrange input.1 whole _ bb] at vb
  exact ⟨i.app,(GnuImage.parse_iff _ _ _).mpr input.1,lea,record,len,whole,va,vb⟩

/-- Every candidate in the five-position cover is a genuine read of
the same record, including positions selected by neither provider. -/
theorem record_fields (ok : inspect raw fs = some (.returned a b o)) :
    ∃ app record, GnuImage.parse raw true = some app ∧ read app o.ptr 8 = some record ∧
      record.length = 8 ∧ ∀ k < 5, field raw k = load32 record k := by
  obtain ⟨app,parse,lea,record,len,whole,_⟩ := returned_record ok
  refine ⟨app,record,parse,whole,len,?_⟩
  intro k bound
  have valid := (GnuImage.parse_iff _ _ _).mp parse
  simp [field,parse,lea,GnuImage.word_subrange valid whole k (by omega)]

theorem frozen_record (old : inspect raw fs = some (.returned a b o))
    (new : inspect raw gs = some (.returned c d p)) :
    o.ptr = p.ptr ∧ ∃ app record, GnuImage.parse raw true = some app ∧
      read app o.ptr 8 = some record ∧ record.length = 8 ∧
      load32 record o.offA = some o.first ∧ load32 record o.offB = some o.second ∧
      load32 record p.offA = some p.first ∧ load32 record p.offB = some p.second := by
  obtain ⟨app,parse,lea,record,len,whole,va,vb⟩ := returned_record old
  obtain ⟨app',parse',lea',record',_,whole',vc,vd⟩ := returned_record new
  cases Option.some.inj (parse.symm.trans parse')
  have same := NeededMachine.Inst.lea.inj (Option.some.inj (lea.symm.trans lea'))
  rw [← same] at whole'
  cases Option.some.inj (whole.symm.trans whole')
  exact ⟨same,app,record,parse,whole,len,va,vb,vc,vd⟩

private theorem head_byte {file : Raw} {img : Image} {pc n : Nat}
    {code : Bytes} {b : UInt8} (valid : GnuImage.Profile file false img)
    (bytes : read img pc (n+2) = some code) (op : read img pc 1 = some [b]) :
    ∃ rest, code = b :: rest ∧ read img (pc+1) (n+1) = some rest := by
  have start := GnuImage.read_subrange valid bytes 0 1 (by decide) (by omega)
  have tail := GnuImage.read_subrange valid bytes 1 (n+1) (by omega) (by omega)
  have len := (GnuImage.read_bytes valid bytes).1
  cases code with
  | nil => contradiction
  | cons x xs =>
    have eq : b = x := by simpa [op] using start
    subst x
    have size : xs.length = n+1 := Nat.succ.inj len
    exact ⟨xs,rfl,by simpa [List.take_of_length_le (Nat.le_of_eq size)] using tail⟩

/-- Reassemble the MOV and RET bytes from instruction fetches within one
executable symbol. No disassembly is supplied by the caller. -/
private theorem encoded {file : Raw} {img : Image} {pc off width : Nat} {code : Bytes}
    (valid : GnuImage.Profile file false img)
    (mov : NeededMachine.reader (read img) pc = some (.mov off width))
    (ret : NeededMachine.reader (read img) (pc+width) = some .ret)
    (bytes : read img pc (width+1) = some code) :
    SysvAccessProjection.Encoding code off := by
  have last : read img (pc+width) 1 = some [0xc3] := by
    obtain ⟨i,fetch,res⟩ := Option.bind_eq_some.mp ret
    cases i <;> simp [pure] at res
    unfold ElfCall.fetch at fetch
    obtain ⟨op,first,h⟩ := Option.bind_eq_some.mp fetch
    split at h <;> first | exact first | simp [bind, Option.bind_eq_some, pure] at h
    obtain ⟨mode,_,h⟩ := h
    split at h <;> simp [Option.bind_eq_some] at h
    obtain ⟨ds,_,h⟩ := h
    split at h <;> simp [Option.bind_eq_some] at h
  obtain ⟨i,fetch,res⟩ := Option.bind_eq_some.mp mov
  cases i <;> simp [pure] at res
  obtain ⟨rfl,rfl⟩ := res
  unfold ElfCall.fetch at fetch
  obtain ⟨op,opcode,h⟩ := Option.bind_eq_some.mp fetch
  split at h <;> simp [bind, Option.bind_eq_some, pure] at h
  obtain ⟨mode,modrm,h⟩ := h
  split at h <;> simp [Option.bind_eq_some] at h
  · obtain ⟨rfl,rfl⟩ := h
    obtain ⟨_,rfl,tail⟩ := head_byte valid bytes opcode
    obtain ⟨_,rfl,endByte⟩ := head_byte valid tail modrm
    cases Option.some.inj (endByte.symm.trans last)
    exact .base
  obtain ⟨ds,disp,h⟩ := h
  split at h <;> simp [guard,Option.bind_eq_some] at h
  obtain ⟨pos,rfl,rfl⟩ := h
  obtain ⟨_,rfl,tail⟩ := head_byte valid bytes opcode
  obtain ⟨_,rfl,next⟩ := head_byte valid tail modrm
  obtain ⟨_,rfl,endByte⟩ := head_byte valid next disp
  cases Option.some.inj (endByte.symm.trans last)
  exact .disp _ pos

private theorem provider_bytes {i : Input} {p : Patch} {u : Mapped} {ptr off width value : Nat}
    (backing : Backed i fs p u)
    (leaf : NeededMachine.Leaf (read i.app) (read u.img) ptr p.target.sym.value
      p.target.sym.size off width value) :
    ∃ code, read u.img p.target.sym.value p.target.sym.size = some code ∧
      SysvAccessProjection.Encoding code off := by
  obtain ⟨_,file,_,⟨valid,shared,_⟩,_,mem,_⟩ := backing
  obtain ⟨t,_,checks,eq⟩ := shared
  rw [← eq] at mem
  have sym : p.target.sym = GnuTables.symbol t := List.mem_singleton.mp mem
  have executable : GnuImage.executable u.img p.target.sym.value p.target.sym.size = true := by
    rw [sym]
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,rx⟩ := checks
    exact rx
  obtain ⟨code,_,bytes⟩ := GnuImage.executable_bytes valid executable
  refine ⟨code,bytes,?_⟩
  obtain ⟨mov,ret,_,size,_⟩ := leaf
  rw [size] at bytes
  exact encoded valid mov ret bytes

/-- Both selected files supply concrete machine code for the independently
checked field access model. The two checks receive the identical record. -/
theorem returned_readers (ok : inspect raw fs = some (.returned a b o)) :
    ∃ i u v record codeA codeB,
      Inputs raw fs i ∧ Ready i [a,b] ∧ Backed i fs a u ∧ Backed i fs b v ∧
      read i.app o.ptr 8 = some record ∧ record.length = 8 ∧
      read u.img a.target.sym.value a.target.sym.size = some codeA ∧
      read v.img b.target.sym.value b.target.sym.size = some codeB ∧
      SysvAccessProjection.checkRead codeA record o.offA o.first = true ∧
      SysvAccessProjection.checkRead codeB record o.offB o.second = true := by
  obtain ⟨i,input,plan,calls⟩ := returned_iff.mp ok
  obtain ⟨u,v,left,right,_⟩ := execute_calls input plan calls
  obtain ⟨_,_,first,second,shape,_⟩ := calls
  cases Option.some.inj ((owner_iff.mpr first).symm.trans left.1)
  cases Option.some.inj ((owner_iff.mpr second).symm.trans right.1)
  obtain ⟨app,parse,_,record,len,whole,va,vb⟩ := returned_record ok
  cases Option.some.inj (parse.symm.trans ((GnuImage.parse_iff _ _ _).mpr input.1))
  obtain ⟨codeA,readA,encA⟩ := provider_bytes left shape.2.2.1
  obtain ⟨codeB,readB,encB⟩ := provider_bytes right shape.2.2.2.1
  exact ⟨_,_,_,record,codeA,codeB,input,plan,left,right,whole,len,readA,readB,
    (SysvAccessProjection.checked _ _ _ _).mpr ⟨encA,va⟩,
    (SysvAccessProjection.checked _ _ _ _).mpr ⟨encB,vb⟩⟩

end AbiLean.NeededFiles
