/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordLayout

/-!
# Size guard for all declarations, including unused records

Cache the width of each definition once, following declaration order.
The table contains word counts. The limit is in bytes and is applied to
every complete record. The profile uses four-byte int words. A host also
needs room for one word even when there are no declared records.
-/
namespace AbiLean.RecordBounds
open HeaderSyntax HeaderElab RecordLayout

abbrev Table := List (String × Nat)

/-- For well-ordered definitions the zero fallback is unreachable. -/
def measure (t : Table) : Ty → Nat
  | .scalar => 1
  | .tag name => (t.lookup name).getD 0

def count (t : Table) : List Field → Nat
  | [] => 0
  | (ty,_) :: fs => measure t ty + count t fs

def build (t : Table) : List Record → Table
  | [] => t
  | d :: rest => build ((d.name,count t d.fields) :: t) rest

def Fits (ds : List Record) (limit : Nat) :=
  ∀ d ∈ ds, ∃ n, Width ds (.tag d.name) n ∧ 4*n ≤ limit

def check (ds : List Record) (limit : Nat) : Bool :=
  decide (ds.map Record.name).Nodup && checkDefs [] ds &&
    let t := build [] ds
    ds.all fun d => decide (4 * measure t (.tag d.name) ≤ limit)

def ptrdiffMax : Nat := 2^63 - 1

variable {ds prior rest : List Record} {t : Table} {ty : Ty}
  {fs : List Field} {n limit : Nat}

private def Accurate (ds prior : List Record) (t : Table) :=
  ∀ d ∈ prior, Width ds (.tag d.name) (measure t (.tag d.name)) ∧ 0 < measure t (.tag d.name)

private theorem typed (table : Accurate ds prior t) (ok : Known prior ty) :
    Width ds ty (measure t ty) ∧ 0 < measure t ty := by
  cases ty with
  | scalar => exact ⟨.scalar,Nat.zero_lt_one⟩
  | tag name =>
    obtain ⟨d,hit,rfl⟩ := List.mem_map.mp ok
    exact table d hit

private theorem counted (table : Accurate ds prior t)
    (known : ∀ f ∈ fs, Known prior f.1) :
    Span ds fs (count t fs) ∧ (fs ≠ [] → 0 < count t fs) := by
  induction fs with
  | nil => exact ⟨.nil,by simp⟩
  | cons f fs ih =>
    obtain ⟨ty,label⟩ := f
    obtain ⟨head,pos⟩ := typed table (known _ (List.mem_cons_self ..))
    obtain ⟨tail,_⟩ := ih fun g hit => known g (List.mem_cons_of_mem _ hit)
    rw [count]
    exact ⟨.cons head tail,fun _ => Nat.add_pos_left pos _⟩

private theorem built (defs : Definitions ds) (split : ds = prior ++ rest)
    (table : Accurate ds prior t) : Accurate ds ds (build t rest) := by
  induction rest generalizing prior t with
  | nil =>
    rw [List.append_nil] at split
    subst prior
    exact table
  | cons d rest ih =>
    have dec : d ∈ ds := split.symm ▸ List.mem_append.mpr (.inr (List.mem_cons_self ..))
    have ok : RecordOK prior d := by simpa using defs.2 prior d rest split
    have names := defs.1
    rw [split,List.map_append] at names
    obtain ⟨parts,pos⟩ := counted table ok.2.2
    rw [build]
    apply ih (prior := prior ++ [d]) (by simpa using split)
    intro g hit
    rcases List.mem_append.mp hit with old | last
    · have ne : g.name ≠ d.name := (List.pairwise_append.mp names).2.2 _
        (List.mem_map_of_mem Record.name old) _ (by simp)
      have diff : (g.name == d.name) = false := by simp [ne]
      simpa [measure,List.lookup_cons,diff] using table g old
    · obtain rfl := List.mem_singleton.mp last
      simp only [measure,List.lookup_cons,beq_self_eq_true,Option.getD_some]
      exact ⟨.record dec rfl parts,pos ok.1⟩

/-- A type declared in the header has a unique positive width, whether
or not an instance of the type occurs in any initializer. -/
theorem total (defs : Definitions ds) (ok : Known ds ty) :
    Width ds ty (measure (build [] ds) ty) ∧ 0 < measure (build [] ds) ty :=
  typed (built defs (prior := []) (by simp) (by simp [Accurate])) ok

theorem width_eq (defs : Definitions ds) (size : Width ds ty n) :
    measure (build [] ds) ty = n := by
  have ok : Known ds ty := by
    cases size with
    | scalar => trivial
    | record dec hit _ => exact List.mem_map.mpr ⟨_,dec,hit⟩
  exact (total defs ok).1.unique defs size

theorem admitted_iff : check ds limit = true ↔ Definitions ds ∧ Fits ds limit := by
  simp only [check,Bool.and_eq_true,decide_eq_true_eq,checkDefs_iff,List.all_eq_true]
  constructor
  · rintro ⟨defs,all⟩
    refine ⟨defs,?_⟩
    intro d hit
    have ok : Known ds (.tag d.name) := List.mem_map_of_mem Record.name hit
    exact ⟨_,(total defs ok).1,all d hit⟩
  · rintro ⟨defs,fit⟩
    refine ⟨defs,?_⟩
    intro d hit
    obtain ⟨w,declared,bound⟩ := fit d hit
    rw [width_eq defs declared]
    exact bound

theorem check_iff (defs : Definitions ds) : check ds limit = true ↔ Fits ds limit :=
  admitted_iff.trans ⟨And.right,fun h => ⟨defs,h⟩⟩

theorem Fits.bound (fit : Fits ds limit) (defs : Definitions ds)
    (base : 4 ≤ limit) (size : Width ds ty n) : 4*n ≤ limit := by
  cases size with
  | scalar => exact base
  | @record d name n dec hit parts =>
    obtain ⟨_,w,bound⟩ := fit d dec
    rwa [w.unique defs (.record dec rfl parts)] at bound

theorem Fits.initialized {x v} (fit : Fits ds limit) (defs : Definitions ds)
    (base : 4 ≤ limit) (val : Initializes ds ty x v) :
    4 * (RecordOffset.words v).length ≤ limit :=
  fit.bound defs base (width val)

end AbiLean.RecordBounds
