#pragma once

/* X1 = 25 MHz; main PLL /25 *400 /2 = 200 MHz.
 * AHB = 200 MHz, APB1 = 50 MHz, APB2 = 100 MHz.
 * Consumed by the GD32 CMSIS system-clock selection.
 */
#define ARCH_SYSTEM_CLOCK_HZ (200000000U)

/* Main PLLQ is 400/9 MHz at this system clock, so CK48M uses PLLSAIP.
 * PLLSAI shares HXTAL / PLLPSC: 25 MHz /25 *192 /4 = 48 MHz.
 * R output is unused; configure a legal divider without enabling a consumer.
 */
#define ARCH_CK48M_PLLSAI_N 192U
#define ARCH_CK48M_PLLSAI_P 4U
#define ARCH_CK48M_PLLSAI_R 2U

/* USB1: embedded USBFS PHY, no PA9 VBUS sensing and no PA10 ID input. */
#define ARCH_USB_MAP_TABLE { \
    { .controller = USBFS_BASE, .gpio_rcu = RCU_GPIOA, .gpio_port = GPIOA, \
      .dm_pin = GPIO_PIN_11, .dp_pin = GPIO_PIN_12, .af = GPIO_AF_10, \
      .irqn = USBFS_IRQn, .irq_priority = 6, \
      .clock_source = ARCH_USB_CLOCK_PLLSAIP, .vbus_sensing = false } \
}

/********************************************************************************************************************************************************************/
//arch gpio 配置 - arch_gpio

#define ARCH_GPIO_PIN_MAP_TABLE \
    {\
        /* PIN 0: LED1, PD10, active high */\
        {\
            .rcu = RCU_GPIOD,\
            .gpio_periph = GPIOD,\
            .gpio_pin = GPIO_PIN_10,\
        }\
    }

/********************************************************************************************************************************************************************/
//arch uart 配置 - arch_uart (DBG_PORT: PA2 TX / PA3 RX, USART1 AF7)
#define ARCH_UART_MAP_TABLE {\
        {\
            .uart_periph = USART1,\
            .uart_irqn = USART1_IRQn,\
            .uart_rcu = RCU_USART1,\
            .dma_periph = DMA0,\
            .dma_priority = DMA_PRIORITY_HIGH,\
            .tx_dma_subperiph = DMA_SUBPERI4,\
            .tx_dma_channel = DMA_CH6,\
            .uart_tx_pin = {\
                .port_rcu = RCU_GPIOA,\
                .port = GPIOA,\
                .pin = GPIO_PIN_2,\
                .af = GPIO_AF_7\
            },\
            .uart_rx_pin = {\
                .port_rcu = RCU_GPIOA,\
                .port = GPIOA,\
                .pin = GPIO_PIN_3,\
                .af = GPIO_AF_7\
            }\
        }\
    }

/* PA8 未连接外设，不定义 ARCH_ONE_WIRE_MAP_TABLE。 */
