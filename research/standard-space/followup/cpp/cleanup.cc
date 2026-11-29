#include "api.hpp"
#include <cstdio>

static void record(int id) { std::printf("%d", id); }
struct ClientGuard { ~ClientGuard() { record(1); } };

int main() {
    try {
        ClientGuard outer;
        raise_traced(record);
    } catch (const Error&) {
        record(4);
    } catch (...) {
        record(5);
    }
}
