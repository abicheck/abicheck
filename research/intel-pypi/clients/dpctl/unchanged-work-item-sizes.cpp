#include <syclinterface/dpctl_sycl_device_interface.h>

using SizeQuery = size_t* (*)(const DPCTLSyclDeviceRef);
SizeQuery max_work_item_sizes = DPCTLDevice_GetMaxWorkItemSizes1d;
