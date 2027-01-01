/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveTags

/-!
# Updates to the value halves of ELF64 dynamic records

The selected DSO tags are the address-valued fields adjusted in the
writable PT_DYNAMIC profile. Version definitions and requirements keep
their link-time offsets. For the main ET_EXEC a supplied debugger address
replaces DT_DEBUG. A zero bias needs no pointer adjustment.
-/
namespace AbiLean.PhaseTags
open GnuImage (Image Segment Tag)
open DataPlan (Patch applyAll Separate)
open DataMemory (Memory load Apart)

def pointer (k v : Nat) : Bool :=
  k == 4 || k == 5 || k == 6 || (k == 7 && v != 0) || k == 0x6ffffff0

def value (bias : Nat) (debug : Option Nat) (r : Tag) : Option Nat :=
  if r.1 = 21 then if debug = some r.2 then none else debug
  else if bias ≠ 0 ∧ pointer r.1 r.2 then some (bias+r.2)
  else none

def adjusted (bias : Nat) (debug : Option Nat) (r : Tag) : Tag :=
  (r.1,(value bias debug r).getD r.2)

def Valid (bias : Nat) (debug : Option Nat) (r : Tag) :=
  (r.1 = 21 → debug.isSome = true → r.2 = 0) ∧
    (value bias debug r).all (fun v => decide (v < 2^64)) = true

instance (bias debug r) : Decidable (Valid bias debug r) := by unfold Valid; infer_instance

def Fits (i : Image) (bias : Nat) (debug : Option Nat) :=
  ∀ t ∈ i.tags, Valid bias debug t

instance (i bias debug) : Decidable (Fits i bias debug) := by unfold Fits; infer_instance

/-- The inverse consumes a newly read record. No old argument is
consulted. Refuse an unexpected debug address or a subtraction underflow. -/
def normalize (bias : Nat) (debug : Option Nat) (r : Tag) : Option Tag :=
  if r.1 = 21 then
    match debug with
    | none => some r
    | some v => if r.2 = v then some (r.1,0) else none
  else if bias ≠ 0 ∧ pointer r.1 r.2 then
    if bias ≤ r.2 then some (r.1,r.2-bias) else none
  else some r

/-- Only value words with an assigned replacement produce a store.
The list order is record order. Separation makes its final map invariant
under permutations. -/
def updates (bias : Nat) (debug : Option Nat) (p : Nat) : List Tag → List Patch
  | [] => []
  | r :: rs =>
    let rest := updates bias debug (p+16) rs
    match value bias debug r with
    | none => rest
    | some v => ⟨p+8,v⟩ :: rest

def patches (i : Image) (bias : Nat) (debug : Option Nat) :=
  match LiveTags.segment i with
  | none => []
  | some d => updates bias debug (bias+d.va) i.tags

def plan (i : Image) (bias : Nat) (debug : Option Nat) (m : Memory) : Option (List Patch) := do
  let j ← LiveTags.refresh i (LiveTags.get m bias)
  if Fits j bias debug then some (patches j bias debug) else none

def refresh (i : Image) (bias : Nat) (debug : Option Nat) (m : Memory) : Option Image := do
  let j ← LiveTags.refresh i (LiveTags.get m bias)
  let tags ← j.tags.mapM (normalize bias debug)
  return {j with tags}

variable {i : Image} {bias p k v : Nat} {debug : Option Nat} {r : Tag} {rs : List Tag}
  {d : Segment} {m : Memory} {q : Patch}

theorem inverse (ok : Valid bias debug r) :
    normalize bias debug (adjusted bias debug r) = some r := by
  obtain ⟨key,arg⟩ := r
  by_cases dbg : key = 21
  · cases debug with
    | none => simp [adjusted,value,normalize,dbg]
    | some x =>
      have z : arg = 0 := ok.1 dbg rfl
      cases x <;> simp [adjusted,value,normalize,dbg,z]
  · by_cases move : bias ≠ 0 ∧ pointer key arg
    · have still : pointer key (bias+arg) := by
        have pos : bias+arg ≠ 0 := by have := move.1; omega
        have old := move.2
        simp [pointer,pos] at old ⊢
        omega
      simp [normalize,adjusted,value,dbg,move.1,move.2,still,Nat.add_sub_cancel_left]
    · simp [normalize,adjusted,value,dbg,move]

theorem position : q ∈ updates bias debug p rs ↔
    ∃ k r, rs[k]? = some r ∧ value bias debug r = some q.value ∧ q.addr = p+k*16+8 := by
  induction rs generalizing p with
  | nil => simp [updates]
  | cons r rs ih =>
    have shift (k : Nat) : p+16+k*16+8 = p+(k+1)*16+8 := by omega
    constructor
    · intro hit
      have early : (value bias debug r = some q.value ∧ q.addr = p+8) ∨
          q ∈ updates bias debug (p+16) rs := by
        rw [updates] at hit
        cases val : value bias debug r with
        | none => exact .inr (by simpa only [val] using hit)
        | some v =>
          simp only [val,List.mem_cons] at hit
          rcases hit with rfl|later
          · exact .inl ⟨rfl,rfl⟩
          · exact .inr later
      rcases early with first|later
      · exact ⟨0,r,by simp,first⟩
      · obtain ⟨k,t,hk,eq,addr⟩ := (ih (p := p+16)).mp later
        exact ⟨k+1,t,by simpa using hk,eq,addr.trans (shift k)⟩
    · rintro ⟨k,t,hk,eq,addr⟩
      cases k with
      | zero =>
        simp only [List.getElem?_cons_zero,Option.some.injEq] at hk
        subst t
        have same : q = ⟨p+8,q.value⟩ := by cases q; simp at addr ⊢; exact addr
        simp only [updates,eq,List.mem_cons]
        exact .inl same
      | succ k =>
        have later := (ih (p := p+16)).mpr ⟨k,t,by simpa using hk,eq,addr.trans (shift k).symm⟩
        rw [updates]
        cases value bias debug r <;> simp [later]

theorem update_bounds (mem : q ∈ updates bias debug p rs) :
    p+8 ≤ q.addr ∧ q.addr+8 ≤ p+rs.length*16 := by
  obtain ⟨k,_,hit,_,addr⟩ := position.mp mem
  have lt := List.getElem?_eq_some_iff.mp hit
  obtain ⟨lt,_⟩ := lt
  omega

theorem updates_separate (bias : Nat) (debug : Option Nat) (p : Nat) (rs : List Tag) :
    Separate (updates bias debug p rs) := by
  induction rs generalizing p with
  | nil => exact .nil
  | cons r rs ih =>
    rw [updates]
    cases value bias debug r with
    | none => exact ih _
    | some v =>
      refine List.pairwise_cons.mpr ⟨?_,ih _⟩
      intro q hit
      have h := (update_bounds hit).1
      exact .inl (by dsimp; omega)

theorem patches_eq (seg : LiveTags.segment i = some d) :
    patches i bias debug = updates bias debug (bias+d.va) i.tags := by
  unfold patches
  rw [seg]

theorem separate (i : Image) (bias : Nat) (debug : Option Nat) :
    Separate (patches i bias debug) := by
  unfold patches
  split
  · exact .nil
  · exact updates_separate _ _ _ _

theorem prefix_size (spec : GnuImage.TagSpec (GnuImage.rows i.raw d) i.tags) :
    (i.tags.length+1)*16 ≤ d.filesz := by
  obtain ⟨_,pad,eq,_⟩ := spec
  have len := congrArg List.length eq
  simp only [GnuImage.rows,List.length_map,List.length_range,List.length_append,
    List.length_cons] at len
  omega

/-- The null terminator and every padding byte are outside all stores. -/
theorem active (e : LiveTags.Embedded i) (seg : LiveTags.segment i = some d)
    (mem : q ∈ patches i bias debug) :
    bias+d.va+8 ≤ q.addr ∧ q.addr+8 ≤ bias+d.va+i.tags.length*16 ∧
      (i.tags.length+1)*16 ≤ d.filesz := by
  obtain ⟨_,_,_,hit,_,_,_,spec⟩ := e
  cases Option.some.inj (seg.symm.trans hit)
  rw [patches_eq seg] at mem
  have bd := update_bounds mem
  exact ⟨bd.1,bd.2,prefix_size spec⟩

theorem within (e : LiveTags.Embedded i) (seg : LiveTags.segment i = some d)
    (mem : q ∈ patches i bias debug) :
    bias+d.va ≤ q.addr ∧ q.addr+8 ≤ bias+d.va+d.filesz := by
  obtain ⟨lo,hi,len⟩ := active e seg mem
  omega

theorem frame (m : Memory) (seg : LiveTags.segment i = some d)
    (out : ∀ k r, i.tags[k]? = some r → ∀ v, value bias debug r = some v →
      p < bias+d.va+k*16+8 ∨ bias+d.va+k*16+16 ≤ p) :
    applyAll m (patches i bias debug) p = m p := by
  apply DataPlan.frame
  intro q hit
  rw [patches_eq seg] at hit
  obtain ⟨k,r,atRow,write,addr⟩ := position.mp hit
  have := out k r atRow _ write
  unfold DataPlan.Covers
  omega

theorem padding (e : LiveTags.Embedded i) (seg : LiveTags.segment i = some d)
    (atEnd : bias+d.va+i.tags.length*16 ≤ p) :
    applyAll m (patches i bias debug) p = m p := by
  apply DataPlan.frame
  intro q hit
  have stop := (active e seg hit).2.1
  unfold DataPlan.Covers
  omega

theorem key (m : Memory) (seg : LiveTags.segment i = some d) (k : Nat) :
    load (applyAll m (patches i bias debug)) (bias+d.va+k*16) 8 =
    load m (bias+d.va+k*16) 8 := by
  rw [patches_eq seg]
  apply DataPlan.load_frame
  intro q hit
  obtain ⟨_,_,_,_,addr⟩ := position.mp hit
  unfold Apart
  omega

theorem argument (m : Memory) (seg : LiveTags.segment i = some d)
    (fits : Fits i bias debug) (row : i.tags[k]? = some r)
    (old : load m (bias+d.va+k*16+8) 8 = some r.2) :
    load (applyAll m (patches i bias debug)) (bias+d.va+k*16+8) 8 =
      some (adjusted bias debug r).2 := by
  have valid := fits r (List.mem_of_getElem? row)
  rw [patches_eq seg]
  unfold adjusted
  cases set : value bias debug r with
  | none =>
    refine (DataPlan.load_frame _ ?_).trans old
    intro q hit
    obtain ⟨j,t,atRow,write,addr⟩ := position.mp hit
    have ne : k ≠ j := by
      rintro rfl
      cases Option.some.inj (row.symm.trans atRow)
      rw [set] at write
      contradiction
    unfold Apart
    omega
  | some v =>
    have limit := valid.2
    simp [set] at limit
    have mem : Patch.mk (bias+d.va+k*16+8) v ∈ updates bias debug (bias+d.va) i.tags :=
      position.mpr ⟨k,r,row,set,rfl⟩
    exact DataPlan.load_slot m (updates_separate _ _ _ _) mem limit

end AbiLean.PhaseTags
