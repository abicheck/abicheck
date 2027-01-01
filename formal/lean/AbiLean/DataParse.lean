/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataFiles
import AbiLean.NeededRecord

/-! Exact parser domain and totality of the two file-backed operands. -/
namespace AbiLean.DataFiles
open GnuImage (read)
open RelayFiles (File)
variable {h : Host} {u v : Base} {f : File} {d t : Data}

private theorem head {α : Type} {xs : List α} {s : α} (one : ∃ a, xs = [a]) :
    xs.head? = some s ↔ xs = [s] := by
  obtain ⟨a,rfl⟩ := one
  simp

theorem parseBase_iff : parseBase h = some u ↔ Primary h u := by
  constructor
  · intro ok
    obtain ⟨app,h₁,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨client,h₂,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨frame,h₃,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨left,h₄,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨a,h₅,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨s,h₆,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨right,h₇,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨b,h₈,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨t,h₉,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨fixed,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    have ra := (DataTables.reader_iff _ _).mp h₅
    have rb := (GnuTables.shared_iff _ _).mp h₈
    obtain ⟨k,hk,_⟩ := ra.single
    have single : ∃ x, b.symbols = [x] := by
      obtain ⟨_,_,_,rfl⟩ := rb
      exact ⟨_,rfl⟩
    exact ⟨(GnuImage.parse_iff _ _ _).mp h₁,(GnuTables.executable_iff _ _).mp h₂,
      RelayFiles.decode_iff.mp h₃,(GnuImage.parse_iff _ _ _).mp h₄,ra,
      (head ⟨k,hk⟩).mp h₆,(GnuImage.parse_iff _ _ _).mp h₇,rb,(head single).mp h₉,fixed⟩
  · rintro ⟨app,client,frame,left,a,s,right,b,t,fixed⟩
    have code := (RelayFiles.decode_iff (i := ⟨u.app,u.client,[]⟩) (f := u.frame)).mpr frame
    simp only [parseBase,bind,(GnuImage.parse_iff _ _ _).mpr app,
      (GnuTables.executable_iff _ _).mpr client,code,(GnuImage.parse_iff _ _ _).mpr left,
      (DataTables.reader_iff _ _).mpr a,s,(GnuImage.parse_iff _ _ _).mpr right,
      (GnuTables.shared_iff _ _).mpr b,t,List.head?_cons,Option.bind_some,Option.some_bind]
    exact if_pos fixed

theorem parseData_iff : parseData u f = some d ↔ Supplied u f d := by
  constructor
  · intro ok
    obtain ⟨img,e,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨info,i,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨s,k,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨ident,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    have p := (DataTables.owner_iff _ _).mp i
    obtain ⟨x,hx,_⟩ := p.single
    exact ⟨(DataImage.parse_iff _ _).mp e,p,(head ⟨x,hx⟩).mp k,ident⟩
  · rintro ⟨img,info,s,ident⟩
    simp only [parseData,bind,(DataImage.parse_iff _ _).mpr img,
      (DataTables.owner_iff _ _).mpr info,s,List.head?_cons,Option.some_bind]
    exact if_pos ident

theorem Primary.unique (a : Primary h u) (b : Primary h v) : u = v :=
  Option.some.inj ((parseBase_iff.mpr a).symm.trans (parseBase_iff.mpr b))

theorem Supplied.unique (a : Supplied u f d) (b : Supplied u f t) : d = t :=
  Option.some.inj ((parseData_iff.mpr a).symm.trans (parseData_iff.mpr b))

private theorem word_of_read {i : GnuImage.Image} {p : Nat} {bs : DsoLoad.Bytes}
    (ordered : DataImage.Ordered i) (got : read i p 4 = some bs) :
    ∃ x, ElfCall.word (read i) p = some x := by
  have len := (ordered.bytes got).1
  rw [ElfCall.word,got]
  match bs with
  | [a,b,c,d] => exact ⟨_,rfl⟩
  | [] | [_] | [_,_] | [_,_,_] | _::_::_::_::_::_ => simp at len

theorem Supplied.operand (a : Supplied u f d) :
    ∃ x, ElfCall.word (read d.img) d.info.addend = some x := by
  obtain ⟨img,p,s,_⟩ := a
  obtain ⟨_,_,_,_,_,_,_,_,mapped,_⟩ := p.bounds (s ▸ List.mem_singleton_self d.slot)
  cases loc : GnuImage.locate d.img d.info.addend 4 with
  | none => simp [GnuImage.writable,loc] at mapped
  | some seg =>
    apply word_of_read img.ordered
    rw [GnuImage.read,loc]
    rfl

theorem Primary.operand (a : Primary h u) :
    ∃ y, ElfCall.word (read u.app) (u.frame.ptr+4) = some y := by
  obtain ⟨img,_,⟨_,code⟩,_⟩ := a
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,ptr⟩ := code
  obtain ⟨bs,_,whole⟩ := GnuImage.executable_bytes img ptr
  exact word_of_read (DataImage.ordinary img)
    (GnuImage.read_subrange img whole 4 4 (by decide) (by decide))

end AbiLean.DataFiles
