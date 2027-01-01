/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseTagRows

/-!
# ELF dynamic pointer adjustment and inverse normalization

The original map supplies every input word. The updates write physical
bytes into this map. Later decoding reads those bytes again, including
the terminator and trailing rows, then recovers the link-time version of
the table. Other writes may intervene if they preserve PT_DYNAMIC.
-/
namespace AbiLean.PhaseTags
open GnuImage (Image Segment Tag rows tagAt TagSpec)
open LiveMap (Maps fetch)
open LiveTags (Embedded segment windows Same)
open LiveSlices (Window)
open DataMemory (Memory load)
open DataPlan (Patch applyAll)

variable {i : Image} {bias p n k : Nat} {debug : Option Nat} {m m' : Memory}
  {d : Segment} {ws : List Window} {r : Tag} {rs ts : List Tag}

/-- Derive the actual stores from the unadjusted memory image. -/
theorem plan_eq (e : Embedded i) (maps : Maps m i bias) (fits : Fits i bias debug) :
    plan i bias debug m = some (patches i bias debug) := by
  have raw := LiveTags.restored (ws := []) (m' := m) e maps (fun _ _ _ _ => rfl)
  simp only [plan,bind,raw,Option.some_bind,if_pos fits]

theorem load_fetch (m : Memory) (p n : Nat) :
    load m p n = (fetch m p n).map DsoLoad.littleEndian := by
  induction n generalizing p with
  | zero => rfl
  | succ n ih =>
    rw [load,fetch,ih]
    cases m p <;> cases fetch m (p+1) n <;> rfl

private theorem initial_word {rw : Segment} (ordered : DataImage.Ordered i)
    (mem : rw ∈ i.loads) (bound : rw.offset+rw.filesz ≤ i.raw.size)
    (embed : GnuImage.Embedded rw d) (maps : Maps m i bias)
    (k : Nat) (fit : k+8 ≤ d.filesz) :
    load m (bias+d.va+k) 8 = some (GnuImage.word i.raw (d.offset+k) 8) := by
  obtain ⟨start,stop,va,_⟩ := embed
  have cover : GnuImage.Covers i.raw rw (d.va+k) 8 :=
    ⟨by omega,by omega,by omega,bound⟩
  have read : GnuImage.read i (d.va+k) 8 = some (GnuImage.slice i.raw (d.offset+k) 8) := by
    apply Option.map_eq_some.mpr
    refine ⟨rw,ordered.locates mem cover,?_⟩
    exact congrArg (fun x => GnuImage.slice i.raw x 8)
      (show GnuImage.offsetOf rw (d.va+k) = d.offset+k by unfold GnuImage.offsetOf; omega)
  rw [Nat.add_assoc,load_fetch,maps read]
  rfl

private theorem atRow (d : Segment) (i : Image) (lt : k < d.filesz / 16) :
    (rows i.raw d)[k]? = some (tagAt i.raw d k) := by
  rw [rows,List.getElem?_map,List.getElem?_range lt]
  rfl

private theorem record (spec : TagSpec (rows i.raw d) i.tags) (lt : k < d.filesz / 16) :
    i.tags[k]? = some (tagAt i.raw d k) ∨
    (i.tags.length ≤ k ∧ tagAt i.raw d k = (0,0)) := by
  obtain ⟨_,pad,split,paddingZero⟩ := spec
  have hit := atRow d i lt
  rw [split] at hit
  by_cases early : k < i.tags.length
  · exact .inl (by rwa [List.getElem?_append_left early] at hit)
  · have late := Nat.le_of_not_gt early
    rw [List.getElem?_append_right late] at hit
    have mem := List.mem_of_getElem? hit
    exact .inr ⟨late,(List.mem_cons.mp mem).elim id (paddingZero _)⟩

private theorem argument_at (e : Embedded i) (seg : segment i = some d)
    (spec : TagSpec (rows i.raw d) i.tags) (fits : Fits i bias debug)
    (lt : k < d.filesz / 16)
    (old : load m (bias+d.va+k*16+8) 8 = some (tagAt i.raw d k).2) :
    load (applyAll m (patches i bias debug)) (bias+d.va+k*16+8) 8 =
      some (adjusted bias debug (tagAt i.raw d k)).2 := by
  rcases record spec lt with early|⟨late,zero⟩
  · exact argument m seg fits early old
  · rw [zero] at old ⊢
    rw [show adjusted bias debug (0,0) = (0,0) by simp [adjusted,value,pointer]]
    refine (DataMemory.load_same (mem' := m) ?_).trans old
    exact fun j _ => padding e seg (by omega)

private theorem entry_of {read : Memory} {t : Tag}
    (key : load read (bias+d.va+k*16) 8 = some t.1)
    (arg : load read (bias+d.va+k*16+8) 8 = some t.2) :
    LiveTags.entry (LiveTags.get read bias) d k = some t := by
  rw [load_fetch] at key arg
  obtain ⟨_,h,r⟩ := Option.map_eq_some.mp key
  obtain ⟨_,g,z⟩ := Option.map_eq_some.mp arg
  simp only [LiveTags.entry,LiveTags.get,← Nat.add_assoc,h,g,bind,Option.some_bind,r,z]
  <;> rfl

private theorem dynamic_same {d : Segment} {seg : Option Segment}
    (hit : seg = some d) (same : Same m m' bias (LiveTags.includeSegment seg ws))
    (fit : n+8 ≤ d.filesz) :
    load m' (bias+d.va+n) 8 = load m (bias+d.va+n) 8 := by
  subst seg
  apply DataMemory.load_same
  intro j lt
  rw [Nat.add_assoc (bias+d.va)]
  exact same ⟨d.va,d.filesz⟩ (List.mem_cons_self _ _) (n+j) (by dsimp; omega)

theorem each (e : Embedded i) (maps : Maps m i bias) (fits : Fits i bias debug)
    (same : Same (applyAll m (patches i bias debug)) m' bias (windows i ws))
    (seg : segment i = some d) (lt : k < d.filesz / 16) :
    LiveTags.entry (LiveTags.get m' bias) d k =
      some (adjusted bias debug (tagAt i.raw d k)) := by
  have e' := e
  obtain ⟨ordered,rw,_,found,mem,load,embed,spec⟩ := e
  cases Option.some.inj (seg.symm.trans found)
  obtain ⟨_,_,_,_,_,_,bound⟩ := load
  apply entry_of
  · rw [dynamic_same seg same (by omega),key m seg]
    exact initial_word ordered mem bound embed maps (k*16) (by omega)
  · rw [Nat.add_assoc (bias+d.va),dynamic_same seg same (by omega),
      ← Nat.add_assoc (bias+d.va)]
    apply argument_at e' seg spec fits lt
    simp only [tagAt,Nat.add_assoc d.offset,Nat.add_assoc (bias+d.va)]
    exact initial_word ordered mem bound embed maps (k*16+8) (by omega)

private theorem spec_adjusted (spec : TagSpec rs ts) :
    TagSpec (rs.map (adjusted bias debug)) (ts.map (adjusted bias debug)) := by
  obtain ⟨active,pad,rfl,zero⟩ := spec
  have same : adjusted bias debug (0,0) = (0,0) := by simp [adjusted,value,pointer]
  constructor
  · intro t hit
    obtain ⟨r,mem,rfl⟩ := List.mem_map.mp hit
    exact active r mem
  · refine ⟨pad.map (adjusted bias debug),by simp [same],?_⟩
    intro t hit
    obtain ⟨r,mem,rfl⟩ := List.mem_map.mp hit
    rw [zero r mem,same]

private theorem read_all {α β : Type} (f : α → Option β) (g : α → β) (xs : List α)
    (h : ∀ a ∈ xs, f a = some (g a)) : xs.mapM f = some (xs.map g) := by
  induction xs with
  | nil => rfl
  | cons a l ih =>
    rw [List.mapM_cons,h a (by simp),ih (fun x hx => h x (List.mem_cons_of_mem _ hx))]
    rfl

theorem adjusted_refresh (e : Embedded i) (maps : Maps m i bias) (fits : Fits i bias debug)
    (same : Same (applyAll m (patches i bias debug)) m' bias (windows i ws)) :
    LiveTags.refresh i (LiveTags.get m' bias) =
      some {i with tags := i.tags.map (adjusted bias debug)} := by
  have e2 := e
  obtain ⟨_,_,d,seg,_,_,_,spec⟩ := e
  have read := read_all (LiveTags.entry (LiveTags.get m' bias) d)
    (adjusted bias debug ∘ tagAt i.raw d) (List.range (d.filesz/16))
    (fun k hit => each e2 maps fits same seg (List.mem_range.mp hit))
  have tags := (GnuImage.tags_iff _ _).mpr
    (spec_adjusted (bias := bias) (debug := debug) spec)
  rw [rows,List.map_map] at tags
  simp only [LiveTags.refresh,seg,bind,Option.some_bind,read,tags]
  <;> rfl

theorem inverse_all (valid : ∀ t ∈ ts, Valid bias debug t) :
    (ts.map (adjusted bias debug)).mapM (normalize bias debug) = some ts := by
  induction ts with
  | nil => rfl
  | cons a l ih =>
    rw [List.map_cons,List.mapM_cons,inverse (valid a (by simp)),
      ih (fun x hx => valid x (List.mem_cons_of_mem _ hx))]
    rfl

/-- The inverse sees only the freshly loaded dynamic records. The
original tag list is the conclusion of the proof. -/
theorem restored (e : Embedded i) (maps : Maps m i bias) (fits : Fits i bias debug)
    (same : Same (applyAll m (patches i bias debug)) m' bias (windows i ws)) :
    refresh i bias debug m' = some i := by
  have hit := adjusted_refresh e maps fits same
  simp only [refresh,bind,hit,Option.some_bind,inverse_all fits]
  <;> rfl

theorem after (e : Embedded i) (maps : Maps m i bias) (fits : Fits i bias debug)
    (ps : List Patch) (seg : segment i = some d)
    (disjoint : ∀ q ∈ ps, DataMemory.Apart (bias+d.va) d.filesz q.addr 8) :
    refresh i bias debug (applyAll (applyAll m (patches i bias debug)) ps) = some i := by
  apply restored (ws := []) e maps fits
  have singleton : windows i [] = [⟨d.va,d.filesz⟩] := by
    rw [windows,seg]
    rfl
  rw [singleton]
  intro w mem j lt
  cases List.mem_singleton.mp mem
  apply DataPlan.frame
  intro q h
  have sep := disjoint q h
  dsimp only at lt ⊢
  unfold DataMemory.Apart at sep
  unfold DataPlan.Covers
  omega

end AbiLean.PhaseTags
