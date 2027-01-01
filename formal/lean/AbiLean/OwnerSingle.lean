/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerFiles
import AbiLean.AliasCertificate

/-! A deployment without interposition refines to the earlier one-owner
machine. It has no extra mapping or extra writes. -/
namespace AbiLean.OwnerSingle
open AliasFiles (Base Host Primary Supplied Data)
open OwnerModel
open OwnerFiles
open RelayFiles (File)
open PageModel (Mode)
open AliasModel (Event Rejected)

def attach (d : Data) (e : Event) : Report :=
  match e with
  | .dependency | .version | .missingPeer | .missingSlot => ⟨none,e⟩
  | _ => ⟨some ⟨false,false,d.p,d.q⟩,e⟩

variable {h : Host} {u : Base} {d : Data} {f : File} {x y : Nat} {m : Mode}

theorem local_run (d : Data) (x y : Nat) (m : Mode) :
    attach d (AliasModes.observation d x y m) =
      ⟨some ⟨false,false,d.p,d.q⟩,run ⟨false,false,d.p,d.q⟩ x y m⟩ := by
  obtain ⟨s,r⟩ := m
  cases s <;> cases r <;> try rfl
  by_cases a : d.p + 4 ≤ 12288 <;> by_cases b : d.q + 4 ≤ 12288 <;>
    simp [attach,AliasModes.observation,AliasModes.operand,AliasModes.Clear,run,
      AliasModel.success,a,b]

theorem plain (base : Primary h u) (file : Supplied u f d) (m : Mode) :
    inspect h (some f) none m = (AliasModel.inspect h (some f) m).map (attach d) := by
  obtain ⟨x,y,w⟩ := (leaf file).total
  have read := (AliasModes.access file w.1 w.2 m).checked file
  have req := demand_iff.mpr ⟨_,base,rfl⟩
  have need : Required (requireOf u) (facts f d x y) := required file
  simp [inspect,req,offerOpt,projected (leaf file) w,Option.map_some,bind,
    Option.some_bind,evaluate,if_pos need,AliasModel.inspect,AliasFiles.parseBase_iff.mpr base,
    AliasFiles.parseData_iff.mpr file,AliasModel.evaluate,file.2.1.exports.2.2.1,
    List.mem_singleton,read]
  simp only [resolve,requireOf,facts]
  by_cases ok : u.a.requirement.version = d.slot.key.version <;>
    by_cases a : u.a.request.key = d.slot.key <;>
    by_cases b : u.b.request.key = d.peer.key <;>
    simp [ok,a,b,bound,local_run] <;> rfl

theorem single_iff (base : Primary h u) (file : Supplied u f d)
    {b : DataPlacement.Bases} (placed : PagePlacement.Placed b) {r : Report} :
    inspect h (some f) none m = some r ↔
      ∃ e, AliasCertificate.Execution h (some f) m b e ∧ attach d e = r := by
  rw [plain base file]
  change attach d <$> AliasModel.inspect h (some f) m = some r ↔ _
  rw [Option.map_eq_some]
  simp only [AliasCertificate.projection placed,
    AliasModel.inspect_iff]

end AbiLean.OwnerSingle
