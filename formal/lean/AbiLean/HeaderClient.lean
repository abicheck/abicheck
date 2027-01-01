/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderText

/-!
# An unchanged client with a single direct integer result

The expression is one object name and any finite number of field
selections. Both the macro-use site and the closing token are required.
-/
namespace AbiLean.HeaderClient
open HeaderLex HeaderText
open SourceProjection (Use)

def legal (u : Use) := ordinary u.name && u.fields.all ordinary

def chain : Tokens → Tokens
  | [] => [";","}"]
  | f :: fs => "." :: f :: chain fs

def start := ["int","main","(","void",")","{","LOCAL","return"]

def body (u : Use) := start ++ u.name :: chain u.fields

def suffixes : Tokens → Option Tokens
  | [";","}"] => some []
  | "." :: f :: fs => (suffixes fs).map (f :: ·)
  | _ => none

theorem suffixes_iff {ts fs : Tokens} : suffixes ts = some fs ↔ ts = chain fs := by
  constructor
  · intro h
    induction ts using suffixes.induct generalizing fs with
    | case1 => cases h; rfl
    | case2 f xs ih =>
      rw [suffixes] at h
      obtain ⟨_,tail,rfl⟩ := Option.map_eq_some'.mp h
      rw [chain,ih tail]
    | case3 => rw [suffixes] at h <;> simp_all
  · rintro rfl
    induction fs with
    | nil => rfl
    | cons h t ih => simp [chain,suffixes,ih]

def after : Tokens → Option Use
  | [] => none
  | root :: ts => do
    let fs ← suffixes ts
    let u := Use.mk root fs
    if legal u then some u else none

theorem after_iff {ts : Tokens} {u : Use} :
    after ts = some u ↔ ts = u.name :: chain u.fields ∧ legal u = true := by
  obtain ⟨name,fields⟩ := u
  cases ts with
  | nil => simp [after]
  | cons a rest =>
    simp only [after,bind,Option.bind_eq_some,suffixes_iff,Option.ite_none_right_eq_some,
      Option.some.injEq,Use.mk.injEq,List.cons.injEq]
    constructor
    · rintro ⟨_,rfl,ok,rfl,rfl⟩; exact ⟨⟨rfl,rfl⟩,ok⟩
    · rintro ⟨⟨rfl,rfl⟩,ok⟩; exact ⟨_,rfl,ok,rfl,rfl⟩

def parseBody (ts : Tokens) : Option Use :=
  if ts.take start.length = start then after (ts.drop start.length) else none

theorem parseBody_iff {ts : Tokens} {u : Use} :
    parseBody ts = some u ↔ ts = body u ∧ legal u = true := by
  rw [parseBody,Option.ite_none_right_eq_some,after_iff]
  constructor
  · rintro ⟨eq,tail,ok⟩
    exact ⟨by simpa only [body,eq,tail] using (List.take_append_drop start.length ts).symm,ok⟩
  · rintro ⟨rfl,ok⟩; simp [body,ok]

def Program (raw : Bytes) (u : Use) :=
  ClientTokens raw (body u) ∧ legal u = true

def parse (bs : Bytes) := (client bs).bind parseBody

theorem parse_iff {bs : Bytes} {u : Use} : parse bs = some u ↔ Program bs u := by
  simp only [parse,Program,Option.bind_eq_some,parseBody_iff,client_iff]
  exact ⟨fun ⟨_,h,eq,ok⟩ => ⟨eq ▸ h,ok⟩,fun ⟨h,ok⟩ => ⟨_,h,rfl,ok⟩⟩

theorem Program.unique {bs : Bytes} {u v : Use} (a : Program bs u) (b : Program bs v) :
    u = v := Option.some.inj ((parse_iff.mpr a).symm.trans (parse_iff.mpr b))

end AbiLean.HeaderClient
