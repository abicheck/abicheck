/- SPDX-License-Identifier: Apache-2.0 -/
import SealMinimum
import DiscoverPinned
import AbiLean.DiscoverCheck

/-!
# Identical discovery observations with different reads

Only the two operand words of the pinned disjoint provider change. The two
differences cancel in the actual client arithmetic. An accepted log and
syscall stream therefore cannot authenticate the provider payload.
-/
namespace AbiLean.DiscoverAmbiguity
open AliasWitness (host disjointRaw)
open AliasFiles (Base Data Primary Supplied)
open AliasModel (Seen success)
open OwnerPlacement (Bases Placed)
open OwnerPath (Search select)
open OwnerModel (Report)
open DiscoverFormat (Context need)
open DiscoverImages (Shape Fits)
open DiscoverPlan (plan)
open DiscoverCheck (verify)
open DiscoverTranscript (Evidence)
open RelayFiles (File)
open SealAtlas (classify encode)
open PageModel (normal)
set_option maxRecDepth 60000
set_option maxHeartbeats 30000000

def old : File := (need,disjointRaw)
def change (f : File) : File := (f.1,AliasEdit.put f.2 8188 8192 6 27)
def new := change old
def path (f : File) := OwnerPath.two need (some f) none
def report (x y : Nat) : Report := ⟨some ⟨false,false,12284,12288⟩,.returned x y 123⟩

structure Ready (l : Shape) (u : Base) (d : Data) (f : File) (x y : Nat) : Prop where
  main : Primary host u
  file : Supplied u f d
  bound : AliasLink.Bound u d
  p : d.p = 12284
  q : d.q = 12288
  safe : SealGuard.extraOK (some f) = true
  shape : Fits f false l
  seen : Seen host (some f) normal (.returned x y 123)

variable {l : Shape} {u : Base} {d : Data} {f : File} {b : Bases} {z x y : Nat} {c : Context}

private theorem initial (fit : Fits f false l) (safe : SealGuard.extraOK (some f) = true)
    (oldRun : Seen host (some f) normal (.returned 7 11 123))
    (room : AliasReach.certificate (some f) 12284 12288 4096 = true) :
    ∃ u d, Ready l u d f 7 11 ∧ AliasEdit.Room d 4096 := by
  have event := oldRun
  cases oldRun with
  | @ran u g d _ main present file bound _ =>
    cases Option.some.inj present
    have typed := (AliasTables.owner_iff d.img d).mpr ⟨rfl,file.2.1⟩
    simp [AliasReach.certificate,(PageImage.parse_iff _ _).mpr file.1,typed] at room
    exact ⟨u,d,⟨main,file,bound,room.1,room.2.1,safe,fit,event⟩,room.2.2⟩

theorem seed : ∃ l u d, Ready l u d old 7 11 ∧ AliasEdit.Room d 4096 := by
  have read : (DiscoverImages.optional (some old)).isSome = true :=
    DiscoverPinned.files .disjoint
  obtain ⟨l,ok⟩ := Option.isSome_iff_exists.mp read
  cases l with
  | none => exact False.elim (DiscoverImages.optional_iff.mp ok)
  | some l =>
    have safe := List.all_eq_true.mp SealGuard.guarded AliasWitness.disjoint
      (List.mem_of_getElem? (n := 2) rfl)
    exact ⟨l,initial (DiscoverImages.optional_iff.mp ok) safe AliasWitness.baseline LiveMinimum.room⟩

theorem retained (f : File) (size : 8196 ≤ f.2.size) :
    DataPrefix.Same f.2 (change f).2 4096 := by
  refine ⟨AliasEdit.size _ _ _ _ _,?_⟩
  intro off n fit
  apply List.ext_getElem?
  intro i
  rw [GnuImage.slice_eq,GnuImage.slice_eq,List.getElem?_take,List.getElem?_take,
    List.getElem?_drop,List.getElem?_drop]
  split
  · change (AliasEdit.put f.2 8188 8192 6 27)[off+i]? = f.2[off+i]?
    exact AliasEdit.outside (by omega) (by omega) (by omega)
  · rfl

private theorem installed {a v : Nat} (bound : a+4 ≤ f.2.size)
    (hit : DataMemory.load (AliasBytes.place (fun j => f.2[j]?) 8188 4 8192 4 6 27) a 4 = some v) :
    DataMemory.load (fun j => (change f).2[j]?) a 4 = some v := by
  refine Eq.trans (DataMemory.load_same ?_) hit
  intro j lt
  have fit : a+j < f.2.size := by omega
  obtain ⟨_,ok⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present hit lt)
  simp [change,AliasEdit.put,Array.getElem?_eq_getElem,Array.getElem_ofFn,fit,ok]

theorem changed (one : Ready l u d f 7 11) (room : AliasEdit.Room d 4096) :
    ∃ t, Ready l u t (change f) 6 27 := by
  obtain ⟨main,file,bound,p,q,safe,⟨geo,size,overlay⟩,_⟩ := one
  change l.size = 16384 at size
  have fit : 8196 ≤ f.2.size := by have := overlay.bounds.2.2.2; omega
  have same := retained f fit
  have eq : d.img.raw = f.2 := by
    obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := file.1
    exact eq
  have same' : DataPrefix.Same d.img.raw (change f).2 4096 := eq.symm ▸ same
  let t := {d with img := {d.img with raw := (change f).2}}
  have ⟨front,dyn,_,_,_,_,_,_,seg,member,flags,a,b,_,_⟩ := room
  have oldProfile : PageImage.Profile d.img.raw d.img := eq.symm ▸ file.1
  have next : PageImage.Profile (change f).2 t.img :=
    AliasEdit.profile oldProfile same' front (fun s h => of_decide_eq_true (List.all_eq_true.mp dyn s h))
  have nextFile : Supplied u (change f) t :=
    ⟨next,AliasEdit.metadata file.2.1 room same',file.2.2⟩
  have ready := (AliasLink.binds_iff main nextFile).mpr ((AliasLink.binds_iff main file).mp bound)
  have keep := SealMinimum.stable file.1 oldProfile same' front next safe
  have ge := (DiscoverMap.stable file.1.1 same front).trans (DiscoverMap.decode_iff.mpr geo)
  refine ⟨t,main,nextFile,ready,p,q,keep,⟨DiscoverMap.decode_iff.mp ge,size,
    overlay.retain same front⟩,.ran main rfl nextFile ready
    (.returned rfl (by intro i _; simp [PageModel.policy,normal]) ?_
      (by intro i _; simp [PageModel.policy,normal]) ?_)⟩
  all_goals
    have addr : seg.va = seg.offset + 4096 := by
      obtain ⟨_,_,_,loads,⟨roFlag,_⟩,_,_,_,_,_,_,_,_,rwVA,_⟩ := overlay
      obtain ⟨_,_,_,_,found,_,_,_,pair,_⟩ := file.1
      rw [← found,loads] at pair
      rw [pair] at member
      simp only [List.mem_cons,List.not_mem_nil,or_false] at member
      change _ = 4 at roFlag
      rcases member with rfl | rfl
      · omega
      · exact rwVA
  · have cov : GnuImage.Covers (change f).2 seg d.p 4 := by
      unfold GnuImage.Covers; rw [same'.size]; exact a
    apply AliasEdit.from_raw next member cov
    rw [show GnuImage.offsetOf seg d.p = 8188 by unfold GnuImage.offsetOf; have := a.1; omega]
    exact installed (by omega) (AliasBytes.place_left _ (by decide) 8192 4 27)
  · have cov : GnuImage.Covers (change f).2 seg d.q 4 := by
      unfold GnuImage.Covers; rw [same'.size]; exact b
    apply AliasEdit.from_raw next member cov
    rw [show GnuImage.offsetOf seg d.q = 8192 by unfold GnuImage.offsetOf; have := b.1; omega]
    have joint : AliasBytes.Joint 8188 4 8192 4 6 27 :=
      (AliasBytes.separate (.inl (by decide))).mpr ⟨by decide,by decide⟩
    exact installed fit (AliasBytes.place_right _ (by decide) (AliasBytes.joint_iff.mp joint).2.2)

theorem Ready.name (one : Ready l u d f x y) : u.need = need := by
  have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨u,one.main,rfl⟩).symm.trans
    OwnerWitness.client)
  exact (congrArg OwnerModel.Demand.need eq).trans DiscoverPinned.need_eq

theorem Ready.hit (one : Ready l u d f x y) : f.1 = need := one.file.2.2.1.trans one.name

theorem Ready.attempts (one : Ready l u d f x y) :
    DiscoverSearch.attempts (path f) need = [(0,some f)] := by
  have yes : OwnerPath.Hit (path f) need 0 f := by
    have h := one.hit
    rcases f with ⟨name,raw⟩
    change name = need at h
    subst name
    exact ⟨rfl,0,rfl,rfl⟩
  exact DiscoverSearch.found (pre := []) (post := [1]) rfl (by simp [OwnerPath.Miss]) yes

theorem Ready.won (one : Ready l u d f x y) :
    DiscoverSearch.winner (path f) need = some 0 ∧ OwnerPath.Chosen (path f) need (some f) :=
  DiscoverSearch.last_iff.mp (by rw [one.attempts]; rfl)

def Runs (f : File) (x y : Nat) (b : Bases) (z : Nat) :=
  (∃ i, SealDomain.parse host (path f) none b z = some i ∧ classify i = .single) ∧
  ∀ v, SealCertificate.Observed v host (path f) none b z normal (encode .single) (report x y)

theorem Ready.runs (one : Ready l u d f x y) (placed : Placed b) (debug : z < 2^64) :
    Runs f x y b z := by
  have chosen : OwnerPath.Chosen (path f) u.need (some f) := by rw [one.name]; exact one.won.2
  obtain ⟨phase,pageOK⟩ := Bool.and_eq_true_iff.mp one.safe
  have accepted := PhaseGuard.single one.main one.file phase placed debug
  have parsed : SealDomain.parse host (path f) none b z = some (some ⟨u,d,none⟩) :=
    SealDomain.parse_iff.mpr
      ⟨.single one.main chosen rfl one.file (PhaseFiles.guard_iff.mp accepted),
        SealGuard.pages one.main one.file pageOK (by simp) placed⟩
  have single : classify (some ⟨u,d,none⟩) = .single := by
    obtain ⟨ver,right,left⟩ := (AliasLink.binds_iff one.main one.file).mp one.bound
    rw [one.file.2.1.exports.2.2.1,List.mem_singleton] at ver
    simp [classify,SealLookup.choose,ver,right,left]
  refine ⟨⟨_,parsed,single⟩,?_⟩
  intro v
  apply (SealProjection.parses placed parsed).mpr
  refine ⟨by rw [single],?_⟩
  rw [OwnerSearch.inspect_of one.main,OwnerPath.select_iff.mpr chosen,OwnerSingle.plain one.main one.file,
    one.seen.checked]
  simp only [Option.map,OwnerSingle.attach,one.p,one.q,report]

variable {g : File} {t : Data} {x' y' : Nat}

theorem common_names (one : Ready l u d f x y) (two : Ready l u t g x' y') (c : Context) :
    c.names (path f) = c.names (path g) := by
  simp only [DiscoverFormat.Context.names,one.won.1,two.won.1]

theorem common_plan (one : Ready l u d f x y) (two : Ready l u t g x' y')
    (valid : c.valid none = true) (b : Bases) :
    ∃ p, plan c host (path f) none b = some p ∧ plan c host (path g) none b = some p := by
  obtain ⟨left,ha⟩ := Option.isSome_iff_exists.mp DiscoverPinned.readers.1
  obtain ⟨right,hb⟩ := Option.isSome_iff_exists.mp DiscoverPinned.readers.2
  let maps : DiscoverImages.Maps := ⟨left,right,some l,none⟩
  refine ⟨DiscoverPlan.render c (path f) b maps [(0,some f)],?_,?_⟩
  · exact DiscoverPlan.plan_iff.mpr ⟨valid,rfl,maps,_,⟨DiscoverImages.read_iff.mp ha,
      DiscoverImages.read_iff.mp hb,⟨_,one.won.2,one.shape⟩,trivial⟩,
      DiscoverSearch.attempts_iff.mp one.attempts,rfl⟩
  · exact DiscoverPlan.plan_iff.mpr ⟨valid,rfl,maps,_,⟨DiscoverImages.read_iff.mp ha,
      DiscoverImages.read_iff.mp hb,⟨_,two.won.2,two.shape⟩,trivial⟩,
      DiscoverSearch.attempts_iff.mp two.attempts,rfl⟩

private theorem same_trace (b : Bases) (s : String) (x y x' y' : Nat) :
    DiscoverStrace.parse b (report x y).event s =
      DiscoverStrace.parse b (report x' y').event s := by
  have step (l : String) :
      DiscoverStrace.line b (report x y).event l =
      DiscoverStrace.line b (report x' y').event l := by
    unfold DiscoverStrace.line
    cases DiscoverStrace.lex l with
    | none => rfl
    | some tok => cases tok <;> rfl
  unfold DiscoverStrace.parse
  induction s.splitOn "\n" with
  | nil => rfl
  | cons h ss ih => rw [DiscoverStrace.lines,DiscoverStrace.lines,step,ih]

private theorem same_check (p : DiscoverTape.Plan) (n : SealText.Names) (b : Bases)
    (e : Evidence) (ev : List SealScript.Mark) (t : DiscoverTape.Trace)
    (calls : List SealOffsets.Mark) (x y x' y' : Nat) :
    DiscoverTranscript.agrees p n b e ev (report x y) t calls =
      DiscoverTranscript.agrees p n b e ev (report x' y') t calls := by
  have ext : SealReceipt.extras b (report x y).event =
      SealReceipt.extras b (report x' y').event := by
    funext tail
    cases tail with
    | nil => rfl
    | cons a rest => cases rest <;> rfl
  have code : SealReceipt.code (report x y).event = SealReceipt.code (report x' y').event := rfl
  simp only [DiscoverTranscript.agrees,SealReceipt.agrees,ext,code]

private theorem passes (one : Ready l u d f x y) (placed : Placed b)
    (debug : z < 2^64) {p : DiscoverTape.Plan} (planOK : plan c host (path f) none b = some p)
    (e : Evidence) :
    verify c host (path f) none b z e = some (report x y) ↔
      SealNames.named (c.names (path f)) (path f) none = true ∧
      ∃ t calls, DiscoverStrace.parse b (report x y).event e.trace = some t ∧
        SealOffsets.align e.log (DiscoverTape.ops t) = some calls ∧
        DiscoverTranscript.agrees p (c.names (path f)) b e (encode .single) (report x y) t calls = true := by
  have run := (SealCertificate.projection placed).mpr ((one.runs placed debug).2 PhaseCheck.ordinary)
  simp only [verify,planOK,bind,Option.some_bind,DiscoverTranscript.verify,
    DiscoverPinned.names,decide_eq_true placed,Bool.true_and,Bool.and_true,
    Option.ite_none_right_eq_some,run,Option.bind_eq_some]
  apply and_congr_right
  intro _
  constructor
  · rintro ⟨t,ht,m,hm,ok,_⟩
    exact ⟨t,m,ht,hm,ok⟩
  · rintro ⟨t,m,ht,hm,ok⟩
    exact ⟨t,ht,m,hm,ok,trivial⟩

theorem transfer (one : Ready l u d f x y) (two : Ready l u t g x' y')
    (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64) (e : Evidence) :
    verify c host (path f) none b z e = some (report x y) ↔
    verify c host (path g) none b z e = some (report x' y') := by
  obtain ⟨_,a,b'⟩ := common_plan one two valid b
  have names := common_names one two c
  rw [passes one placed debug a,passes two placed debug b',names]
  have named : SealNames.named (c.names (path g)) (path f) none =
      SealNames.named (c.names (path g)) (path g) none := by
    rw [SealNames.named,SealNames.named,show SealNames.bytes "libshared.so.1" = need from rfl,
      OwnerPath.select_iff.mpr one.won.2,
      OwnerPath.select_iff.mpr two.won.2]
    rfl
  simp only [named,same_trace b e.trace x y x' y',
    same_check _ _ _ _ _ _ _ x y x' y']

theorem files : ∃ l u d t, Ready l u d old 7 11 ∧ Ready l u t new 6 27 := by
  obtain ⟨l,u,d,one,room⟩ := seed
  obtain ⟨t,two⟩ := changed one room
  exact ⟨l,u,d,t,one,two⟩

theorem distinct : old.2 ≠ new.2 ∧ DataPrefix.Same old.2 new.2 4096 := by
  obtain ⟨_,_,_,_,one,two⟩ := files
  have span := one.shape.2.2.bounds.2.2.2
  rw [one.shape.2.1] at span
  refine ⟨?_,retained old (Nat.le_trans (by decide) span)⟩
  intro same
  have eq : old = new := Prod.ext rfl same
  have before := one.seen
  rw [eq] at before
  cases before.unique two.seen

/-- The plan and the complete typed suffix are fixed independently of the
evidence. Both actual executions exist. Verification against either file
accepts exactly the same evidence, returning different pairs on success. -/
theorem collision (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64) :
    Runs old 7 11 b z ∧ Runs new 6 27 b z ∧
    c.names (path old) = c.names (path new) ∧
    (∃ p, plan c host (path old) none b = some p ∧ plan c host (path new) none b = some p) ∧
    ∀ e, verify c host (path old) none b z e = some (report 7 11) ↔
      verify c host (path new) none b z e = some (report 6 27) := by
  obtain ⟨_,_,_,_,one,two⟩ := files
  exact ⟨one.runs placed debug,two.runs placed debug,common_names one two c,
    common_plan one two valid b,transfer one two valid placed debug⟩

theorem accepted (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
    {e : Evidence} {r : Report} (ok : verify c host (path old) none b z e = some r) :
    r = report 7 11 ∧ verify c host (path new) none b z e = some (report 6 27) := by
  obtain ⟨⟨_,run⟩,_,_,_,pass⟩ := collision valid placed debug
  have cert := (DiscoverCheck.verify_iff PhaseCheck.ordinary).mp ok
  obtain ⟨_,_,parsed,_,result⟩ := cert.projection
  have hit := ((SealProjection.parses placed parsed).mp (run PhaseCheck.ordinary)).2
  have eq := Option.some.inj (result.symm.trans hit)
  exact ⟨eq,(pass e).mp (eq ▸ ok)⟩

#print axioms distinct
#print axioms collision
#print axioms accepted
end AbiLean.DiscoverAmbiguity
