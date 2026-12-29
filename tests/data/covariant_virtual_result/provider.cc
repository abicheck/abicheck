// SPDX-License-Identifier: Apache-2.0
#include "api.h"
unsigned P::marker() { return 33; }
unsigned Token::token() { return number; }
unsigned View::other() { return 77; }
Token* View::select(bool) { return nullptr; }
struct Results { Result first; Result first_alternate; Result second; Result second_alternate; };
static Results result{{101}, {202}, {301}, {402}};
struct Factories { Factory first; Factory second; };
static Factories supplier{Factory(1), Factory(2)};
static_assert(sizeof(Result) == 32);
static_assert(sizeof(Factory) == 32);
Result* Factory::select(bool nil) { return nil ? nullptr : id == 1 ? &result.first : &result.second; }
extern "C" View* factory() { return &supplier.first; }
