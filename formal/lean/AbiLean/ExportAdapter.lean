/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordSource
import AbiLean.HeaderPrint
import AbiLean.DsoLoad

/-!
# The four textual adapters for a versioned data export

The logical client reads pair.inner.x. The generated reader spells the
same expression without the extra spaces. The types and the complete
initializer of the logical header are copied byte for byte, with the
linkage changed and the final empty LOCAL macro removed.

This is a correspondence of byte templates. The header grammar and
object layout are checked separately by RecordSource. No compiler
behavior, object emission or successful linkage follows from these
equalities alone.
-/
namespace AbiLean.ExportAdapter
open DsoLoad (Bytes)
open HeaderPrint (bytes)

structure Files where
  decl : Bytes
  definition : Bytes
  reader : Bytes
  script : Bytes
  deriving Repr, DecidableEq

/-- A split at the earliest byte occurrence of a nonempty delimiter. -/
inductive First (sep : Bytes) : Bytes → Bytes → Bytes → Prop where
  | here {ys} : First sep (sep ++ ys) [] ys
  | later {b raw xs ys} (skip : ∀ tail, b :: raw ≠ sep ++ tail)
      (rest : First sep raw xs ys) : First sep (b :: raw) (b :: xs) ys

def cut (sep : Bytes) : Bytes → Option (Bytes × Bytes)
  | [] => none
  | b :: raw =>
    if (b :: raw).take sep.length = sep then some ([],(b :: raw).drop sep.length)
    else (cut sep raw).map fun p => (b :: p.1,p.2)

variable {sep raw xs ys : Bytes}

theorem First.join (h : First sep raw xs ys) : raw = xs ++ (sep ++ ys) := by
  induction h with
  | here => rfl
  | later _ _ ih => rw [List.cons_append,← ih]

private theorem skip_iff : raw.take sep.length ≠ sep ↔ ∀ tail, raw ≠ sep ++ tail := by
  constructor
  · rintro miss t rfl
    exact miss (List.take_left ..)
  · intro miss hit
    have eq := List.take_append_drop sep.length raw
    rw [hit] at eq
    exact miss _ eq.symm

theorem cut_iff (nonempty : sep ≠ []) :
    cut sep raw = some (xs,ys) ↔ First sep raw xs ys := by
  constructor
  · intro h
    induction raw generalizing xs with
    | nil => contradiction
    | cons b rest ih =>
      rw [cut] at h
      split at h
      · rename_i hit
        cases h
        have eq := List.take_append_drop sep.length (b :: rest)
        rw [hit] at eq
        have ok := First.here (sep := sep) (ys := (b :: rest).drop sep.length)
        rwa [eq] at ok
      · rename_i skip
        obtain ⟨⟨u,v⟩,sub,eq⟩ := Option.map_eq_some'.mp h
        cases eq
        exact .later (skip_iff.mp skip) (ih sub)
  · intro h
    induction h with
    | @here ys =>
      cases sep with
      | nil => contradiction
      | cons b rest =>
        rw [List.cons_append,cut]
        have take := List.take_left (b :: rest) ys
        have drop := List.drop_left (b :: rest) ys
        rw [List.cons_append] at take drop
        rw [if_pos take,drop]
    | later miss _ ih =>
      rw [cut,if_neg (skip_iff.mpr miss),ih]
      rfl

theorem absent_iff (nonempty : sep ≠ []) :
    cut sep raw = none ↔ ∀ left right, raw ≠ left ++ (sep ++ right) := by
  constructor
  · intro h left right eq
    subst raw
    induction left with
    | nil =>
      have hit := (cut_iff nonempty).mpr (First.here (sep := sep) (ys := right))
      rw [List.nil_append,hit] at h
      contradiction
    | cons b left ih =>
      rw [List.cons_append,cut] at h
      split at h
      · contradiction
      · cases q : cut sep (left ++ (sep ++ right)) with
        | none => exact ih q
        | some => rw [q] at h; contradiction
  · intro absent
    cases h : cut sep raw with
    | none => rfl
    | some t =>
      obtain ⟨l,r⟩ := t
      exact (absent l r ((cut_iff nonempty).mp h).join).elim

def qualifier := bytes "static const "
def marker := bytes "#define LOCAL\n"

/-- Exactly one qualifier, at the beginning of a line. The first
LOCAL directive after the qualifier occupies the entire last line. -/
def Split (raw types init : Bytes) : Prop :=
  First qualifier raw types (init ++ marker) ∧
  (∀ a b, init ++ marker ≠ a ++ (qualifier ++ b)) ∧
  First marker (init ++ marker) init [] ∧
  types.getLast? = some 10 ∧ init.getLast? = some 10

def parts (raw : Bytes) : Option (Bytes × Bytes) := do
  let (types,rest) ← cut qualifier raw
  let (init,suffix) ← cut marker rest
  if suffix = [] ∧ cut qualifier rest = none ∧
     types.getLast? = some 10 ∧ init.getLast? = some 10 then some (types,init) else none

variable {types init : Bytes}

theorem parts_iff : parts raw = some (types,init) ↔ Split raw types init := by
  have qs : qualifier ≠ [] := by decide +kernel
  have ms : marker ≠ [] := by decide +kernel
  constructor
  · intro h
    obtain ⟨⟨ts,rest⟩,a,next⟩ := Option.bind_eq_some.mp h
    obtain ⟨⟨xs,last⟩,b,ok⟩ := Option.bind_eq_some.mp next
    dsimp only at ok
    split at ok
    · cases ok
      rename_i yes
      obtain ⟨rfl,clear,end1,end2⟩ := yes
      have second := (cut_iff ms).mp b
      have join := second.join
      rw [List.append_nil] at join
      subst rest
      exact ⟨(cut_iff qs).mp a,(absent_iff qs).mp clear,second,end1,end2⟩
    · contradiction
  · rintro ⟨a,clear,b,end1,end2⟩
    simp only [parts,bind,Option.bind,(cut_iff qs).mpr a,(cut_iff ms).mpr b,
      (absent_iff qs).mpr clear,end1,end2,if_true,and_self]

theorem Split.unique {other body : Bytes} (left : Split raw types init)
    (right : Split raw other body) : types = other ∧ init = body :=
  Prod.mk.inj (Option.some.inj ((parts_iff.mpr left).symm.trans (parts_iff.mpr right)))

def logical := bytes "#include \"config.h\"\nint main ( void ) { LOCAL return pair . inner . x ; } \n"
def use : SourceProjection.Use := ⟨"pair",["inner","x"]⟩

abbrev Parameters (name version : Bytes) : Prop :=
  (name = bytes "pair" ∨ name = bytes "lost") ∧
  (version = bytes "TAG_1.0" ∨ version = bytes "TAG_2.0")

def declaration (name : Bytes) : Bytes :=
  bytes "extern const struct Pair pair" ++
  (if name = bytes "lost" then bytes " __asm__(\"lost\")" else []) ++ bytes ";\n"

def opening := bytes "#include \"decl.h\"\nconst "

def reader : Bytes :=
  bytes "#include \"decl.h\"\n#ifdef __cplusplus\nextern \"C\"\n#endif\n" ++
  bytes "int read_pair(void) { return pair.inner.x; }\n"

def script (name version : Bytes) : Bytes :=
  version ++ bytes " { global: " ++ name ++ bytes "; local: *; };\n"

def render (types init name version : Bytes) : Files :=
  ⟨types ++ declaration name,opening ++ init,reader,script name version⟩

def Corresponds (client header name version : Bytes) (f : Files) : Prop :=
  client = logical ∧ Parameters name version ∧
  ∃ types init, Split header types init ∧ f = render types init name version

def adapt (client header name version : Bytes) : Option Files := do
  let (types,init) ← parts header
  if client = logical ∧ Parameters name version then some (render types init name version)
  else none

def check (client header name version : Bytes) (f : Files) : Bool :=
  decide (adapt client header name version = some f)

variable {client header name version : Bytes} {f : Files}

theorem adapt_iff : adapt client header name version = some f ↔
    Corresponds client header name version f := by
  constructor
  · intro ok
    obtain ⟨⟨ts,init⟩,a,b⟩ := Option.bind_eq_some.mp ok
    dsimp only at b
    split at b
    · rename_i h
      exact ⟨h.1,h.2,_,_,parts_iff.mp a,(Option.some.inj b).symm⟩
    · contradiction
  · rintro ⟨rfl,p,types,init,s,rfl⟩
    simp only [adapt,bind,Option.bind,parts_iff.mpr s]
    rw [if_pos ⟨trivial,p⟩]

theorem check_iff : check client header name version f = true ↔
    Corresponds client header name version f := by
  rw [check,decide_eq_true_eq,adapt_iff]

theorem Corresponds.unique {g : Files} (a : Corresponds client header name version f)
    (b : Corresponds client header name version g) : f = g :=
  Option.some.inj ((adapt_iff.mpr a).symm.trans (adapt_iff.mpr b))

/-- Remove the declaration suffix and the definition prefix. The
remaining two pieces reconstruct every byte of the logical header. -/
def reconstruct (name : Bytes) (f : Files) : Bytes :=
  f.decl.take (f.decl.length - (declaration name).length) ++
    (qualifier ++ (f.definition.drop opening.length ++ marker))

theorem Corresponds.reconstructs (ok : Corresponds client header name version f) :
    reconstruct name f = header := by
  obtain ⟨_,_,ts,init,s,rfl⟩ := ok
  simp only [reconstruct,render,List.length_append,Nat.add_sub_cancel,List.take_left,List.drop_left]
  exact s.1.join.symm

theorem logical_ok : HeaderClient.Program logical use := by
  rw [show logical = HeaderPrint.render use by decide +kernel]
  exact HeaderPrint.program (by decide +kernel)

theorem Corresponds.program (ok : Corresponds client header name version f) :
    HeaderClient.Program client use := ok.1.symm ▸ logical_ok

theorem Corresponds.templates (ok : Corresponds client header name version f) :
    ∃ ts init, Split header ts init ∧ f.decl = ts ++ declaration name ∧
      f.definition = opening ++ init ∧ f.reader = reader ∧ f.script = script name version := by
  obtain ⟨_,_,ts,init,s,rfl⟩ := ok
  exact ⟨ts,init,s,rfl,rfl,rfl,rfl⟩

theorem Corresponds.source {r : RecordSource.Row}
    (ok : Corresponds client header name version f)
    (src : RecordSource.Source client header r) :
    ∃ e, HeaderRaw.File (reconstruct name f) e ∧ HeaderRaw.Returns e use r.value := by
  obtain ⟨u,e,prog,typed,ret⟩ := src.input
  rw [ok.reconstructs,← HeaderClient.Program.unique prog ok.program]
  exact ⟨e,typed,ret⟩

/-- Spell the exact object and field names of the parsed logical client
in the C/C++ reader template. -/
def readerFor (u : SourceProjection.Use) : Bytes :=
  bytes "#include \"decl.h\"\n#ifdef __cplusplus\nextern \"C\"\n#endif\n" ++
  bytes "int read_pair(void) { return " ++ bytes u.name ++
  u.fields.flatMap (fun field => bytes "." ++ bytes field) ++ bytes "; }\n"

theorem Corresponds.same_path {u : SourceProjection.Use}
    (ok : Corresponds client header name version f) (prog : HeaderClient.Program client u) :
    f.reader = readerFor u := by
  have fixed := HeaderClient.Program.unique prog ok.program
  obtain ⟨_,_,_,_,_,eq,_⟩ := ok.templates
  rw [fixed,eq]
  decide +kernel

/-- All admitted symbol and version spellings have fixed lengths. -/
def keyOf (text : Bytes) : Bytes × Bytes :=
  ((text.drop (bytes "TAG_1.0 { global: ").length).take (bytes "pair").length,
    text.take (bytes "TAG_1.0").length)

theorem Corresponds.key (ok : Corresponds client header name version f) :
    keyOf f.script = (name,version) := by
  obtain ⟨_,_,_,_,_,_,eq⟩ := ok.templates
  rw [eq]
  rcases ok.2.1 with ⟨rfl|rfl,rfl|rfl⟩ <;> decide +kernel

theorem Corresponds.injective {c h symbol ver : Bytes}
    (a : Corresponds client header name version f) (b : Corresponds c h symbol ver f) :
    client = c ∧ header = h ∧ name = symbol ∧ version = ver := by
  obtain ⟨rfl,rfl⟩ := Prod.mk.inj (a.key.symm.trans b.key)
  exact ⟨a.1.trans b.1.symm,a.reconstructs.symm.trans b.reconstructs,rfl,rfl⟩

end AbiLean.ExportAdapter
