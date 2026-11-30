namespace ReplayCoverage

/-- A finite selector preserves every observation determined by its key. -/
theorem covers_projection {Cell Key Value : Type}
    (key : Cell → Key) (observe : Cell → Value) (model : Key → Value)
    (full selected : List Cell)
    (faithful : ∀ c ∈ full, observe c = model (key c))
    (subset : ∀ r ∈ selected, r ∈ full)
    (covers : ∀ c ∈ full, ∃ r ∈ selected, key r = key c) :
    ∀ c ∈ full, ∃ r ∈ selected, key r = key c ∧ observe r = observe c := by
  intro c hc
  obtain ⟨r, hr, heq⟩ := covers c hc
  exact ⟨r, hr, heq, by rw [faithful r (subset r hr), faithful c hc, heq]⟩


/-- Full coverage of joint signatures also covers ordered old/new signatures. -/
theorem covers_ordered_pairs {Cell Key : Type} (key : Cell → Key)
    (full selected : List Cell)
    (covers : ∀ c ∈ full, ∃ r ∈ selected, key r = key c)
    (old new : Cell) (ho : old ∈ full) (hn : new ∈ full) :
    ∃ a ∈ selected, ∃ b ∈ selected, (key a, key b) = (key old, key new) := by
  obtain ⟨a, ha, ea⟩ := covers old ho
  obtain ⟨b, hb, eb⟩ := covers new hn
  exact ⟨a, ha, b, hb, by rw [ea, eb]⟩


/-- Little-endian digits, padded to eight places (enough for byte values
    even in base two). Prefixes and separators are handled by the compiler replay. -/
def digits (base : Nat) : Nat → Nat → List Nat
  | 0, _ => []
  | width + 1, n => n % base :: digits base width (n / base)

def value (base : Nat) : List Nat → Nat
  | [] => 0
  | digit :: rest => digit + base * value base rest

set_option maxRecDepth 4096 in
set_option maxHeartbeats 4000000 in
theorem fixed_int_radices :
    ([2, 8, 10, 16] : List Nat).all (fun b =>
      (List.range 256).all (fun n => value b (digits b 8 n) == n)) = true := by
  decide +kernel

end ReplayCoverage
