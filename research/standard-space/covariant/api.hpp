struct Left { virtual ~Left() = default; long pad; };
struct Right { virtual ~Right() = default; long tag; };
#ifdef SWAP
struct Item : Right, Left {};
#else
struct Item : Left, Right {};
#endif
struct Source { virtual Right* get(bool empty) = 0; };
extern "C" Source* source();
extern "C" Item* item();
extern "C" Right* expected();
