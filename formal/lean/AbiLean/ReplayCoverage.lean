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

end ReplayCoverage
