/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderInit

/-!
# Canonical header tokens

Record definitions precede an optional static object. A final directive
defines LOCAL to expand to the empty sequence or one const declaration.
The lexer checks directive placement. Each name occupies one token, with
identifier validity and declaration checks deferred to elaboration.
-/
namespace AbiLean.HeaderParse
open HeaderSyntax

/-- Spelling of a type and a name, followed by a separator and the suffix. -/
def spelled : Field → String → Tokens → Tokens
  | (.scalar,name),sep,ts => "int" :: name :: sep :: ts
  | (.tag tag,name),sep,ts => "struct" :: tag :: name :: sep :: ts

inductive Fields : Tokens → List Field → Tokens → Prop where
  | last : Fields (spelled f ";" ("}" :: ";" :: rest)) [f] rest
  | more (others : Fields mid fs rest) : Fields (spelled f ";" mid) (f :: fs) rest

inductive Object : Tokens → Obj → Tokens → Prop where
  | decl (value : Expr ts init (";" :: rest)) :
      Object ("const" :: spelled (ty,name) "=" ts) ⟨ty,name,init⟩ rest

inductive Directive : Tokens → Option Obj → Prop where
  | empty : Directive ["#","define","LOCAL"] none
  | present (obj : Object ts o []) : Directive ("#" :: "define" :: "LOCAL" :: ts) (some o)

inductive Grammar : Tokens → Header → Prop where
  | only (line : Directive ts l) : Grammar ts ⟨[],none,l⟩
  | global (obj : Object ts o mid) (line : Directive mid l) :
      Grammar ("static" :: ts) ⟨[],some o,l⟩
  | record (fields : Fields ts fs mid) (tail : Grammar mid ⟨defs,g,l⟩) :
      Grammar ("struct" :: tag :: "{" :: ts) ⟨⟨tag,fs⟩ :: defs,g,l⟩

private def named (sep : String) : Parser Field
  | "int" :: name :: tok :: ts =>
    if tok = sep then some ((.scalar,name),ts) else none
  | "struct" :: tag :: name :: tok :: ts =>
    if tok = sep then some ((.tag tag,name),ts) else none
  | _ => none

private theorem named_iff {ts sep f rest} :
    named sep ts = some (f,rest) ↔ ts = spelled f sep rest := by
  constructor
  · intro ok
    unfold named at ok
    split at ok <;> first | contradiction | split at ok <;> simp_all
    all_goals obtain ⟨rfl,rfl⟩ := ok; rfl
  · rintro rfl
    rcases f with ⟨(_ | tag),name⟩ <;> simp [spelled,named]

private theorem shrinks (f : Field) (sep : String) (ts : Tokens) :
    ts.length < (spelled f sep ts).length := by
  rcases f with ⟨(_ | tag),name⟩ <;> simp [spelled] <;> omega

theorem Fields.shorter {ts fs rest} (h : Fields ts fs rest) : rest.length < ts.length := by
  induction h with
  | last => exact Nat.lt_trans (by simp; omega) (shrinks _ _ _)
  | more _ ih => exact Nat.lt_trans ih (shrinks _ _ _)

private theorem Fields.start {ts fs rest} (h : Fields ts fs rest) :
    ts.take 2 ≠ ["}",";"] := by
  have ne (f : Field) (ts : Tokens) : (spelled f ";" ts).take 2 ≠ ["}",";"] := by
    rcases f with ⟨(_ | tag),name⟩ <;> simp [spelled]
  cases h <;> apply ne

private def fields : Nat → Parser (List Field)
  | 0 => fun _ => none
  | n+1 => fun ts => (named ";" ts).bind fun p =>
    if p.2.take 2 = ["}",";"] then some ([p.1],p.2.drop 2)
    else (fields n p.2).map fun q => (p.1 :: q.1,q.2)

private theorem fields_iff {n ts fs rest} (size : List.length ts ≤ n) :
    fields n ts = some (fs,rest) ↔ Fields ts fs rest := by
  induction n generalizing ts fs rest with
  | zero =>
    constructor
    · simp [fields]
    · intro h
      have := h.shorter
      omega
  | succ n ih =>
    rw [fields, Option.bind_eq_some]
    constructor
    · rintro ⟨⟨f,mid⟩,parsed,after⟩
      obtain rfl := named_iff.mp parsed
      change (if mid.take 2 = ["}",";"] then some ([f],mid.drop 2)
        else (fields n mid).map fun q => (f :: q.1,q.2)) = some (fs,rest) at after
      split at after
      · rename_i endFields
        have decomp := List.take_append_drop 2 mid
        rw [endFields] at decomp
        obtain ⟨rfl,rfl⟩ := Prod.mk.inj (Option.some.inj after)
        conv => arg 1; rw [← decomp]
        exact .last
      · obtain ⟨⟨ys,rs⟩,ok,eq⟩ := Option.map_eq_some'.mp after
        cases eq
        have := shrinks f ";" mid
        exact .more ((ih (by omega)).mp ok)
    · intro h
      cases h with
      | last => exact ⟨_,named_iff.mpr rfl,rfl⟩
      | @more mid fs rest f others =>
        have := shrinks f ";" mid
        refine ⟨_,named_iff.mpr rfl,?_⟩
        simp [others.start,(ih (by omega)).mpr others]

private def object : Parser Obj
  | "const" :: body => (named "=" body).bind fun f =>
    (initExpr f.2).bind fun value =>
      match value.2 with
      | ";" :: rest => some (⟨f.1.1,f.1.2,value.1⟩,rest)
      | _ => none
  | _ => none

private theorem object_iff {ts o rest} : object ts = some (o,rest) ↔ Object ts o rest := by
  constructor
  · intro h
    unfold object at h
    split at h
    · obtain ⟨⟨⟨ty,name⟩,initial⟩,parsed,after⟩ := Option.bind_eq_some.mp h
      obtain rfl := named_iff.mp parsed
      obtain ⟨⟨v,tail⟩,expr,endObj⟩ := Option.bind_eq_some.mp after
      simp only at endObj
      split at endObj
      · cases endObj
        exact .decl (initExpr_iff.mp expr)
      · contradiction
    · contradiction
  · rintro ⟨val⟩
    rw [object,named_iff.mpr rfl]
    simp [initExpr_iff.mpr val]

private def directive : Tokens → Option (Option Obj)
  | "#" :: "define" :: "LOCAL" :: body =>
    if body = [] then some none
    else (object body).bind fun p => if p.2 = [] then some (some p.1) else none
  | _ => none

private theorem directive_iff {ts l} : directive ts = some l ↔ Directive ts l := by
  constructor
  · intro h
    unfold directive at h
    split at h
    · split at h
      · rename_i no
        subst_vars
        cases h
        exact .empty
      · obtain ⟨⟨o,rest⟩,ok,endObj⟩ := Option.bind_eq_some.mp h
        simp only at endObj
        split at endObj
        · subst_vars
          cases endObj
          exact .present (object_iff.mp ok)
        · contradiction
    · contradiction
  · intro h
    cases h with
    | empty => rfl
    | present obj =>
      have parseObj := object_iff.mpr obj
      cases obj
      simp [directive,parseObj]

private def header : Nat → Tokens → Option Header
  | 0 => fun _ => none
  | n+1 => fun ts =>
    match ts with
    | "struct" :: tag :: "{" :: body =>
      (fields body.length body).bind fun p =>
        (header n p.2).map fun h => {h with defs := ⟨tag,p.1⟩ :: h.defs}
    | "static" :: body =>
      (object body).bind fun p => (directive p.2).map fun l => ⟨[],some p.1,l⟩
    | other => (directive other).map fun l => ⟨[],none,l⟩

private theorem header_iff {n ts h} (size : List.length ts ≤ n) :
    header n ts = some h ↔ Grammar ts h := by
  induction n generalizing ts h with
  | zero =>
    have nil : ts = [] := List.eq_nil_of_length_eq_zero (Nat.eq_zero_of_le_zero size)
    subst ts
    constructor
    · simp [header]
    · intro g
      cases g with
      | only line => cases line
  | succ n ih =>
    rw [header]
    constructor
    · intro ok
      dsimp only at ok
      split at ok
      · obtain ⟨⟨fs,mid⟩,parsed,tail⟩ := Option.bind_eq_some.mp ok
        obtain ⟨⟨defs,g,l⟩,go,rfl⟩ := Option.map_eq_some'.mp tail
        have f := (fields_iff (Nat.le_refl _)).mp parsed
        have := f.shorter
        simp only [List.length_cons] at size
        exact .record f ((ih (by omega)).mp go)
      · obtain ⟨⟨o,mid⟩,parsed,tail⟩ := Option.bind_eq_some.mp ok
        obtain ⟨l,dir,rfl⟩ := Option.map_eq_some'.mp tail
        exact .global (object_iff.mp parsed) (directive_iff.mp dir)
      · obtain ⟨l,line,rfl⟩ := Option.map_eq_some'.mp ok
        exact .only (directive_iff.mp line)
    · intro g
      cases g with
      | only line =>
        have parsed := directive_iff.mpr line
        cases line <;> simp [parsed]
      | global obj line => simp [object_iff.mpr obj,directive_iff.mpr line]
      | record fields tail =>
        have := fields.shorter
        simp only [List.length_cons] at size
        simp [(fields_iff (Nat.le_refl _)).mpr fields,(ih (by omega)).mpr tail]

def parse (ts : Tokens) : Option Header := header ts.length ts

theorem parse_iff {ts h} : parse ts = some h ↔ Grammar ts h := header_iff (Nat.le_refl _)

theorem Grammar.unique {ts h k} (a : Grammar ts h) (b : Grammar ts k) : h = k :=
  Option.some.inj ((parse_iff.mpr a).symm.trans (parse_iff.mpr b))

end AbiLean.HeaderParse
