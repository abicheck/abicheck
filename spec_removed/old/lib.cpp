
#include <sycl/sycl.hpp>
#include "api.h"
using namespace sycl;
constexpr specialization_id<int> sy_sc{1};
constexpr specialization_id<int> sy_sd{2};
void scale(queue &q, float *p, size_t n) {
  q.submit([&](handler &h) {
    h.parallel_for<class sy_kern>(range<1>(n), [=](id<1> it, kernel_handler kh) {
      p[it] = kh.get_specialization_constant<sy_sc>() + kh.get_specialization_constant<sy_sd>();
    });
  }).wait();
}
void reduce(queue &q, float *p) { q.single_task<class sy_reduce>([=]{ p[0] += 1; }).wait(); }
