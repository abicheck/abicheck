/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordTree
import AbiLean.RecordBounds

/-!
# Source files to declared offsets and initialized object bytes

The membership judgment uses source semantics for the integer, type
declarations for the offset, and initializer order for the complete
object. The algorithm need not search for a declaration-level proof.
-/
namespace AbiLean.RecordSource
open HeaderSyntax HeaderElab HeaderLex HeaderText
open HeaderRaw (File Select Returns)
open RecordOffset (index words)
open RecordBounds (ptrdiffMax)
open SourceProjection (Binds lookup follow Use Env)

structure Row where
  cells : List Int
  pos : Nat
  value : Int
  deriving DecidableEq, Repr

def Row.data (r : Row) := RecordBytes.encode r.cells
def Row.off (r : Row) := 4 * r.pos

def Source (client headerFile : Bytes) (r : Row) :=
  ∃ u ts h e d o, HeaderClient.Program client u ∧
    HeaderTokens headerFile ts ∧ HeaderParse.Grammar ts h ∧ names h = true ∧
    Elaborates h e ∧ RecordBounds.Fits h.defs ptrdiffMax ∧
    Binds e u.name d ∧ RecordTree.declaration h u.name = some o ∧
    Initializes h.defs o.ty o.init d.2 ∧
    RecordLayout.Offset h.defs o.ty u.fields r.pos ∧
    words d.2 = r.cells ∧ Select d.2 u.fields r.value

def derive (client headerFile : Bytes) : Option Row := do
  let u ← HeaderClient.parse client
  let ts ← header headerFile
  let h ← HeaderParse.parse ts
  guard (names h && RecordBounds.check h.defs ptrdiffMax)
  let e ← elabHeader h
  let d ← lookup e u.name
  let j ← index d.2 u.fields
  let n ← follow d.2 u.fields
  return ⟨words d.2,j,n⟩

variable {c raw : Bytes} {r : Row}

theorem derive_iff : derive c raw = some r ↔ Source c raw r := by
  simp only [derive,bind,Option.bind_eq_some,guard,Alternative.failure,pure,
    Option.ite_none_right_eq_some,Bool.and_eq_true,Option.some.injEq,
    HeaderClient.parse_iff,header_iff,HeaderParse.parse_iff,elab_iff,
    SourceProjection.lookup_some,← HeaderRaw.select_iff]
  constructor
  · rintro ⟨u,prog,ts,lex,h,g,_,⟨⟨ok,fit⟩,_⟩,e,init,d,bound,j,pos,n,selected,rfl⟩
    obtain ⟨o,decl,obj⟩ := RecordTree.typed init bound
    exact ⟨u,ts,h,e,d,o,prog,lex,g,ok,init,(RecordBounds.check_iff init.1).mp fit,
      bound,decl,obj,(RecordLayout.offset_iff init.1 obj).mpr pos,rfl,selected⟩
  · rintro ⟨u,ts,h,e,d,o,prog,lex,g,ok,init,fit,bound,decl,obj,pos,eq,selected⟩
    exact ⟨u,prog,ts,lex,h,g,(),⟨⟨ok,(RecordBounds.check_iff init.1).mpr fit⟩,trivial⟩,
      e,init,d,bound,r.pos,(RecordLayout.offset_iff init.1 obj).mp pos,
      r.value,selected,by rw [eq]⟩

theorem Source.input (src : Source c raw r) :
    ∃ u e, HeaderClient.Program c u ∧ File raw e ∧ Returns e u r.value := by
  obtain ⟨u,ts,h,e,d,_,prog,lex,g,ok,init,_,bound,_,_,_,_,selected⟩ := src
  exact ⟨u,e,prog,⟨ts,h,lex,g,ok,init⟩,d,bound,selected⟩

theorem Source.valid (src : Source c raw r) : RecordTree.Valid r.cells := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,obj,_,eq,_⟩ := src
  rw [← eq]
  exact RecordTree.valid obj

theorem Source.size (src : Source c raw r) :
    r.off + 4 ≤ r.data.length ∧ r.data.length ≤ ptrdiffMax := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,init,fit,_,_,obj,off,eq,_⟩ := src
  rw [Row.data,RecordBytes.size,← eq]
  have lt := off.bound init.1 (RecordLayout.width obj)
  exact ⟨by unfold Row.off; omega,fit.initialized init.1 (by decide) obj⟩

theorem Source.selects (src : Source c raw r) : r.cells[r.pos]? = some r.value := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,init,_,_,_,obj,off,eq,selected⟩ := src
  obtain ⟨j,pos,atPos⟩ := RecordOffset.selected_iff.mp selected
  rw [(RecordLayout.offset_iff init.1 obj).mp off] at pos
  rw [← eq,Option.some.inj pos]
  exact atPos

theorem Source.fits (src : Source c raw r) : RecordBytes.Fits r.value :=
  src.valid _ (List.mem_of_getElem? src.selects)

theorem Source.read (src : Source c raw r) :
    RecordBytes.load r.data r.off = some r.value.toNat :=
  RecordBytes.read src.selects src.fits

end AbiLean.RecordSource
