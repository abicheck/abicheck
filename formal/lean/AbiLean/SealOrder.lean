/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataPlan

/-!
# What a list of visible milestones determines

Each mark starts a block. Its stores may be reordered within that block
and must finish before the next mark. The final block must also finish.
The observer erases every store. For a fixed block list we characterize
all possible hidden histories, including repeated marks, duplicate
stores and empty blocks.
-/
namespace AbiLean.SealOrder
open DataPlan (Patch)

structure Block (α : Type) where
  mark : α
  stores : List Patch
  deriving Repr, DecidableEq

variable {α : Type}

def visible : List (Sum α Patch) → List α
  | [] => []
  | .inl a :: es => a :: visible es
  | .inr _ :: es => visible es

def hidden : List (Sum α Patch) → List Patch
  | [] => []
  | .inl _ :: es => hidden es
  | .inr p :: es => p :: hidden es

inductive Realizes : List (Block α) → List (Sum α Patch) → Prop
  | nil : Realizes [] []
  | cons {b : Block α} {bs : List (Block α)} {ps : List Patch} {es : List (Sum α Patch)}
      (order : ps.Perm b.stores) (tail : Realizes bs es) :
      Realizes (b :: bs) (.inl b.mark :: (ps.map Sum.inr ++ es))

def canonical (bs : List (Block α)) : List (Sum α Patch) :=
  bs.flatMap fun b => .inl b.mark :: b.stores.map Sum.inr

variable {b : Block α} {bs cs : List (Block α)} {es fs : List (Sum α Patch)}
  {ps qs : List Patch} {p q : Patch}

theorem canonical_ok (bs : List (Block α)) : Realizes bs (canonical bs) := by
  induction bs with
  | nil => exact .nil
  | cons b bs ih => exact .cons (.refl _) ih

theorem Realizes.append (left : Realizes bs es) (right : Realizes cs fs) :
    Realizes (bs ++ cs) (es ++ fs) := by
  induction left with
  | nil => exact right
  | cons order _ ih =>
    rw [List.cons_append,List.cons_append,List.append_assoc]
    exact .cons order ih

theorem visible_append (es fs : List (Sum α Patch)) :
    visible (es ++ fs) = visible es ++ visible fs := by
  induction es with
  | nil => rfl
  | cons a es ih => cases a <;> simp [visible,ih]

theorem hidden_append (es fs : List (Sum α Patch)) :
    hidden (es ++ fs) = hidden es ++ hidden fs := by
  induction es with
  | nil => rfl
  | cons a es ih => cases a <;> simp [hidden,ih]

theorem visible_stores (ps : List Patch) : visible (α := α) (ps.map Sum.inr) = [] := by
  induction ps with
  | nil => rfl
  | cons p ps ih => simp [visible,ih]

theorem hidden_stores (ps : List Patch) : hidden (α := α) (ps.map Sum.inr) = ps := by
  induction ps with
  | nil => rfl
  | cons p ps ih => simp [hidden,ih]

theorem Realizes.visible_eq (run : Realizes bs es) : visible es = bs.map Block.mark := by
  induction run with
  | nil => rfl
  | cons _ _ ih => simp [visible,visible_append,visible_stores,ih]

theorem Realizes.hidden_perm (run : Realizes bs es) :
    (hidden es).Perm (bs.flatMap Block.stores) := by
  induction run with
  | nil => exact .refl _
  | cons order _ ih =>
    rw [hidden,hidden_append,hidden_stores,List.flatMap_cons]
    exact order.append ih

theorem canonical_hidden (bs : List (Block α)) :
    hidden (canonical bs) = bs.flatMap Block.stores := by
  induction bs with
  | nil => rfl
  | cons b bs ih =>
    change hidden (.inl b.mark :: (b.stores.map Sum.inr ++ canonical bs)) = _
    rw [hidden,hidden_append,hidden_stores,ih,List.flatMap_cons]

/-- Independent membership test using contiguous slices of the proposed
hidden history. The final empty-list test rules out trailing stores. -/
def Chunks : List (Block α) → List Patch → Prop
  | [],ps => ps = []
  | b :: bs,ps =>
    (ps.take b.stores.length).Perm b.stores ∧ Chunks bs (ps.drop b.stores.length)

def check : List (Block α) → List Patch → Bool
  | [],ps => ps.isEmpty
  | b :: bs,ps => decide ((ps.take b.stores.length).Perm b.stores) &&
      check bs (ps.drop b.stores.length)

def Possible (bs : List (Block α)) (ps : List Patch) :=
  ∃ es, Realizes bs es ∧ hidden es = ps

/-- Once a feasible hidden history is given, its split at the visible
marks is uniquely determined by the store counts of the blocks. -/
def weave : List (Block α) → List Patch → List (Sum α Patch)
  | [],_ => []
  | b :: bs,ps => .inl b.mark ::
      ((ps.take b.stores.length).map Sum.inr ++ weave bs (ps.drop b.stores.length))

theorem Realizes.chunks (run : Realizes bs es) : Chunks bs (hidden es) := by
  induction run with
  | nil => rfl
  | @cons b bs ps es order _ ih =>
    rw [hidden,hidden_append,hidden_stores,Chunks,← order.length_eq,List.take_left,List.drop_left]
    exact ⟨order,ih⟩

theorem Realizes.reconstruct (run : Realizes bs es) : weave bs (hidden es) = es := by
  induction run with
  | nil => rfl
  | @cons b bs ps es order _ ih =>
    rw [hidden,hidden_append,hidden_stores,weave,← order.length_eq,List.take_left,List.drop_left,ih]

theorem Chunks.weave_ok (ok : Chunks bs ps) :
    Realizes bs (weave bs ps) ∧ hidden (weave bs ps) = ps := by
  induction bs generalizing ps with
  | nil =>
    rw [Chunks] at ok
    subst ps
    exact ⟨.nil,rfl⟩
  | cons b bs ih =>
    rw [Chunks] at ok
    obtain ⟨tail,eq⟩ := ih ok.2
    refine ⟨.cons ok.1 tail,?_⟩
    rw [weave,hidden,hidden_append,hidden_stores,eq,List.take_append_drop]

theorem realizes_iff :
    Realizes bs es ↔ Chunks bs (hidden es) ∧ weave bs (hidden es) = es := by
  constructor
  · exact fun run => ⟨run.chunks,run.reconstruct⟩
  · rintro ⟨ok,eq⟩
    exact eq ▸ ok.weave_ok.1

theorem possible_iff : Possible bs ps ↔ Chunks bs ps := by
  constructor
  · rintro ⟨_,run,rfl⟩
    exact run.chunks
  · exact fun ok => ⟨_,ok.weave_ok⟩

theorem check_iff : check bs ps = true ↔ Possible bs ps := by
  rw [possible_iff]
  induction bs generalizing ps with
  | nil => simp [check,Chunks]
  | cons b bs ih => simp only [check,Bool.and_eq_true,decide_eq_true_eq,ih,Chunks]

/-- An order is forced precisely when all stores in each block are
indistinguishable. Equality concerns both their addresses and values. -/
def Uniform (bs : List (Block α)) : Prop :=
  ∀ b ∈ bs, ∀ p ∈ b.stores, ∀ q ∈ b.stores, p = q

def Recoverable (bs : List (Block α)) : Prop :=
  ∀ es fs, Realizes bs es → Realizes bs fs → visible es = visible fs → hidden es = hidden fs

instance (bs : List (Block α)) : Decidable (Uniform bs) := by
  unfold Uniform
  infer_instance

private theorem forced (order : ps.Perm qs)
    (same : ∀ a ∈ qs, ∀ c ∈ qs, a = c) : ps = qs := by
  apply List.ext_getElem order.length_eq
  intro i l r
  exact same _ (order.mem_iff.mp (List.getElem_mem l)) _ (List.getElem_mem r)

theorem Realizes.forced (run : Realizes bs es) (same : Uniform bs) :
    es = canonical bs := by
  induction run with
  | nil => rfl
  | @cons b bs ps es order _ ih =>
    have one := SealOrder.forced order (same b (by simp))
    have rest := ih (fun c mem => same c (List.mem_cons_of_mem _ mem))
    rw [one,rest]
    rfl

/-- Both schedules can be identical except for the two adjacent stores
shown here, even when the block contains duplicates. -/
theorem swap (block : b ∈ bs) (left : p ∈ b.stores) (right : q ∈ b.stores) (ne : p ≠ q) :
    ∃ front back, Realizes bs (front ++ .inr p :: .inr q :: back) ∧
      Realizes bs (front ++ .inr q :: .inr p :: back) := by
  obtain ⟨pre,post,rfl⟩ := List.mem_iff_append.mp block
  have first := List.perm_cons_erase left
  have remains : q ∈ b.stores.erase p :=
    (List.mem_cons.mp (first.mem_iff.mp right)).resolve_left (Ne.symm ne)
  let rest := (b.stores.erase p).erase q
  have forward : (p :: q :: rest).Perm b.stores :=
    (first.trans (.cons p (List.perm_cons_erase remains))).symm
  have backward := (List.Perm.swap p q rest).trans forward
  refine ⟨canonical pre ++ [.inl b.mark],rest.map Sum.inr ++ canonical post,?_,?_⟩
  · rw [List.append_assoc]
    exact (canonical_ok pre).append (.cons forward (canonical_ok post))
  · rw [List.append_assoc]
    exact (canonical_ok pre).append (.cons backward (canonical_ok post))

theorem ambiguity (block : b ∈ bs) (left : p ∈ b.stores) (right : q ∈ b.stores) (ne : p ≠ q) :
    ∃ es fs, Realizes bs es ∧ Realizes bs fs ∧
      visible es = visible fs ∧ hidden es ≠ hidden fs := by
  obtain ⟨front,back,one,two⟩ := swap block left right ne
  refine ⟨_,_,one,two,one.visible_eq.trans two.visible_eq.symm,?_⟩
  rw [hidden_append,hidden_append,hidden,hidden]
  exact fun eq => ne (List.cons.inj (List.append_cancel_left eq)).1

theorem recoverable_iff : Recoverable bs ↔ Uniform bs := by
  constructor
  · intro recovers b block p left q right
    by_cases ne : p = q
    · exact ne
    obtain ⟨es,fs,one,two,eq,diff⟩ := ambiguity block left right ne
    exact False.elim (diff (recovers es fs one two eq))
  · intro same es fs one two _
    rw [one.forced same,two.forced same]

theorem unique_iff :
    (∀ es, Realizes bs es → es = canonical bs) ↔ Uniform bs := by
  constructor
  · intro h
    apply recoverable_iff.mp
    intro es fs one two _
    rw [h es one,h fs two]
  · exact fun same _ run => run.forced same

/-- Even a decoder specialized to this exact block list cannot recover
the hidden order in the presence of a block with distinct stores. -/
theorem decoder_iff :
    (∃ decode : List α → List Patch, ∀ es, Realizes bs es → decode (visible es) = hidden es) ↔
      Uniform bs := by
  constructor
  · rintro ⟨decode,all⟩
    apply recoverable_iff.mp
    intro es fs one two eq
    rw [← all es one,← all fs two,eq]
  · intro same
    refine ⟨fun _ => bs.flatMap Block.stores,?_⟩
    intro es run
    rw [run.forced same,canonical_hidden]

theorem ambiguity_iff :
    (∃ es fs, Realizes bs es ∧ Realizes bs fs ∧
      visible es = visible fs ∧ hidden es ≠ hidden fs) ↔
    ∃ b ∈ bs, ∃ p ∈ b.stores, ∃ q ∈ b.stores, p ≠ q := by
  constructor
  · rintro ⟨es,fs,one,two,same,diff⟩
    apply Decidable.byContradiction
    intro unique
    have uniform : Uniform bs :=
      fun b hb p hp q hq => Decidable.not_not.mp (fun ne => unique ⟨b,hb,p,hp,q,hq,ne⟩)
    exact diff (recoverable_iff.mpr uniform es fs one two same)
  · rintro ⟨_,hb,_,hp,_,hq,ne⟩
    exact ambiguity hb hp hq ne

theorem Realizes.split (run : Realizes (bs ++ cs) es) :
    ∃ left right, es = left ++ right ∧ Realizes bs left ∧ Realizes cs right := by
  induction bs generalizing es with
  | nil => exact ⟨[],es,rfl,.nil,run⟩
  | cons b bs ih =>
    rw [List.cons_append] at run
    cases run with
    | @cons _ _ ps rest order tail =>
      obtain ⟨left,right,rfl,l,r⟩ := ih tail
      refine ⟨_,_,?_,.cons order l,r⟩
      rw [List.cons_append,List.append_assoc]

private theorem place {k : Nat} (mem : p ∈ ps) (lt : k < ps.length) :
    ∃ swaps, List.Perm swaps ps ∧ swaps[k]? = some p := by
  let rest := ps.erase p
  have len : k ≤ rest.length := by
    rw [show rest = ps.erase p from rfl,List.length_erase_of_mem mem]
    omega
  have shifted : (rest.take k ++ p :: rest.drop k).Perm (p :: rest) := by
    simpa only [List.take_append_drop] using
      (List.perm_middle (a := p) (l₁ := rest.take k) (l₂ := rest.drop k))
  refine ⟨_,shifted.trans (List.perm_cons_erase mem).symm,?_⟩
  rw [List.getElem?_append_right (by rw [List.length_take_of_le len]; exact Nat.le_refl _),
    List.length_take_of_le len,Nat.sub_self,List.getElem?_cons_zero]

/-- Every position of a block, in isolation, admits exactly the stores
of that block. Joint choices are constrained by the full multiplicities
in `possible_iff`. -/
theorem position_iff (before : List (Block α)) (b : Block α) (after : List (Block α))
    {k : Nat} (lt : k < b.stores.length) :
    (∃ es, Realizes (before ++ b :: after) es ∧
      (hidden es)[(before.flatMap Block.stores).length+k]? = some p) ↔ p ∈ b.stores := by
  constructor
  · rintro ⟨es,run,atIndex⟩
    obtain ⟨a,c,rfl,front,tail⟩ := run.split
    cases tail with
    | @cons _ _ ps rest order _ =>
      rw [hidden_append,← front.hidden_perm.length_eq,List.getElem?_append_right (by omega),
        Nat.add_sub_cancel_left,hidden,hidden_append,hidden_stores,
        List.getElem?_append_left (by rwa [order.length_eq])] at atIndex
      exact order.mem_iff.mp (List.mem_of_getElem? atIndex)
  · intro member
    obtain ⟨ps,perm,hit⟩ := place member lt
    refine ⟨_,(canonical_ok before).append (.cons perm (canonical_ok after)),?_⟩
    rw [hidden_append,canonical_hidden,List.getElem?_append_right (by omega),
      Nat.add_sub_cancel_left,hidden,hidden_append,hidden_stores,
      List.getElem?_append_left (by rwa [perm.length_eq]),hit]

/-- A global permutation alone misses the barrier between two blocks.
Repeated marks and empty store lists do not remove that barrier. -/
theorem barrier :
    let p : Patch := ⟨8,0⟩
    let q : Patch := ⟨8,1⟩
    let bs : List (Block Nat) := [⟨0,[p]⟩,⟨0,[]⟩,⟨0,[q]⟩]
    [q,p].Perm (bs.flatMap Block.stores) ∧ check bs [q,p] = false ∧
      check [Block.mk 0 [p,q]] [q,p] = true ∧ Uniform bs ∧
      Uniform [Block.mk 0 [p,p]] := by decide

end AbiLean.SealOrder
