/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.Layout
import AbiLean.RecordBounds

/-!
# Sequential LP64 layout of nested all-int records

A descriptor uses the size and alignment computed by the general Layout
rules on the descriptors of its direct members. The byte-level path
judgment follows named columns in those offset lists. Neither judgment
mentions word counts, flattened values or positional initializers.
-/
namespace AbiLean.RecordLP64
open HeaderSyntax HeaderElab RecordLayout
open Layout (FType tInt alignUp offsetsFrom offsets endFrom maxAlign)

mutual
  inductive Describe (ds : List Record) : Ty → FType → Prop where
    | scalar : Describe ds .scalar tInt
    | record {d ts} (declared : d ∈ ds) (members : Columns ds d.fields ts) :
        Describe ds (.tag d.name) ⟨d.name,Layout.sizeOf ts,maxAlign ts⟩

  inductive Columns (ds : List Record) : List Field → List FType → Prop where
    | nil : Columns ds [] []
    | cons {ty name fs t ts} (head : Describe ds ty t) (rest : Columns ds fs ts) :
        Columns ds ((ty,name) :: fs) (t :: ts)
end

/-- Match member names to the offset list in declaration order. -/
def find : List Field → List Nat → String → Option (Ty × Nat)
  | (ty,name) :: fs, o :: os, key => if name = key then some (ty,o) else find fs os key
  | _, _, _ => none

inductive At (ds : List Record) : Ty → List String → Nat → Prop where
  | scalar : At ds .scalar [] 0
  | record {d ts key ty path i j} (declared : d ∈ ds) (members : Columns ds d.fields ts)
      (pos : find d.fields (offsets ts) key = some (ty,i)) (tail : At ds ty path j) :
      At ds (.tag d.name) (key :: path) (i + j)

variable {ds : List Record} {d : Record} {fs : List Field} {ty : Ty} {ts : List FType}
  {t : FType} {name : String} {path : List String} {n i j : Nat}

private theorem aligned (k : Nat) : alignUp (4*k) 4 = 4*k := by
  unfold alignUp
  omega

private theorem nonempty (defs : Definitions ds) (dec : d ∈ ds) : d.fields ≠ [] := by
  obtain ⟨pre,post,eq⟩ := List.mem_iff_append.mp dec
  exact (defs.2 pre d post eq).1

private inductive Flat : List FType → Nat → Prop where
  | nil : Flat [] 0
  | cons {t : FType} {ts : List FType} {i n : Nat} (size : t.size = 4*i) (align : t.align = 4) (rest : Flat ts n) :
      Flat (t :: ts) (i+n)

private theorem Flat.ends (flat : Flat ts n) (k : Nat) :
    endFrom (4*k) ts = 4*(k+n) := by
  induction flat generalizing k with
  | nil => rfl
  | cons size align _ ih =>
    rw [endFrom,size,align,aligned,← Nat.mul_add,ih,Nat.add_assoc]

private theorem Flat.max (flat : Flat ts n) (ne : ts ≠ []) : maxAlign ts = 4 := by
  have fold {rows count} (ok : Flat rows count) :
      rows.foldl (fun m t => Nat.max m t.align) 4 = 4 := by
    induction ok with
    | nil => rfl
    | cons _ align _ ih => rw [List.foldl_cons,align]; exact ih
  cases flat with
  | nil => contradiction
  | cons _ align rest => rw [maxAlign,List.foldl_cons,align]; exact fold rest

private theorem Flat.size (flat : Flat ts n) (ne : ts ≠ []) :
    Layout.sizeOf ts = 4*n := by
  unfold Layout.sizeOf
  have e := flat.ends 0
  simp only [Nat.mul_zero,Nat.zero_add] at e
  rw [flat.max ne,e,aligned]

private theorem Columns.ne (columns : Columns ds fs ts) (ne : fs ≠ []) : ts ≠ [] := by
  cases columns <;> simp_all

def shape (ty : Ty) (n : Nat) : FType :=
  ⟨match ty with | .scalar => "int" | .tag name => name,4*n,4⟩

theorem dimensions (defs : Definitions ds) (w : Width ds ty n) :
    Describe ds ty (shape ty n) := by
  refine Width.rec (motive_1 := fun ty n _ => Describe ds ty (shape ty n))
    (motive_2 := fun fs n _ => ∃ ts, Columns ds fs ts ∧ Flat ts n) ?_ ?_ ?_ ?_ w
  · exact .scalar
  · intro d name n dec hit _ parts
    obtain ⟨ts,cols,flat⟩ := parts
    have ne := cols.ne (nonempty defs dec)
    subst name
    have desc := Describe.record dec cols
    rw [flat.size ne,flat.max ne] at desc
    exact desc
  · exact ⟨[],.nil,.nil⟩
  · intro _ _ _ _ _ _ _ first rest
    obtain ⟨ts,cols,flat⟩ := rest
    exact ⟨_,.cons first cols,.cons rfl rfl flat⟩

private theorem unpack (defs : Definitions ds) (typed : Describe ds ty t) :
    ∃ n, Width ds ty n ∧ t = shape ty n := by
  refine Describe.rec (motive_1 := fun ty t _ => ∃ n, Width ds ty n ∧ t = shape ty n)
    (motive_2 := fun fs ts _ => ∃ n, Span ds fs n ∧ Flat ts n) ?_ ?_ ?_ ?_ typed
  · exact ⟨1,.scalar,rfl⟩
  · intro d ts dec cols parts
    obtain ⟨n,span,flat⟩ := parts
    have ne := cols.ne (nonempty defs dec)
    exact ⟨_,.record dec rfl span,by rw [flat.size ne,flat.max ne]; rfl⟩
  · exact ⟨0,.nil,.nil⟩
  · intro _ _ _ _ _ _ _ first rest
    obtain ⟨n,size,rfl⟩ := first
    obtain ⟨m,span,flat⟩ := rest
    exact ⟨_,.cons size span,.cons rfl rfl flat⟩

theorem describe_iff (defs : Definitions ds) :
    Describe ds ty t ↔ ∃ n, Width ds ty n ∧ t = shape ty n :=
  ⟨unpack defs,fun ⟨_,w,eq⟩ => eq.symm ▸ dimensions defs w⟩

theorem record (defs : Definitions ds) (dec : d ∈ ds) (w : Width ds (.tag d.name) n) :
    ∃ ts, Columns ds d.fields ts ∧ Layout.sizeOf ts = 4*n ∧ maxAlign ts = 4 ∧
      ∀ k, endFrom (4*k) ts = 4*(k+n) := by
  have parts : Span ds d.fields n := by
    cases w with
    | record other hit span =>
      cases same_tag defs other dec hit
      exact span
  have complete {fields m} (span : Span ds fields m) :
      ∃ ts, Columns ds fields ts ∧ Flat ts m := by
    induction fields generalizing m with
    | nil => cases span; exact ⟨_,.nil,.nil⟩
    | cons _ _ ih =>
      cases span with
      | cons width rest =>
        obtain ⟨_,cols,flat⟩ := ih rest
        exact ⟨_,.cons (dimensions defs width) cols,.cons rfl rfl flat⟩
  obtain ⟨_,cols,flat⟩ := complete parts
  have ne := cols.ne (nonempty defs dec)
  exact ⟨_,cols,flat.size ne,flat.max ne,flat.ends⟩

/-- Each field begins at exactly its word displacement from an aligned base. -/
theorem column (defs : Definitions ds) (cols : Columns ds fs ts)
    (slot : Slot ds fs name ty i) (k : Nat) :
    find fs (offsetsFrom (4*k) ts) name = some (ty,4*(k+i)) := by
  induction slot generalizing ts k with
  | first =>
    cases cols with
    | cons head _ =>
      obtain ⟨_,_,rfl⟩ := unpack defs head
      simp [offsetsFrom,find,shape,aligned]
  | later skip w _ ih =>
    cases cols with
    | cons head tail =>
      obtain ⟨n,width,rfl⟩ := unpack defs head
      rw [offsetsFrom,find,if_neg skip]
      change find _ (offsetsFrom (alignUp (4*k) 4 + 4*n) _) _ = _
      rw [aligned,← Nat.mul_add,ih tail,w.unique defs width,Nat.add_assoc]

theorem slot_of_column (defs : Definitions ds) (cols : Columns ds fs ts) {k : Nat}
    (hit : find fs (offsetsFrom (4*k) ts) name = some (ty,j)) :
    ∃ i, Slot ds fs name ty i ∧ j = 4*(k+i) := by
  induction fs generalizing ts k with
  | nil => cases cols; contradiction
  | cons _ _ ih =>
    cases cols with
    | cons head tail =>
      obtain ⟨n,width,rfl⟩ := unpack defs head
      simp only [offsetsFrom,find,shape,aligned,← Nat.mul_add] at hit
      split at hit
      · rename_i eq
        cases eq
        cases hit
        exact ⟨_,.first,rfl⟩
      · rename_i ne
        obtain ⟨i,slot,eq⟩ := ih tail hit
        exact ⟨_,.later ne width slot,by rw [eq,Nat.add_assoc]⟩

theorem column_iff (defs : Definitions ds) (cols : Columns ds fs ts) :
    find fs (offsets ts) name = some (ty,j) ↔
      ∃ i, Slot ds fs name ty i ∧ j = 4*i := by
  constructor
  · intro hit
    simpa using slot_of_column defs cols (k := 0) hit
  · rintro ⟨i,slot,rfl⟩
    simpa [offsets] using column defs cols slot 0

theorem at_offset (defs : Definitions ds) (off : Offset ds ty path i) :
    At ds ty path (4*i) := by
  induction off with
  | scalar => exact .scalar
  | @record d name key ty path i j dec eq slot _ ih =>
    have known : Known ds (.tag d.name) := List.mem_map_of_mem Record.name dec
    obtain ⟨_,cols,_⟩ := record defs dec (RecordBounds.total defs known).1
    subst name
    rw [Nat.mul_add]
    exact .record dec cols ((column_iff defs cols).mpr ⟨_,slot,rfl⟩) ih

/-- This covers all finite member paths and rules out every other byte index. -/
theorem offset_iff (defs : Definitions ds) :
    At ds ty path j ↔ ∃ i, Offset ds ty path i ∧ j = 4*i := by
  constructor
  · intro hit
    induction hit with
    | scalar => exact ⟨_,.scalar,rfl⟩
    | record dec cols pos _ ih =>
      obtain ⟨_,slot,rfl⟩ := (column_iff defs cols).mp pos
      obtain ⟨_,sub,rfl⟩ := ih
      exact ⟨_,.record dec rfl slot sub,(Nat.mul_add ..).symm⟩
  · rintro ⟨_,off,rfl⟩
    exact at_offset defs off

theorem initialized {x v} (defs : Definitions ds) (val : Initializes ds ty x v) :
    Describe ds ty (shape ty (RecordOffset.words v).length) ∧
      ∀ path j, At ds ty path j ↔ ∃ i, RecordOffset.index v path = some i ∧ j = 4*i := by
  refine ⟨dimensions defs (width val),?_⟩
  intro path j
  simp only [offset_iff defs, RecordLayout.offset_iff defs val]

end AbiLean.RecordLP64
