#pragma once
#include <stdbool.h>
#include "bsp/bsp_usb_hid.h"

/* Implementation-only results: never part of the BSP public contract. */
typedef enum {
    BSP_USB_HID_OK = 0,
    BSP_USB_HID_BUSY,
    BSP_USB_HID_NOT_READY,
    BSP_USB_HID_INVALID_ARG,
    BSP_USB_HID_UNSUPPORTED,
    BSP_USB_HID_CONFIG_ERROR,
    BSP_USB_HID_HARDWARE_ERROR,
    BSP_USB_HID_RETRY,
} bsp_usb_hid_result_t;
