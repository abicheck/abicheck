/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasExecution
import AbiLean.OwnerCPU

/-!
# Preparatory writes before the final relocation pass

Both machines fetch instructions from their images. Only data reads use
the shared byte map. The final relocation pass supplies all six slots
read by this caller, even if preparation overwrote those slots. We need
agreement only at the selected four-byte data operands. The public
statements use the simpler sufficient condition of avoiding all possible
operand locations.
-/
namespace AbiLean.PhaseCPU
open AliasFiles (Base Data Host Primary Supplied)
open AliasModel (Event)
open AliasCPU (At start)
open OwnerFiles (Preload)
open OwnerPlacement (Bases Placed origin pick)
open PageExecution (checked)
open PageRead (Policy Allowed First)
open PageModel (Mode)
open DataPlan (Patch applyAll)
open DataMemory (Memory Apart load)
open RelayFiles (File)

variable {h : Host} {u : Base} {d t : Data} {f g : File} {b : Bases}
  {a z both : Bool} {m : Mode} {ps prep : List Patch} {e : Event}
  {π : Policy} {mem other : Memory} {addr ptr ref : Nat}

private def body (u : Base) (b : Bases) (π : Policy) (r : Memory) :=
  DataCPU.body u.left u.right b.left b.right (checked r π 8) (checked r π 4)

private def trace (u : Base) (b : Bases) (π : Policy) (r : Memory) (di ax r12 : Nat) :=
  At u.app u.left u.right b.left b.right (checked r π 8) (body u b π r) π
    (start u.app di ax r12)

private def Together (u : Base) (b : Bases) (π : Policy) (mem other : Memory) :=
  ∃ event, ∀ r, r = mem ∨ r = other → ∀ di ax r12, trace u b π r di ax r12 event

private theorem Together.same (placed : Placed b) (run : Together u b π mem other) (e : Event) :
    (∃ di ax r12, trace u b π mem di ax r12 e) ↔
      ∃ di ax r12, trace u b π other di ax r12 e := by
  obtain ⟨event,seen⟩ := run
  constructor
  · rintro ⟨di,ax,r12,hit⟩
    have eq := AliasCPU.At.unique placed.1.1 (seen mem (.inl rfl) di ax r12) hit
    exact ⟨di,ax,r12,eq ▸ seen other (.inr rfl) di ax r12⟩
  · rintro ⟨di,ax,r12,hit⟩
    have eq := AliasCPU.At.unique placed.1.1 (seen other (.inr rfl) di ax r12) hit
    exact ⟨di,ax,r12,eq ▸ seen mem (.inl rfl) di ax r12⟩

private theorem Together.finite (run : Together u b π mem other) :
    ¬ ∃ di ax r12, ∀ n, ∃ r, RelayCPU.run u.app (checked mem π 8) (body u b π mem)
      n (start u.app di ax r12) = some (.live r) := by
  obtain ⟨_,seen⟩ := run
  rintro ⟨di,ax,r12,live⟩
  exact AliasCPU.At.finite (seen mem (.inl rfl) di ax r12) live

private def policy (both : Bool) (m : Mode) (b : Bases) :=
  if both then OwnerCPU.policy m b else PageModel.policy m b.owner

private theorem clear (away : ∀ s, addr+8 ≤ origin b s+8192 ∨ origin b s+16384 ≤ addr) :
    Allowed (policy both m b) addr 8 := by
  intro i lt
  have free (s : Bool) : PageModel.policy m (origin b s) (addr+i) = none := by
    have sep := away s
    rw [PageModel.policy,if_neg (by omega),if_neg (by omega)]
  cases both
  · exact free false
  · change OwnerCPU.policy m b (addr+i) = none
    unfold OwnerCPU.policy
    split
    · exact free true
    · exact free false

private theorem slot_policy (placed : Placed b) (s : Bool) (present : both = true ∨ s = false)
    (lo : 8192 ≤ addr) (hi : addr < 12288) :
    policy both m b (origin b s+addr) = m.slot := by
  cases both
  · cases show s = false by simpa using present
    change PageModel.policy m b.owner (b.owner+addr) = m.slot
    rw [PageModel.policy,if_pos (by omega)]
  · change OwnerCPU.policy m b (origin b s+addr) = _
    rw [OwnerCPU.local_policy placed m s (by omega),PageModel.policy,if_pos (by omega)]

private theorem append (raw : Memory) (before after : List Patch) :
    applyAll raw (before ++ after) = applyAll (applyAll raw before) after := by
  induction before generalizing raw with
  | nil => rfl
  | cons _ _ ih => exact ih _

private theorem preserved (raw : Memory) (ps : List Patch)
    (safe : ∀ p ∈ prep, Apart addr 4 p.addr 8) (π : Policy) :
    PageRead.read (applyAll raw (prep ++ ps)) π addr 4 =
      PageRead.read (applyAll raw ps) π addr 4 := by
  rw [append]
  apply PageRead.transport _ (fun _ _ => rfl)
  intro j lt
  have equal : applyAll raw prep (addr+j) = raw (addr+j) := by
    apply DataPlan.frame
    intro p hit
    have far := safe p hit
    unfold Apart at far
    unfold DataPlan.Covers
    omega
  suffices aux : ∀ r v : Memory, r (addr+j) = v (addr+j) →
      applyAll r ps (addr+j) = applyAll v ps (addr+j) from aux _ _ equal
  induction ps with
  | nil => exact fun _ _ h => h
  | cons p ps ih =>
    intro r v h
    exact ih _ _ (by simp [DataMemory.write,h])

private def used (u : Base) (b : Bases) (a z : Bool) (ptr ref : Nat) : List Patch :=
  [⟨u.frame.left.got,b.left+u.symA.value⟩,⟨u.frame.right.got,b.right+u.symB.value⟩,
   ⟨b.left+u.a.request.got,origin b a+8192⟩,⟨b.right+u.b.request.got,origin b z+8200⟩,
   ⟨origin b a+8192,ptr⟩,⟨origin b z+8200,ref⟩]

private theorem shared (base : Primary h u) (vd : AliasPlacement.Valid u d)
    (placed : Placed b) (raw : Memory) (m : Mode)
    (front : both = true ∨ a = false) (back : both = true ∨ z = false)
    (sep : DataPlan.Separate ps) (fit : ∀ p ∈ ps, p.value < 2^47)
    (slots : used u b a z ptr ref ⊆ ps)
    (left : ∀ i < 4, applyAll raw ps (ptr+i) ≠ none)
    (right : ∀ i < 4, applyAll raw ps (ref+i) ≠ none)
    (safeA : ∀ p ∈ prep, Apart ptr 4 p.addr 8)
    (safeB : ∀ p ∈ prep, Apart ref 4 p.addr 8) :
    Together u b (policy both m b) (applyAll raw (prep ++ ps)) (applyAll raw ps) := by
  let π := policy both m b
  let can := fun r => r = applyAll raw (prep ++ ps) ∨ r = applyAll raw ps
  let ws := fun r => checked r π 8
  let data := fun r => checked r π 4
  have caller := base.2.2.1.2
  have first := base.fixed.first
  have second := base.fixed.second
  have slot {r : Memory} (hr : can r) {addr v : Nat} (ok : Allowed π addr 8)
      (hit : Patch.mk addr v ∈ used u b a z ptr ref) : ws r addr = some v := by
    have small : v < 2^47 := fit _ (slots hit)
    have write (init : Memory) : load (applyAll init ps) addr 8 = some v :=
      DataPlan.load_slot _ sep (slots hit) (show v < 2^64 by omega)
    have read : load r addr 8 = some v := by
      rcases hr with rfl | rfl
      · rw [append]; exact write _
      · exact write _
    simp only [ws,checked,PageRead.value_iff.mpr ⟨ok,read⟩]
  have ⟨_,ahi,_,_,bhi,_,_,_,lhi,_,_,rhi,_⟩ := vd
  have ga {r} (hr : can r) : ws r u.frame.left.got = some (b.left+u.symA.value) := by
    refine slot hr (clear ?_) (by simp [used])
    intro s
    have lo : 0x402000 ≤ origin b s := (placed.at_owner s).2.1.1
    omega
  have gb {r} (hr : can r) : ws r u.frame.right.got = some (b.right+u.symB.value) := by
    refine slot hr (clear ?_) (by simp [used])
    intro s
    have lo : 0x402000 ≤ origin b s := (placed.at_owner s).2.1.1
    omega
  have la {r} (hr : can r) : ws r (b.left+u.a.request.got) = some (origin b a+8192) := by
    refine slot hr (clear ?_) (by simp [used])
    intro s
    have apart : origin b s+16384 ≤ b.left ∨ b.left+8192 ≤ origin b s :=
      (placed.at_owner s).2.2.2.1
    omega
  have lb {r} (hr : can r) : ws r (b.right+u.b.request.got) = some (origin b z+8200) := by
    refine slot hr (clear ?_) (by simp [used])
    intro s
    have apart : origin b s+16384 ≤ b.right ∨ b.right+8192 ≤ origin b s :=
      (placed.at_owner s).2.2.2.2
    omega
  cases opened : m.slot with
  | some reason =>
    have stop : First π (origin b a+8192) 8 0 reason := PageRead.first_zero.mpr
      ((slot_policy placed a front (Nat.le_refl _) (by decide)).trans opened)
    refine ⟨.first (b.left+(u.symA.value+7)) (origin b a+8192) 0 reason,?_⟩
    intro r hr
    have bad : PageRead.read r π (origin b a+8192) 8 = some (.fault 0 reason) :=
      PageRead.fault_exact.mpr ⟨stop,by intro i lt; omega⟩
    have fail : ws r (origin b a+8192) = none := by simp [ws,checked,bad]
    exact PageCPU.slot_blocked (right := u.right) (data := data r) caller first placed.1.1
      (ga hr) (la hr) fail stop
  | none =>
    have pa {r} (hr : can r) : ws r (origin b a+8192) = some ptr := by
      refine slot hr ?_ (by simp [used])
      intro i lt
      unfold π
      rw [Nat.add_assoc,slot_policy placed a front (by omega) (by omega),opened]
    have pb {r} (hr : can r) : ws r (origin b z+8200) = some ref := by
      refine slot hr ?_ (by simp [used])
      intro i lt
      unfold π
      rw [Nat.add_assoc,slot_policy placed z back (by omega) (by omega),opened]
    obtain ⟨va,readA⟩ := PageRead.total (policy := π) left
    have l {r} (hr : can r) : PageRead.read r π ptr 4 = some va := by
      rcases hr with rfl | rfl
      · exact (preserved raw ps safeA π).trans readA
      · exact readA
    cases va with
    | fault i why =>
      have stop := (PageRead.fault_exact.mp readA).1
      refine ⟨.first (b.left+(u.symA.value+10)) (ptr+i) i why,?_⟩
      intro r hr
      have fail : data r ptr = none := by simp only [data,checked,l hr]
      exact PageCPU.operand_blocked (right := u.right) caller first placed.1.1
        (ga hr) (la hr) (pa hr) fail stop
    | value x =>
      have vx {r} (hr : can r) : data r ptr = some x := by simp only [data,checked,l hr]
      obtain ⟨vb,readB⟩ := PageRead.total (policy := π) right
      have rightRead {r} (hr : can r) : PageRead.read r π ref 4 = some vb := by
        rcases hr with rfl | rfl
        · exact (preserved raw ps safeB π).trans readB
        · exact readB
      cases vb with
      | fault i why =>
        have stop := (PageRead.fault_exact.mp readB).1
        refine ⟨.second x (b.right+(u.symB.value+10)) (ref+i) i why,?_⟩
        intro r hr
        have fail : data r ref = none := by simp only [data,checked,rightRead hr]
        exact AliasCPU.second caller first second placed.1.1 (ga hr) (gb hr)
          (la hr) (lb hr) (pa hr) (pb hr) (vx hr) fail stop
      | value y =>
        refine ⟨AliasModel.success x y,?_⟩
        intro r hr
        have vy : data r ref = some y := by simp only [data,checked,rightRead hr]
        exact AliasCPU.returned caller first second placed.1.1 (ga hr) (gb hr)
          (la hr) (lb hr) (pa hr) (pb hr) (vx hr) vy

private theorem frame {bias : Nat} (lo : 8208 ≤ addr) (hi : addr+4 ≤ 16384)
    (safe : ∀ p ∈ prep, Apart (bias+8208) (16384-8208) p.addr 8) :
    ∀ p ∈ prep, Apart (bias+addr) 4 p.addr 8 := by
  intro p member
  have disjoint := safe p member
  unfold Apart at *
  omega

private theorem single_run (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (AliasPlacement.patches u d b.toBases))
    (safe : ∀ p ∈ prep, Apart (b.owner+8208) (16384-8208) p.addr 8) (m : Mode) :
    Together u b (PageModel.policy m b.owner)
      (AliasPlacement.memory u d b.toBases (prep ++ ps)) (AliasPlacement.memory u d b.toBases ps) := by
  have vd := AliasPlacement.valid base file
  have sep := AliasPlacement.separated placed.1 vd
  have canon := AliasPlacement.canonical placed.1 vd
  obtain ⟨pl,ph,ql,qh⟩ := file.bounds
  refine shared (both := false) (a := false) (z := false) base vd placed
    (PagePlacement.initial u.app u.left u.right (PageImage.byte d.img) b.toBases) m
    (.inr rfl) (.inr rfl) (perm.symm.pairwise sep (fun {_ _} h => Or.symm h))
    (fun p h => (canon p (perm.mem_iff.mp h)).2.2) ?_ ?_ ?_ (frame pl ph safe) (frame ql qh safe)
  · intro patch hit
    apply perm.mem_iff.mpr
    simp only [used,List.mem_cons,List.not_mem_nil,or_false] at hit
    rcases hit with rfl|rfl|rfl|rfl|rfl|rfl <;> simp [AliasPlacement.patches,origin]
  · intro i lt absent
    exact file.left i lt ((AliasPlacement.operand placed.1 vd perm pl ph i lt).symm.trans absent)
  · intro i lt absent
    exact file.right i lt ((AliasPlacement.operand placed.1 vd perm ql qh i lt).symm.trans absent)

theorem single (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (AliasPlacement.patches u d b.toBases))
    (safe : ∀ p ∈ prep, Apart (b.owner+8208) (16384-8208) p.addr 8) :
    AliasExecution.Observed u d m b.toBases (prep ++ ps) e ↔
      AliasExecution.Observed u d m b.toBases ps e :=
  (single_run base file placed perm safe m).same placed (AliasExecution.absolute u b.toBases e)

theorem single_finite (base : Primary h u) (file : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (AliasPlacement.patches u d b.toBases))
    (safe : ∀ p ∈ prep, Apart (b.owner+8208) (16384-8208) p.addr 8) (m : Mode) :
    ¬ AliasExecution.Diverges u d m b.toBases (prep ++ ps) :=
  (single_run base file placed perm safe m).finite

private theorem dual_run (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (OwnerPlacement.patches u d t a z b))
    (safe : ∀ s : Bool, ∀ p ∈ prep, Apart (origin b s+8208) (16384-8208) p.addr 8)
    (m : Mode) : Together u b (OwnerCPU.policy m b)
      (OwnerPlacement.memory u d t a z b (prep ++ ps)) (OwnerPlacement.memory u d t a z b ps) := by
  have vd := AliasPlacement.valid base file
  have vt := pre.1.valid base file
  have sep := OwnerPlacement.separated (a := a) (z := z) placed vd vt
  have canon := OwnerPlacement.canonical (a := a) (z := z) placed vd vt
  have selected (s : Bool) : ∃ f', OwnerFiles.Leaf f' (pick d t s) := by
    cases s
    · exact ⟨_,OwnerFiles.leaf file⟩
    · exact ⟨_,pre.1⟩
  obtain ⟨_,l⟩ := selected a
  obtain ⟨_,r⟩ := selected z
  obtain ⟨pl,ph,_⟩ := l.bounds
  obtain ⟨_,_,ql,qh⟩ := r.bounds
  refine shared (both := true) (a := a) (z := z) base vd placed
    (OwnerPlacement.initial u d t b) m
    (.inl rfl) (.inl rfl) (perm.symm.pairwise sep (fun {_ _} h => Or.symm h))
    (fun p h => (canon p (perm.mem_iff.mp h)).2.2) ?_ ?_ ?_
    (frame pl ph (safe a)) (frame ql qh (safe z))
  · intro patch hit
    apply perm.mem_iff.mpr
    simp only [used,List.mem_cons,List.not_mem_nil,or_false] at hit
    rcases hit with rfl|rfl|rfl|rfl|rfl|rfl <;> simp [OwnerPlacement.patches]
    · cases a <;> simp [origin,pick]
    · cases z <;> simp [origin,pick]
  · intro i lt absent
    exact l.left i lt ((OwnerPlacement.operand placed vd vt perm a pl ph i lt).symm.trans absent)
  · intro i lt absent
    exact r.right i lt ((OwnerPlacement.operand placed vd vt perm z ql qh i lt).symm.trans absent)

theorem dual (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (OwnerPlacement.patches u d t a z b))
    (safe : ∀ s : Bool, ∀ p ∈ prep, Apart (origin b s+8208) (16384-8208) p.addr 8) :
    OwnerCPU.Observed u d t a z m b (prep ++ ps) e ↔ OwnerCPU.Observed u d t a z m b ps e :=
  (dual_run base file pre placed perm safe m).same placed (OwnerCPU.absolute u a z b e)

theorem dual_finite (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (OwnerPlacement.patches u d t a z b))
    (safe : ∀ s : Bool, ∀ p ∈ prep, Apart (origin b s+8208) (16384-8208) p.addr 8)
    (m : Mode) : ¬ OwnerCPU.Diverges u d t a z m b (prep ++ ps) :=
  (dual_run base file pre placed perm safe m).finite

end AbiLean.PhaseCPU
