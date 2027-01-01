/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageTimed

/-!
# Exactly which short checks decide binary availability?

Even if the values disagree, a previously available reader remains
callable exactly when its required opens still work. The proof uses
the open and close rules. No assumption about later read values is needed.
-/
namespace AbiLean.CoverageTimed
open CoverageContract CoverageTransfer TimedSession
open GnuImage (Raw)
open TimedContract (Good Summarizes success)
open TimedSuite (status Probe)
open TimedLookup (Status)

def opens (a b : Catalog) :=
  ∀ k right, status a k right = .ready → status b k right = .ready

def tests := TimedSuite.suite.take 10

theorem ten : tests.length = 10 ∧ tests.Nodup := by decide +kernel

def available (a b : Catalog) := tests.all fun p =>
  decide (status a p.key p.right = .ready → status b p.key p.right = .ready)

theorem available_iff {a b : Catalog} : available a b = true ↔ opens a b := by
  simp only [available,List.all_eq_true,decide_eq_true_eq]
  constructor
  · intro h k r
    have mem : Probe.mk k r false ∈ tests := by cases k <;> cases r <;> decide
    exact h _ mem
  · exact fun h p _ => h p.key p.right

variable {l r : Raw} {x : Families} {y : Tables}

theorem mapStep (family : extract l r x y) (ok : opens (y .old) (y .replacement))
    {s t : State} {z : Row} (one : Step l r (x .old) s z t) (good : success z.2 = true) :
    ∃ w, Step l r (x .replacement) s w t ∧ success w.2 = true ∧ mask w = mask z := by
  cases one with
  | publish k => exact ⟨_,.publish k,rfl,rfl⟩
  | write h g => exact ⟨_,.write h g,rfl,rfl⟩
  | close pin held => exact ⟨_,.close pin held,rfl,rfl⟩
  | @call p right _ pin held _ =>
    have value := (value_iff (s := s) (p := p) (right := right)
      (family .replacement)).mpr rfl
    exact ⟨_,.call pin held value,rfl,rfl⟩
  | @acquire p right st origin free bind =>
    cases st <;> try contradiction
    have next := ok p.key right ((bind_iff (family .old _)).mp bind)
    exact ⟨_,.acquire origin free ((bind_iff (family .replacement _)).mpr next),rfl,rfl⟩

theorem mapRun (family : extract l r x y) (ok : opens (y .old) (y .replacement))
    {s t : State} {zs : List Row} (run : Run l r (x .old) s zs t) (good : Good zs = true) :
    ∃ ws, Run l r (x .replacement) s ws t ∧ Good ws = true ∧ ws.map mask = zs.map mask := by
  induction run with
  | nil => exact ⟨_,.nil _,rfl,rfl⟩
  | cons one _ ih =>
    simp only [Good,List.all_cons,Bool.and_eq_true] at good
    obtain ⟨w,edge,ok,masked⟩ := mapStep family ok one good.1
    obtain ⟨ws,rest,done,eq⟩ := ih good.2
    exact ⟨_,.cons edge rest,by simpa [Good,ok] using done,by simp [masked,eq]⟩

private theorem unmask {zs : List Row} {k : Key} {right : Bool}
    (eq : zs.map mask = [(.publish k,.ack),(.openReader right,.opened .ready)]) :
    zs = [(.publish k,.ack),(.openReader right,.opened .ready)] := by
  rcases zs with _ | ⟨⟨cmd,a⟩,zs⟩
  · contradiction
  rcases zs with _ | ⟨⟨op,b⟩,tail⟩
  · simp at eq
  cases cmd <;> cases op <;> simp [mask] at eq
  obtain ⟨⟨rfl,rfl⟩,⟨rfl,rfl⟩,rfl⟩ := eq
  rfl

theorem binary (family : extract l r x y) :
    Compatible (raw l r) (demand .binary) x ↔ available (y .old) (y .replacement) = true := by
  rw [active,available_iff]
  constructor
  · intro same k right ready
    let zs : List Row := [(.publish k,.ack),(.openReader right,.opened .ready)]
    have old : ∃ s, Run l r (x .old) start zs s := by
      refine ⟨_,.cons (.publish k) (.cons (.acquire (.new rfl rfl) ?_ ?_) (.nil _))⟩
      · cases right <;> rfl
      · exact (bind_iff (family .old k)).mpr ready
    obtain ⟨_,ws,_,⟨s,run⟩,eq⟩ :=
      same (.finite zs (.returned ())) ⟨.inl rfl,zs,rfl,old,rfl⟩
    have eqRows : ws = zs := unmask (Trace.finite.inj eq).1.symm
    rw [eqRows] at run
    unfold zs at run
    cases run with
    | cons first rest =>
      cases first
      cases rest with
      | cons second _ =>
        cases second with
        | acquire origin _ bind =>
          cases origin with
          | kept h => contradiction
          | new _ h =>
            cases h
            exact (bind_iff (family .replacement _)).mp bind
  · rintro ok _ ⟨axis,rows,good,⟨s,old⟩,rfl⟩
    obtain ⟨ws,run,yes,eq⟩ := mapRun family ok old good
    exact ⟨axis,ws,yes,⟨s,run⟩,by simp [visible,eq]⟩

end AbiLean.CoverageTimed
