#include <syclinterface/dpctl_sycl_device_interface.h>

bool independent_progress(DPCTLSyclDeviceRef device) {
    return DPCTLDevice_GetSubGroupIndependentForwardProgress(device);
}
