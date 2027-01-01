/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseMachine
import AbiLean.PhaseCPU

/-!
# The caller after startup and relocation

The caller uses the entire sequence of writes of the actual trace.
On refusal the loader never starts the caller. On success all slots
have been installed and the startup writes are outside the operands.
-/
namespace AbiLean.PhaseStop
open PhaseData (Inputs members image body)
open PhaseFrame (Safe)
open PhaseSchedule (Visit)
open PhaseMachine (Trace Run)
open LiveInstall (Order)
open LiveSpace (Site)
open AliasFiles (Host Base Data Primary Supplied)
open OwnerPlacement (Bases)
open OwnerFiles (Preload)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)

def finish (x : Inputs) (b : Bases) (m : Mode) (r : Report) (t : Trace) :=
  match x.extra with
  | none => LiveExecution.finish (LiveExecution.first x.u x.d m b r t.stores) r t.reloc.stop
  | some w => LiveExecution.finish (LiveExecution.both x.u x.d w m b r t.stores) r t.reloc.stop

def Diverges (x : Inputs) (b : Bases) (m : Mode) (t : Trace) :=
  ∃ a c, t.reloc.stop = .ready a c ∧
    match x.extra with
    | none => AliasExecution.Diverges x.u x.d m b.toBases t.stores
    | some w => OwnerCPU.Diverges x.u x.d w a c m b t.stores

variable {x : Inputs} {b : Bases} {z : Nat} {o : Order} {v : Visit} {t : Trace}
  {h : Host} {u : Base} {d extra : Data} {f g : File} {m : Mode} {r : Report}
  {a c : Bool}

private theorem windows (ok : Safe x b z) (s : Site) (active : s ∈ members x) :
    LiveLayout.guard x.u s (LiveTags.windows (image x s) (body x s)) = true := by
  obtain ⟨_,_,_,seg,_⟩ := (ok.valid.tables active).1
  rw [LiveTags.windows,seg]
  exact (ok.data active seg).1

private theorem fixed (ok : Safe x b z) : LiveRead.fixed x.u = true := by
  rw [LiveRead.fixed,Bool.and_eq_true,Bool.and_eq_true]
  exact ⟨⟨windows ok .app (by simp [members]),windows ok .left (by simp [members])⟩,
    windows ok .right (by simp [members])⟩

theorem single_guard (base : Primary h u) (file : Supplied u f d) (ok : Safe ⟨u,d,none⟩ b z) :
    LiveRead.guard h (some f) none = true := by
  apply (LiveRead.single_iff base file).mpr
  rw [← LiveRead.required u]
  have fields := windows ok .owner (by simp [members])
  simp only [image,body] at fields
  exact ⟨fixed (x := ⟨u,d,none⟩) ok,fields⟩

theorem dual_guard (base : Primary h u) (file : Supplied u f d) (pre : Preload u g extra)
    (ok : Safe ⟨u,d,some extra⟩ b z) : LiveRead.guard h (some f) (some g) = true := by
  apply (LiveRead.dual_iff base file pre).mpr
  rw [← LiveRead.required u d.img,← LiveRead.earlier u extra.img]
  have fields := windows ok .owner (by simp [members])
  have added := windows ok .extra (by simp [members])
  simp only [image,body,Option.getD_some] at fields added
  exact ⟨fixed (x := ⟨u,d,some extra⟩) ok,fields,added⟩

theorem safe_operands (ok : Safe x b z) (run : Run o v x b z t) :
    ∀ s : Bool, ∀ p ∈ t.setup, DataMemory.Apart (OwnerPlacement.origin b s+8208)
      (16384-8208) p.addr 8 := by
  rw [(PhaseMachine.run_iff ok).mp run]
  exact ok.operand

theorem single_steps (base : Primary h u) (file : Supplied u f d)
    (ok : Safe ⟨u,d,none⟩ b z) (run : Run o v ⟨u,d,none⟩ b z t) :
    LiveInstall.Single o u d b t.reloc.writes t.reloc.stop := by
  rw [(PhaseMachine.run_iff ok).mp run]
  exact (LiveInstall.single_iff base file (single_guard base file ok) ok.placed).mpr ⟨rfl,rfl⟩

theorem dual_steps (base : Primary h u) (file : Supplied u f d) (pre : Preload u g extra)
    (ok : Safe ⟨u,d,some extra⟩ b z) (run : Run o v ⟨u,d,some extra⟩ b z t) :
    LiveInstall.Dual o u d extra b t.reloc.writes t.reloc.stop := by
  rw [(PhaseMachine.run_iff ok).mp run]
  exact (LiveInstall.dual_iff base file pre (dual_guard base file pre ok) ok.placed).mpr ⟨rfl,rfl⟩

theorem single_ready (base : Primary h u) (file : Supplied u f d)
    (ok : Safe ⟨u,d,none⟩ b z) (run : Run o v ⟨u,d,none⟩ b z t)
    (ready : t.reloc.stop = .ready a c) :
    t.reloc.writes.Perm (AliasPlacement.patches u d b.toBases) := by
  rw [(PhaseMachine.run_iff ok).mp run] at ready ⊢
  simp only [PhaseMachine.result,PhaseData.tape,LivePlan.single_eq base file] at ready ⊢
  split at ready
  · contradiction
  split at ready
  · contradiction
  split at ready
  · contradiction
  rename_i h1 h2 h3
  rw [if_neg h1,if_neg h2,if_neg h3]
  exact o.perm _

theorem dual_ready (base : Primary h u) (file : Supplied u f d) (pre : Preload u g extra)
    (ok : Safe ⟨u,d,some extra⟩ b z) (run : Run o v ⟨u,d,some extra⟩ b z t)
    (ready : t.reloc.stop = .ready a c) :
    t.reloc.writes.Perm (OwnerPlacement.patches u d extra a c b) := by
  rw [(PhaseMachine.run_iff ok).mp run] at ready ⊢
  simp only [PhaseMachine.result,PhaseData.tape,LivePlan.dual_eq base file pre] at ready ⊢
  split at ready
  · contradiction
  split at ready
  · contradiction
  split at ready
  · contradiction
  rename_i h1 h2 h3
  rw [if_neg h1,if_neg h2,if_neg h3]
  cases ready
  let ps := OwnerPlacement.patches u d extra (OwnerLink.left u extra) (OwnerLink.right u extra) b
  exact (o.perm (LivePlan.interleave ps)).trans (LivePlan.interleave_perm ps)

private theorem finish_congr {A B : Bool → Bool → Prop} {s : LivePlan.Status}
    (same : ∀ a c, s = .ready a c → (A a c ↔ B a c)) :
    LiveExecution.finish A r s ↔ LiveExecution.finish B r s := by
  cases s with
  | ready a c => exact same a c rfl
  | _ => rfl

theorem single (base : Primary h u) (file : Supplied u f d)
    (ok : Safe ⟨u,d,none⟩ b z) (run : Run o v ⟨u,d,none⟩ b z t) :
    finish ⟨u,d,none⟩ b m r t ↔ OwnerModel.inspect h (some f) none m = some r := by
  have steps := single_steps base file ok run
  rw [← LiveExecution.single_iff (o := o) base file (single_guard base file ok) ok.placed]
  have same : finish ⟨u,d,none⟩ b m r t ↔
      LiveExecution.finish (LiveExecution.first u d m b r t.reloc.writes) r t.reloc.stop := by
    simp only [finish]
    apply finish_congr
    intro a c ready
    have perm := single_ready base file ok run ready
    simp only [LiveExecution.first,Trace.stores,
      PhaseCPU.single base file ok.placed perm (safe_operands ok run false)]
  rw [same]
  constructor
  · exact fun hit => ⟨_,_,steps,hit⟩
  · rintro ⟨ps,s,actual,obs⟩
    obtain ⟨rfl,rfl⟩ := LiveLoop.Run.unique actual steps
    exact obs

theorem dual (base : Primary h u) (file : Supplied u f d) (pre : Preload u g extra)
    (ok : Safe ⟨u,d,some extra⟩ b z) (run : Run o v ⟨u,d,some extra⟩ b z t) :
    finish ⟨u,d,some extra⟩ b m r t ↔ OwnerModel.inspect h (some f) (some g) m = some r := by
  have steps := dual_steps base file pre ok run
  rw [← LiveExecution.dual_iff (o := o) base file pre (dual_guard base file pre ok) ok.placed]
  have same : finish ⟨u,d,some extra⟩ b m r t ↔
      LiveExecution.finish (LiveExecution.both u d extra m b r t.reloc.writes) r t.reloc.stop := by
    simp only [finish]
    apply finish_congr
    intro a c ready
    have perm := dual_ready base file pre ok run ready
    simp only [LiveExecution.both,Trace.stores,
      PhaseCPU.dual base file pre ok.placed perm (safe_operands ok run)]
  rw [same]
  constructor
  · exact fun hit => ⟨_,_,steps,hit⟩
  · rintro ⟨ps,s,actual,obs⟩
    obtain ⟨rfl,rfl⟩ := LiveLoop.Run.unique actual steps
    exact obs

/-- Neither the loader nor a reached caller can execute forever. -/
theorem finite (ok : Safe x b z) (run : Run o v x b z t) (m : Mode) :
    ¬ PhaseMachine.Infinite o v x b z ∧ ¬ Diverges x b m t := by
  refine ⟨PhaseMachine.finite ok o v,?_⟩
  rintro ⟨a,c,ready,live⟩
  obtain ⟨⟨_,base⟩,⟨_,file⟩,loaded⟩ := ok.valid
  rcases x with ⟨u,d,_|w⟩
  · have perm := single_ready base file ok run ready
    exact PhaseCPU.single_finite base file ok.placed perm (safe_operands ok run false) m live
  · obtain ⟨_,pre⟩ := loaded w rfl
    have perm := dual_ready base file pre ok run ready
    exact PhaseCPU.dual_finite base file pre ok.placed perm (safe_operands ok run) m live

end AbiLean.PhaseStop
