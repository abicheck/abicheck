/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveConflict
import AbiLean.LiveInstall

/-!
# Exact byte checks for placed metadata and fresh relocation

The windows include the entire dynamic segment and every table fetched
by the client, readers and data providers. The check inspects only the
writes in the resolved tape. Even an overlapping store is safe if it
preserves every covered metadata byte. Exactness here concerns raw
fetches under arbitrary prefixes of permutations. A changed fetch need
not change the decoded plan or the eventual behavior of a particular run.
-/
namespace AbiLean.LiveExact
open LiveConflict (relocate check Mapped Needed)
open LiveSlices (Window Available)
open LiveMap (Maps Family)
open LiveInstall (Order Single Dual)
open LiveLoop (Stable)
open LivePlan (Status)
open AliasFiles (Base Data Host Primary Supplied)
open RelayFiles (File)
open OwnerFiles (Preload Leaf)
open OwnerPlacement (Bases Placed)
open DataPlan (Patch applyAll)
open DataMemory (Memory)

def hostWindows (u : Base) (b : Bases) : List Window :=
  relocate 0 (LiveRead.app u.app) ++
  relocate b.left (LiveRead.reader u.left) ++
  relocate b.right (LiveRead.reader u.right)

def singleWindows (u : Base) (d : Data) (b : Bases) :=
  hostWindows u b ++ relocate b.owner (LiveRead.leaf d.img)

def dualWindows (u : Base) (d t : Data) (b : Bases) :=
  singleWindows u d b ++ relocate b.extra (LiveRead.leaf t.img)

def singleOK (u : Base) (d : Data) (b : Bases) :=
  check (LiveMap.single u d b.toBases) (singleWindows u d b) (LivePlan.single u d b).writes

def dualOK (u : Base) (d t : Data) (b : Bases) :=
  check (OwnerPlacement.initial u d t b) (dualWindows u d t b) (LivePlan.dual u d t b).writes

variable {i : GnuImage.Image} {bias : Nat} {m m' : Memory} {ws vs : List Window}
  {h : Host} {u : Base} {d t : Data} {f g : File} {b : Bases} {ps : List Patch}
  {o : Order} {s : Status}

private theorem dynamic {dyn rw : GnuImage.Segment} (ordered : DataImage.Ordered i)
    (mem : rw ∈ i.loads) (load : GnuImage.Load i.raw rw 6)
    (inside : GnuImage.Embedded rw dyn)
    (tags : GnuImage.TagSpec (GnuImage.rows i.raw dyn) i.tags) :
    ∃ bs, GnuImage.read i dyn.va dyn.filesz = some bs := by
  obtain ⟨_,_,_,_,_,_,bound⟩ := load
  obtain ⟨start,stop,va,_⟩ := inside
  have pos : 0 < dyn.filesz := by
    obtain ⟨_,pad,eq,_⟩ := tags
    have len := congrArg List.length eq
    simp only [GnuImage.rows,List.length_map,List.length_range,List.length_append,
      List.length_cons] at len
    omega
  have valid : GnuImage.Covers i.raw rw dyn.va dyn.filesz :=
    ⟨by omega,by omega,by omega,bound⟩
  exact ⟨_,Option.map_eq_some.mpr ⟨rw,ordered.locates mem valid,rfl⟩⟩

private theorem include_available {dyn : GnuImage.Segment} {seg : Option GnuImage.Segment}
    (found : seg = some dyn) (hit : ∃ bs, GnuImage.read i dyn.va dyn.filesz = some bs)
    (ready : Available i ws) : Available i (LiveTags.includeSegment seg ws) := by
  subst seg
  intro w mem
  rcases List.mem_cons.mp mem with rfl|later
  · exact hit
  · exact ready w later

theorem available (ok : LiveTags.Embedded i) (ready : Available i ws) :
    Available i (LiveTags.windows i ws) := by
  obtain ⟨ordered,rw,dyn,found,mem,load,inside,tags⟩ := ok
  exact include_available found (dynamic ordered mem load inside tags) ready

private theorem leaf_mapped (file : Leaf f d) (maps : Maps m d.img bias) :
    Mapped m (relocate bias (LiveRead.leaf d.img)) :=
  Mapped.of_available maps (available (LiveTags.leaf file.1) (LiveSlices.owner_ok file.2))

private theorem family_mapped (base : Primary h u) (file : Supplied u f d)
    (maps : Family m u d b.toBases) : Mapped m (singleWindows u d b) := by
  obtain ⟨ap,c,_,lp,a,_,rp,r,_⟩ := base
  have app := Mapped.of_available maps.app
    (available (LiveTags.ordinary ap) (LiveSlices.client_ok c))
  have left := Mapped.of_available maps.left
    (available (LiveTags.ordinary lp) (LiveSlices.reader_ok a))
  have right := Mapped.of_available maps.right
    (available (LiveTags.ordinary rp) (LiveSlices.reader_ok r))
  exact ((app.append left).append right).append (leaf_mapped (OwnerFiles.leaf file) maps.owner)

theorem single_mapped (base : Primary h u) (file : Supplied u f d) (placed : Placed b) :
    Mapped (LiveMap.single u d b.toBases) (singleWindows u d b) :=
  family_mapped base file (LiveMap.single_maps base file placed.1)

theorem dual_mapped (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) :
    Mapped (OwnerPlacement.initial u d t b) (dualWindows u d t b) := by
  obtain ⟨maps,more⟩ := LiveMap.dual_maps base file pre placed
  exact (family_mapped (b := b) base file maps).append (leaf_mapped pre.1 more)

private theorem join (left : Stable m (Needed ws) ps) (right : Stable m (Needed vs) ps) :
    Stable m (Needed (ws ++ vs)) ps := by
  intro front back perm x hit
  exact (LiveConflict.needed_append.mp hit).elim (left front back perm x) (right front back perm x)

private theorem local_stable {site : LiveSpace.Site} (placed : Placed b)
    (valid : AliasPlacement.Valid u d) (safe : LiveLayout.guard u site ws = true)
    (fits : LiveLayout.Fits u b ps) :
    Stable m (Needed (relocate (LiveSpace.base b site) ws)) ps := by
  intro front back perm x hit
  exact LiveLayout.stable placed valid safe fits front back perm x
    (LiveConflict.needed_relocate.mp hit)

private theorem family_stable (placed : Placed b) (valid : AliasPlacement.Valid u d)
    (fixed : LiveRead.fixed u = true) (data : LiveRead.data d.img = true)
    (fits : LiveLayout.Fits u b ps) : Stable m (Needed (singleWindows u d b)) ps := by
  simp only [LiveRead.fixed,Bool.and_eq_true] at fixed
  have ac := local_stable (m := m) placed valid fixed.1.1 fits
  have al := local_stable (m := m) placed valid fixed.1.2 fits
  have ar := local_stable (m := m) placed valid fixed.2 fits
  have ad := local_stable (m := m) placed valid ((LiveRead.required u d.img).trans data) fits
  simp only [LiveSpace.base] at ac al ar ad
  exact join (join (join ac al) ar) ad

/-- The local separation test still suffices for every placement.
The exact check can also accept a store with identical overlapping bytes. -/
theorem single_guard (base : Primary h u) (file : Supplied u f d)
    (ok : LiveRead.guard h (some f) none = true) (placed : Placed b) :
    singleOK u d b = true := by
  obtain ⟨fixed,data⟩ := (LiveRead.single_iff base file).mp ok
  have fits := (LiveLayout.single u d b).subset (LivePlan.single_sub base file b)
  exact LiveConflict.check_iff.mpr
    (family_stable placed (AliasPlacement.valid base file) fixed data fits)

theorem dual_guard (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : LiveRead.guard h (some f) (some g) = true) (placed : Placed b) :
    dualOK u d t b = true := by
  obtain ⟨fixed,data,extra⟩ := (LiveRead.dual_iff base file pre).mp ok
  have fits := (LiveLayout.dual u d t _ _ b).subset (LivePlan.dual_sub base file pre b)
  have valid := AliasPlacement.valid base file
  let mem := OwnerPlacement.initial u d t b
  have sd := family_stable (m := mem) placed valid fixed data fits
  have st := local_stable (m := mem) placed valid ((LiveRead.earlier u t.img).trans extra) fits
  simp only [LiveSpace.base] at st
  exact LiveConflict.check_iff.mpr (join sd st)

/-- Exact for preservation of the full unparsed windows, including
padding and any bytes not interpreted by a higher-level decoder. -/
theorem single_fetches (base : Primary h u) (file : Supplied u f d) (placed : Placed b) :
    singleOK u d b = true ↔
      ∀ front back, (front ++ back).Perm (LivePlan.single u d b).writes →
        ∀ w ∈ singleWindows u d b,
          LiveMap.fetch (applyAll (LiveMap.single u d b.toBases) front) w.start w.size =
            LiveMap.fetch (LiveMap.single u d b.toBases) w.start w.size :=
  LiveConflict.fetches_iff (single_mapped base file placed)

theorem dual_fetches (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) :
    dualOK u d t b = true ↔
      ∀ front back, (front ++ back).Perm (LivePlan.dual u d t b).writes →
        ∀ w ∈ dualWindows u d t b,
          LiveMap.fetch (applyAll (OwnerPlacement.initial u d t b) front) w.start w.size =
            LiveMap.fetch (OwnerPlacement.initial u d t b) w.start w.size :=
  LiveConflict.fetches_iff (dual_mapped base file pre placed)

private def Fixed (m m' : Memory) (ws : List Window) :=
  ∀ x, Needed ws x → m' x = m x

private theorem Fixed.split (all : Fixed m m' (ws ++ vs)) :
    Fixed m m' ws ∧ Fixed m m' vs :=
  ⟨fun x hit => all x (LiveConflict.needed_append.mpr (.inl hit)),
   fun x hit => all x (LiveConflict.needed_append.mpr (.inr hit))⟩

private theorem Fixed.localize (all : Fixed m m' (relocate bias ws)) :
    LiveTags.Same m m' bias ws :=
  fun w hw j hj => all _ (LiveConflict.needed_relocate.mpr ⟨w,hw,j,hj,rfl⟩)

private theorem fixed {front : List Patch} {tape : LiveLoop.Tape Status}
    (ok : check m ws tape.writes = true) (ord : Order)
    (sub : front ⊆ (ord.plan tape).writes) : Fixed m (applyAll m front) ws := by
  have allowed : front ⊆ tape.writes := fun _ h => (ord.permutation _).mem_iff.mp (sub h)
  have clean := LiveLoop.stable_iff.mp (LiveConflict.check_iff.mp ok)
  exact fun _ hit => LiveLoop.unchanged clean allowed hit

private theorem readFamily (base : Primary h u) (file : Supplied u f d)
    (maps : Family m u d b.toBases) (all : Fixed m m' (singleWindows u d b)) :
    LiveRead.host u b m' = some u ∧ LiveRead.provider d.img b.owner m' = some d := by
  unfold singleWindows hostWindows at all
  obtain ⟨fixedHost,owner⟩ := all.split
  obtain ⟨first,right⟩ := fixedHost.split
  obtain ⟨app,left⟩ := first.split
  obtain ⟨ap,c,_,lp,a,sa,rp,r,sr,_⟩ := base
  have ac := LiveRead.readClient ap c maps.app app.localize
  have al := LiveRead.readPic lp a maps.left left.localize
  have ar := LiveRead.readPic rp r maps.right right.localize
  refine ⟨?_,LiveRead.readProvider (OwnerFiles.leaf file) maps.owner owner.localize⟩
  simp only [LiveRead.host,bind,ac,al,ar,Option.some_bind,sa,sr]
  <;> rfl

theorem single_fresh (base : Primary h u) (file : Supplied u f d)
    (ok : singleOK u d b = true) (placed : Placed b) (o : Order)
    (front : List Patch) (sub : front ⊆ (o.plan (LivePlan.single u d b)).writes) :
    LiveInstall.single o u d b (applyAll (LiveMap.single u d b.toBases) front) =
      some (o.plan (LivePlan.single u d b)) := by
  unfold singleOK at ok
  have all := fixed (tape := LivePlan.single u d b) ok o sub
  have maps := LiveMap.single_maps base file placed.1
  obtain ⟨host,owner⟩ := readFamily base file maps all
  rw [LiveInstall.single,host,owner]
  rfl

theorem dual_fresh (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : dualOK u d t b = true) (placed : Placed b) (o : Order)
    (front : List Patch) (sub : front ⊆ (o.plan (LivePlan.dual u d t b)).writes) :
    LiveInstall.dual o u d t b (applyAll (OwnerPlacement.initial u d t b) front) =
      some (o.plan (LivePlan.dual u d t b)) := by
  unfold dualOK dualWindows at ok
  have all := fixed (tape := LivePlan.dual u d t b) ok o sub
  obtain ⟨primary,other⟩ := all.split
  obtain ⟨maps,more⟩ := LiveMap.dual_maps base file pre placed
  obtain ⟨host,owner⟩ := readFamily base file maps primary
  have extra := LiveRead.readProvider pre.1 more other.localize
  rw [LiveInstall.dual,host,owner,extra]
  rfl

theorem single_iff (base : Primary h u) (file : Supplied u f d)
    (ok : singleOK u d b = true) (placed : Placed b) :
    Single o u d b ps s ↔
      ps = (o.plan (LivePlan.single u d b)).writes ∧ s = (o.plan (LivePlan.single u d b)).stop :=
  LiveLoop.run_iff (single_fresh base file ok placed o)

theorem dual_iff (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : dualOK u d t b = true) (placed : Placed b) :
    Dual o u d t b ps s ↔
      ps = (o.plan (LivePlan.dual u d t b)).writes ∧ s = (o.plan (LivePlan.dual u d t b)).stop :=
  LiveLoop.run_iff (dual_fresh base file pre ok placed o)

theorem single_finite (base : Primary h u) (file : Supplied u f d)
    (ok : singleOK u d b = true) (placed : Placed b) (o : Order) :
    ¬ LiveLoop.Infinite (LiveInstall.single o u d b) (LiveMap.single u d b.toBases) 0 :=
  (LiveLoop.run (single_fresh base file ok placed o)).finite

theorem dual_finite (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ok : dualOK u d t b = true) (placed : Placed b) (o : Order) :
    ¬ LiveLoop.Infinite (LiveInstall.dual o u d t b) (OwnerPlacement.initial u d t b) 0 :=
  (LiveLoop.run (dual_fresh base file pre ok placed o)).finite

end AbiLean.LiveExact
