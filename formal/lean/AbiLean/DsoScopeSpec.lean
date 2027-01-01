/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScope
import AbiLean.DsoImageSpec
import AbiLean.DsoTableSpec

/-!
# An independent relation from file contents to the binding

The specification uses headers, segment contents, dynamic table constraints
and two prefix factorizations. It does not use the verdict, the search
algorithm, successful parses, or any facts about the eventual return value.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoTables DsoCall
open DsoProjection (offer request words offer_iff request_iff)

def Client (app : Bytes) (c : Image) (n : Need) : Prop :=
  DsoImageSpec.Layout app true c ∧ DsoTableSpec.ImportSpec c n ∧
  n.got % 8 = 0 ∧
  ∃ raw, ElfLoad.window c.rw n.got 8 = some raw ∧ littleEndian raw = 0

def File (raw : Bytes) (d : Object) : Prop :=
  d.raw = raw ∧ DsoImageSpec.Layout raw false d.image ∧ DsoTableSpec.ExportSpec d.image d.sym

/-- The scope is a list of full images, not a list of claimed symbols.
Check every loaded file, even when an earlier one supplies the symbol. -/
inductive Loaded (n : Need) : List Bytes → List Object → Prop
  | nil : Loaded n [] []
  | cons {raw xs d ds} (valid : File raw d) (separate : d.sym.library ≠ n.library)
      (rest : Loaded n xs ds) : Loaded n (raw :: xs) (d :: ds)

def Candidate (n : Need) (entries : List Entry) (d : Object) : Prop :=
  ∃ f, First (fileMatch n) entries f ∧ File f.2 d ∧ d.sym.library = n.library

/-- The dependency must define the required version. The object supplying
the symbol may be earlier in the list and have a different SONAME. -/
inductive Search (c : Image) (n : Need) (ds : List Object) (entries : List Entry) : Link → Prop
  | absent (miss : ∀ f ∈ entries, ¬ fileMatch n f) : Search c n ds entries .absent
  | version {d} (hit : Candidate n entries d) (bad : d.sym.version ≠ n.version) :
      Search c n ds entries .version
  | symbol {d} (hit : Candidate n entries d) (versionOK : d.sym.version = n.version)
      (miss : ∀ w ∈ ds ++ [d], ¬ exports n w) : Search c n ds entries .symbol
  | bound {d w} (hit : Candidate n entries d) (versionOK : d.sym.version = n.version)
      (winner : First (exports n) (ds ++ [d]) w) : Search c n ds entries (.bound c n w)

def Resolution (app : Bytes) (s : Scope) (r : Link) : Prop :=
  ∃ c n ds, Client app c n ∧ Loaded n s.earlier ds ∧ Search c n ds s.entries r

variable {app raw : Bytes} {s : Scope} {c : Image} {n : Need} {d w : Object}
  {xs : List Bytes} {ds : List Object} {entries : List Entry} {r : Link}

theorem request_spec : request app = some (c,n) ↔ Client app c n := by
  rw [request_iff,DsoImageSpec.parse_iff,DsoTableSpec.need_iff]
  unfold Client words
  by_cases align : n.got % 8 = 0 <;> simp [align,Option.map_eq_some]

theorem decode_spec : decode raw = some d ↔ File raw d := by
  constructor
  · intro h
    unfold decode at h
    cases eq : offer raw with
    | none => simp [eq] at h
    | some pair =>
      rw [eq] at h
      cases h
      obtain ⟨p,q⟩ := (offer_iff _ _ _).mp eq
      exact ⟨rfl,DsoImageSpec.parse_iff.mp p,DsoTableSpec.provide_iff.mp q⟩
  · rintro ⟨rfl,p,q⟩
    rw [decode,(offer_iff _ _ _).mpr
      ⟨DsoImageSpec.parse_iff.mpr p,DsoTableSpec.provide_iff.mpr q⟩]
    rfl

theorem globals_iff : globals n xs = some ds ↔ Loaded n xs ds := by
  constructor
  · induction xs generalizing ds with
    | nil =>
      intro h
      cases h
      exact .nil
    | cons a xs ih =>
      rw [globals]
      intro h
      obtain ⟨x,hx,rest⟩ := Option.bind_eq_some.mp h
      by_cases sep : x.sym.library ≠ n.library
      · simp [guard,sep,Option.bind_eq_some] at rest
        obtain ⟨tail,ok,rfl⟩ := rest
        exact .cons (decode_spec.mp hx) sep (ih ok)
      · simp [guard,Alternative.failure,sep] at rest
  · intro h
    induction h with
    | nil => rfl
    | cons valid sep rest ih =>
      simp [globals,decode_spec.mpr valid,sep,guard,ih]

theorem Loaded.member (h : Loaded n xs ds) (hw : w ∈ ds) :
    w.raw ∈ xs ∧ File w.raw w := by
  induction h with
  | nil => cases hw
  | cons valid _ _ ih =>
    rcases List.mem_cons.mp hw with rfl | tail
    · rw [valid.1]
      exact ⟨List.mem_cons_self _ _,valid⟩
    · obtain ⟨mem,file⟩ := ih tail
      exact ⟨List.mem_cons_of_mem _ mem,file⟩

theorem load_iff : load c n ds entries = some r ↔ Search c n ds entries r := by
  constructor
  · intro h
    unfold load at h
    cases found : pick (fileMatch n) entries with
    | none =>
      rw [found] at h
      cases h
      exact .absent ((pick_none _ _).mp found)
    | some f =>
      rw [found] at h
      obtain ⟨d,valid,rest⟩ := Option.bind_eq_some.mp h
      by_cases same : d.sym.library = n.library
      · have hit : Candidate n entries d :=
          ⟨_,(pick_some _ _ _).mp found,decode_spec.mp valid,same⟩
        by_cases ver : d.sym.version = n.version
        · simp [guard,same,ver] at rest
          subst r
          unfold bindSymbol
          cases win : pick (exports n) (ds ++ [d]) with
          | none => exact .symbol hit ver ((pick_none _ _).mp win)
          | some w => exact .bound hit ver ((pick_some _ _ _).mp win)
        · simp [guard,same,ver] at rest
          subst r
          exact .version hit ver
      · simp [guard,Alternative.failure,same] at rest
  · intro h
    cases h with
    | absent miss => simp [load,(pick_none _ _).mpr miss]
    | version hit bad =>
      obtain ⟨f,first,file,same⟩ := hit
      simp [load,(pick_some _ _ _).mpr first,decode_spec.mpr file,guard,same,bad]
    | symbol hit ver miss =>
      obtain ⟨f,first,file,same⟩ := hit
      simp [load,(pick_some _ _ _).mpr first,decode_spec.mpr file,guard,same,ver,
        bindSymbol,(pick_none _ _).mpr miss]
    | bound hit ver winner =>
      obtain ⟨f,first,file,same⟩ := hit
      simp [load,(pick_some _ _ _).mpr first,decode_spec.mpr file,guard,same,ver,
        bindSymbol,(pick_some _ _ _).mpr winner]

theorem link_iff : link app s = some r ↔ Resolution app s r := by
  simp only [link,bind,Option.bind_eq_some,Prod.exists,request_spec,globals_iff,load_iff]
  constructor
  · rintro ⟨c,n,client,ds,loaded,h⟩
    exact ⟨c,n,ds,client,loaded,h⟩
  · rintro ⟨c,n,ds,client,loaded,h⟩
    exact ⟨c,n,client,ds,loaded,h⟩

theorem Resolution.unique {t : Link} (a : Resolution app s r) (b : Resolution app s t) : r = t :=
  Option.some.inj ((link_iff.mpr a).symm.trans (link_iff.mpr b))

/-- The selected code belongs to a genuine input file. The earlier
objects are not admitted as anonymous metadata or trusted summaries. -/
theorem Resolution.source (h : Resolution app s (.bound c n w)) :
    Client app c n ∧ File w.raw w ∧ exports n w ∧
    (w.raw ∈ s.earlier ∨ (n.library,w.raw) ∈ s.entries) := by
  obtain ⟨_,_,ds,client,loaded,search⟩ := h
  cases search with
  | @bound d _ hit _ winner =>
    have mem := First.member _ winner
    obtain ⟨_,_,_,_,matched⟩ := winner
    refine ⟨client,?_,matched,?_⟩
    · rcases List.mem_append.mp mem with early | last
      · exact (loaded.member early).2
      · obtain ⟨f,_,file,_⟩ := hit
        have eq := List.mem_singleton.mp last
        subst w
        rw [file.1]
        exact file
    · rcases List.mem_append.mp mem with early | last
      · exact .inl (loaded.member early).1
      · obtain ⟨⟨name,raw⟩,first,file,_⟩ := hit
        have member := First.member _ first
        obtain ⟨_,_,_,_,eq⟩ := first
        have filename : name = n.library := eq
        have selected := List.mem_singleton.mp last
        subst w
        rw [file.1,← filename]
        exact .inr member

end AbiLean.DsoScope
