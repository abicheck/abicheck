/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedMemory

/-!
# Exact temporally ordered table agreement

Check one backing byte per queried address at the earlier of the
current decode and the first write to that page. The last stop test
is included. Equal bytes suffice for identical decisions. Equality
of full table contents is stronger than equal decisions.
-/
namespace AbiLean.TimedRefresh
open TimedMemory
open PhaseData (Inputs Agrees initial image members body)
open PhaseFrame (Safe updates)
open OwnerPlacement (Bases)
open DiscoverWindows (Verified)
open LiveSpace (Site base)
open LiveInstall (Order)
open LiveSlices (Window)
open DataPlan (Patch)
open PhaseSchedule (Visit)
open LifetimeWindows (seed)
open DiscoverFootprint (offset)

def byteOK (x : Inputs) (b : Bases) (z : Nat) (d : Target) (edits : Edits)
    (front : List Patch) (a : Nat) :=
  backing x b d (updates x b z) edits front a ==
    (seed d.key (image x d.site).raw).files d.key (offset (a-base b d.site))

def check (x : Inputs) (b : Bases) (z : Nat) (d : Target) (edits : Edits)
    (front : List Patch) (active : Site → Bool) :=
  if active d.site then
    (body x d.site).all fun w => (List.range w.size).all fun j =>
      byteOK x b z d edits front (base b d.site+w.start+j)
  else true

def stable (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat)
    (d : Target) (edits : Edits) :=
  let ps := (SealLoop.result o x b z).reloc.writes
  (List.range (ps.length+1)).all fun n =>
    check x b z d edits (ps.take n) (v n)

def plan (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat)
    (d : Target) (edits : Edits) : TimedLoop.Plan :=
  fun front => SealLoop.read o v x b front.length
    (view x b d (updates x b z) edits front)

variable {x : Inputs} {b : Bases} {z : Nat} {d : Target} {edits : Edits}
  {front : List Patch} {active : Site → Bool} {o : Order} {v : Visit}

/-- No successful or rejected decode can generate a ninth slot. -/
theorem bounded : TimedLoop.Bounded (plan o v x b z d edits) 8 :=
  TimedLoop.all_plans o v x b _

theorem check_iff (safe : Safe x b z) (dso : d.site ≠ .app) (live : d.site ∈ members x)
    (verified : Verified x b d.site) (fits : LiveLayout.Fits x.u b front) :
    check x b z d edits front active = true ↔
      Agrees x b active (view x b d (updates x b z) edits front) := by
  let mem := view x b d (updates x b z) edits front
  have eq {w : Window} {j : Nat} (hit : w ∈ body x d.site) (lt : j < w.size) :
      let a := base b d.site+w.start+j
      byteOK x b z d edits front a = true ↔ mem a = initial x b a := by
    dsimp only [mem]
    rw [at_site safe dso live fits hit lt,original safe verified live hit lt d.key,
      Option.some.injEq,byteOK,beq_iff_eq]
  have good : check x b z d edits front active = true ↔
      (active d.site = true → ∀ w ∈ body x d.site, ∀ j < w.size,
        mem (base b d.site+w.start+j) = initial x b (base b d.site+w.start+j)) := by
    unfold check
    split
    · next yes =>
      simp only [yes,forall_const,List.all_eq_true,List.mem_range]
      exact forall_congr' fun _ => forall_congr' fun h =>
        forall_congr' fun _ => forall_congr' fun lt => eq h lt
    · next no => simp [no]
  rw [good]
  constructor
  · intro same s ms act w hit
    obtain ⟨bs,someBytes⟩ := (safe.valid.tables ms).2 w hit
    rw [someBytes]
    apply LiveMap.Maps.preserve (safe.valid.mapped safe.placed ms) someBytes
    intro j lt
    by_cases picked : s = d.site
    · subst s; exact same act w hit j lt
    · exact other safe dso picked ms fits hit lt edits
  · intro same act w hit j lt
    obtain ⟨bs,someBytes⟩ := (safe.valid.tables live).2 w hit
    have read := (same _ live act w hit).trans someBytes
    obtain ⟨len,actual⟩ := LiveMap.fetch_iff.mp read
    exact (actual j (by omega)).trans
      (LiveMap.Maps.byte (safe.valid.mapped safe.placed live) someBytes j lt).symm

theorem prefix_fits (safe : Safe x b z) (o : Order) (n : Nat) :
    LiveLayout.Fits x.u b ((SealLoop.result o x b z).reloc.writes.take n) := by
  have fits := safe.valid.fits b LiveInstall.normal
  rw [SealLoop.identity] at fits
  exact (fits.perm (o.perm _)).subset (List.take_subset _ _)

theorem stable_iff (safe : Safe x b z) (dso : d.site ≠ .app) (live : d.site ∈ members x)
    (verified : Verified x b d.site) :
    stable o v x b z d edits = true ↔
      ∀ n ≤ (SealLoop.result o x b z).reloc.writes.length,
        Agrees x b (v n) (view x b d (updates x b z) edits
          ((SealLoop.result o x b z).reloc.writes.take n)) := by
  simp only [stable,List.all_eq_true,List.mem_range,Nat.lt_succ_iff]
  exact forall_congr' fun n => forall_congr' fun _ =>
    check_iff safe dso live verified (prefix_fits safe o n)

theorem preserves (safe : Safe x b z) (dso : d.site ≠ .app) (live : d.site ∈ members x)
    (verified : Verified x b d.site) (pass : stable o v x b z d edits = true) :
    let tape := (SealLoop.result o x b z).reloc
    TimedLoop.Run (plan o v x b z d edits) [] tape.writes (some tape.stop) := by
  apply TimedLoop.baseline
  intro left right split
  have eq := (stable_iff safe dso live verified).mp pass left.length
    (by rw [split]; simp)
  rw [split,List.take_left] at eq
  unfold plan SealLoop.read
  rw [PhaseData.refresh_eq safe.valid eq]
  simp only [SealLoop.result,SealLookup.matches_tape safe.valid,Option.map]

end AbiLean.TimedRefresh
