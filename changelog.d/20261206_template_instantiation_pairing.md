### Fixed

- A template instantiation whose function type changed (an `api::Box<Widget>::get` parameter retyped, a `twice<int>` return retyped) is now reported as one `func_params_changed` / `func_return_changed` on that instantiation instead of a removal plus an unrelated addition (`compare/instantiation_replacement.py`). Overload-set rerouting is now keyed per class-template specialization, so `C<int>::f` and `C<long>::f` swapping overloads in opposite directions is reported (`compare/overload_set_key.py`).
