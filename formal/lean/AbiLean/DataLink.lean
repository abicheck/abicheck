/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataFiles
import AbiLean.RelayLink

/-!
# Eager binding for a data import and two function imports

Derive the search order, version checks, and exact link report from parsed
tables. The provider's local RELATIVE relocation needs no symbol lookup.
-/
namespace AbiLean.DataLink
open DataFiles RelayLink
open RelayPatch (Write commit)
open NeededBinding (Definition Library Key matchesKey scope)
open NeededGraph (order_iff)
open NeededLink (select named select_edges fileMiss loaded present chosen accepts)
open DsoScope (pick)

def world (u : Base) (candidate : Option Data) : World :=
  ⟨u.client, [u.a.lib,u.b] ++ (candidate.map (·.info.lib)).toList,
    fun x => if x = u.first then ⟨[u.a.requirement],[u.a.request]⟩ else ⟨[],[]⟩⟩

def schedule (u : Base) : Schedule := [u.need,u.second,u.first]

def writes (u : Base) (d : Data) : List Write :=
  [⟨⟨some u.first,u.a.request⟩,⟨u.need,d.slot⟩⟩,
   ⟨⟨none,u.frame.left⟩,⟨u.first,u.symA⟩⟩,
   ⟨⟨none,u.frame.right⟩,⟨u.second,u.symB⟩⟩]

variable {u : Base} {h : Host} {f : RelayFiles.File} {d : Data} {c : Option Data}

private structure Shape (u : Base) : Prop where
  ab : u.first ≠ u.second
  ca : u.need ≠ u.first
  cb : u.need ≠ u.second
  roots : u.client.needed = [u.first,u.second]
  na : u.a.lib.needed = [u.need]
  nb : u.b.needed = []
  checks : u.client.requirements =
    [⟨u.second,u.symB.key.version⟩,⟨u.first,u.symA.key.version⟩]
  imports : u.client.imports = [u.frame.left,u.frame.right]
  sa : u.a.lib.symbols = [u.symA]
  sb : u.b.symbols = [u.symB]
  va : u.a.lib.versions = [u.symA.key.version]
  vb : u.b.versions = [u.symB.key.version]
  ka : u.frame.left.key = u.symA.key
  kb : u.frame.right.key = u.symB.key
  diff : u.symA.key ≠ u.symB.key
  left : u.symA.key ≠ u.a.request.key
  right : u.symB.key ≠ u.a.request.key

private theorem versionB {i : GnuImage.Image} {lib : Library} {s : Definition}
    (shared : GnuTables.Shared i lib) (single : lib.symbols = [s]) :
    lib.versions = [s.key.version] := by
  obtain ⟨t,_,_,rfl⟩ := shared
  have eq : GnuTables.symbol t = s := (List.cons.inj single).1
  subst s
  rfl

private theorem shape (base : Primary h u) : Shape u := by
  obtain ⟨_,_,⟨imports,_⟩,_,reader,sa,_,shared,sb,_,_,ab,ca,cb,roots,nb,checks,ka,kb,
    diff,right,_⟩ := base
  obtain ⟨s,single,va,_,left⟩ := reader.single
  have eq : s = u.symA := (List.cons.inj (single.symm.trans sa)).1
  subst s
  exact ⟨ab,ca,cb,roots,reader.needed,nb,checks,imports,sa,sb,va,versionB shared sb,ka,kb,
    fun e => diff (congrArg Key.name e), fun e => left (congrArg Key.name e),
    fun e => right (congrArg Key.name e)⟩

private def Eligible (u : Base) : Option Data → Prop
  | none => True
  | some d => d.info.lib.name = u.need ∧ d.info.lib.needed = []

/-- Only the exported interface is used in graph lookup. Data access
and initialization requirements belong to the memory profile. -/
structure Export (u : Base) (d : Data) : Prop where
  name : d.info.lib.name = u.need
  leaf : d.info.lib.needed = []
  symbol : d.info.lib.symbols = [d.slot]

theorem exported (file : Supplied u f d) : Export u d := by
  obtain ⟨_,provider,symbol,_,name,_⟩ := file
  obtain ⟨_,_,_,deps,_⟩ := provider.single
  exact ⟨name,deps,symbol⟩

private theorem eligible (file : Export u d) : Eligible u (some d) :=
  ⟨file.name,file.leaf⟩

private theorem first (u : Base) (c : Option Data) :
    select (world u c).libs u.first = some u.a.lib := by
  simp [world,select,pick,named,Base.first]

private theorem second (s : Shape u) (c : Option Data) :
    select (world u c).libs u.second = some u.b := by
  simp [world,select,pick,named,Base.second,show u.a.lib.name ≠ u.b.name from s.ab]

private theorem last (s : Shape u) (ok : Eligible u c) :
    select (world u c).libs u.need = c.map (·.info.lib) := by
  have a : u.a.lib.name ≠ u.need := Ne.symm s.ca
  have b : u.b.name ≠ u.need := Ne.symm s.cb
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
  change NeededGraph.FIFO _ _ ([u.need] ++ u.b.needed) _
  rw [s.nb]
  refine .visit (by simp [s.ca,s.cb]) ?_
  rw [select_edges,last s ok]
  cases c with
  | none => exact .done
  | some d =>
    obtain ⟨_,deps⟩ := ok
    change NeededGraph.FIFO _ _ d.info.lib.needed _
    rw [deps]
    exact .done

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
    loaded (world u (some d)).app (world u (some d)).libs = [u.a.lib,u.b,d.info.lib] := by
  unfold loaded
  change chosen _ (world u (some d)).names = _
  rw [names s ok]
  simp [chosen,first,second s,last s ok]

private theorem check_order (s : Shape u) (ok : Eligible u (some d)) :
    (world u (some d)).checks =
      [(none,⟨u.second,u.symB.key.version⟩),(none,⟨u.first,u.symA.key.version⟩),
       (some u.first,u.a.requirement)] := by
  rw [World.checks,names s ok]
  simp [World.jobs,world,s.checks,s.ca,Ne.symm s.ab]

private theorem versions (s : Shape u) (ok : Eligible u (some d)) :
    versionError (world u (some d)) =
      if u.a.requirement.version ∉ d.info.lib.versions then some (some u.first,u.a.requirement)
      else none := by
  have va : accepts [u.a.lib,u.b,d.info.lib] ⟨u.first,u.symA.key.version⟩ :=
    ⟨u.a.lib,by simp,rfl,by simp [s.va]⟩
  have vb : accepts [u.a.lib,u.b,d.info.lib] ⟨u.second,u.symB.key.version⟩ :=
    ⟨u.b,by simp,rfl,by simp [s.vb]⟩
  have vc : accepts [u.a.lib,u.b,d.info.lib] u.a.requirement ↔
      u.a.requirement.version ∈ d.info.lib.versions := by
    have a : u.a.lib.name ≠ u.a.requirement.owner := Ne.symm s.ca
    have b : u.b.name ≠ u.a.requirement.owner := Ne.symm s.cb
    obtain ⟨name,_⟩ := ok
    simp [accepts,name,Base.need,a,b]
  rw [versionError,check_order s ok,loaded_eq s ok]
  simp [pick,va,vb,vc]

private theorem requests (s : Shape u) (d : Data) :
    (world u (some d)).requests (schedule u) =
      [⟨some u.first,u.a.request⟩,⟨none,u.frame.left⟩,⟨none,u.frame.right⟩] := by
  simp [World.requests,World.block,World.jobs,world,schedule,s.imports,s.ca,Ne.symm s.ab]

private theorem targets (s : Shape u) (supplied : Export u d) :
    (world u (some d)).targets = [⟨u.first,u.symA⟩,⟨u.second,u.symB⟩,⟨u.need,d.slot⟩] := by
  rw [World.targets,loaded_eq s (eligible supplied)]
  obtain ⟨name,_,slot⟩ := supplied
  simp [scope,s.sa,s.sb,slot,name,Base.first,Base.second]

private theorem patches (s : Shape u) (supplied : Export u d) :
    commit (world u (some d)).targets ((world u (some d)).requests (schedule u)) =
      if u.a.request.key ≠ d.slot.key then ([],some ⟨some u.first,u.a.request⟩)
      else (writes u d,none) := by
  rw [targets s supplied,requests s]
  by_cases eq : d.slot.key = u.a.request.key
  · simp [commit,pick,matchesKey,s.left,s.right,s.diff,s.ka,s.kb,writes,eq]
  · simp [commit,pick,matchesKey,s.left,s.right,eq,Ne.symm eq]

namespace Export

theorem link_eq (base : Primary h u) (supplied : Export u d) :
    link (world u (some d)) (schedule u) =
      if u.a.requirement.version ∉ d.info.lib.versions then .version (some u.first,u.a.requirement)
      else if u.a.request.key ≠ d.slot.key then .symbol [] ⟨some u.first,u.a.request⟩
      else .ready (writes u d) := by
  have s := shape base
  have ok := eligible supplied
  rw [link,files s ok,versions s ok,patches s supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;>
    by_cases k : u.a.request.key = d.slot.key <;> simp [v,k]

theorem version_iff (base : Primary h u) (supplied : Export u d) :
    link (world u (some d)) (schedule u) = .version (some u.first,u.a.requirement) ↔
      u.a.requirement.version ∉ d.info.lib.versions := by
  rw [link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;>
    by_cases k : u.a.request.key = d.slot.key <;> simp [v,k]

theorem symbol_iff (base : Primary h u) (supplied : Export u d) :
    link (world u (some d)) (schedule u) = .symbol [] ⟨some u.first,u.a.request⟩ ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key ≠ d.slot.key := by
  rw [link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;> simp [v]

theorem ready_iff (base : Primary h u) (supplied : Export u d) :
    link (world u (some d)) (schedule u) = .ready (writes u d) ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key = d.slot.key := by
  rw [link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;> simp [v]

theorem version_failure_iff (base : Primary h u) (supplied : Export u d) :
    Failure (world u (some d)) .versionAdmission ↔
      u.a.requirement.version ∉ d.info.lib.versions := by
  rw [failure_iff (valid (shape base) (eligible supplied)),link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;>
    by_cases k : u.a.request.key = d.slot.key <;> simp [stage,v,k]

theorem symbol_failure_iff (base : Primary h u) (supplied : Export u d) :
    Failure (world u (some d)) .name ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key ≠ d.slot.key := by
  rw [failure_iff (valid (shape base) (eligible supplied)),link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;>
    by_cases k : u.a.request.key = d.slot.key <;> simp [stage,v,k]

theorem binds_iff (base : Primary h u) (supplied : Export u d) :
    Binds (world u (some d)) ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key = d.slot.key := by
  rw [binding_iff (valid (shape base) (eligible supplied)),link_eq base supplied]
  by_cases v : u.a.requirement.version ∈ d.info.lib.versions <;>
    by_cases k : u.a.request.key = d.slot.key <;> simp [v,k]

end Export

theorem link_eq (base : Primary h u) (supplied : Supplied u f d) :
    link (world u (some d)) (schedule u) =
      if u.a.requirement.version ∉ d.info.lib.versions then .version (some u.first,u.a.requirement)
      else if u.a.request.key ≠ d.slot.key then .symbol [] ⟨some u.first,u.a.request⟩
      else .ready (writes u d) :=
  Export.link_eq base (exported supplied)

theorem version_iff (base : Primary h u) (supplied : Supplied u f d) :
    link (world u (some d)) (schedule u) = .version (some u.first,u.a.requirement) ↔
      u.a.requirement.version ∉ d.info.lib.versions :=
  Export.version_iff base (exported supplied)

theorem symbol_iff (base : Primary h u) (supplied : Supplied u f d) :
    link (world u (some d)) (schedule u) = .symbol [] ⟨some u.first,u.a.request⟩ ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key ≠ d.slot.key :=
  Export.symbol_iff base (exported supplied)

theorem ready_iff (base : Primary h u) (supplied : Supplied u f d) :
    link (world u (some d)) (schedule u) = .ready (writes u d) ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key = d.slot.key :=
  Export.ready_iff base (exported supplied)

theorem version_failure_iff (base : Primary h u) (supplied : Supplied u f d) :
    Failure (world u (some d)) .versionAdmission ↔
      u.a.requirement.version ∉ d.info.lib.versions :=
  Export.version_failure_iff base (exported supplied)

theorem symbol_failure_iff (base : Primary h u) (supplied : Supplied u f d) :
    Failure (world u (some d)) .name ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key ≠ d.slot.key :=
  Export.symbol_failure_iff base (exported supplied)

theorem binds_iff (base : Primary h u) (supplied : Supplied u f d) :
    Binds (world u (some d)) ↔
      u.a.requirement.version ∈ d.info.lib.versions ∧ u.a.request.key = d.slot.key :=
  Export.binds_iff base (exported supplied)

end AbiLean.DataLink
