/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderLex
import AbiLean.HeaderSyntax

/-!
# Audited preprocessing and naming restrictions

There is one terminal object-like macro definition. Its expansion
is empty or a declaration in the body of main. The include has a fixed
spelling and is interpreted against exactly the supplied file. No
line splices, extra directives, comments or implicit macro definitions.
-/
namespace AbiLean.HeaderText
open HeaderLex HeaderSyntax

def lower (c : Char) := 'a' ≤ c && c ≤ 'z'
def upper (c : Char) := 'A' ≤ c && c ≤ 'Z'
def digit (c : Char) := '0' ≤ c && c ≤ '9'

def named (initial : Char → Bool) (s : String) :=
  match s.toList with
  | [] => false
  | x :: xs => initial x && xs.all fun c => lower c || upper c || digit c

def reserved : List String :=
  ["alignas","alignof","and","and_eq","asm","auto","bitand","bitor","bool","break",
   "case","catch","char","class","compl","const","constexpr","continue","decltype",
   "default","delete","do","double","dynamic_cast","else","enum","explicit","export",
   "extern","false","float","for","friend","goto","if","inline","int","long","main",
   "mutable","namespace","new","noexcept","not","not_eq","nullptr","operator","or",
   "or_eq","private","protected","public","register","reinterpret_cast","restrict",
   "return","short","signed","sizeof","static","static_assert","static_cast","struct",
   "switch","template","this","thread_local","throw","true","try","typedef","typeid",
   "typename","union","unsigned","using","virtual","void","volatile","while","xor",
   "xor_eq","linux","unix"]

def ordinary (s : String) := named lower s && !reserved.contains s
def tag (s : String) := named upper s && s != "LOCAL"

def tyOK : Ty → Bool
  | .scalar => true
  | .tag s => tag s

def objOK : Option Obj → Bool
  | none => true
  | some o => tyOK o.ty && ordinary o.name

def names (h : Header) :=
  h.defs.all (fun d => tag d.name &&
    d.fields.all (fun v => tyOK v.1 && ordinary v.2)) &&
  objOK h.globalObj && objOK h.localObj

def eraseLines (ts : Tokens) := ts.filter (· != "\n")
def beforeHash (t : String) := t != "#"
def beforeLF (t : String) := t != "\n"
def startsLine (ts : Tokens) := ts = [] ∨ ts.getLast? = some "\n"

instance (ts : Tokens) : Decidable (startsLine ts) := by unfold startsLine; infer_instance

/-- The sole directive is the last physical line, including its final LF. -/
def Frames (ts words : Tokens) :=
  ∃ pre line, Segment beforeHash ts pre ("#" :: line) ∧ startsLine pre ∧
    ∃ body, Segment beforeLF line body ["\n"] ∧
      words = eraseLines pre ++ "#" :: body

def frame (ts : Tokens) : Option Tokens := do
  let d := cut beforeHash ts
  let "#" :: line := d.2 | none
  let b := cut beforeLF line
  if startsLine d.1 ∧ b.2 = ["\n"] then
    some (eraseLines d.1 ++ "#" :: b.1)
  else none

theorem frame_iff {ts words : Tokens} : frame ts = some words ↔ Frames ts words := by
  constructor
  · intro eq
    have seg := cut_ok beforeHash ts
    cases a : cut beforeHash ts with
    | mk pre rest =>
      rw [a] at seg
      cases rest with
      | nil => simp [frame,a] at eq
      | cons t line =>
        by_cases h : t = "#"
        · subst t
          have word := cut_ok beforeLF line
          simp [frame,a] at eq
          obtain ⟨⟨start,finish⟩,rfl⟩ := eq
          rw [finish] at word
          exact ⟨pre,line,seg,start,_,word,rfl⟩
        · simp [frame,a,h] at eq
  · rintro ⟨pre,line,s,start,body,b,rfl⟩
    simp [frame,s.eq,b.eq,start]

/-- The raw file must end in LF. The lexer discards horizontal space,
so a terminal LF token alone cannot rule out an unterminated last line. -/
def HeaderTokens (bs : Bytes) (words : Tokens) :=
  bs.getLast? = some 10 ∧ ∃ ts, Lexed bs ts ∧ Frames ts words

def header (bs : Bytes) :=
  if bs.getLast? = some 10 then (tokens bs).bind frame else none

theorem header_iff {bs words} : header bs = some words ↔ HeaderTokens bs words := by
  simp only [header,Option.ite_none_right_eq_some,Option.bind_eq_some,
    HeaderTokens,tokens_iff,frame_iff]

theorem missing_lf {bs : Bytes} (h : bs.getLast? ≠ some 10) : header bs = none := by
  simp [header,h]

def includeLine : Bytes := "#include \"config.h\"\n".toList.map (·.toNat.toUInt8)

def skip (pre : Bytes) (bs : Bytes) :=
  if bs.take pre.length = pre then some (bs.drop pre.length) else none

theorem skip_iff {pre bs rest : Bytes} : skip pre bs = some rest ↔ bs = pre ++ rest := by
  constructor
  · simp only [skip,Option.ite_none_right_eq_some,Option.some.injEq]
    rintro ⟨head,rfl⟩
    simpa only [head] using (List.take_append_drop pre.length bs).symm
  · rintro rfl
    simp [skip]

def ClientTokens (bs : Bytes) (words : Tokens) :=
  ∃ rest, bs = includeLine ++ rest ∧ rest.getLast? = some 10 ∧
    ∃ ts, Lexed rest ts ∧ eraseLines ts = words

def client (bs : Bytes) : Option Tokens := do
  let rest ← skip includeLine bs
  if rest.getLast? = some 10 then (tokens rest).map eraseLines else none

theorem client_iff {bs words} : client bs = some words ↔ ClientTokens bs words := by
  simp only [client,ClientTokens,bind,Option.bind_eq_some,skip_iff,
    Option.ite_none_right_eq_some,Option.map_eq_some',tokens_iff]

end AbiLean.HeaderText
