import AbiLean.LambdaReceiverSchedule

namespace AbiLean.LambdaLvalueQualifiers

open LambdaReceiverSchedule

abbrev Row := LambdaReceiverSchedule.Row 3
def canonical : List Row := LambdaReceiverSchedule.canonical 3
def reference : List Row := LambdaReceiverSchedule.reference 3

theorem reference_contains (row : Row) : row ∈ reference :=
  LambdaReceiverSchedule.reference_contains row

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed :=
  LambdaReceiverSchedule.canonical_covers (by decide) row

theorem canonical_size : canonical.length = 132 := rfl

theorem reference_size : reference.length = 1584 :=
  LambdaReceiverSchedule.reference_length 3

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    132 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup :=
    LambdaReceiverSchedule.canonical_distinct (by decide) (by decide)
  simpa only [← canonical_size] using LambdaReceiverSchedule.minimum_rows unique schedule covered

end AbiLean.LambdaLvalueQualifiers
