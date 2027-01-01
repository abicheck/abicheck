/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedPayload
import AbiLean.TimedSession

/-!
# Rechecking the file at every command boundary

Only the designated old object accepts edits. The two complete
eight-byte payloads correspond to two independently admitted images
which agree everywhere else. A supporting image describes bytes,
without changing path, file identity, or the age of a loaded copy.
The theorem concerns command boundaries. It makes no admission claim
during an individual eight-byte update or for partially frozen pages.
-/
namespace AbiLean.TimedSnapshot
open TimedSession
open TimedLookup (Admitted lookup inspect canonical)
open GnuImage (Raw)
open TimedPayload (atOpen)

def Same (old fresh : Raw) : Prop :=
  ∀ j, (j < 8188 ∨ 8196 ≤ j) → old[j]? = fresh[j]?

def validRow (row : Row) : Bool :=
  match row.1 with
  | .write a b => decide ((a,b) = (7,11) ∨ (a,b) = (6,27))
  | _ => true

def validEdits (log : String) : Bool :=
  match parse log with
  | some rows => rows.all validRow
  | none => false

def view (k : Key) (s : State) :=
  if k = .old ∧ s.old = some (6,27) then Key.fresh else k

def Snapshot (l r : Raw) (fs : Images) (pre : List Row) (s : State) (k : Key) : Prop :=
  let now := fs (view k s)
  (fs k).size = 13088 ∧ now.size = 13088 ∧
  (∀ j, (atOpen (fs k) k pre).files 0 j = now[j]?.getD 0) ∧
  (∀ right loaded st, Bind l r (fs k) right loaded st ↔ Bind l r now right loaded st) ∧
  ∃ i j, Admitted l r (fs k) i ∧ Admitted l r now j ∧ i.d.q = j.d.q ∧
    ∀ right loaded rb ob,
      let plan := canonical (lookup i right) right loaded rb ob i.d.q
      lookup i right = lookup j right ∧
      inspect l r (fs k) right loaded rb ob = some (lookup i right,plan) ∧
      inspect l r now right loaded rb ob = some (lookup i right,plan)

def Rechecked (l r : Raw) (fs : Images) (log : String) : Prop :=
  ∃ rows final, parse log = some rows ∧ Run l r fs start rows final ∧ final.pin = none ∧
    ∀ pre post, rows = pre ++ post → ∃ s,
      Run l r fs start pre s ∧ (∀ k, Snapshot l r fs pre s k) ∧
      ∀ right status tail, post = (.openReader right,.opened status) :: tail →
        ∃ p, Source s p ∧ p.has right = false ∧
          Bind l r (fs (view p.key s)) right s.pin.isSome status

variable {l r : Raw} {fs : Images} {c : Catalog} {s t : State} {xs : List Row}
  {log : String}

private def Allowed (s : State) :=
  s.old = none ∨ s.old = some (7,11) ∨ s.old = some (6,27)

private theorem keeps {row : Row} (one : Step l r fs s row t)
    (ok : validRow row = true) (h : Allowed s) : Allowed t := by
  cases one with
  | publish | close | call => exact h
  | acquire => unfold bindResult; split <;> exact h
  | write =>
    simp only [validRow,decide_eq_true_eq] at ok
    exact .inr (ok.imp (congrArg some) (congrArg some))

private theorem allowed (run : Run l r fs s xs t) (ok : xs.all validRow = true)
    (h : Allowed s) : Allowed t := by
  induction run with
  | nil => exact h
  | cons one _ ih =>
    obtain ⟨head,rest⟩ := Bool.and_eq_true_iff.mp ok
    exact ih rest (keeps one head h)

private theorem digits (f g : Nat → UInt8) (off : Nat)
    (eq : TimedWords.word f off = TimedWords.word g off) (j : Nat) (lt : j < 4) :
    f (off+j) = g (off+j) := by
  have read (v : Nat → UInt8) :
      DataMemory.load (fun i => some (v i)) off 4 = some (TimedWords.word v off) := rfl
  exact Option.some.inj ((DataBytes.load_eq_iff (read f) (read g)).mp eq j lt)

private theorem current_view (old : c .old = ⟨.ready,.ready,12288,7,11⟩)
    (fresh : c .fresh = ⟨.ready,.ready,12288,6,27⟩) (allowed : Allowed s) (k : Key) :
    current c k s.old = ((c (view k s)).first,(c (view k s)).second) := by
  by_cases eq : k = .old
  · subst k
    rcases allowed with h|h|h <;> simp [current,view,h,old,fresh]
  · simp [view,current,eq]

private theorem outside (same : Same (fs .old) (fs .fresh)) (k : Key)
    (xs : List Row) (s : State) (j : Nat) (out : j < 8188 ∨ 8196 ≤ j) :
    (atOpen (fs k) k xs).files 0 j = (fs (view k s))[j]?.getD 0 := by
  have no : ∀ x, TimedPage.Event.file 0 j x ∉ TimedPayload.edits k xs := by
    intro x hit
    have bounds := TimedPayload.edits_bound k xs hit
    omega
  rw [atOpen]
  change TimedPage.files (TimedPayload.initial (fs k)) (TimedPayload.edits k xs) 0 j = _
  rw [TimedPage.files_unchanged _ no,TimedPayload.initial,view]
  split
  · next h => rw [h.1,same j out]
  · rfl

theorem replay (all : ∀ k, summary l r (fs k) = some (c k))
    (old : c .old = ⟨.ready,.ready,12288,7,11⟩)
    (fresh : c .fresh = ⟨.ready,.ready,12288,6,27⟩)
    (same : Same (fs .old) (fs .fresh)) (run : Run l r fs start xs s)
    (ok : xs.all validRow = true) (k : Key) (j : Nat) :
    (atOpen (fs k) k xs).files 0 j = (fs (view k s))[j]?.getD 0 := by
  by_cases out : j < 8188 ∨ 8196 ≤ j
  · exact outside same k xs s j out
  have eq := TimedPayload.prepared k run
  rw [← payload all,current_view old fresh (allowed run ok (.inl rfl)) k] at eq
  obtain ⟨_,i,_,info⟩ := summary_iff.mp (all (view k s))
  rw [← info] at eq
  let f := (atOpen (fs k) k xs).files 0
  let g := fun a : Nat => (fs (view k s))[a]?.getD 0
  change (TimedWords.word f 8188,TimedWords.word f 8192) =
    (TimedWords.word g 8188,TimedWords.word g 8192) at eq
  by_cases low : j < 8192
  · have e := digits f g 8188 (congrArg Prod.fst eq) (j-8188) (by omega)
    rw [show 8188 + (j-8188) = j by omega] at e
    exact e
  · have e := digits f g 8192 (congrArg Prod.snd eq) (j-8192) (by omega)
    rw [show 8192 + (j-8192) = j by omega] at e
    exact e

private theorem stable (old : c .old = ⟨.ready,.ready,12288,7,11⟩)
    (fresh : c .fresh = ⟨.ready,.ready,12288,6,27⟩) (s : State) (k : Key) :
    (c k).a = (c (view k s)).a ∧ (c k).b = (c (view k s)).b ∧
    (c k).q = (c (view k s)).q := by
  unfold view
  split
  · next h => rw [h.1,old,fresh]; exact ⟨rfl,rfl,rfl⟩
  · exact ⟨rfl,rfl,rfl⟩

theorem snapshot (all : ∀ k, summary l r (fs k) = some (c k))
    (old : c .old = ⟨.ready,.ready,12288,7,11⟩)
    (fresh : c .fresh = ⟨.ready,.ready,12288,6,27⟩)
    (same : Same (fs .old) (fs .fresh)) (run : Run l r fs start xs s)
    (ok : xs.all validRow = true) (k : Key) : Snapshot l r fs xs s k := by
  obtain ⟨len,i,orig,hi⟩ := summary_iff.mp (all k)
  obtain ⟨size,j,now,hj⟩ := summary_iff.mp (all (view k s))
  obtain ⟨a,b,q⟩ := stable old fresh s k
  refine ⟨len,size,replay all old fresh same run ok k,?_,?_⟩
  · intro right loaded st
    rw [bind_iff (all k),bind_iff (all (view k s)),a,b]
  · rw [← hi,← hj] at a b q
    change i.d.q = j.d.q at q
    refine ⟨i,j,orig,now,q,?_⟩
    intro right loaded rb ob
    have eq : lookup i right = lookup j right := by
      cases right
      · exact a
      · exact b
    exact ⟨eq,TimedLookup.inspect_iff.mpr ⟨i,orig,(TimedLookup.ordered_iff orig).mpr
      ⟨rfl,TimedLookup.effects_eq orig _ _ _ _⟩⟩,
      TimedLookup.inspect_iff.mpr ⟨j,now,(TimedLookup.ordered_iff now).mpr
        ⟨eq.symm,by rw [TimedLookup.effects_eq now,eq,q]⟩⟩⟩

/-- Rechecking uses the original object key for the lease, even when
its current byte contents are those of the other admitted file. -/
theorem recheck (all : ∀ k, summary l r (fs k) = some (c k))
    (old : c .old = ⟨.ready,.ready,12288,7,11⟩)
    (fresh : c .fresh = ⟨.ready,.ready,12288,6,27⟩)
    (same : Same (fs .old) (fs .fresh)) (cert : Certified l r fs log)
    (valid : validEdits log = true) : Rechecked l r fs log := by
  obtain ⟨rows,final,parsed,run,closed⟩ := cert
  refine ⟨rows,final,parsed,run,closed,?_⟩
  simp only [validEdits,parsed] at valid
  intro pre post split
  rw [split] at run valid
  obtain ⟨state,history,rest⟩ := Run.append_iff.mp run
  have edits : pre.all validRow = true := by
    rw [List.all_append] at valid
    exact (Bool.and_eq_true_iff.mp valid).1
  have current := snapshot all old fresh same history edits
  refine ⟨state,history,current,?_⟩
  rintro right status tail rfl
  cases rest with
  | cons one _ =>
    cases one with
    | @acquire p _ _ source free bind =>
      exact ⟨p,source,free,((current p.key).2.2.2.1 _ _ _).mp bind⟩

/-- Restore a file array from the command prefix, preserving the length
of the original file. No catalog choice is involved in this operation. -/
def materialize (o : Raw) (k : Key) (pre : List Row) : Raw :=
  Array.ofFn (fun j : Fin o.size => (atOpen o k pre).files 0 j.val)

theorem Snapshot.exact {k : Key} (state : Snapshot l r fs xs s k) :
    materialize (fs k) k xs = fs (view k s) := by
  obtain ⟨orig,now,bytes,_⟩ := state
  unfold materialize
  apply Array.ext
  · rw [Array.size_ofFn,orig,now]
  · intro j _ lt
    rw [Array.getElem_ofFn]
    change (atOpen (fs k) k xs).files 0 j = _
    rw [bytes,Array.getElem?_eq_getElem lt]; rfl

/-- Reparse and look up against the reconstructed array itself. This
also covers openings which stopped at a version or symbol error. -/
theorem Rechecked.opened {right : Bool} {status : TimedLookup.Status} {tail : List Row}
    (checked : Rechecked l r fs log)
    (atRow : parse log = some (xs ++ (.openReader right,.opened status) :: tail)) :
    ∃ s p i j, Run l r fs start xs s ∧ Source s p ∧ p.has right = false ∧
      Admitted l r (fs p.key) i ∧ Admitted l r (materialize (fs p.key) p.key xs) j ∧
      i.d.q = j.d.q ∧ ∀ rb ob,
        let plan := canonical status right s.pin.isSome rb ob i.d.q
        inspect l r (fs p.key) right s.pin.isSome rb ob = some (status,plan) ∧
        inspect l r (materialize (fs p.key) p.key xs) right s.pin.isSome rb ob =
          some (status,plan) := by
  obtain ⟨rows,_,parsed,_,_,prefixes⟩ := checked
  obtain ⟨s,history,all,opens⟩ := prefixes xs _ (Option.some.inj (parsed.symm.trans atRow))
  obtain ⟨p,source,free,bind⟩ := opens right status tail rfl
  have snapshot := all p.key
  have content := snapshot.exact
  obtain ⟨_,_,_,_,i,j,orig,now,q,effects⟩ := snapshot
  obtain ⟨z,seen,ordered⟩ := bind
  cases now.unique seen
  have actual := ((TimedLookup.ordered_iff now).mp (ordered 0 0)).1
  refine ⟨s,p,i,j,history,source,free,orig,?_,q,?_⟩
  · rw [content]
    exact now
  · intro rb ob
    obtain ⟨eq,left,rightCheck⟩ := effects right s.pin.isSome rb ob
    rw [← actual,← eq,content]
    exact ⟨left,rightCheck⟩

end AbiLean.TimedSnapshot
