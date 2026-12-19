#pragma once

/* Only built with UNIT_TEST=1 via this target's test.mk.
 * USB identity/enabling remains in bsp_cfg.h. */
#define TARGET_USB_HID_HELLO_TEST_ENABLE 1
#define TARGET_USB_HID_HELLO_DEVICE_NAME "default"
