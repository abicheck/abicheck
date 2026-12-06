
#include <sycl/sycl.hpp>
#include "api.h"
using namespace sycl;

SYCL_EXTERNAL float sy_help(float x) { return x * 2; }
SYCL_EXTERNAL float sy_scal(float x) { return x + 1; }
void scale(queue &q, float *p, size_t n) {
  q.submit([&](handler &h) {
    
    h.parallel_for<class sy_kern>(range<1>(n), [=](id<1> it) [[sycl::device_has(sycl::aspect::fp64)]] {
      p[it] = sy_help(p[it]);
    });
  }).wait();
}
void reduce(queue &q, float *p) { q.single_task<class sy_reduce>([=]{ p[0] += 1; }).wait(); }
