#include <syclinterface/dpctl_sycl_device_interface.h>

uint32_t vendor_id(DPCTLSyclDeviceRef device) {
    return DPCTLDevice_GetVendorId(device);
}
