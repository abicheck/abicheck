/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasFiles
import AbiLean.RelayLink

/-!
# Two readers of the same transitive dependency

Derive the FIFO scope, version checks, first failing relocation and
complete writes from the graph. The owner is discovered twice but
loaded once. The right reader is relocated before the left reader.
-/
namespace AbiLean.AliasLink
open AliasFiles RelayLink
open RelayPatch (Write commit)
open NeededBinding (Definition Library Key matchesKey scope)
open NeededGraph (order_iff)
open NeededLink (select named select_edges fileMiss loaded present chosen accepts)
open DsoScope (pick)

def world (u : Base) (candidate : Option Data) : World :=
  ⟨u.client, [u.a.lib,u.b.lib] ++ (candidate.map (·.lib)).toList,
    fun x => if x = u.first then ⟨[u.a.requirement],[u.a.request]⟩
      else if x = u.second then ⟨[u.b.requirement],[u.b.request]⟩ else ⟨[],[]⟩⟩

def schedule (u : Base) : Schedule := [u.need,u.second,u.first]

def prior (u : Base) (d : Data) : Write :=
  ⟨⟨some u.second,u.b.request⟩,⟨u.need,d.peer⟩⟩

def writes (u : Base) (d : Data) : List Write :=
  [prior u d,⟨⟨some u.first,u.a.request⟩,⟨u.need,d.slot⟩⟩,
   ⟨⟨none,u.frame.left⟩,⟨u.first,u.symA⟩⟩,
   ⟨⟨none,u.frame.right⟩,⟨u.second,u.symB⟩⟩]

variable {u : Base} {h : Host} {f : RelayFiles.File} {d : Data} {c : Option Data}

private structure Shape (u : Base) : Prop where
  ab : u.first ≠ u.second
  ca : u.need ≠ u.first
  cb : u.need ≠ u.second
  roots : u.client.needed = [u.first,u.second]
  na : u.a.lib.needed = [u.need]
  nb : u.b.lib.needed = [u.need]
  same : u.b.requirement = u.a.requirement
  checks : u.client.requirements =
    [⟨u.second,u.symB.key.version⟩,⟨u.first,u.symA.key.version⟩]
  imports : u.client.imports = [u.frame.left,u.frame.right]
  sa : u.a.lib.symbols = [u.symA]
  sb : u.b.lib.symbols = [u.symB]
  va : u.a.lib.versions = [u.symA.key.version]
  vb : u.b.lib.versions = [u.symB.key.version]
  ka : u.frame.left.key = u.symA.key
  kb : u.frame.right.key = u.symB.key
  diff : u.symA.key ≠ u.symB.key
  left : u.symA.key ≠ u.a.request.key
  right : u.symB.key ≠ u.a.request.key
  leftB : u.symA.key ≠ u.b.request.key
  rightB : u.symB.key ≠ u.b.request.key

private theorem shape (base : Primary h u) : Shape u := by
  obtain ⟨_,_,⟨imports,_⟩,_,reader,sa,_,readerB,sb,g⟩ := base
  obtain ⟨s,single,va,_,left⟩ := reader.single
  obtain ⟨t,singleB,vb,_,right⟩ := readerB.single
  cases (List.cons.inj (single.symm.trans sa)).1
  cases (List.cons.inj (singleB.symm.trans sb)).1
  have same : u.b.requirement = u.a.requirement :=
    by
      have mk := congrArg (fun x => NeededBinding.Requirement.mk x u.b.requirement.version) g.owner
      exact mk.trans (congrArg (NeededBinding.Requirement.mk u.need) g.ver)
  exact ⟨g.ab,g.ca,g.cb,g.roots,reader.needed,by rw [readerB.needed,same]; rfl,
    same,g.checks,imports,sa,sb,va,vb,g.ka,g.kb,
    fun e => g.diff (congrArg Key.name e), fun e => left (congrArg Key.name e),
    fun e => g.rightOther (congrArg Key.name e),fun e => g.leftOther (congrArg Key.name e),
    fun e => right (congrArg Key.name e)⟩

private def Eligible (u : Base) : Option Data → Prop
  | none => True
  | some d => d.lib.name = u.need ∧ d.lib.needed = []

private theorem eligible (file : Supplied u f d) : Eligible u (some d) :=
  ⟨file.name,file.leaf⟩

private theorem first (u : Base) (c : Option Data) :
    select (world u c).libs u.first = some u.a.lib := by
  simp [world,select,pick,named,Base.first]

private theorem second (s : Shape u) (c : Option Data) :
    select (world u c).libs u.second = some u.b.lib := by
  simp [world,select,pick,named,Base.second,show u.a.lib.name ≠ u.b.lib.name from s.ab]

private theorem last (s : Shape u) (ok : Eligible u c) :
    select (world u c).libs u.need = c.map (·.lib) := by
  have a : u.a.lib.name ≠ u.need := Ne.symm s.ca
  have b : u.b.lib.name ≠ u.need := Ne.symm s.cb
  cases c with
  | none => simp [world,select,pick,named,a,b]
  | some d =>
    obtain ⟨name,_⟩ := ok
    simp [world,select,pick,named,a,b,name]

private theorem names (s : Shape u) (ok : Eligible u c) :
    (world u c).names = [u.first,u.second,u.need] := by
  apply order_iff.mpr
  change NeededGraph.Traversal _ u.client.needed _
  rw [s.roots]
  refine .visit (by simp) ?_
  rw [select_edges,first]
  change NeededGraph.FIFO _ _ ([u.second] ++ u.a.lib.needed) _
  rw [s.na]
  refine .visit (by simp [Ne.symm s.ab]) ?_
  rw [select_edges,second s]
  change NeededGraph.FIFO _ _ ([u.need] ++ u.b.lib.needed) _
  rw [s.nb]
  refine .visit (by simp [s.ca,s.cb]) ?_
  rw [select_edges,last s ok]
  cases c with
  | none => exact .skip (by simp) .done
  | some d =>
    obtain ⟨_,deps⟩ := ok
    change NeededGraph.FIFO _ _ ([u.need] ++ d.lib.needed) _
    rw [deps]
    exact .skip (by simp) .done

private theorem valid (s : Shape u) (ok : Eligible u c) :
    ScheduleOK (world u c) (schedule u) := by
  rw [ScheduleOK,names s ok]
  exact List.reverse_perm [u.first,u.second,u.need]

private theorem files (s : Shape u) (ok : Eligible u c) :
    fileMiss (world u c).app (world u c).libs = if c.isSome then none else some u.need := by
  unfold fileMiss
  change pick _ (world u c).names = _
  rw [names s ok]
  simp only [pick,present,first,second s,last s ok]
  cases c <;> simp

theorem dependency (base : Primary h u) :
    link (world u none) (schedule u) = .dependency u.need := by
  rw [link,files (shape base) (show Eligible u none from trivial)]
  rfl

theorem dependency_failure (base : Primary h u) :
    Failure (world u none) .dependency := by
  rw [failure_iff (valid (shape base) (show Eligible u none from trivial)),dependency base]
  rfl

private theorem loaded_eq (s : Shape u) (ok : Eligible u (some d)) :
    loaded (world u (some d)).app (world u (some d)).libs = [u.a.lib,u.b.lib,d.lib] := by
  unfold loaded
  change chosen _ (world u (some d)).names = _
  rw [names s ok]
  simp [chosen,first,second s,last s ok]

private theorem check_order (s : Shape u) (ok : Eligible u (some d)) :
    (world u (some d)).checks =
      [(none,⟨u.second,u.symB.key.version⟩),(none,⟨u.first,u.symA.key.version⟩),
       (some u.first,u.a.requirement),(some u.second,u.b.requirement)] := by
  rw [World.checks,names s ok]
  simp [World.jobs,world,s.checks,s.ca,s.cb,Ne.symm s.ab]

private theorem versions (s : Shape u) (ok : Eligible u (some d)) :
    versionError (world u (some d)) =
      if u.a.requirement.version ∉ d.lib.versions then some (some u.first,u.a.requirement)
      else none := by
  have va : accepts [u.a.lib,u.b.lib,d.lib] ⟨u.first,u.symA.key.version⟩ :=
    ⟨u.a.lib,by simp,rfl,by simp [s.va]⟩
  have vb : accepts [u.a.lib,u.b.lib,d.lib] ⟨u.second,u.symB.key.version⟩ :=
    ⟨u.b.lib,by simp,rfl,by simp [s.vb]⟩
  have vc : accepts [u.a.lib,u.b.lib,d.lib] u.a.requirement ↔
      u.a.requirement.version ∈ d.lib.versions := by
    have a : u.a.lib.name ≠ u.a.requirement.owner := Ne.symm s.ca
    have b : u.b.lib.name ≠ u.a.requirement.owner := Ne.symm s.cb
    obtain ⟨name,_⟩ := ok
    simp [accepts,name,Base.need,a,b]
  rw [versionError,check_order s ok,loaded_eq s ok]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;> simp [pick,va,vb,vc,s.same,v]

private theorem requests (s : Shape u) (d : Data) :
    (world u (some d)).requests (schedule u) =
      [⟨some u.second,u.b.request⟩,⟨some u.first,u.a.request⟩,⟨none,u.frame.left⟩,⟨none,u.frame.right⟩] := by
  simp [World.requests,World.block,World.jobs,world,schedule,s.imports,s.ca,s.cb,Ne.symm s.ab]

private theorem targets (s : Shape u) (file : Supplied u f d) :
    (world u (some d)).targets =
      [⟨u.first,u.symA⟩,⟨u.second,u.symB⟩,⟨u.need,d.slot⟩,⟨u.need,d.peer⟩] := by
  rw [World.targets,loaded_eq s (eligible file)]
  simp [scope,s.sa,s.sb,file.symbols,file.name,Base.first,Base.second]

private theorem patches (s : Shape u) (file : Supplied u f d) :
    commit (world u (some d)).targets ((world u (some d)).requests (schedule u)) =
      if u.b.request.key ≠ d.peer.key then ([],some ⟨some u.second,u.b.request⟩)
      else if u.a.request.key ≠ d.slot.key then ([prior u d],some ⟨some u.first,u.a.request⟩)
      else (writes u d,none) := by
  rw [targets s file,requests s]
  have cross : d.slot.key ≠ u.b.request.key := fun e => file.cross.1 (congrArg Key.name e)
  have other : d.peer.key ≠ u.a.request.key := fun e => file.cross.2 (congrArg Key.name e)
  by_cases b : d.peer.key = u.b.request.key
  · by_cases a : d.slot.key = u.a.request.key
    · have diff : u.a.request.key ≠ u.b.request.key := a ▸ cross
      simp [commit,pick,matchesKey,s.left,s.right,s.leftB,s.rightB,s.diff,s.ka,s.kb,
        writes,prior,diff,a,b]
    · have diff : u.b.request.key ≠ u.a.request.key := b ▸ other
      simp [commit,pick,matchesKey,s.left,s.right,s.leftB,s.rightB,cross,diff,prior,
        a,Ne.symm a,b]
  · simp [commit,pick,matchesKey,s.leftB,s.rightB,cross,b,Ne.symm b]

theorem report (base : Primary h u) (file : Supplied u f d) :
    link (world u (some d)) (schedule u) =
      if u.a.requirement.version ∉ d.lib.versions then .version (some u.first,u.a.requirement)
      else if u.b.request.key ≠ d.peer.key then .symbol [] ⟨some u.second,u.b.request⟩
      else if u.a.request.key ≠ d.slot.key then .symbol [prior u d] ⟨some u.first,u.a.request⟩
      else .ready (writes u d) := by
  have s := shape base
  have ok := eligible file
  rw [link,files s ok,versions s ok,patches s file]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;> simp [v,a,b]

def Bound (u : Base) (d : Data) := Binds (world u (some d))

def Version (u : Base) (d : Data) := Failure (world u (some d)) .versionAdmission

def MissingPeer (u : Base) (d : Data) := link (world u (some d)) (schedule u) =
    .symbol [] ⟨some u.second,u.b.request⟩

def MissingSlot (u : Base) (d : Data) := link (world u (some d)) (schedule u) =
    .symbol [prior u d] ⟨some u.first,u.a.request⟩

theorem version_iff (base : Primary h u) (file : Supplied u f d) :
    Version u d ↔ u.a.requirement.version ∉ d.lib.versions := by
  rw [Version,failure_iff (valid (shape base) (eligible file)),report base file]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;> simp [v,a,b,stage]

theorem peer_iff (base : Primary h u) (file : Supplied u f d) :
    MissingPeer u d ↔ u.a.requirement.version ∈ d.lib.versions ∧
      u.b.request.key ≠ d.peer.key := by
  rw [MissingPeer,report base file]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;> simp [v,a,b]

theorem slot_iff (base : Primary h u) (file : Supplied u f d) :
    MissingSlot u d ↔ u.a.requirement.version ∈ d.lib.versions ∧
      u.b.request.key = d.peer.key ∧ u.a.request.key ≠ d.slot.key := by
  rw [MissingSlot,report base file]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;> simp [v,a,b]

theorem binds_iff (base : Primary h u) (file : Supplied u f d) :
    Bound u d ↔ u.a.requirement.version ∈ d.lib.versions ∧
      u.b.request.key = d.peer.key ∧ u.a.request.key = d.slot.key := by
  rw [Bound,binding_iff (valid (shape base) (eligible file)),report base file]
  by_cases v : u.a.requirement.version ∈ d.lib.versions <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;> simp [v,a,b]

theorem plan (base : Primary h u) (file : Supplied u f d) (ok : Bound u d) :
    RelayPatch.Plan (world u (some d)).targets
      ((world u (some d)).requests (schedule u)) (writes u d) := by
  obtain ⟨v,b,a⟩ := (binds_iff base file).mp ok
  have hit := report base file
  simp [v,b,a] at hit
  exact (RelayLink.ready_iff.mp hit).2.2

/-- Graph facts used when a separately loaded leaf contributes definitions
to lookup but cannot discharge a dependency on a different SONAME. -/
theorem scope_inputs (base : Primary h u) (file : Supplied u f d) :
    let w := world u (some d)
    NeededLink.AllFiles w.app w.libs ∧
    (Versions w ↔ u.a.requirement.version ∈ d.lib.versions) ∧
    w.targets = [⟨u.first,u.symA⟩,⟨u.second,u.symB⟩,⟨u.need,d.slot⟩,⟨u.need,d.peer⟩] ∧
    w.requests (schedule u) =
      [⟨some u.second,u.b.request⟩,⟨some u.first,u.a.request⟩,⟨none,u.frame.left⟩,⟨none,u.frame.right⟩] ∧
    u.symA.key ≠ u.a.request.key ∧ u.symB.key ≠ u.a.request.key ∧
    u.symA.key ≠ u.b.request.key ∧ u.symB.key ≠ u.b.request.key ∧
    u.symA.key ≠ u.symB.key := by
  have s := shape base
  refine ⟨NeededLink.files_iff.mp (files s (eligible file)),?_,targets s file,
    requests s d,s.left,s.right,s.leftB,s.rightB,s.diff⟩
  rw [← RelayLink.versions_iff, versions s (eligible file)]
  by_cases ok : u.a.requirement.version ∈ d.lib.versions <;> simp [ok]

end AbiLean.AliasLink
