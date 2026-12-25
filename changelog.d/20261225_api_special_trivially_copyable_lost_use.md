### Fixed

- **`trivially_copyable_lost` is a break only where a value or an array crosses.** When the
  headers of both releases show that the class is still passed as before (only assignment
  became non-trivial), or that no function takes or returns it by value, the finding is
  `COMPATIBLE_WITH_RISK` and says why. A class whose destructor may have become non-trivial
  also stays `BREAKING` wherever a declaration holds a pointer to it: the pointer may lead to
  an array, whose allocation stores an element count now. The same holds for a class that
  contains it or derives from it, whose layout must also have been measured. Without that evidence it stays
  `BREAKING`.
