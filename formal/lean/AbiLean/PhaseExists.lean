/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseProof

/-!
# Existence of a complete modeled observer stream

The file profiles bound both the size and the address of every load.
All file-backed bytes are present in the initial map and stay present
through any list of writes. This gives an explicit stream for each
post-state. It makes no claim that a native process produced the stream.
-/
namespace AbiLean.PhaseExists
open PhaseData (Inputs members image initial)
open PhaseFrame (Safe)
open PhaseMachine (Trace)
open PhaseCapture (Snapshot Key Covers Matches)
open OwnerPlacement (Bases Placed)
open LiveSpace (Site base)
open DataPlan (applyAll)
open GnuImage (Image Raw Segment)

variable {x : Inputs} {s : Site} {b : Bases} {z : Nat} {p : Segment}
  {i : Image} {raw : Raw}

private def Bounded (i : Image) (p : Segment) :=
  p.va < 2^64 ∧ 0 < p.filesz ∧ p.filesz ≤ 16384 ∧ p.offset+p.filesz ≤ i.raw.size

private theorem ordinary {client : Bool} {lo : Nat}
    (profile : GnuImage.Profile raw client i) (bounds : RelayFiles.ImageBounds i lo)
    (hit : p ∈ i.loads) : Bounded i p := by
  obtain ⟨lower,upper⟩ := bounds p hit
  obtain ⟨_,a,c,_,_,_,⟨_,rx,rw,_⟩,eq,loads,_⟩ := profile
  unfold Bounded
  rw [eq]
  rw [loads] at hit
  simp only [List.mem_cons,List.not_mem_nil,or_false] at hit
  rcases hit with rfl|rfl <;> unfold GnuImage.Load at rx rw <;> omega

private theorem data (profile : PageImage.Profile raw i)
    (hit : p ∈ i.loads) : Bounded i p := by
  have hi := (profile.extent hit).2.2
  obtain ⟨_,a,c,_,_,_,⟨_,ro,rw,_⟩,eq,loads,_⟩ := profile
  unfold Bounded
  rw [eq]
  rw [loads] at hit
  simp only [List.mem_cons,List.not_mem_nil,or_false] at hit
  rcases hit with rfl|rfl <;> unfold GnuImage.Load at ro rw <;> omega

private theorem bounded (valid : PhaseData.Valid x) (active : s ∈ members x)
    (hit : p ∈ (image x s).loads) : Bounded (image x s) p := by
  obtain ⟨⟨_,main⟩,⟨_,file⟩,loaded⟩ := valid
  have fixed := main.fixed
  obtain ⟨app,_,_,left,_,_,right,_⟩ := main
  cases s with
  | app => exact ordinary app fixed.appBounds hit
  | left => exact ordinary left fixed.leftBounds hit
  | right => exact ordinary right fixed.rightBounds hit
  | owner => exact data file.1 hit
  | extra =>
    cases choice : x.extra with
    | none => simp [members,choice] at active
    | some t =>
      obtain ⟨_,pre⟩ := loaded t choice
      simp only [image,choice,Option.getD_some] at hit ⊢
      exact data pre.1.1 hit

private theorem base_fits (placed : Placed b) (s : Site) : base b s < 2^64 := by
  have l := placed.1.1.1.2.2
  have r := placed.1.1.2.1.2.2
  have d := placed.1.2.2.1
  have t := placed.2.2.1
  cases s <;> simp only [base] <;> omega

theorem present (ok : Safe x b z) (active : s ∈ members x)
    (hit : p ∈ (image x s).loads) (t : Trace) :
    ∀ k < p.filesz, applyAll (initial x b) t.stores (base b s+p.va+k) ≠ none := by
  obtain ⟨_,positive,_,size⟩ := bounded ok.valid active hit
  have cover : GnuImage.Covers (image x s).raw p p.va p.filesz :=
    ⟨Nat.le_refl _,by omega,Nat.le_refl _,size⟩
  have loc := (ok.valid.tables active).1.1.locates hit cover
  have read : ∃ bytes, GnuImage.read (image x s) p.va p.filesz = some bytes := by
    rw [GnuImage.read,loc]
    exact ⟨_,rfl⟩
  obtain ⟨bytes,read⟩ := read
  obtain ⟨len,old⟩ := LiveMap.fetch_iff.mp (ok.valid.mapped ok.placed active read)
  apply PageOrder.backed
  intro k lt
  have fit : k < bytes.length := by rwa [len]
  rw [old k fit,List.getElem?_eq_getElem fit]
  exact Option.some_ne_none _

private def row (mem : DataMemory.Memory) (b : Bases) (s : Site) (p : Segment) : Snapshot :=
  ⟨s,p.va,List.ofFn fun k : Fin p.filesz => (mem (base b s+p.va+k.val)).getD 0⟩

private def collect (x : Inputs) (b : Bases) (t : Trace) (sites : List Site) :=
  let mem := applyAll (initial x b) t.stores
  sites.flatMap fun s => (image x s).loads.map (row mem b s)

def rows (x : Inputs) (b : Bases) (t : Trace) := collect x b t (members x)

private theorem tagged (mem : DataMemory.Memory) (b : Bases) (a s : Site)
    (loads : List Segment) (va size : Nat) :
    ((loads.map (row mem b a)).map Snapshot.key).count (Key.mk s va size) =
      if a = s then (loads.map fun l => (l.va,l.filesz)).count (va,size) else 0 := by
  induction loads with
  | nil => simp
  | cons l ls ih =>
    rw [List.map_cons,List.map_cons,List.map_cons,List.count_cons,List.count_cons,ih]
    by_cases eq : a = s <;> simp [eq,Snapshot.key,row]

private theorem counts (x : Inputs) (b : Bases) (t : Trace) (sites : List Site)
    (unique : sites.Nodup) (s : Site) (va size : Nat) :
    ((collect x b t sites).map Snapshot.key).count (Key.mk s va size) =
      if s ∈ sites then ((image x s).loads.map fun l => (l.va,l.filesz)).count (va,size)
      else 0 := by
  induction sites with
  | nil => simp [collect]
  | cons a ss ih =>
    obtain ⟨miss,tail⟩ := List.nodup_cons.mp unique
    unfold collect at *
    rw [List.flatMap_cons,List.map_append,List.count_append,tagged,ih tail]
    by_cases eq : a = s
    · subst a; simp [miss]
    · simp [eq,Ne.symm eq]

theorem covers (valid : PhaseData.Valid x) (b : Bases) (t : Trace) : Covers x (rows x b t) := by
  intro s va size
  rw [rows,counts x b t _ (PhaseData.nodup x)]
  by_cases active : s ∈ members x
  · by_cases zero : size = 0
    · rw [if_pos active,if_neg (fun h => h.2 zero),List.count_eq_zero]
      intro hit
      obtain ⟨p,mem,pair⟩ := List.mem_map.mp hit
      have positive := (bounded valid active mem).2.1
      have eq := (Prod.mk.inj pair).2
      omega
    · rw [if_pos active,if_pos ⟨active,zero⟩]
  · simp [active]

theorem captures (ok : Safe x b z) (t : Trace) : Matches x b t (rows x b t) := by
  intro r hit k lt
  obtain ⟨s,active,rowHit⟩ := List.mem_flatMap.mp hit
  obtain ⟨p,mem,rfl⟩ := List.mem_map.mp rowHit
  simp only [row,List.length_ofFn] at lt
  obtain ⟨v,hv⟩ := Option.ne_none_iff_exists'.mp (present ok active mem t k lt)
  simp only [row,List.getElem_ofFn,hv,Option.getD_some]

theorem format (ok : Safe x b z) (debug : z < 2^64) (t : Trace) :
    PhaseWire.Format b z (PhaseWire.pack b z (rows x b t)) (rows x b t) := by
  refine ⟨debug,?_,rfl⟩
  intro r hit
  obtain ⟨s,active,rowHit⟩ := List.mem_flatMap.mp hit
  obtain ⟨p,mem,rfl⟩ := List.mem_map.mp rowHit
  obtain ⟨va,positive,small,_⟩ := bounded ok.valid active mem
  simp only [PhaseWire.Valid,row,List.length_ofFn]
  exact ⟨base_fits ok.placed s,va,positive,small⟩

theorem stream (ok : Safe x b z) (debug : z < 2^64) (t : Trace) :
    ∃ raw rows, PhaseWire.Format b z raw rows ∧ Covers x rows ∧ Matches x b t rows :=
  ⟨_,_,format ok debug t,covers ok.valid b t,captures ok t⟩

/-- An admitted trace reaching the caller has a complete modeled
stream that verifies, including when a later operand faults. -/
theorem verified {o : LiveInstall.Order} {v : PhaseCheck.Policy} {h : AliasFiles.Host}
    {s : OwnerPath.Search} {pre : Option RelayFiles.File} {t : Trace}
    {m : PageModel.Mode} {r : OwnerModel.Report}
    (placed : Placed b) (debug : z < 2^64)
    (sel : PhaseFiles.Selected h s pre b z (some x))
    (run : PhaseMachine.Run o (v x) x b z t)
    (ready : ∃ a c, t.reloc.stop = .ready a c) (finish : PhaseStop.finish x b m r t) :
    ∃ raw, PhaseProof.verify o v h s pre b z m raw = some (t,r) := by
  obtain ⟨raw,rs,fmt,allRows,same⟩ := stream (sel.safe placed) debug t
  exact ⟨raw,PhaseProof.verify_iff.mpr ⟨placed,x,rs,sel,run,ready,finish,fmt,allRows,same⟩⟩

end AbiLean.PhaseExists
