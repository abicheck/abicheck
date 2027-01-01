/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LivePlan

/-!
# Eager relocation of one freshly opened PIC reader

The inputs are two ET_DYN readers and one shared, dependency-free provider.
Each opening sees the reader's local group, with no interposition. A reader
has one GLOB_DAT and a version need. Only the first opening of the provider
processes its two RELATIVE records. The caller supplies that lifetime fact
and the load biases. Effects record ordered writes before a possible error.
They say nothing about rollback, unload, or the persistence of a mapping.
-/
namespace AbiLean.TimedLookup
open GnuImage (Raw Image)
open DsoLoad (Bytes)
open NeededBinding (Definition Target Key matchesKey scope HasSymbol)
open DsoScope (pick First)
open DataPlan (Patch)
open RelayTables (Relay)

structure Inputs where
  left : Image
  right : Image
  a : Relay
  b : Relay
  d : AliasTables.Owner
  deriving DecidableEq, Repr

def reader (i : Inputs) (right : Bool) := if right then i.b else i.a
def image (i : Inputs) (right : Bool) := if right then i.right else i.left
def object (i : Inputs) (right : Bool) := if right then i.d.peer else i.d.slot

private def ascii (s : String) : Bytes := s.toList.map (fun c => c.toNat.toUInt8)
def ownerName := ascii "libshared.so.1"
def version := ascii "TAG_1.0"
def library (right : Bool) := if right then ascii "libright.so.1" else ascii "libleft.so.1"
def function (right : Bool) := if right then ascii "read_b" else ascii "read_a"
def symbol (right : Bool) := if right then ascii "peer" else ascii "slot"

def Fixed (img : Image) (r : Relay) (right : Bool) : Prop :=
  r.lib.name = library right ∧ r.requirement.owner = ownerName ∧
  r.requirement.version = version ∧ r.request.key.name = symbol right ∧
  r.request.got = 8184 ∧ RelayFiles.ImageBounds img 0 ∧
  ∀ s ∈ r.lib.symbols, s.key = ⟨function right,version⟩ ∧
    DataCPU.Left img s.value s.size r.request.got

instance (img r right) : Decidable (Fixed img r right) := by
  unfold Fixed DataCPU.Left
  infer_instance

/-- Admit missing names or a different version. An export for the opposite
slot would change which address wins and belongs to a different profile. -/
def Layout (d : AliasTables.Owner) : Prop :=
  d.lib.name = ownerName ∧ d.p = 12284 ∧ (d.q = 12284 ∨ d.q = 12288) ∧
  d.slot.key.name ≠ symbol true ∧ d.peer.key.name ≠ symbol false ∧
  ∃ s ∈ d.img.loads, s.flags = 6 ∧ s.va = s.offset + 4096 ∧
    s.va ≤ 8192 ∧ 12292 ≤ s.va + s.filesz

instance (d) : Decidable (Layout d) := by unfold Layout; infer_instance

def Admitted (l r o : Raw) (i : Inputs) : Prop :=
  GnuImage.Profile l false i.left ∧ DataTables.Reader i.left i.a ∧
  GnuImage.Profile r false i.right ∧ DataTables.Reader i.right i.b ∧
  PageImage.Profile o i.d.img ∧ AliasTables.Provider i.d ∧
  Fixed i.left i.a false ∧ Fixed i.right i.b true ∧ Layout i.d

def parse (l r o : Raw) : Option Inputs := do
  let left ← GnuImage.parse l false
  let a ← DataTables.readerData left
  let right ← GnuImage.parse r false
  let b ← DataTables.readerData right
  let provider ← PageImage.parse o
  let d ← AliasTables.ownerData provider
  if Fixed left a false ∧ Fixed right b true ∧ Layout d then some ⟨left,right,a,b,d⟩
  else none

variable {l r o : Raw} {i : Inputs}

theorem parse_iff : parse l r o = some i ↔ Admitted l r o i := by
  constructor
  · intro ok
    obtain ⟨left,pl,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨a,ra,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨right,pr,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨b,rb,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨img,po,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨d,rd,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨valid,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    obtain ⟨rfl,provider⟩ := (AliasTables.owner_iff _ _).mp rd
    exact ⟨(GnuImage.parse_iff _ _ _).mp pl,(DataTables.reader_iff _ _).mp ra,
      (GnuImage.parse_iff _ _ _).mp pr,(DataTables.reader_iff _ _).mp rb,
      (PageImage.parse_iff _ _).mp po,provider,valid⟩
  · rintro ⟨pl,ra,pr,rb,po,provider,valid⟩
    simp only [parse,bind,(GnuImage.parse_iff _ _ _).mpr pl,(DataTables.reader_iff _ _).mpr ra,
      (GnuImage.parse_iff _ _ _).mpr pr,(DataTables.reader_iff _ _).mpr rb,
      (PageImage.parse_iff _ _).mpr po,(AliasTables.owner_iff _ _).mpr ⟨rfl,provider⟩,
      Option.some_bind,if_pos valid]

theorem Admitted.unique {j : Inputs} (ok : Admitted l r o i) (ok' : Admitted l r o j) :
    i = j := Option.some.inj ((parse_iff.mpr ok).symm.trans (parse_iff.mpr ok'))

theorem Admitted.provider (ok : Admitted l r o i) : AliasTables.Provider i.d :=
  ok.2.2.2.2.2.1

theorem Admitted.layout (ok : Admitted l r o i) : Layout i.d :=
  ok.2.2.2.2.2.2.2.2

theorem Admitted.addends (ok : Admitted l r o i) : i.d.p = 12284 ∧ (i.d.q = 12284 ∨ i.d.q = 12288) :=
  ⟨ok.layout.2.1,ok.layout.2.2.1⟩

/-- Both operands are initialized file bytes in the unique covering load.
The page-image profile separates all PT_LOAD memory ranges, including BSS. -/
theorem Admitted.byte (ok : Admitted l r o i) (j : Nat) (lt : j < 8) :
    PageImage.byte i.d.img (12284+j) = o[8188+j]? := by
  have profile := ok.2.2.2.2.1
  obtain ⟨s,mem,_,delta,lo,hi⟩ := ok.layout.2.2.2.2.2
  have lim := (profile.limits mem).2
  have raw : i.d.img.raw = o := by
    obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := profile
    exact eq
  rw [← raw,Array.getElem?_eq_getElem (show 8188+j < i.d.img.raw.size by omega)]
  apply profile.byte_iff.mpr
  refine ⟨s,mem,.inl ⟨by omega,by omega,?_⟩⟩
  rw [show GnuImage.offsetOf s (12284+j) = 8188+j by unfold GnuImage.offsetOf; omega]
  exact Array.getElem?_eq_getElem (by omega)

theorem Admitted.tables (ok : Admitted l r o i) (right : Bool) :
    DataTables.Reader (image i right) (reader i right) := by
  cases right
  · exact ok.2.1
  · exact ok.2.2.2.1

theorem Admitted.fixed (ok : Admitted l r o i) (right : Bool) :
    Fixed (image i right) (reader i right) right := by
  cases right
  · exact ok.2.2.2.2.2.2.1
  · exact ok.2.2.2.2.2.2.2.1

theorem Admitted.code (ok : Admitted l r o i) (right : Bool) :
    ∃ s, (reader i right).lib.symbols = [s] ∧ s.key = ⟨function right,version⟩ ∧
      DataCPU.Left (image i right) s.value s.size 8184 := by
  obtain ⟨s,syms,_⟩ := (ok.tables right).single
  obtain ⟨_,_,_,_,got,_,code⟩ := ok.fixed right
  rw [← got]
  exact ⟨s,syms,code _ (by simp [syms])⟩

inductive Status where
  | version
  | symbol
  | ready
  deriving Repr, DecidableEq

def targets (i : Inputs) (right : Bool) := scope [(reader i right).lib,i.d.lib]

def winner (i : Inputs) (right : Bool) :=
  pick (matchesKey (reader i right).request) (targets i right)

def lookup (i : Inputs) (right : Bool) : Status :=
  if (reader i right).requirement.version ∉ i.d.lib.versions then .version
  else if (winner i right).isSome then .ready else .symbol

/-- The target and GOT addresses come from the decoded symbol and relocation. -/
def effects (i : Inputs) (right loaded : Bool) (readerBias ownerBias : Nat) : List Patch :=
  if (reader i right).requirement.version ∉ i.d.lib.versions then []
  else
    let writes := if loaded then [] else LivePlan.relative i.d ownerBias
    match winner i right with
    | none => writes
    | some t => writes ++ [⟨readerBias+(reader i right).request.got,ownerBias+t.sym.value⟩]

def inspect (l r o : Raw) (right loaded : Bool) (readerBias ownerBias : Nat) :
    Option (Status × List Patch) :=
  (parse l r o).map fun i => (lookup i right,effects i right loaded readerBias ownerBias)

def relative (ownerBias q : Nat) : List Patch :=
  [⟨ownerBias+8192,ownerBias+12284⟩,⟨ownerBias+8200,ownerBias+q⟩]

def glob (right : Bool) (readerBias ownerBias : Nat) : Patch :=
  ⟨readerBias+8184,ownerBias+(if right then 8200 else 8192)⟩

def canonical (status : Status) (right loaded : Bool) (readerBias ownerBias q : Nat) : List Patch :=
  let writes := if loaded then [] else relative ownerBias q
  match status with
  | .version => []
  | .symbol => writes
  | .ready => writes ++ [glob right readerBias ownerBias]

theorem Admitted.relative_iff (ok : Admitted l r o i) (bias : Nat) (ps : List Patch) :
    OwnerInstall.Relative i.d bias ps ↔ ps = relative bias i.d.q := by
  rw [OwnerInstall.relative_iff ok.provider,relative,ok.addends.1]

theorem Admitted.target (ok : Admitted l r o i) (right : Bool) :
    winner i right = if (object i right).key = (reader i right).request.key then
      some ⟨i.d.lib.name,object i right⟩ else none := by
  obtain ⟨s,syms,key,_⟩ := ok.code right
  have own : s.key ≠ (reader i right).request.key := by
    intro eq
    have bad := congrArg Key.name eq
    rw [key,(ok.fixed right).2.2.2.1] at bad
    exact (show function right ≠ symbol right by cases right <;> decide +kernel) bad
  have other : (object i (!right)).key ≠ (reader i right).request.key := by
    intro eq
    have bad := congrArg Key.name eq
    rw [(ok.fixed right).2.2.2.1] at bad
    cases right
    · exact ok.layout.2.2.2.2.1 bad
    · exact ok.layout.2.2.2.1 bad
  simp only [winner,targets,scope,List.flatMap_cons,List.flatMap_nil,syms,
    ok.provider.exports.2.1,List.map_cons,List.map_nil,List.cons_append,List.nil_append,
    pick,matchesKey,if_neg own]
  cases right
  · change i.d.peer.key ≠ _ at other
    rw [if_neg other]
    rfl
  · change i.d.slot.key ≠ _ at other
    rw [if_neg other]
    rfl

theorem effects_eq (ok : Admitted l r o i) (right loaded : Bool)
    (readerBias ownerBias : Nat) :
    effects i right loaded readerBias ownerBias =
      canonical (lookup i right) right loaded readerBias ownerBias i.d.q := by
  have rel := (ok.relative_iff ownerBias _).mp (LivePlan.relative_ok ok.provider ownerBias)
  have addr : (object i right).value = if right then 8200 else 8192 := by
    cases right
    · exact ok.provider.slots.1
    · exact ok.provider.slots.2.1
  rw [effects,lookup,rel,ok.target]
  by_cases miss : (reader i right).requirement.version ∉ i.d.lib.versions
  · rw [if_pos miss,if_pos miss]
    rfl
  rw [if_neg miss,if_neg miss]
  by_cases hit : (object i right).key = (reader i right).request.key <;>
    simp [hit,(ok.fixed right).2.2.2.2.1,addr,canonical,glob]


/-- Resolve a refusal to the provider's advertised version or to the
requested name once that version has passed. The version node itself
is a metadata symbol, distinct from both data import names. -/
theorem lookup_eq (ok : Admitted l r o i) (right : Bool) :
    lookup i right =
      if version ≠ i.d.slot.key.version then .version
      else if (object i right).key.name ≠ symbol right then .symbol else .ready := by
  have req : (reader i right).request.key.version = version :=
    (ok.tables right).version_eq.trans (ok.fixed right).2.2.1
  have obj : (object i right).key.version = i.d.slot.key.version := by
    cases right
    · rfl
    · exact ok.provider.exports.2.2.2.1.symm
  rw [lookup,ok.target,(ok.fixed right).2.2.1,ok.provider.exports.2.2.1]
  simp only [List.mem_singleton]
  by_cases bad : version ≠ i.d.slot.key.version
  · rw [if_pos bad,if_pos bad]
  rw [if_neg bad,if_neg bad]
  have key : (object i right).key = (reader i right).request.key ↔
      (object i right).key.name = symbol right := by
    constructor
    · intro eq
      rw [eq,(ok.fixed right).2.2.2.1]
    · intro name
      exact Key.mk.injEq .. |>.mpr ⟨name.trans (ok.fixed right).2.2.2.1.symm,
        obj.trans ((Decidable.of_not_not bad).symm.trans req.symm)⟩
  by_cases name : (object i right).key.name = symbol right <;> simp [key,name]

/-- A prior map suppresses the whole RELATIVE prefix. Otherwise the
raw relocation vector specifies all those writes in its own order. -/
def Initialized (i : Inputs) (loaded : Bool) (bias : Nat) (ps : List Patch) : Prop :=
  if loaded then ps = [] else OwnerInstall.Relative i.d bias ps

inductive Ordered (i : Inputs) (right loaded : Bool) (rb ob : Nat) :
    Status → List Patch → Prop
  | version (bad : (reader i right).requirement.version ∉ i.d.lib.versions) :
      Ordered i right loaded rb ob .version []
  | symbol {pre} (ok : (reader i right).requirement.version ∈ i.d.lib.versions)
      (init : Initialized i loaded ob pre)
      (miss : ¬ HasSymbol (targets i right) (reader i right).request) :
      Ordered i right loaded rb ob .symbol pre
  | ready {pre} {t : Target}
      (ok : (reader i right).requirement.version ∈ i.d.lib.versions)
      (init : Initialized i loaded ob pre)
      (win : First (matchesKey (reader i right).request) (targets i right) t)
      (owner : t.owner = i.d.lib.name) :
      Ordered i right loaded rb ob .ready
        (pre ++ [⟨rb+(reader i right).request.got,ob+t.sym.value⟩])

variable {right loaded : Bool} {rb ob : Nat} {status : Status} {ps : List Patch}

theorem ordered_iff (ok : Admitted l r o i) :
    Ordered i right loaded rb ob status ps ↔
      lookup i right = status ∧ effects i right loaded rb ob = ps := by
  have init (xs : List Patch) : Initialized i loaded ob xs ↔
      xs = (if loaded then [] else LivePlan.relative i.d ob) := by
    rw [Initialized,ok.relative_iff,(ok.relative_iff ob _).mp
      (LivePlan.relative_ok ok.provider ob)]
    split <;> rfl
  have miss : winner i right = none ↔
      ¬ HasSymbol (targets i right) (reader i right).request := by
    simp [winner,DsoScope.pick_none,HasSymbol]
  constructor
  · intro h
    cases h with
    | version bad => simp [lookup,effects,bad]
    | symbol v pre gone =>
      simp [lookup,effects,v,miss.mpr gone,(init _).mp pre]
    | @ready _ t v pre win _ =>
      have eq : winner i right = some t := (DsoScope.pick_some _ _ _).mpr win
      simp [lookup,effects,v,eq,(init _).mp pre]
  · rintro ⟨rfl,rfl⟩
    rw [lookup,effects]
    by_cases ver : (reader i right).requirement.version ∈ i.d.lib.versions
    · rw [if_neg (not_not_intro ver),if_neg (not_not_intro ver)]
      cases hit : winner i right with
      | none => exact .symbol ver ((init _).mpr rfl) (miss.mp hit)
      | some t =>
        refine .ready ver ((init _).mpr rfl) ((DsoScope.pick_some _ _ _).mp hit) ?_
        rw [ok.target] at hit
        split at hit
        · cases hit; rfl
        · contradiction
    · rw [if_pos ver,if_pos ver]
      exact .version ver

theorem inspect_iff : inspect l r o right loaded rb ob = some (status,ps) ↔
    ∃ i, Admitted l r o i ∧ Ordered i right loaded rb ob status ps := by
  simp only [inspect,Option.map_eq_some',Prod.mk.injEq,parse_iff]
  exact exists_congr fun i => and_congr_right fun ok => (ordered_iff ok).symm

theorem unsupported : inspect l r o right loaded rb ob = none ↔
    ¬ ∃ i, Admitted l r o i := by
  simp only [inspect,Option.map_eq_none',← parse_iff]
  cases parse l r o <;> simp

end AbiLean.TimedLookup
