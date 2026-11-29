#include <stddef.h>
struct Empty {};
struct Root { virtual ~Root(); virtual const void* virtual_receiver(); int root_tag; };
struct Left : virtual Root { virtual ~Left(); int left_tag; };
struct Right : virtual Root {
    virtual const void* receiver();
    virtual ~Right();
    int right_tag;
};
struct Tail { long payload; char tail[COUNT]; Tail(); };
struct Both : BASES {
    char marker;
    const void* virtual_receiver() override;
    const void* receiver() override;
    ~Both() override;
    static void operator delete(void*) noexcept;
};
extern "C" Both* make();
extern "C" Right* right_of(Both*);
extern "C" Root* root_of(Both*);
extern "C" const void* marker_of(Both*);
extern "C" unsigned events();
extern "C" const void* complete_receiver(Both*);
