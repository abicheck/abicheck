#include "api.hpp"
extern "C" const Envelope* envelope() {
    static const Envelope value{"hello", 73};
    return &value;
}
unsigned long tagged(const std::string& s) { return s.size(); }
