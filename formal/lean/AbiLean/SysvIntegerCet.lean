/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvIntegerExcess

/- AMD64 §13 final DSO properties, independent of the signed RDI payload.
   No inference about hardware or loader enforcement from a property bit. -/
namespace AbiLean.SysvIntegerCet
open SysvIntegerExcess

inductive Mask | off | branch | shadow | full
  deriving DecidableEq
open Mask

def flags : Mask → Bool × Bool
  | off => (false,false)
  | branch => (true,false)
  | shadow => (false,true)
  | full => (true,true)

theorem all_bits (ibt shstk : Bool) : ∃ m, flags m = (ibt,shstk) := by
  cases ibt <;> cases shstk
  · exact ⟨off,rfl⟩
  · exact ⟨shadow,rfl⟩
  · exact ⟨branch,rfl⟩
  · exact ⟨full,rfl⟩

def lost (a b : Mask) :=
  ((flags a).1 && !(flags b).1) || ((flags a).2 && !(flags b).2)

def label : Mask → String
  | off => "(none)" | branch => "IBT" | shadow => "SHSTK" | full => "IBT, SHSTK"

def optionName : Mask → String
  | off => "none" | branch => "branch" | shadow => "return" | full => "full"

/-- Fixed schema 8 IDs measured on the release pair. -/
def ids : Mask → Mask → String × String
  | off, branch => ("4b08c404d7000595","10d70395e99da4f4")
  | off, shadow => ("7773c61d13f8b237","117494339ea36e2a")
  | off, full => ("71e17352f07c82b7","a5fb9428b593d7fd")
  | branch, off => ("ee2d69e141e37894","6106f7abacce5e44")
  | branch, shadow => ("60dbbc514c3c0ae2","3afa65e2348d1cba")
  | branch, full => ("f916ffb0d4c857b5","0154aa5caf142a8f")
  | shadow, off => ("eb83001bab4e1089","96ffd1fcb9321958")
  | shadow, branch => ("dea502517b972231","e630044c2a455b57")
  | shadow, full => ("4fa988b1908a5ec1","5a5f1811d2f28314")
  | full, off => ("5efd1c4490fc1b6c","2caae09b76f25ef0")
  | full, branch => ("cd06178945c90d72","72e64d49e5c2c3d2")
  | full, shadow => ("fb4b761c0c2010ef","626b4cc54a76e099")
  | _, _ => ("","")

abbrev Delta := Mask × Mask

def finding (d : Delta) : List String :=
  let (a,b) := d
  if a = b then [] else
  let risk := lost a b
  let verb := if risk then "weakened" else "improved"
  ["cet_protection_" ++ verb, ".note.gnu.property",
    "CET protection " ++ verb ++ ": " ++ label a ++ " → " ++ label b,
    label a, label b, "null", if risk then "risk" else "compatible", "modified", "binary",
    (ids a b).1, (ids a b).2,
    if risk then "verify_deployment_compatibility" else "review_recommended",
    if risk then "contextual_risk" else "",
    if risk then "An x86 CET control-flow-protection feature (IBT and/or SHSTK) was dropped from .note.gnu.property. CET is enforced per link map: a single non-IBT DSO disables indirect-branch tracking for the whole process, so weakening it silently lowers the runtime hardening of every consumer."
    else "An x86 CET feature (IBT/SHSTK) was added to .note.gnu.property — a hardening improvement. Informational.",
    if risk then "Restore the hardening flag in the build, or record why it was dropped."
    else "Mention the change in the release notes; nothing has to be fixed.",
    "unknown","NOT_APPLICABLE","non_entity_finding","complete","EVALUATED",
    if risk then "COMPATIBLE_WITH_RISK" else "COMPATIBLE","0","[]"]

def verdict (width : List String) (d : Delta) : String :=
  if width.head? = some "BREAKING" then "BREAKING"
  else if d.1 = d.2 then "NO_CHANGE"
  else if lost d.1 d.2 then "COMPATIBLE_WITH_RISK" else "COMPATIBLE"

def joint (s : Scenario) (d : Delta) :=
  let (width,changed) := outcome s
  (verdict width d, (width.tail, changed), finding d)

theorem breaking_iff (a b : Param) (d : Delta) :
    verdict (report a b) d = "BREAKING" ↔ ∃ w, breakAt a b w := by
  rw [← verdict_exact]
  unfold verdict
  split <;> simp_all
  split <;> try decide
  split <;> decide

def masks := [off,branch,shadow,full]
def deltas : List Delta := masks.flatMap fun a => masks.map (fun b => (a,b))
def norm (d : Delta) : Delta := if d.1 = d.2 then (off,off) else d
def selected := deltas.filter fun d => decide (norm d = d)

theorem covered (s : Scenario) (d : Delta) :
    representative s ∈ basis ∧ norm d ∈ selected := by
  refine ⟨representative_mem s, ?_⟩
  rcases d with ⟨a,b⟩
  cases a <;> cases b <;> decide

theorem preserves_joint (s : Scenario) (d : Delta) :
    joint (representative s) (norm d) = joint s d := by
  unfold joint
  rw [preserves]
  by_cases h : d.1 = d.2 <;> simp [norm, verdict, finding, h]

theorem sizes : deltas.length * replay.length = 288 ∧
    selected.length * basis.length = 117 := by decide
private theorem distinct_product {α β : Type} (xs : List α) (ys : List β)
    (hx : xs.Nodup) (hy : ys.Nodup) :
    (xs.flatMap fun x => ys.map fun y => (x,y)).Nodup := by
  apply List.pairwise_flatMap.mpr
  constructor
  · intro x _
    apply List.pairwise_map.mpr
    exact List.Pairwise.imp (fun h e => h (congrArg Prod.snd e)) hy
  · apply List.Pairwise.imp _ hx
    intro a b h x hx' y hy' e
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp hx'
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp hy'
    exact h (congrArg Prod.fst e)

/-- Distinguish by the two finding lists and the decoded mismatch bit alone. -/
theorem minimum_joint (suite : List (Scenario × Delta))
    (cover : ∀ s d, joint s d ∈ suite.map (fun p => joint p.1 p.2)) :
    117 ≤ suite.length := by
  let xs := basis.map fun s => ((outcome s).1.tail,(outcome s).2)
  let ys := selected.map finding
  let available := suite.map fun p => (joint p.1 p.2).2
  have unique := distinct_product xs ys (by decide) (by decide)
  have sub : (xs.flatMap fun x => ys.map fun y => (x,y)) ⊆ available := by
    intro z hz
    obtain ⟨x,hx,hz⟩ := List.mem_flatMap.mp hz
    obtain ⟨y,hy,rfl⟩ := List.mem_map.mp hz
    obtain ⟨s,_,rfl⟩ := List.mem_map.mp hx
    obtain ⟨d,_,rfl⟩ := List.mem_map.mp hy
    obtain ⟨p,hp,e⟩ := List.mem_map.mp (cover s d)
    exact List.mem_map.mpr ⟨p,hp,congrArg Prod.snd e⟩
  have bound := PackIndexing.required_length _ _ unique sub
  rw [show available.length = suite.length from List.length_map _ _] at bound
  exact bound


/-- Both masks are necessary even when the two widths are known. -/
def observed (left right : Bool) (d : Delta) :=
  (if left then some d.1 else none, if right then some d.2 else none)

theorem mask_evidence (left right : Bool) :
    HiddenContracts.Exact (observed left right) (fun d => (finding d).isEmpty) ↔ left = true ∧ right = true := by
  constructor
  · intro h
    constructor
    · cases left with
      | true => rfl
      | false => cases h.same_label (off,off) (branch,off) rfl
    · cases right with
      | true => rfl
      | false => cases h.same_label (off,off) (off,branch) rfl
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (a,b) => (finding (a.getD off, b.getD off)).isEmpty, fun _ => rfl⟩

def exportRows : IO Unit := do
  for d in deltas do
    IO.println (String.intercalate "\t" ([optionName d.1, optionName d.2,
      if norm d = d then "basis" else "extra"] ++
      pairs.map (fun (a,b) => verdict (report a b) d) ++ finding d))

end AbiLean.SysvIntegerCet
