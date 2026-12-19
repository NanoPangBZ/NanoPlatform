#pragma once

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
