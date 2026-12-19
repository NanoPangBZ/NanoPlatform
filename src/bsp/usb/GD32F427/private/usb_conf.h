#pragma once
#include "arch_cfg.h"
#include "bsp_cfg.h"
#include "gd32f4xx.h"
/* Device-only USBFS, FIFO transfers, no STOP/deep-sleep or remote wakeup. */
#define USE_USB_FS
#define USB_FS_CORE
#define USE_DEVICE_MODE
#define USBFS_SOF_OUTPUT 0U
#define USBFS_LOW_POWER 0U
/* Sizes are 32-bit words; USBFS has 320 words. EP1 keyboard, EP2 mouse. */
#define RX_FIFO_FS_SIZE 128U
#define TX0_FIFO_FS_SIZE 64U
#define TX1_FIFO_FS_SIZE 32U
#define TX2_FIFO_FS_SIZE 32U
#define TX3_FIFO_FS_SIZE 0U
#if RX_FIFO_FS_SIZE + TX0_FIFO_FS_SIZE + TX1_FIFO_FS_SIZE + TX2_FIFO_FS_SIZE + TX3_FIFO_FS_SIZE > 320U
#error "USBFS FIFO budget exceeded"
#endif
#define __ALIGN_BEGIN
#define __ALIGN_END __attribute__((aligned(4)))
#ifndef __packed
#define __packed
#endif
/* Called before the upstream standard-request dispatch touches host indices. */
struct _usb_core_driver;
struct _usb_req;
int bsp_usb_setup_allowed(struct _usb_core_driver *, const struct _usb_req *);
#if defined(BSP_USB_HID_MAP_TABLE) && defined(ARCH_USB_MAP_TABLE)
#define USBD_SETUP_FILTER bsp_usb_setup_allowed
#endif
