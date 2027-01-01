/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderClient
import AbiLean.HeaderParse
import AbiLean.HeaderElab
import AbiLean.CoverageSource

/-!
# Independent byte membership, binding and evaluation

Membership uses lexical, grammar, definition and initialization judgments.
A client that cannot read its *new* field is still inside the domain.
Out-of-grammar input has no execution judgment and no verdict.
-/
namespace AbiLean.HeaderRaw
open HeaderLex HeaderText
open HeaderClient (Program)
open HeaderElab (Elaborates)
open SourceProjection (Env Value Use Binds lookup lookup_some follow)
open CoverageSource (Input)
open CoverageTransfer (Side)

def File (raw : Bytes) (e : Env) :=
  ∃ words h, HeaderTokens raw words ∧ HeaderParse.Grammar words h ∧
    names h = true ∧ Elaborates h e

def elaborate (bs : Bytes) : Option Env := do
  let ts ← header bs
  let h ← HeaderParse.parse ts
  if names h then HeaderElab.elabHeader h else none

theorem file_iff {raw : Bytes} {e : Env} : elaborate raw = some e ↔ File raw e := by
  simp only [elaborate,File,bind,Option.bind_eq_some,header_iff,HeaderParse.parse_iff,
    Option.ite_none_right_eq_some,HeaderElab.elab_iff]
  exact ⟨fun ⟨ts,lex,h,g⟩ => ⟨ts,h,lex,g⟩,fun ⟨ts,h,lex,g⟩ => ⟨ts,lex,h,g⟩⟩

theorem File.unique {raw : Bytes} {e f : Env} (a : File raw e) (b : File raw f) : e = f :=
  Option.some.inj ((file_iff.mpr a).symm.trans (file_iff.mpr b))

/-- Evaluate a selection by visible declaration and positional member judgment.
Only an integer is allowed in the return position. -/
inductive Select : Value → List String → Int → Prop
  | integer (n) : Select (.integer n) [] n
  | field {env f fs d n} (bound : Binds env f d) (selected : Select d.2 fs n) :
      Select (.record env) (f :: fs) n

def Returns (e : Env) (u : Use) (n : Int) :=
  ∃ d, Binds e u.name d ∧ Select d.2 u.fields n

def Refuses (e : Env) (u : Use) := ¬ ∃ n, Returns e u n

theorem select_iff {v : Value} {fs n} : Select v fs n ↔ follow v fs = some n := by
  constructor
  · intro derivation
    induction derivation with
    | integer => rfl
    | field bound _ ih => simp [follow,(lookup_some _ _ _).mpr bound,ih]
  · induction fs generalizing v with
    | nil =>
      cases v with
      | integer k => intro h; cases h; exact .integer _
      | record => intro h; contradiction
    | cons f fs ih =>
      cases v with
      | integer => intro h; contradiction
      | record e =>
        simp only [follow,Option.bind_eq_some]
        rintro ⟨d,hit,val⟩
        exact .field ((lookup_some _ _ _).mp hit) (ih val)

theorem returns_iff {e : Env} {u : Use} {n} :
    Returns e u n ↔ SourceProjection.read e u = some n := by
  simp only [Returns,SourceProjection.read,Option.bind_eq_some,lookup_some,select_iff]

theorem refuses_iff {e : Env} {u : Use} :
    Refuses e u ↔ SourceProjection.read e u = none := by
  simp only [Refuses,returns_iff]
  cases SourceProjection.read e u <;> simp

structure Files where
  client : Bytes
  old : Bytes
  replacement : Bytes

def Files.atSide (x : Files) : Side → Bytes
  | .old => x.old
  | .replacement => x.replacement

def Ready (x : Files) (u : Use) (a b : Env) :=
  Program x.client u ∧ File x.old a ∧ File x.replacement b

def Domain (x : Files) :=
  ∃ u a b n, Ready x u a b ∧ Returns a u n

def decode (x : Files) : Option Input := do
  let u ← HeaderClient.parse x.client
  let a ← elaborate x.old
  let b ← elaborate x.replacement
  return ⟨a,b,[u]⟩

def Extract (x : Files) (i : Input) := ∃ u, Ready x u i.old i.new ∧ i.uses = [u]

def project (x : Files) : Option Input := do
  let i ← decode x
  if i.uses.all (fun u => (SourceProjection.read i.old u).isSome) then some i else none

variable {x : Files} {i : Input}

theorem decode_iff : decode x = some i ↔ Extract x i := by
  obtain ⟨a,b,us⟩ := i
  simp only [decode,bind,Option.bind_eq_some,HeaderClient.parse_iff,file_iff,
    pure,Option.some.injEq,CoverageSource.Input.mk.injEq,Extract,Ready]
  constructor
  · rintro ⟨u,ok,_,old,_,new,rfl,rfl,rfl⟩
    exact ⟨u,⟨ok,old,new⟩,rfl⟩
  · rintro ⟨u,⟨ok,old,new⟩,rfl⟩
    exact ⟨u,ok,_,old,_,new,rfl,rfl,rfl⟩

theorem project_iff :
    project x = some i ↔ Extract x i ∧ CoverageSource.Domain i := by
  simp only [project,bind,Option.bind_eq_some,decode_iff,Option.ite_none_right_eq_some,
    Option.some.injEq,List.all_eq_true,Option.isSome_iff_ne_none,CoverageSource.Domain,
    CoverageSource.Valid]
  exact ⟨fun ⟨_,ok,yes,eq⟩ => eq ▸ And.intro ok yes,fun ⟨ok,yes⟩ => ⟨_,ok,yes,rfl⟩⟩

theorem input_iff : Domain x ↔ ∃ i, project x = some i := by
  constructor
  · rintro ⟨u,a,b,n,well,ret⟩
    refine ⟨⟨a,b,[u]⟩,project_iff.mpr ⟨⟨u,well,rfl⟩,?_⟩⟩
    intro z mem
    obtain rfl := List.mem_singleton.mp mem
    exact Option.ne_none_iff_exists'.mpr ⟨_,returns_iff.mp ret⟩
  · rintro ⟨i,ok⟩
    obtain ⟨⟨u,well,eq⟩,valid⟩ := project_iff.mp ok
    obtain ⟨n,h⟩ := Option.ne_none_iff_exists'.mp (valid u (by simp [eq]))
    exact ⟨u,i.old,i.new,n,well,returns_iff.mpr h⟩

end AbiLean.HeaderRaw
