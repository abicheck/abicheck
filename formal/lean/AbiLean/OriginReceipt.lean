/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginTrace
import AbiLean.OriginTag
import AbiLean.OriginStore
import AbiLean.DiscoverExit

/-!
# One backing object for every observed open, both mmaps and close

The sealed inventory is an external observation, independent of the
files proposed to the discovery checker. Checking bytes is exact. No
digest, name or inode comparison is used as a byte equality theorem.
-/
namespace AbiLean.OriginReceipt
open DiscoverFormat (Context need opened closed)
open DiscoverMemory (file exec)
open DiscoverPlan (fixed reservation)
open DiscoverTranscript (Evidence)
open AliasFiles (Host)
open OwnerPath (Search select)
open OwnerPlacement (Bases)
open OwnerModel (Report)
open RelayFiles (File)
open LiveSpace (Site hi base)
open OriginPlan (sites)
open OriginTrace (Row)
open OriginTag (tag)
open OriginStore (Inventory)
open GnuImage (Raw)

structure Sample where
  key : Nat
  mask : Nat
  bytes : Raw

def inventory (xs : List Sample) : Inventory := fun key => do
  let obj ← xs.find? (fun row => row.key == key)
  if obj.mask = 15 then some obj.bytes else none

abbrev Keys := Site → Nat

structure Capture where
  raw : String
  pipe : Nat
  keys : Keys
  samples : List Sample

def tagged (key : Nat) (line : String) :=
  line.replace ", 3, 0)" (", 3" ++ tag key ++ ", 0)")

def block (c : Context) (s : Search) (b : Bases) (keys : Keys) (r : Site) : List Row :=
  let path := (c.names s).path r
  let key := keys r
  let a := reservation (exec r) (hi r) (base b r)
  let d := fixed (hi r) (base b r)
  [⟨some (opened path true),"openat(AT_FDCWD</>, \"" ++ path ++
    "\", O_RDONLY|O_CLOEXEC) = 3" ++ tag key⟩,
   ⟨some a,tagged key a⟩,⟨some d,tagged key d⟩,⟨some closed,OriginTag.close key⟩]

def rows (c : Context) (s : Search) (pre : Option File) (b : Bases) (keys : Keys) :=
  (sites s pre).flatMap (block c s b keys)

def Bound (h : Host) (s : Search) (pre : Option File) (keys : Keys) (inv : Inventory) :=
  ∀ r ∈ sites s pre, ∃ f, file h s pre r = some f ∧ inv (keys r) = some f.2

def check (h : Host) (s : Search) (pre : Option File) (keys : Keys) (inv : Inventory) :=
  (sites s pre).all fun site => (file h s pre site).any fun f =>
    decide (inv (keys site) = some f.2)

def Distinct (s : Search) (pre : Option File) (cap : Capture) :=
  (cap.samples.map Sample.key).Nodup ∧ ((sites s pre).map cap.keys).Nodup

instance (s : Search) (pre : Option File) (cap : Capture) : Decidable (Distinct s pre cap) := by
  unfold Distinct
  infer_instance

def verify (c : Context) (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat)
    (e : Evidence) (cap : Capture) : Option Report :=
  (DiscoverExit.verify c h s pre b z e).filter fun _ =>
    (select s need).isSome && decide (Distinct s pre cap) &&
    check h s pre cap.keys (inventory cap.samples) &&
    decide (OriginTrace.render cap.pipe (e.trace.splitOn "\n") (rows c s pre b cap.keys) =
      some (cap.raw.splitOn "\n"))

def Accepted (v : PhaseCheck.Policy) (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (e : Evidence) (cap : Capture) (r : Report) :=
  DiscoverCheck.Certified v c h s pre b z e r ∧ DiscoverExit.Exact e r.event ∧
  (∃ f, select s need = some f) ∧ Distinct s pre cap ∧
  Bound h s pre cap.keys (inventory cap.samples) ∧
  OriginTrace.Lines cap.pipe (e.trace.splitOn "\n") (rows c s pre b cap.keys) (cap.raw.splitOn "\n")

variable {c : Context} {h : Host} {s : Search} {pre : Option File}
  {b : Bases} {z : Nat} {e : Evidence} {cap : Capture} {r : Report} {v : PhaseCheck.Policy}

theorem check_iff {keys : Keys} {inv : Inventory} :
    check h s pre keys inv = true ↔ Bound h s pre keys inv := by
  simp only [check,List.all_eq_true,Bound]
  apply forall_congr'
  intro site
  cases file h s pre site <;> simp

theorem verify_iff (v : PhaseCheck.Policy) :
    verify c h s pre b z e cap = some r ↔ Accepted v c h s pre b z e cap r := by
  simp [verify,Accepted,DiscoverExit.verify_iff v,check_iff,OriginTrace.render_iff,
    Option.isSome_iff_exists,and_assoc]

theorem Accepted.previous (a : Accepted v c h s pre b z e cap r) :
    DiscoverExit.verify c h s pre b z e = some r :=
  (DiscoverExit.verify_iff v).mpr ⟨a.1,a.2.1⟩

theorem Accepted.tape (a : Accepted v c h s pre b z e cap r) :
    ∃ t, DiscoverStrace.Trace b r.event e.trace t ∧
      ((rows c s pre b cap.keys).map Row.actual).Sublist (cap.raw.splitOn "\n") ∧
      (rows c s pre b cap.keys).map Row.plain = (DiscoverTape.effects t).filter OriginPlan.keep ∧
      (DiscoverTape.effects t).filter OriginPlan.keep =
        (sites s pre).flatMap (OriginPlan.block c s b) := by
  obtain ⟨cert,_,⟨f,hit⟩,_,_,align⟩ := a
  obtain ⟨_,⟨_,_,ms,ls,images,recorded,rfl⟩,_,_,_,_,t,_,_,trace,_,joint,_⟩ := cert
  cases DiscoverSearch.attempts_iff.mpr recorded
  exact ⟨t,trace,align.ordered.2.1,align.ordered.2.2.trans
    (congrArg (List.filter OriginPlan.keep) (OriginTrace.project trace)),
    OriginPlan.matched images hit joint⟩

end AbiLean.OriginReceipt
