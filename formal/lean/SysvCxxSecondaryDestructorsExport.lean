import AbiLean.SysvCxxSecondaryDestructors

open AbiLean.SysvCxxVttLifetime
open AbiLean.SysvCxxSecondaryDestructors

def main (args : List String) : IO Unit :=
  if args.contains "--symbols" then
    profiles.forM fun p =>
      IO.println (String.intercalate "," ([label p] ++ (lookup AbiLean.SysvCxxSecondaryDestructors.schedule p).map (fun b => toString b.toNat)))
  else if args.contains "--unanchored-covariant-result" || args.contains "--unnamed-covariant-thunk" then
    (if args.contains "--compact" then UnanchoredCovariantResult.basis else Vcall.edits).forM fun e => do
      let (old, next) := UnanchoredCovariantResult.observes e
      let mode := if Vcall.changed e then "changed" else "same"
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat, mode] ++ (old ++ next).map toString))
  else if args.contains "--local-covariant-result-rtti" ||
      args.contains "--local-covariant-base-rtti" ||
      args.contains "--local-covariant-leaf-rtti" ||
      args.contains "--local-covariant-nonleaf-rtti" ||
      args.contains "--local-covariant-table-rtti" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label] ++ (LocalCovariantResultRtti.trace e.1 ++ LocalCovariantResultRtti.trace e.2).map toString))
  else if args.contains "--local-covariant-result" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label] ++ (LocalCovariantResult.trace e.1 ++ LocalCovariantResult.trace e.2).map toString))
  else if args.contains "--local-covariant-receiver" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label] ++ (LocalCovariantReceiver.trace e.1 ++ LocalCovariantReceiver.trace e.2).map toString))
  else if args.contains "--covariant-adjustments" then
    (if args.contains "--compact" then basis else edits).forM fun e => do
      let (receiver, result) := named e
      IO.println (String.intercalate "," ([label e.1, label e.2, receiver.label, result.label] ++
        (CovariantAdjustments.trace e.1 ++ CovariantAdjustments.trace e.2).map toString))
  else if args.contains "--covariant-result" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label] ++ (CovariantResult.trace e.1 ++ CovariantResult.trace e.2).map toString))
  else if args.contains "--method-vcall" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," [toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label, toString (MethodVcall.token e.1), toString (MethodVcall.token e.2)])
  else if args.contains "--vcall" then
    (if args.contains "--compact" then scalarBasis else Vcall.edits).forM fun e =>
      IO.println (String.intercalate "," ([toString e.1.toNat, toString e.2.toNat,
        (Vcall.named e).label] ++ (Vcall.trace e.1 ++ Vcall.trace e.2).map toString))
  else
    (if args.contains "--compact" then basis else edits).forM fun e => do
      let (complete, deleting) := named e
      IO.println (String.intercalate "," ([label e.1, label e.2, complete.label, deleting.label] ++
        (trace (args.contains "--virtual") e.1).map toString ++
        (trace (args.contains "--virtual") e.2).map toString))
