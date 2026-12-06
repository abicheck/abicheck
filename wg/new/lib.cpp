
#include <sycl/sycl.hpp>
#include "api.h"
using namespace sycl;

SYCL_EXTERNAL float sy_help(float x) { return x * 2; }
SYCL_EXTERNAL float sy_scal(float x) { return x + 1; }
void scale(queue &q, float *p, size_t n) {
  q.submit([&](handler &h) {
    
    h.parallel_for<class sy_kern>(nd_range<1>(n, 32), [=](nd_item<1> it) [[sycl::reqd_work_group_size(32)]] {
      p[it.get_global_id(0)] = sy_help(1);
    });
  }).wait();
}
void reduce(queue &q, float *p) { q.single_task<class sy_reduce>([=]{ p[0] += 1; }).wait(); }
