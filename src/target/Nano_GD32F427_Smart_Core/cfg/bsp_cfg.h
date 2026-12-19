#pragma once

/* USB HID 设备配置 */
#define BSP_USB_HID_MAP_TABLE { \
    { .name = "default", .arch_usb_port = 0, \
      .keyboard_enabled = true, .mouse_enabled = true, \
      .vid = 0x1003, .pid = 0x1212, .bcd_device = 0x0100, \
      .manufacturer = "NanoPlatform", .product = "Nano USB Keyboard Mouse", \
      .serial = "SmartCore-001", .report_interval_ms = 1, \
      .max_power_ma = 100, .self_powered = false, .queue_capacity = 32 } \
}


/* led映射表 */
#define BSP_LED_MAP_TABLE {\
        {\
            .name = "tick",\
            .pin = 0,\
            .active_level = 1,\
        },\
    }

/* UART映射表 */
#define BSP_UART_MAP_TABLE {\
        {\
            .name = "dbg",\
            .arch_uart_port = 0,\
            .baud_rate = 115200,\
            .send_buffer_size = 128,\
            .write_buffer_size = 1024,\
            .read_buffer_size = 1024,\
        },\
    }
