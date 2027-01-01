/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportBuild

/-!
# Resolution and execution for independently selected files

The operational relation mentions the actual version records and hash
chain. Successful lookup in this relation is derived from the short
keys in the report, in both directions. Only the reference semantics
of the declared file profile is modeled here.
-/
namespace AbiLean.ExportLink
open ExportBuild ExportTables ExportMemory
open DsoLoad (Bytes)
open GnuImage (Raw Image read)
open GnuTables (Slices tag chunks_iff)

def Resolved (c d : Image) (n : Need) (e : Offer) :=
  ∃ a b hash k, AppSlices c a ∧ Slices d false b ∧ HasVersion a b ∧
    read d (tag d 4) 24 = some hash ∧ lookup b hash n.name = some k ∧ Defined b e k

theorem resolved_iff {c d : Image} {n : Need} {e : Offer}
    (ask : Imports c n) (offer : Exports d e) (same : n.library = e.library) :
    Resolved c d n e ↔ n.version = e.version ∧ n.name = e.name := by
  obtain ⟨a,b,app,lib,version⟩ := offer.admission ask same
  constructor
  · rintro ⟨a',b',h,k,p,q,accepted,got,found,_⟩
    cases Option.some.inj ((appTables_iff _ _).mpr app |>.symm.trans ((appTables_iff _ _).mpr p))
    cases Option.some.inj ((chunks_iff _ _ _).mpr lib |>.symm.trans ((chunks_iff _ _ _).mpr q))
    have yes := version.mp accepted
    obtain ⟨t,_,_,slice,hash,_,result⟩ := offer.resolution ask yes
    cases Option.some.inj ((chunks_iff _ _ _).mpr lib |>.symm.trans ((chunks_iff _ _ _).mpr slice))
    cases Option.some.inj (got.symm.trans hash)
    rw [result] at found
    exact ⟨yes,by split at found <;> simp_all only [reduceCtorEq]⟩
  · rintro ⟨yes,eq⟩
    obtain ⟨t,h,k,slice,hash,row,result⟩ := offer.resolution ask yes
    cases Option.some.inj ((chunks_iff _ _ _).mpr lib |>.symm.trans ((chunks_iff _ _ _).mpr slice))
    rw [if_pos eq] at result
    exact ⟨a,b,h,k,app,lib,version.mpr yes,hash,result,row⟩

/-- A property of a selected import and definition, before or after a
GOT write. The files supply everything except the process load bias. -/
abbrev Test := Image → Image → Need → Offer → Nat → Prop

def Linked (app : Raw) (file : Bytes) (lib : Raw) (test : Test) :=
  ∃ c d n e off, GnuImage.Profile app true c ∧ Imports c n ∧
    DataImage.Profile lib d ∧ Exports d e ∧ ExportCPU.Code c n.got off ∧
    n.library = file ∧ e.library = file ∧ Resolved c d n e ∧ test c d n e off

def Seen (value status : Nat) : Test := fun c d n e _ =>
  ∀ base, Placed base →
    let m := patched c d base n.got e.address
    ExportCPU.Observation c (words m) (ints m) value status

def Safe : Test := fun _ _ _ e off => off + 4 ≤ e.size

def Returns (app : Raw) (file : Bytes) (lib : Raw) (v : Nat) :=
  Linked app file lib (fun c d n e off => Safe c d n e off ∧ Seen v (v%256) c d n e off)

variable {client file : Bytes} {s t : Release} {p q : Entry}

theorem linked_iff (left : Admitted client file s p) (right : Admitted client file t q)
    {test : Test} {P : Prop}
    (equiv : ∀ c d, GnuImage.Profile s.app true c → Imports c p.head.need →
      ExportCPU.Code c p.head.need.got p.head.off →
      DataImage.Profile t.lib d → Exports d q.body.offer →
      read d q.body.offer.address q.body.offer.size = some q.body.data →
      (test c d p.head.need q.body.offer p.head.off ↔ P)) :
    Linked s.app file t.lib test ↔ Matches p.head q.body ∧ P := by
  obtain ⟨c,app,ask,code⟩ := left.caller
  obtain ⟨d,lib,offer,_,_,_,data⟩ := right.provider
  have same := left.same.1.trans right.same.2.1.symm
  have res := resolved_iff ask offer same
  have eq := equiv c d app ask code lib offer data
  constructor
  · rintro ⟨c',d',n,e,off,a,u,b,w,instr,_,_,found,ok⟩
    obtain ⟨rfl,rfl⟩ := Prod.mk.inj (Option.some.inj
      ((ExportParse.app_iff.mpr ⟨app,ask⟩).symm.trans (ExportParse.app_iff.mpr ⟨a,u⟩)))
    obtain ⟨rfl,rfl⟩ := Prod.mk.inj (Option.some.inj
      ((ExportParse.lib_iff.mpr ⟨lib,offer⟩).symm.trans (ExportParse.lib_iff.mpr ⟨b,w⟩)))
    cases Option.some.inj ((ExportCPU.decode_iff.mpr code).symm.trans
      (ExportCPU.decode_iff.mpr instr))
    exact ⟨res.mp found,eq.mp ok⟩
  · rintro ⟨found,ok⟩
    exact ⟨_,_,_,_,_,app,ask,lib,offer,code,left.same.1,right.same.2.1,res.mpr found,eq.mpr ok⟩

theorem binds (left : Admitted client file s p) (right : Admitted client file t q) :
    Linked s.app file t.lib (fun _ _ _ _ _ => True) ↔ Matches p.head q.body :=
  (linked_iff left right (P := True) (by intros; rfl)).trans (and_iff_left trivial)

theorem safe_iff (left : Admitted client file s p) (right : Admitted client file t q) :
    Linked s.app file t.lib Safe ↔
      Matches p.head q.body ∧ p.row.pos < q.row.cells.length := by
  apply linked_iff left right
  intros
  rw [Safe,left.same.2.2.2.1,right.extent,RecordSource.Row.off]
  omega

private theorem observed {c d : Image} {n : Need} {e : Offer} {off value status x : Nat}
    (code : ExportCPU.Code c n.got off) (first : e.address < 4096)
    (load : ∀ base, Placed base →
      ints (patched c d base n.got e.address) (base+e.address+off) = some x) :
    Seen value status c d n e off ↔ value = x ∧ status = x % 256 := by
  have run (base) (h : Placed base) :=
    ExportCPU.execute code (relocated (app := c) (lib := d) (got := n.got) h first) (load base h)
  exact ⟨fun seen => (run _ sample).observation_iff.mp (seen _ sample),
    fun eq base h => (run base h).observation_iff.mpr eq⟩

/-- Page observation includes incidental reads outside the symbol. -/
theorem physical (left : Admitted client file s p) (right : Admitted client file t q)
    (fits : q.body.offer.address + p.head.off + 4 ≤ 4096) (value status : Nat) :
    Linked s.app file t.lib (Seen value status) ↔ Matches p.head q.body ∧
      value = pageValue t.lib (q.body.offer.address + p.head.off) ∧ status = value % 256 := by
  apply linked_iff left right
  intro c d _ _ code profile _ _
  obtain ⟨_,_,_,first,_,full,_⟩ := right.provider
  obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := profile
  rw [← eq] at full ⊢
  rw [observed code first (fun _ h => ExportMemory.physical h code.got.2 full fits)]
  exact ⟨fun ⟨a,b⟩ => ⟨a,by rw [a,b]⟩,fun ⟨a,b⟩ => ⟨a,by rw [b,a]⟩⟩

/-- An in-bounds read never needs an extra mixed-image fit assumption. -/
theorem returns_iff (left : Admitted client file s p) (right : Admitted client file t q)
    (v : Nat) :
    Returns s.app file t.lib v ↔
      Matches p.head q.body ∧ q.row.cells[p.row.pos]? = some (Int.ofNat v) := by
  apply linked_iff left right
  intro c d _ _ code profile _ data
  obtain ⟨_,_,_,first,_,_,_⟩ := right.provider
  rw [← RecordBytes.read_iff right.source.valid]
  change _ ↔ RecordBytes.load q.row.data p.row.off = some v
  rw [← left.same.2.2.2.1,← right.same.2.2.2.2]
  have length := right.provider.extent.1
  unfold Safe
  by_cases fits : p.head.off + 4 ≤ q.body.offer.size
  · have bound : p.head.off + 4 ≤ q.body.data.length := by omega
    have someWord : ∃ x, RecordBytes.load q.body.data p.head.off = some x := by
      rw [RecordBytes.load,if_pos bound]; exact ⟨_,rfl⟩
    obtain ⟨x,word⟩ := someWord
    rw [observed code first (x := x) (fun _ h =>
      (subload (object h code.got.2 profile first data) bound).trans word),word]
    simp [fits,eq_comm]
    <;> omega
  · rw [RecordBytes.load,if_neg (by omega)]
    simp [fits]

theorem execution (ok : Admitted client file s p) (v : Nat) :
    Returns s.app file s.lib v ↔ p.row.value.toNat = v := by
  rw [returns_iff ok ok,ok.source.selects,and_iff_right ok.same.2.2.1,Option.some.injEq]
  change p.row.value = (v : Int) ↔ _
  have := ok.source.fits.1
  omega

end AbiLean.ExportLink
