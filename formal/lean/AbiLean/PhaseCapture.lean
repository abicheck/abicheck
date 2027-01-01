/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseMachine

/-!
# Comparing post-relocation captures with the modeled byte map

The inventory is the multiset of nonempty file-backed load ranges of
the selected objects. A row identifies an object and a link-time virtual
address. The caller supplies the measured bases. No assumption is made
about the order in which the objects or segments were enumerated.
-/
namespace AbiLean.PhaseCapture
open LiveSpace (Site base)
open PhaseData (Inputs image members initial)
open PhaseMachine (Trace)
open OwnerPlacement (Bases)
open DataPlan (applyAll)
open DataMemory (Memory)
open GnuImage (Segment)

structure Snapshot where
  site : Site
  va : Nat
  bytes : List UInt8
  deriving Repr, DecidableEq

structure Key where
  site : Site
  va : Nat
  size : Nat
  deriving DecidableEq, Repr

def Snapshot.key (r : Snapshot) : Key := ⟨r.site,r.va,r.bytes.length⟩

/-- Every possible site, address and size must occur exactly as often
as required by that site's PT_LOAD entries. Inactive sites and zero
lengths have multiplicity zero. -/
def Covers (x : Inputs) (rows : List Snapshot) : Prop :=
  ∀ (s : Site) (va size : Nat), (rows.map Snapshot.key).count (Key.mk s va size) =
    if s ∈ members x ∧ size ≠ 0 then
      ((image x s).loads.map fun p => (p.va,p.filesz)).count (va,size)
    else 0

def Matches (x : Inputs) (b : Bases) (t : Trace) (rows : List Snapshot) : Prop :=
  ∀ r ∈ rows, ∀ k, (lt : k < r.bytes.length) →
    applyAll (initial x b) t.stores (base b r.site + r.va + k) = some r.bytes[k]

private def ranges (x : Inputs) (ss : List Site) :=
  ss.flatMap fun s => (image x s).loads.map fun p => Key.mk s p.va p.filesz

private def inventory (x : Inputs) :=
  (ranges x (members x)).filter fun key => key.size != 0

/-- Compare in a single forward pass without indexed list lookups. -/
private def bytesEq (mem : Memory) : Nat → List UInt8 → Bool
  | _,[] => true
  | p,byte::rest =>
    if mem p = some byte then bytesEq mem (p+1) rest else false

def check (x : Inputs) (b : Bases) (t : Trace) (rows : List Snapshot) : Bool :=
  decide ((rows.map Snapshot.key).Perm (inventory x)) &&
    let mem := applyAll (initial x b) t.stores
    rows.all fun r => bytesEq mem (base b r.site + r.va) r.bytes

variable {x : Inputs} {b : Bases} {t : Trace} {rows other : List Snapshot}
  {s : Site}

private theorem tagged (p s : Site) (loads : List Segment) (va size : Nat) :
    (loads.map fun l => Key.mk p l.va l.filesz).count (Key.mk s va size) =
      if p = s then (loads.map fun l => (l.va,l.filesz)).count (va,size) else 0 := by
  induction loads with
  | nil => simp
  | cons l ls ih =>
    rw [List.map_cons,List.map_cons,List.count_cons,List.count_cons,ih]
    by_cases eq : p = s <;> simp [eq]

private theorem range_count (x : Inputs) (ss : List Site) (unique : ss.Nodup)
    (s : Site) (va size : Nat) :
    (ranges x ss).count (Key.mk s va size) =
      if s ∈ ss then ((image x s).loads.map fun l => (l.va,l.filesz)).count (va,size) else 0 := by
  induction ss with
  | nil => simp [ranges]
  | cons p ps ih =>
    obtain ⟨miss,tail⟩ := List.nodup_cons.mp unique
    unfold ranges at *
    rw [List.flatMap_cons,List.count_append,tagged,ih tail]
    by_cases eq : p = s
    · subst p; simp [miss]
    · simp [eq,Ne.symm eq]

private theorem multiplicity (x : Inputs) (s : Site) (va size : Nat) :
    (inventory x).count (Key.mk s va size) =
      if s ∈ members x ∧ size ≠ 0 then
        ((image x s).loads.map fun p => (p.va,p.filesz)).count (va,size)
      else 0 := by
  by_cases zero : size = 0
  · subst size
    simp [inventory,List.count_eq_zero]
  · rw [inventory,List.count_filter (by simp [zero]),range_count x _ (PhaseData.nodup x)]
    simp [zero]

private theorem inventory_iff :
    (rows.map Snapshot.key).Perm (inventory x) ↔ Covers x rows := by
  rw [List.perm_iff_count]
  constructor
  · intro ok s va size
    exact (ok (Key.mk s va size)).trans (multiplicity _ _ _ _)
  · rintro ok ⟨s,va,size⟩
    exact (ok s va size).trans (multiplicity _ _ _ _).symm

private theorem bytesEq_iff (mem : Memory) (p : Nat) (bs : List UInt8) :
    bytesEq mem p bs = true ↔ ∀ i, (lt : i < bs.length) → mem (p+i) = some bs[i] := by
  induction bs generalizing p with
  | nil => simp [bytesEq]
  | cons a bs ih =>
    rw [bytesEq]
    constructor
    · intro hit
      split at hit
      · rename_i head
        rintro (_|i) lt
        · exact head
        · simpa [Nat.add_assoc,Nat.add_comm 1 i] using
            (ih _).mp hit i (Nat.lt_of_succ_lt_succ lt)
      · contradiction
    · intro ok
      rw [if_pos (show mem p = some a from ok 0 (Nat.succ_pos _)),ih]
      intro i lt
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using ok (i+1) (Nat.succ_lt_succ lt)

theorem check_iff : check x b t rows = true ↔ Covers x rows ∧ Matches x b t rows := by
  simp only [check,Bool.and_eq_true,decide_eq_true_eq,inventory_iff,List.all_eq_true,
    bytesEq_iff,Matches]

/-- For each declared segment, a passing archive contains its actual
modeled bytes at exactly the listed link-time address and size. -/
theorem segment (ok : check x b t rows = true) (active : s ∈ members x)
    {p : Segment} (hit : p ∈ (image x s).loads) (nonempty : p.filesz ≠ 0) :
    ∃ r ∈ rows, r.site = s ∧ r.va = p.va ∧ r.bytes.length = p.filesz ∧
      LiveMap.fetch (applyAll (initial x b) t.stores) (base b s+p.va) p.filesz = some r.bytes := by
  obtain ⟨covers,bytes⟩ := check_iff.mp ok
  have found : Key.mk s p.va p.filesz ∈ rows.map Snapshot.key := by
    rw [← List.count_pos_iff,covers,if_pos ⟨active,nonempty⟩,List.count_pos_iff]
    exact List.mem_map_of_mem _ hit
  obtain ⟨r,member,eq⟩ := List.mem_map.mp found
  obtain ⟨site,va,size⟩ := Key.mk.inj eq
  refine ⟨r,member,site,va,size,LiveMap.fetch_iff.mpr ⟨size,?_⟩⟩
  intro k lt
  rw [← site,← va,List.getElem?_eq_getElem lt]
  exact bytes r member k lt

theorem check_perm (perm : rows.Perm other) : check x b t rows = check x b t other := by
  apply Bool.eq_iff_iff.mpr
  rw [check_iff,check_iff,← inventory_iff,← inventory_iff]
  constructor
  · rintro ⟨covers,bytes⟩
    exact ⟨(perm.map _).symm.trans covers,fun r h => bytes r (perm.mem_iff.mpr h)⟩
  · rintro ⟨covers,bytes⟩
    exact ⟨(perm.map _).trans covers,fun r h => bytes r (perm.mem_iff.mp h)⟩

theorem no_extra (ok : check x b t rows = true) {r : Snapshot} (hit : r ∈ rows) :
    r.site ∈ members x ∧ r.bytes.length ≠ 0 ∧ ∃ p ∈ (image x r.site).loads,
      p.va = r.va ∧ p.filesz = r.bytes.length := by
  have present : 0 < (rows.map Snapshot.key).count (Key.mk r.site r.va r.bytes.length) :=
    List.count_pos_iff.mpr (List.mem_map_of_mem Snapshot.key hit)
  rw [(check_iff.mp ok).1] at present
  split at present
  · rename_i valid
    obtain ⟨p,hp,pair⟩ := List.mem_map.mp (List.count_pos_iff.mp present)
    exact ⟨valid.1,valid.2,p,hp,Prod.mk.inj pair⟩
  · exact (Nat.lt_irrefl _ present).elim

end AbiLean.PhaseCapture
