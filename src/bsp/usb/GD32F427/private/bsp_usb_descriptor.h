#pragma once
#include <stdbool.h>
#include <stdint.h>

#define BSP_HID_QUEUE_MAX 64U
#define BSP_HID_KEYBOARD 0U
#define BSP_HID_MOUSE 1U
typedef struct {
    const char *name;
    uint8_t arch_usb_port;
    bool keyboard_enabled, mouse_enabled;
    uint16_t vid, pid, bcd_device;
    const char *manufacturer, *product, *serial;
    uint8_t report_interval_ms;
    uint16_t max_power_ma;
    bool self_powered;
    uint8_t queue_capacity;
} bsp_usb_hid_config_t;

typedef struct {
    uint8_t device[20];
    uint8_t config[64];
    uint8_t strings[4][64];
    uint8_t interface_id[2], interface_count;
    uint8_t hid_offset[2], ep_offset[2];
} bsp_usb_descriptors_t;
bool bsp_usb_descriptors_build(bsp_usb_descriptors_t *, const bsp_usb_hid_config_t *);
const uint8_t *bsp_usb_report_descriptor(uint8_t function, uint16_t *length);
