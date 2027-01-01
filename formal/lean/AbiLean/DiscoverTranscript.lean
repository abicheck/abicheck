/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverTape
import AbiLean.DiscoverStrace

/-!
# Check the complete diagnostic stream against a discovery plan and execution

A single ordered strace supplies both the file records and all protection
offsets. No load address, label or count extracted by another tool can
override its position. The optional extra protection belongs to the
loader, outside every reservation.
-/
namespace AbiLean.DiscoverTranscript
open DiscoverTape (Trace Plan output indexed recorded ops)
open SealReceipt (extras code protections render)
open SealOffsets (Boundary Aligned Mark)
open SealText (Names text offsets body)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open OwnerPath (Search)
open AliasFiles (Host)
open RelayFiles (File)

structure Evidence where
  log : Array UInt8
  trace : String
  status : Nat
  tokens : List String

def agrees (p : Plan) (n : Names) (b : Bases) (e : Evidence)
    (ev : List SealScript.Mark) (r : Report) (t : Trace) (calls : List Mark) : Bool :=
  let pos := (output p).length
  let tail := (SealOffsets.protections (ops t)).drop (protections b ev).length
  recorded t == indexed p && e.log.toList == output p ++ text n ev &&
    decide (Boundary e.log pos) && ev.map (render b) == e.tokens &&
    code r.event == some e.status &&
    SealReceipt.agrees b r.event (SealOffsets.protections (ops t)) (protections b ev) &&
    calls == offsets n b pos ev ++ tail.map (fun q => (pos + (body n ev).length,q))

def Joint (p : Plan) (n : Names) (b : Bases) (e : Evidence)
    (ev : List SealScript.Mark) (r : Report) (t : Trace) (calls : List Mark) :=
  DiscoverTape.Matches t p ∧ e.log.toList = output p ++ text n ev ∧
  Boundary e.log (output p).length ∧ ev.map (render b) = e.tokens ∧
  code r.event = some e.status ∧ ∃ tail,
    SealOffsets.protections (ops t) = protections b ev ++ tail ∧
    extras b r.event tail = true ∧
    calls = offsets n b (output p).length ev ++
      tail.map (fun q => ((output p).length + (body n ev).length,q))

variable {p : Plan} {n : Names} {b : Bases} {e : Evidence} {ev : List SealScript.Mark}
  {r : Report} {t : Trace} {calls : List Mark} {h : Host} {s : Search} {pre : Option File}
  {z : Nat} {v : PhaseCheck.Policy}

theorem agrees_iff : agrees p n b e ev r t calls = true ↔ Joint p n b e ev r t calls := by
  simp only [agrees,Joint,Bool.and_eq_true,beq_iff_eq,decide_eq_true_eq,
    DiscoverTape.matches_iff,SealReceipt.agrees_iff,and_assoc]
  repeat (apply and_congr_right; intro)
  constructor
  · rintro ⟨⟨tail,eq,last⟩,whereAt⟩
    rw [eq,List.drop_left] at whereAt
    exact ⟨_,eq,last,whereAt⟩
  · rintro ⟨tail,eq,last,whereAt⟩
    refine ⟨⟨_,eq,last⟩,?_⟩
    rw [eq,List.drop_left,whereAt]

def Accept (v : PhaseCheck.Policy) (p : Plan) (n : Names) (h : Host) (s : Search)
    (pre : Option File) (b : Bases) (z : Nat) (e : Evidence) (r : Report) :=
  (∃ u, AliasFiles.Primary h u ∧ SealNames.Matches u) ∧ SealNames.named n s pre = true ∧
  Placed b ∧ ∃ ev t calls,
    SealCertificate.Observed v h s pre b z PageModel.normal ev r ∧
    DiscoverStrace.Trace b r.event e.trace t ∧ Aligned e.log (ops t) calls ∧
    Joint p n b e ev r t calls

def verify (p : Plan) (n : Names) (h : Host) (s : Search)
    (pre : Option File) (b : Bases) (z : Nat) (e : Evidence) : Option Report := do
  if SealNames.valid h && SealNames.named n s pre && decide (Placed b) then
    let (ev,r) ← SealCertificate.inspect h s pre b z PageModel.normal
    let t ← DiscoverStrace.parse b r.event e.trace
    let calls ← SealOffsets.align e.log (ops t)
    if agrees p n b e ev r t calls then some r else none
  else none

theorem verify_iff (v : PhaseCheck.Policy) :
    verify p n h s pre b z e = some r ↔ Accept v p n h s pre b z e r := by
  simp only [verify,Accept,Option.ite_none_right_eq_some,Bool.and_eq_true,
    SealNames.valid_iff,decide_eq_true_eq,and_assoc]
  repeat (apply and_congr_right; intro)
  rename_i placed
  constructor
  · intro ok
    obtain ⟨⟨ev,_⟩,inspect,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨t,trace,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨calls,bound,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨agree,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases Option.some.inj eq
    exact ⟨_,_,_,(SealCertificate.projection placed).mp inspect,
      DiscoverStrace.parse_iff.mp trace,SealOffsets.align_iff.mp bound,agrees_iff.mp agree⟩
  · rintro ⟨ev,t,calls,obs,trace,bound,ok⟩
    simp only [(SealCertificate.projection placed).mpr obs,bind,Option.some_bind,
      DiscoverStrace.parse_iff.mpr trace,SealOffsets.align_iff.mpr bound,agrees_iff.mpr ok,if_true]

theorem previous (ok : Accept v p n h s pre b z e r) :
    ∃ t calls, DiscoverStrace.Trace b r.event e.trace t ∧
    SealNames.verify h s pre b z n e.log (ops t) e.tokens e.status = some (calls,r) := by
  obtain ⟨valid,name,placed,ev,t,calls,obs,trace,bound,_,raw,cut,events,exit,
    tail,eq,last,atSeal⟩ := ok
  exact ⟨t,calls,trace,(SealNames.verify_iff v).mpr
    ⟨valid,name,bound,placed,ev,tail,obs,events,exit,eq,last,_,raw,cut,atSeal⟩⟩

end AbiLean.DiscoverTranscript
