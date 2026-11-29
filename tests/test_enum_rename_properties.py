"""Invariants for matching removed and added enum names at the same value."""

from hypothesis import given, strategies as st

from abicheck.compare.enum_members import enum_renames

_members = st.dictionaries(st.sampled_from(tuple("ABCDEFGH")), st.integers(-2, 2))


class TestEnumRenameMatching:
    @given(old=_members, new=_members)
    def test_exactly_the_unambiguous_pairs_in_both_directions(self, old, new):
        removed = old.keys() - new.keys()
        added = new.keys() - old.keys()
        expected = {
            (a, b)
            for a in removed
            for b in added
            if old[a] == new[b]
            and sum(old[n] == old[a] for n in removed) == 1
            and sum(new[n] == new[b] for n in added) == 1
        }
        assert set(enum_renames(old, new).items()) == expected
        assert set(enum_renames(new, old).items()) == {(b, a) for a, b in expected}
