#pragma once
#include "bsp_usb_descriptor.h"
#include "usbd_core.h"

typedef struct {
    uint8_t data[BSP_HID_QUEUE_MAX][8];
    uint8_t head, count;
} bsp_usb_report_queue_t;
typedef struct {
    usb_core_driver core;
    usb_class_core callbacks;
    usb_desc descriptor;
    bsp_usb_descriptors_t descriptors;
    void *strings[4];
    const bsp_usb_hid_config_t *config;
    bsp_usb_report_queue_t queue[2];
    uint8_t tx[2][8], last[2][8];
    uint8_t ep0[64];
    volatile bool busy[2];
    uint8_t protocol[2], idle[2], leds;
    uint32_t frame, last_frame[2];
    bool started, suspended, faulted;
    void (*reset_state)(void *);
    void *reset_ctx;
} bsp_usb_device_t;

bool bsp_usb_device_start(bsp_usb_device_t *, const bsp_usb_hid_config_t *, void (*reset)(void *), void *);
void bsp_usb_device_stop(bsp_usb_device_t *);
bool bsp_usb_device_ready(const bsp_usb_device_t *);
/* Caller holds arch_usb_port_lock for queue operations. Reports have 8-byte storage. */
uint8_t bsp_usb_device_space(const bsp_usb_device_t *, uint8_t function);
void bsp_usb_device_put(bsp_usb_device_t *, uint8_t function, const uint8_t report[8]);
void bsp_usb_device_kick(bsp_usb_device_t *, uint8_t function);
