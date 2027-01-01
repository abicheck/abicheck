/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderSyntax

/-!
# Exact positional initialization in the direct-read header fragment

Each record may contain ordinary ints and previously defined records.
Both objects, when present, follow all type definitions. The local
binding precedes the file binding in the lexical environment. Every
record initializer has one explicit brace level and exactly one
initializer per field. An int uses a nonnegative int literal directly.

These rules delimit a fragment. For instance, omitted trailing fields
may be legal in C and C++ but have no derivation here. Identifier and
preprocessor restrictions belong to the separate source grammar.
-/
namespace AbiLean.HeaderElab
open HeaderSyntax
open SourceProjection (Env Value)

def Known (prior : List Record) : Ty → Prop
  | .scalar => True
  | .tag name => name ∈ prior.map Record.name

instance (prior t) : Decidable (Known prior t) := by
  cases t <;> unfold Known <;> infer_instance

def RecordOK (prior : List Record) (d : Record) : Prop :=
  d.fields ≠ [] ∧ (d.fields.map Prod.snd).Nodup ∧
    ∀ f ∈ d.fields, Known prior f.1

instance (prior d) : Decidable (RecordOK prior d) := by
  unfold RecordOK
  infer_instance

def checkDefs (prior : List Record) : List Record → Bool
  | [] => true
  | d :: ds => decide (RecordOK prior d) && checkDefs (prior ++ [d]) ds

def tag (ds : List Record) (name : String) :=
  ds.find? fun d => d.name == name

mutual
  def initValue (ds : List Record) (ty : Ty) (x : Init) : Option Value :=
    match ty,x with
    | .scalar,.num n =>
      if n ≤ 2147483647 then some (.integer (Int.ofNat n)) else none
    | .tag name,.brace xs => do
      let d ← tag ds name
      let env ← initFields ds d.fields xs
      return .record env
    | _,_ => none
  termination_by structural x

  def initFields (ds : List Record) (fs : List Field) (xs : List Init) : Option Env :=
    match fs,xs with
    | [],[] => some []
    | f :: rest,x :: tail => do
      let v ← initValue ds f.1 x
      let env ← initFields ds rest tail
      return (f.2,v) :: env
    | _,_ => none
  termination_by structural xs
end

def scope (ds : List Record) : Option Obj → Option Env
  | none => some []
  | some o => (initValue ds o.ty o.init).map fun v => [(o.name,v)]

def elabHeader (h : Header) : Option Env := do
  if (h.defs.map Record.name).Nodup ∧ checkDefs [] h.defs = true then
    let outer ← scope h.defs h.globalObj
    let inner ← scope h.defs h.localObj
    return inner ++ outer
  else none

/-- Every possible split at a declaration must justify the declaration
using only its predecessors. This also applies to unused types. -/
def Ordered (prior ds : List Record) : Prop :=
  ∀ pre d post, ds = pre ++ d :: post → RecordOK (prior ++ pre) d

def Definitions (ds : List Record) : Prop :=
  (ds.map Record.name).Nodup ∧ Ordered [] ds

mutual
  inductive Initializes (ds : List Record) : Ty → Init → Value → Prop
    | scalar {n} (fit : n ≤ 2147483647) :
        Initializes ds .scalar (.num n) (.integer (Int.ofNat n))
    | record {d xs env} (declared : d ∈ ds) (args : Members ds d.fields xs env) :
        Initializes ds (.tag d.name) (.brace xs) (.record env)

  inductive Members (ds : List Record) : List Field → List Init → Env → Prop
    | nil : Members ds [] [] []
    | cons {ty name fs x xs v env} (head : Initializes ds ty x v)
        (tail : Members ds fs xs env) :
        Members ds ((ty,name) :: fs) (x :: xs) ((name,v) :: env)
end

inductive Scope (ds : List Record) : Option Obj → Env → Prop
  | empty : Scope ds none []
  | object {o v} (value : Initializes ds o.ty o.init v) :
      Scope ds (some o) [(o.name,v)]

def Elaborates (h : Header) (env : Env) : Prop :=
  Definitions h.defs ∧ ∃ outer inner,
    Scope h.defs h.globalObj outer ∧ Scope h.defs h.localObj inner ∧ env = inner ++ outer

variable {ds : List Record} {d : Record} {name : String} {ty : Ty} {x : Init}
  {v : Value} {fs : List Field} {xs : List Init} {e : Env} {o : Option Obj} {h : Header}

theorem checkDefs_iff (prior ds : List Record) :
    checkDefs prior ds = true ↔ Ordered prior ds := by
  induction ds generalizing prior with
  | nil => simp [checkDefs,Ordered]
  | cons d ds ih =>
    rw [checkDefs,Bool.and_eq_true,decide_eq_true_eq,ih]
    constructor
    · rintro ⟨head,tail⟩ (_ | ⟨a,pre⟩) b post eq
      · cases eq; simpa using head
      · cases eq
        simpa using tail pre b post rfl
    · intro ok
      refine ⟨by simpa using ok [] d ds rfl,?_⟩
      intro pre b post eq
      simpa using ok (d :: pre) b post (by rw [eq]; rfl)

theorem tag_iff (names : (ds.map Record.name).Nodup) :
    tag ds name = some d ↔ d ∈ ds ∧ d.name = name := by
  constructor
  · intro ok
    exact ⟨List.mem_of_find?_eq_some ok,eq_of_beq (List.find?_some
      (p := fun a : Record => a.name == name) ok)⟩
  · rintro ⟨hit,rfl⟩
    obtain ⟨pre,post,rfl⟩ := List.mem_iff_append.mp hit
    rw [tag,List.find?_eq_some_iff_append]
    refine ⟨by simp,pre,post,rfl,?_⟩
    intro a mem
    rw [List.map_append] at names
    have diff := (List.pairwise_append.mp names).2.2 _ (List.mem_map_of_mem Record.name mem)
      d.name (by simp)
    simp [show a.name ≠ d.name from diff]

mutual
  theorem init_iff {ty : Ty} {x : Init} {v : Value} (names : (ds.map Record.name).Nodup) :
      initValue ds ty x = some v ↔ Initializes ds ty x v := by
    cases ty <;> cases x
    case scalar.num n =>
      rw [initValue]
      constructor
      · intro ok
        obtain ⟨fit,eq⟩ := Option.ite_none_right_eq_some.mp ok
        cases eq
        exact .scalar fit
      · intro ok
        cases ok with
        | scalar fit => rw [if_pos fit]
    case scalar.brace | tag.num =>
      constructor
      · intro ok; change none = some _ at ok; contradiction
      · intro impossible; cases impossible
    case tag.brace name args =>
      rw [initValue]
      constructor
      · intro ok
        obtain ⟨decl,found,ok⟩ := Option.bind_eq_some.mp ok
        obtain ⟨env,fields,result⟩ := Option.bind_eq_some.mp ok
        obtain ⟨hit,rfl⟩ := (tag_iff names).mp found
        cases result
        exact .record hit ((fields_iff names).mp fields)
      · intro ok
        cases ok with
        | record hit fields =>
          exact Option.bind_eq_some.mpr ⟨_,(tag_iff names).mpr ⟨hit,rfl⟩,
            Option.bind_eq_some.mpr ⟨_,(fields_iff names).mpr fields,rfl⟩⟩
  termination_by structural x

  theorem fields_iff {fs : List Field} {xs : List Init} {e : Env} (names : (ds.map Record.name).Nodup) :
      initFields ds fs xs = some e ↔ Members ds fs xs e := by
    cases fs <;> cases xs
    case nil.nil =>
      rw [initFields]
      constructor
      · intro ok; cases ok; exact .nil
      · intro ok; cases ok; rfl
    case nil.cons | cons.nil =>
      constructor
      · intro ok; change none = some _ at ok; contradiction
      · intro impossible; cases impossible
    case cons.cons head fs x tail =>
      rcases head with ⟨ty,name⟩
      rw [initFields]
      constructor
      · intro ok
        obtain ⟨v,first,ok⟩ := Option.bind_eq_some.mp ok
        obtain ⟨rest,fields,result⟩ := Option.bind_eq_some.mp ok
        cases result
        exact .cons ((init_iff names).mp first) ((fields_iff names).mp fields)
      · intro ok
        cases ok with
        | cons first fields =>
          exact Option.bind_eq_some.mpr ⟨_,(init_iff names).mpr first,
            Option.bind_eq_some.mpr ⟨_,(fields_iff names).mpr fields,rfl⟩⟩
  termination_by structural xs
end

theorem scope_iff (names : (ds.map Record.name).Nodup) :
    scope ds o = some e ↔ Scope ds o e := by
  cases o with
  | none =>
    constructor
    · intro eq; cases eq; exact .empty
    · intro ok; cases ok; rfl
  | some obj =>
    rw [scope,Option.map_eq_some']
    constructor
    · rintro ⟨_,value,rfl⟩
      exact .object ((init_iff names).mp value)
    · intro ok
      cases ok with
      | object value => exact ⟨_,(init_iff names).mpr value,rfl⟩

theorem elab_iff {h : Header} {e : Env} : elabHeader h = some e ↔ Elaborates h e := by
  unfold elabHeader
  rw [Option.ite_none_right_eq_some]
  constructor
  · rintro ⟨⟨names,defs⟩,ok⟩
    obtain ⟨outer,global,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨inner,innerOk,eq⟩ := Option.bind_eq_some.mp ok
    cases eq
    exact ⟨⟨names,(checkDefs_iff ..).mp defs⟩,outer,inner,
      (scope_iff names).mp global,(scope_iff names).mp innerOk,rfl⟩
  · rintro ⟨⟨names,defs⟩,outer,inner,global,innerOk,rfl⟩
    exact ⟨⟨names,(checkDefs_iff ..).mpr defs⟩,
      Option.bind_eq_some.mpr ⟨_,(scope_iff names).mpr global,
        Option.bind_eq_some.mpr ⟨_,(scope_iff names).mpr innerOk,rfl⟩⟩⟩

theorem Elaborates.unique {other : Env} (a : Elaborates h e) (b : Elaborates h other) :
    e = other := Option.some.inj (elab_iff.mpr a |>.symm.trans (elab_iff.mpr b))

/-- A reference has a concrete earlier declaration, strictly before
the owner. Duplicated tags cannot turn the reference into a self edge. -/
theorem Definitions.earlier {field : String} (defs : Definitions ds) (present : d ∈ ds)
    (ref : (.tag name,field) ∈ d.fields) :
    ∃ pre post target, ds = pre ++ d :: post ∧ target ∈ pre ∧
      target.name = name ∧ name ≠ d.name := by
  obtain ⟨pre,post,rfl⟩ := List.mem_iff_append.mp present
  have seen := (defs.2 pre d post rfl).2.2 _ ref
  change name ∈ ([] ++ pre).map Record.name at seen
  rw [List.nil_append] at seen
  obtain ⟨target,hit,rfl⟩ := List.mem_map.mp seen
  refine ⟨pre,post,target,rfl,hit,rfl,?_⟩
  have unique := defs.1
  rw [List.map_append] at unique
  exact (List.pairwise_append.mp unique).2.2 _ (List.mem_map_of_mem Record.name hit)
    _ (by simp)

theorem Members.order (members : Members ds fs xs e) :
    e.map Prod.fst = fs.map Prod.snd ∧ xs.length = fs.length := by
  induction fs generalizing e xs with
  | nil => cases members; exact ⟨rfl,rfl⟩
  | cons f fs ih =>
    cases members with
    | cons _ tail => simp [(ih tail).1,(ih tail).2]

/-- At every declared position, the initializer and the resulting
member share that index, and name lookup returns exactly its value. -/
theorem Members.positional (members : Members ds fs xs e)
    (unique : (fs.map Prod.snd).Nodup) {j : Nat} (field : fs[j]? = some (ty,name)) :
    ∃ arg v, xs[j]? = some arg ∧ e[j]? = some (name,v) ∧
      Initializes ds ty arg v ∧ SourceProjection.lookup e name = some (name,v) := by
  induction fs generalizing e xs j with
  | nil => simp at field
  | cons f fs ih =>
    cases members with
    | @cons t label _ arg rest value tail first later =>
      cases j with
      | zero =>
        rw [List.getElem?_cons_zero] at field
        cases field
        exact ⟨arg,value,by simp,by simp,first,by simp [SourceProjection.lookup]⟩
      | succ j =>
        obtain ⟨fresh,distinct⟩ := List.nodup_cons.mp unique
        rw [List.getElem?_cons_succ] at field
        have ne : label ≠ name := by
          intro eq
          apply fresh
          exact List.mem_map.mpr ⟨_,List.mem_of_getElem? field,eq.symm⟩
        obtain ⟨x,v,hx,hv,typed,lookup⟩ := ih later distinct field
        exact ⟨x,v,by simpa using hx,by simpa using hv,typed,
          by simpa [SourceProjection.lookup,ne] using lookup⟩

/-- The local binding always wins, even with a file object of the same name. -/
theorem Elaborates.local_first {obj : Obj} (ok : Elaborates h e)
    (decl : h.localObj = some obj) :
    ∃ v, Initializes h.defs obj.ty obj.init v ∧
      SourceProjection.lookup e obj.name = some (obj.name,v) := by
  obtain ⟨_,outer,inner,_,scope,rfl⟩ := ok
  rw [decl] at scope
  cases scope with
  | object typed => exact ⟨_,typed,by simp [SourceProjection.lookup]⟩

end AbiLean.HeaderElab
