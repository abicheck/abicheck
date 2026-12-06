#pragma once
#include <sycl/sycl.hpp>
void scale(sycl::queue &q, float *p, size_t n);
void reduce(sycl::queue &q, float *p);
