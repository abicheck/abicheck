#include <string>
struct Envelope { std::string name; unsigned long marker; };
extern "C" const Envelope* envelope();
unsigned long tagged(const std::string&);
