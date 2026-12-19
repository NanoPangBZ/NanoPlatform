#pragma once
#include <stdbool.h>
#include <stdint.h>

/* GD32 private port API. Only USBFS with its embedded FS PHY is supported. */
enum { ARCH_USB_CLOCK_PLLQ = 0, ARCH_USB_CLOCK_PLLSAIP = 1 };
bool arch_usb_port_open(uint8_t port, void (*irq)(void *), void *ctx);
void arch_usb_port_irq_enable(uint8_t port);
void arch_usb_port_close(uint8_t port);
bool arch_usb_port_vbus_sensing(uint8_t port);
uint32_t arch_usb_port_lock(void);
void arch_usb_port_unlock(uint32_t saved_primask);
