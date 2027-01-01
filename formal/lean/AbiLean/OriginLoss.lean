/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginUnique

/-!
# A smaller observation for comparing accepted replacements

After certification the consumer needs neither the directory proposals
nor the decoded address map to recover the report. Use the last close
annotation as a key into the retained samples. The two local witness
checks below receive no report and no proposed data-provider path.
-/
namespace AbiLean.OriginLoss
open OriginReceipt
open OwnerPlacement (Bases)
open OwnerPath (Search)
open AliasFiles (Host)
open RelayFiles (File)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)
open PageModel (normal)
open GnuImage (Raw)

def last (trace : String) :=
  ((trace.splitOn "\n").filter (fun line => line.startsWith "close(")).getLast?

def read (line : Option String) (xs : List Sample) : Option Raw := do
  let label ← line
  let obj ← xs.find? (fun row => OriginTag.close row.key == label)
  inventory xs obj.key

def replay (h : Host) (pre : Option File) (line : Option String) (xs : List Sample) :
    Option Report := do
  let raw ← read line xs
  OwnerModel.inspect h (some (need,raw)) pre normal

variable {c c' : Context} {h : Host} {s t : Search} {pre post : Option File}
  {b b' : Bases} {z z' x y n : Nat} {e e' : Evidence} {cap cap' : Capture} {r w : Report}

theorem lookup {xs : List Sample} {k : Nat} {raw : Raw} (ok : inventory xs k = some raw) :
    read (some (OriginTag.close k)) xs = some raw := by
  obtain ⟨obj,mem,eq,_⟩ := OriginMapping.sample ok
  let p := fun (o : Sample) => OriginTag.close o.key == OriginTag.close k
  change ((xs.find? p).bind (fun row => inventory xs row.key)) = _
  cases found : xs.find? p with
  | none => exact False.elim (List.find?_eq_none.mp found obj mem (by simp [p,eq]))
  | some row =>
    have same := OriginTag.injective (beq_iff_eq.mp (List.find?_some (p := p) found))
    exact (congrArg (inventory xs) same).trans ok

theorem recover (pass : verify c h s pre b z e cap = some r) :
    (∃ raw, read (last cap.raw) cap.samples = some raw ∧
        OwnerPath.select s need = some (need,raw)) ∧
    replay h pre (last cap.raw) cap.samples = some r := by
  have a := (verify_iff PhaseCheck.ordinary).mp pass
  obtain ⟨raw,kept,pick,result⟩ := OriginMapping.bound_owner a
  obtain ⟨_,trace,_⟩ := a.tape
  obtain ⟨_,_,_,_,_,lines⟩ := a
  have label : last cap.raw = some (OriginTag.close (cap.keys .owner)) :=
    OriginLast.last pick trace lines
  rw [label,replay,lookup kept]
  exact ⟨⟨_,rfl,pick⟩,result⟩

def WordWitness (h : Host) (pre : Option File) (line : Option String) (xs : List Sample)
    (x y : Nat) (k : AliasContract.Cause) :=
  (OwnerProbes.predict (replay h pre line xs) normal).any
    (fun r => decide (AliasContract.At x y r.event k)) = true

def ExitWitness (h : Host) (pre : Option File) (line : Option String) (xs : List Sample)
    (x y : Nat) (k : AliasExit.Cause) :=
  (OwnerProbes.predict (replay h pre line xs) normal).any
    (fun r => decide (AliasExit.At x y r.event k)) = true

def words : List AliasContract.Cause :=
  [.version,.missingPeer,.missingSlot,.fieldA 0,.fieldA 1,.fieldA 2,.fieldA 3,
    .fieldB 0,.fieldB 1,.fieldB 2,.fieldB 3]

def exits : List AliasExit.Cause := [.version,.missingPeer,.missingSlot,.combined]

theorem sizes : words.length = 11 ∧ words.Nodup ∧ exits.length = 4 ∧ exits.Nodup :=
  by decide +kernel

open OwnerModel (Offer Demand resolve resolveTwo evaluate inspect)
open AliasModel (Event)

def Possible : Event → Prop
  | .version | .missingPeer | .missingSlot | .returned .. => True
  | _ => False

private theorem resolves (u : Demand) (d t : Offer) (a z : Bool) :
    Possible (resolve u d t a z normal).event := by
  unfold resolve
  split
  · trivial
  split
  · trivial
  split <;> exact True.intro

private theorem selected {f : File} (ok : inspect h (some f) pre normal = some r) :
    Possible r.event := by
  obtain ⟨u,_,rest⟩ := Option.bind_eq_some.mp ok
  obtain ⟨d,look,rest⟩ := Option.bind_eq_some.mp rest
  obtain ⟨t,_,out⟩ := Option.bind_eq_some.mp rest
  obtain ⟨l,_,rfl⟩ := Option.map_eq_some'.mp look
  cases t with
  | none =>
    obtain ⟨_,eq⟩ := Option.ite_none_right_eq_some.mp out
    cases Option.some.inj eq
    exact resolves _ _ _ _ _
  | some t =>
    obtain ⟨_,out⟩ := Option.ite_none_right_eq_some.mp out
    obtain ⟨_,eq⟩ := Option.ite_none_right_eq_some.mp out
    cases Option.some.inj eq
    exact resolves _ _ _ _ _

private theorem predict (pass : verify c h s pre b z e cap = some r) :
    OwnerProbes.predict (replay h pre (last cap.raw) cap.samples) normal = some r ∧
    Possible r.event := by
  obtain ⟨_,_,_,result⟩ := OriginMapping.bound_owner ((verify_iff PhaseCheck.ordinary).mp pass)
  refine ⟨?_,selected result⟩
  rw [(recover pass).2,← result]
  exact (OwnerProbes.reconstruct (OwnerProbes.classify _ _ _) normal).symm

private theorem word_mem {k : AliasContract.Cause}
    (pass : verify c h s pre b z e cap = some r)
    (ok : WordWitness h pre (last cap.raw) cap.samples x y k) : k ∈ words := by
  obtain ⟨pred,legal⟩ := predict pass
  simp only [WordWitness,pred,Option.any_some,decide_eq_true_eq] at ok
  have a : ∀ i, AliasContract.Cause.fieldA i ∈ words := by decide
  have d : ∀ i, AliasContract.Cause.fieldB i ∈ words := by decide
  cases eq : r.event <;> rw [eq] at ok legal <;> cases k <;>
    first | exact False.elim legal | exact False.elim ok | exact a _ | exact d _ | decide

private theorem exit_mem {k : AliasExit.Cause}
    (pass : verify c h s pre b z e cap = some r)
    (ok : ExitWitness h pre (last cap.raw) cap.samples x y k) : k ∈ exits := by
  obtain ⟨pred,legal⟩ := predict pass
  simp only [ExitWitness,pred,Option.any_some,decide_eq_true_eq] at ok
  cases eq : r.event <;> rw [eq] at ok legal <;> cases k <;>
    first | exact False.elim legal | exact False.elim ok | decide

variable (old : verify c h s pre b z e cap = some r)
  (ret : r.event = .returned x y n) (next : verify c' h t post b' z' e' cap' = some w)

include old ret next

theorem pair_loss :
    w.event ≠ .returned x y n ↔
      ∃ k ∈ words, WordWitness h post (last cap'.raw) cap'.samples x y k ∧
        ∀ l, WordWitness h post (last cap'.raw) cap'.samples x y l → k = l := by
  have a := ((verify_iff PhaseCheck.ordinary).mp old).1
  have d := ((verify_iff PhaseCheck.ordinary).mp next).1
  obtain ⟨_,_,_,_,pred⟩ := d.projection
  have alt : ∀ k, OwnerLoss.Witness h t post normal x y k ↔
      WordWitness h post (last cap'.raw) cap'.samples x y k := by
    simp only [OwnerLoss.Witness,OwnerLoss.predict,WordWitness,(recover next).2,pred,implies_true]
  simp only [DiscoverContract.pair_loss a ret d,alt]
  exact ⟨fun ⟨k,_,ok,u⟩ => ⟨k,word_mem next ok,ok,u⟩,
    fun ⟨k,_,ok,u⟩ => ⟨k,AliasContract.member k,ok,u⟩⟩

theorem exit_loss :
    (¬ ∃ p q, w.event = .returned p q n) ↔
      ∃ k ∈ exits, ExitWitness h post (last cap'.raw) cap'.samples x y k ∧
        ∀ l, ExitWitness h post (last cap'.raw) cap'.samples x y l → k = l := by
  have a := ((verify_iff PhaseCheck.ordinary).mp old).1
  have d := ((verify_iff PhaseCheck.ordinary).mp next).1
  obtain ⟨_,_,_,_,pred⟩ := d.projection
  have alt : ∀ k, OwnerLoss.ExitWitness h t post normal x y k ↔
      ExitWitness h post (last cap'.raw) cap'.samples x y k := by
    simp only [OwnerLoss.ExitWitness,OwnerLoss.predict,ExitWitness,(recover next).2,pred,implies_true]
  simp only [DiscoverContract.exit_loss a ret d,alt]
  exact ⟨fun ⟨k,_,ok,u⟩ => ⟨k,exit_mem next ok,ok,u⟩,
    fun ⟨k,_,ok,u⟩ => ⟨k,AliasExit.member k,ok,u⟩⟩

omit old ret next

def wordName : AliasContract.Cause → String
  | .version => "version"
  | .missingPeer => "missingPeer"
  | .missingSlot => "missingSlot"
  | .fieldA i => "a" ++ toString i.val
  | .fieldB i => "b" ++ toString i.val
  | _ => "outside"

def exitName : AliasExit.Cause → String
  | .version => "version"
  | .missingPeer => "missingPeer"
  | .missingSlot => "missingSlot"
  | .combined => "combined"
  | _ => "outside"

def wordLabels (x y : Nat) (observed : Option Report) :=
  (words.filter fun k => observed.any fun out => decide (AliasContract.At x y out.event k)).map wordName

def exitLabels (x y : Nat) (observed : Option Report) :=
  (exits.filter fun k => observed.any fun out => decide (AliasExit.At x y out.event k)).map exitName

theorem labels : (words.map wordName).Nodup ∧ (exits.map exitName).Nodup ∧
    "outside" ∉ words.map wordName ∧ "outside" ∉ exits.map exitName := by decide +kernel

def diagnose (h : Host) (pre : Option File) (line : Option String) (xs : List Sample) (x y : Nat) :=
  let obs := OwnerProbes.predict (replay h pre line xs) normal
  (wordLabels x y obs,exitLabels x y obs)

include old ret next in
theorem changes :
    let out := diagnose h post (last cap'.raw) cap'.samples x y
    (out.1 ≠ [] ↔ w.event ≠ .returned x y n) ∧
    (out.2 ≠ [] ↔ ¬ ∃ p q, w.event = .returned p q n) := by
  simp only [diagnose,wordLabels,exitLabels,ne_eq,List.map_eq_nil_iff,
    pair_loss old ret next,exit_loss old ret next]
  constructor
  · constructor
    · intro nonempty
      obtain ⟨k,mem⟩ := List.exists_mem_of_ne_nil _ nonempty
      obtain ⟨a,ok⟩ := List.mem_filter.mp mem
      refine ⟨k,a,ok,?_⟩
      intro l other
      have event := (predict next).1
      simp only [WordWitness,event,Option.any_some,decide_eq_true_eq] at other
      simp only [event,Option.any_some,decide_eq_true_eq] at ok
      exact AliasContract.At.unique ok other
    · rintro ⟨k,a,ok,_⟩ empty
      exact List.not_mem_nil k (empty ▸ List.mem_filter.mpr ⟨a,ok⟩)
  · constructor
    · intro nonempty
      obtain ⟨k,mem⟩ := List.exists_mem_of_ne_nil _ nonempty
      obtain ⟨a,ok⟩ := List.mem_filter.mp mem
      refine ⟨k,a,ok,?_⟩
      intro l other
      have event := (predict next).1
      simp only [ExitWitness,event,Option.any_some,decide_eq_true_eq] at other
      simp only [event,Option.any_some,decide_eq_true_eq] at ok
      exact AliasExit.At.unique ok other
    · rintro ⟨k,a,ok,_⟩ empty
      exact List.not_mem_nil k (empty ▸ List.mem_filter.mpr ⟨a,ok⟩)

end AbiLean.OriginLoss
