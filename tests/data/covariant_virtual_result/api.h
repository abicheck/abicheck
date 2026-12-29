// SPDX-License-Identifier: Apache-2.0
struct P { virtual unsigned marker(); unsigned long pad; };
struct Token { Token(unsigned n) : number(n) {} virtual unsigned token(); unsigned number; };
struct View { virtual unsigned other(); virtual Token* select(bool); };
struct Result : P, virtual Token { Result(unsigned n) : Token(n) {} };
struct Factory : P, virtual View {
    unsigned id;
    explicit Factory(unsigned selected) : id(selected) {}
    Result* select(bool) override;
};
extern "C" View* factory();
