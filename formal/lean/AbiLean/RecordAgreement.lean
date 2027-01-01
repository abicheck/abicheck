/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordPolicy
import AbiLean.RecordLP64

/-!
# Admission by source declarations, storage and ELF instruction shape

No expected integer, position index, cross-version binding or execution
outcome occurs in the input judgment. The selected byte displacement
comes from sequential LP64 layout. A store puts an int in four bytes
and concatenates member stores in the initializer's declared order.
-/
namespace AbiLean.RecordAgreement
open RecordBuild HeaderLex HeaderText HeaderElab
open SourceProjection (Value Env Binds)
open RecordOffset (words fields)
open CoverageTransfer

mutual
  inductive Stored : Value → Bytes → Prop
    | integer (n : Int) : Stored (.integer n) (DataMemory.encode n.toNat 4)
    | record {e bs} (parts : Blocks e bs) : Stored (.record e) bs
  inductive Blocks : Env → Bytes → Prop
    | nil : Blocks [] []
    | cons {name v e bs rest} (head : Stored v bs) (tail : Blocks e rest) :
        Blocks ((name,v)::e) (bs ++ rest)
end

theorem Stored.encoded {v bs} (store : Stored v bs) :
    bs = RecordBytes.encode (words v) := by
  refine Stored.rec
    (motive_1 := fun v bs _ => bs = RecordBytes.encode (words v))
    (motive_2 := fun e bs _ => bs = RecordBytes.encode (fields e))
    ?_ ?_ ?_ ?_ store
  · intro n; simp [words,RecordBytes.encode]
  · intro _ _ _ eq; exact eq
  · rfl
  · intro _ _ _ _ _ _ _ a b
    rw [fields,RecordBytes.append,a,b]

mutual
  theorem stored (v : Value) : Stored v (RecordBytes.encode (words v)) := by
    cases v with
    | integer n =>
      simpa [words,RecordBytes.encode] using Stored.integer n
    | record e => exact .record (blocks e)
  termination_by structural v

  theorem blocks (e : Env) : Blocks e (RecordBytes.encode (fields e)) := by
    cases e with
    | nil => exact .nil
    | cons head tail =>
      obtain ⟨name,v⟩ := head
      rw [fields,RecordBytes.append]
      exact .cons (stored v) (blocks tail)
  termination_by structural e
end

def Linked (client file : Bytes) (b : Release) :=
  ∃ u ts h env obj d caller lib need exported obs,
    HeaderClient.Program client u ∧ HeaderTokens b.header ts ∧
    HeaderParse.Grammar ts h ∧ names h = true ∧ Elaborates h env ∧
    RecordBounds.Fits h.defs RecordBounds.ptrdiffMax ∧
    Binds env u.name d ∧ RecordTree.declaration h u.name = some obj ∧
    DsoProjection.Bound b.elf.app file b.elf.lib need.got obs caller lib need exported ∧
    Stored d.2 obs.leaf.record ∧
    RecordLP64.At h.defs obj.ty u.fields obs.leaf.off

def Scope (x : Input) :=
  Linked x.client x.file x.old ∧ Linked x.client x.file x.replacement

variable {client file : Bytes} {b : Release} {x : Input}

theorem linked_iff : Linked client file b ↔ ∃ p, Admitted client file b p := by
  constructor
  · rintro ⟨u,ts,h,env,obj,d,c,lib,n,e,obs,
      prog,lex,g,ok,init,fit,bind,decl,bound,store,off⟩
    obtain ⟨o,visible,val⟩ := RecordTree.typed init bind
    cases Option.some.inj (decl.symm.trans visible)
    obtain ⟨j,step,eq⟩ := (RecordLP64.offset_iff init.1).mp off
    have pos := (RecordLayout.offset_iff init.1 val).mp step
    obtain ⟨answer,sel,_⟩ := RecordOffset.indexed pos
    refine ⟨⟨⟨words d.2,j,answer⟩,RecordLink.extract n obs⟩,?_,
      ⟨c,lib,n,e,obs,bound,rfl⟩,store.encoded,eq⟩
    exact ⟨u,ts,h,env,d,obj,prog,lex,g,ok,init,fit,bind,decl,val,step,rfl,
      HeaderRaw.select_iff.mpr sel⟩
  · rintro ⟨p,src,link,data,off⟩
    obtain ⟨u,ts,h,env,d,o,prog,lex,g,ok,init,fit,bind,decl,_,step,eq,_⟩ := src
    obtain ⟨c,lib,n,e,obs,bound,reader⟩ := link
    have bytes := (congrArg RecordLink.Receipt.data reader).trans data
    change obs.leaf.record = RecordBytes.encode p.row.cells at bytes
    refine ⟨u,ts,h,env,o,d,c,lib,n,e,obs,prog,lex,g,ok,init,fit,bind,decl,bound,?_,?_⟩
    · rw [bytes,← eq]; exact stored _
    · exact (RecordLP64.offset_iff init.1).mpr
        ⟨_,step,(congrArg RecordLink.Receipt.off reader).trans off⟩

theorem scope_iff : Scope x ↔ Domain x := by
  rw [Scope,linked_iff,linked_iff]
  exact ⟨fun ⟨⟨p,a⟩,⟨q,b⟩⟩ => ⟨⟨p,q⟩,a,b⟩,fun ⟨_,a,b⟩ => ⟨⟨_,a⟩,⟨_,b⟩⟩⟩

theorem accepted : Scope x ↔ ∃ r, check x = some r :=
  scope_iff.trans RecordBuild.domain_iff

theorem certified (p : Policy Input) :
    CoverageMaximum.Certified Scope RecordPolicy.semantics RecordPolicy.graph
      RecordPolicy.model p := by
  rw [show Scope = Domain from funext fun _ => propext scope_iff]
  exact RecordPolicy.certified p

theorem complete (ok : Scope x) (p : Policy Input) :
    ¬ Compatible RecordPolicy.semantics p x ↔
      ∃ a d, p x a d ∧ ∃ c ∈ RecordPolicy.catalog, RecordPolicy.Witness x a c :=
  RecordPolicy.complete (scope_iff.mp ok) p

end AbiLean.RecordAgreement
