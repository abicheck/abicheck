/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderSyntax

/-!
# Positional initializer grammar

An expression is a decimal token or a brace-enclosed nonempty sequence
of expressions. The last index of each judgment is the untouched suffix.
Type-directed checks, including the required depth of braces, belong to
elaboration. The parser uses token count as fuel with no fixed depth cap.
-/
namespace AbiLean.HeaderParse
open HeaderSyntax

abbrev Tokens := List String
abbrev Parser (α : Type) := Tokens → Option (α × Tokens)

mutual
  inductive Expr : Tokens → Init → Tokens → Prop where
    | num (ok : number s = some n) : Expr (s :: ts) (.num n) ts
    | brace (contents : Body ts xs rest) : Expr ("{" :: ts) (.brace xs) rest

  inductive Body : Tokens → List Init → Tokens → Prop where
    | last (item : Expr ts x ("}" :: rest)) : Body ts [x] rest
    | more (item : Expr ts x ("," :: mid)) (others : Body mid xs rest) :
        Body ts (x :: xs) rest
end

mutual
  theorem Expr.shorter {ts x rest} (e : Expr ts x rest) : rest.length < ts.length := by
    cases e with
    | num => simp
    | brace body => exact Nat.lt.step body.shorter

  theorem Body.shorter {ts xs rest} (b : Body ts xs rest) : rest.length < ts.length := by
    cases b with
    | last item => exact Nat.lt_trans (by simp) item.shorter
    | more item others => exact Nat.lt_trans (Nat.lt.step others.shorter) item.shorter
end

private def item (nested : Parser (List Init)) : Parser Init
  | [] => none
  | s :: ts =>
    if s = "{" then (nested ts).map fun p => (.brace p.1,p.2)
    else (number s).map fun n => (.num n,ts)

private def tail (more : Parser (List Init)) (x : Init) : Parser (List Init)
  | [] => none
  | s :: ts =>
    if s = "}" then some ([x],ts)
    else if s = "," then (more ts).map fun p => (x :: p.1,p.2)
    else none

private def body : Nat → Parser (List Init)
  | 0 => fun _ => none
  | n+1 => fun ts => (item (body n) ts).bind fun p => tail (body n) p.1 p.2

private theorem item_iff {n : Nat} {ts : Tokens} {x : Init} {rest : Tokens}
    (ih : ∀ {us ys rs}, List.length us ≤ n → (body n us = some (ys,rs) ↔ Body us ys rs))
    (size : ts.length ≤ n+1) : item (body n) ts = some (x,rest) ↔ Expr ts x rest := by
  constructor
  · cases ts with
    | nil => simp [item]
    | cons s ts =>
      simp only [item]
      split
      · subst s
        rintro h
        obtain ⟨⟨ys,rs⟩,ok,eq⟩ := Option.map_eq_some'.mp h
        cases eq
        exact .brace ((ih (by simpa using size)).mp ok)
      · intro h
        obtain ⟨v,num,eq⟩ := Option.map_eq_some'.mp h
        cases eq
        exact .num num
  · intro h
    cases h with
    | @num s v ts ok =>
      have ne : s ≠ "{" := by
        rintro rfl
        rw [show number "{" = none by decide +kernel] at ok
        contradiction
      simp [item,ne,ok]
    | brace content =>
      have parsed := (ih (by simpa using size)).mpr content
      simp [item,parsed]

private theorem body_iff {n : Nat} {ts xs rest} (size : List.length ts ≤ n) :
    body n ts = some (xs,rest) ↔ Body ts xs rest := by
  induction n generalizing ts xs rest with
  | zero =>
    constructor
    · simp [body]
    · intro h
      have := h.shorter
      omega
  | succ n ih =>
    rw [body,Option.bind_eq_some]
    constructor
    · rintro ⟨⟨x,mid⟩,one,after⟩
      have e := (item_iff ih size).mp one
      cases mid with
      | nil => contradiction
      | cons s mid =>
        simp only [tail] at after
        split at after
        · subst s
          cases after
          exact .last e
        · split at after
          · subst s
            obtain ⟨⟨ys,rs⟩,ok,eq⟩ := Option.map_eq_some'.mp after
            cases eq
            have lt := e.shorter
            simp only [List.length_cons] at lt
            exact .more e ((ih (by omega)).mp ok)
          · contradiction
    · intro h
      cases h with
      | last item => exact ⟨_,(item_iff ih size).mpr item,rfl⟩
      | more item others =>
        have lt := item.shorter
        simp only [List.length_cons] at lt
        refine ⟨_,(item_iff ih size).mpr item,?_⟩
        simp [tail,(ih (by omega)).mpr others]

def initExpr : Parser Init := fun ts => item (body ts.length) ts

theorem initExpr_iff {ts x rest} : initExpr ts = some (x,rest) ↔ Expr ts x rest :=
  item_iff (fun len => body_iff len) (Nat.le_succ _)

end AbiLean.HeaderParse
