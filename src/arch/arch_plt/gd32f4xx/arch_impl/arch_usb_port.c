#include "arch_cfg.h"
#if defined(ARCH_USB_MAP_TABLE)
#include "arch_usb_port.h"
#include "gd32f4xx.h"
#include "arch_irq_handler.h"

typedef struct {
    uint32_t controller;
    uint32_t gpio_rcu, gpio_port, dm_pin, dp_pin, af;
    IRQn_Type irqn;
    uint8_t irq_priority, clock_source;
    bool vbus_sensing;
} arch_usb_map_t;
static const arch_usb_map_t ports[] = ARCH_USB_MAP_TABLE;
#define PORT_COUNT (sizeof(ports) / sizeof(ports[0]))
static bool opened[PORT_COUNT];

static bool clock_valid(const arch_usb_map_t *map)
{
    uint32_t pll = RCU_PLL;
    uint32_t psc = pll & RCU_PLL_PLLPSC;
    if(psc == 0U || (RCU_ADDCTL & RCU_ADDCTL_CK48MSEL) != 0U ||
       (pll & RCU_PLL_PLLSEL) != RCU_PLLSRC_HXTAL ||
       (RCU_CTL & RCU_CTL_HXTALSTB) == 0U) return false;
    uint32_t n, div;
    if(map->clock_source == ARCH_USB_CLOCK_PLLSAIP) {
        if((RCU_ADDCTL & RCU_ADDCTL_PLL48MSEL) == 0U ||
           (RCU_CTL & RCU_CTL_PLLSAISTB) == 0U) return false;
        n = (RCU_PLLSAI & RCU_PLLSAI_PLLSAIN) >> 6U;
        div = (((RCU_PLLSAI & RCU_PLLSAI_PLLSAIP) >> 16U) + 1U) * 2U;
    } else if(map->clock_source == ARCH_USB_CLOCK_PLLQ) {
        if((RCU_ADDCTL & RCU_ADDCTL_PLL48MSEL) != 0U ||
           (RCU_CTL & RCU_CTL_PLLSTB) == 0U) return false;
        n = (pll & RCU_PLL_PLLN) >> 6U;
        div = (pll & RCU_PLL_PLLQ) >> 24U;
    } else return false;
    return div != 0U && (uint64_t)HXTAL_VALUE * n == (uint64_t)48000000U * psc * div;
}

bool arch_usb_port_open(uint8_t port, void (*irq)(void *), void *ctx)
{
    if(port >= PORT_COUNT || irq == NULL || opened[port]) return false;
    const arch_usb_map_t *m = &ports[port];
    if(m->controller != USBFS_BASE || m->gpio_port != GPIOA ||
       m->gpio_rcu != RCU_GPIOA || m->dm_pin != GPIO_PIN_11 ||
       m->dp_pin != GPIO_PIN_12 || m->af != GPIO_AF_10 || m->irqn != USBFS_IRQn ||
       m->irq_priority >= (1U << __NVIC_PRIO_BITS) || !clock_valid(m)) return false;
    /* Reject aliases of the same physical controller, even at different indices. */
    for(uint32_t i = 0; i < PORT_COUNT; ++i)
        if(opened[i] && ports[i].controller == m->controller) return false;
    NVIC_DisableIRQ(m->irqn);
    NVIC_ClearPendingIRQ(m->irqn);
    rcu_periph_clock_enable(m->gpio_rcu);
    uint32_t pins = m->dm_pin | m->dp_pin;
    gpio_mode_set(m->gpio_port, GPIO_MODE_AF, GPIO_PUPD_NONE, pins);
    gpio_output_options_set(m->gpio_port, GPIO_OTYPE_PP, GPIO_OSPEED_MAX, pins);
    gpio_af_set(m->gpio_port, m->af, pins);
    if(m->vbus_sensing) gpio_mode_set(GPIOA, GPIO_MODE_INPUT, GPIO_PUPD_NONE, GPIO_PIN_9);
    rcu_periph_clock_enable(RCU_USBFS);
    rcu_periph_reset_enable(RCU_USBFSRST);
    rcu_periph_reset_disable(RCU_USBFSRST);
    arch_irq_handler_register(m->irqn, irq, ctx);
    NVIC_SetPriority(m->irqn, m->irq_priority);
    opened[port] = true;
    return true;
}

void arch_usb_port_irq_enable(uint8_t port)
{
    if(port < PORT_COUNT && opened[port]) NVIC_EnableIRQ(ports[port].irqn);
}

void arch_usb_port_close(uint8_t port)
{
    if(port >= PORT_COUNT || !opened[port]) return;
    const arch_usb_map_t *m = &ports[port];
    NVIC_DisableIRQ(m->irqn);
    arch_irq_handler_register(m->irqn, NULL, NULL);
    rcu_periph_reset_enable(RCU_USBFSRST);
    rcu_periph_reset_disable(RCU_USBFSRST);
    NVIC_ClearPendingIRQ(m->irqn);
    gpio_mode_set(m->gpio_port, GPIO_MODE_ANALOG, GPIO_PUPD_NONE, m->dm_pin | m->dp_pin);
    if(m->vbus_sensing) gpio_mode_set(GPIOA, GPIO_MODE_ANALOG, GPIO_PUPD_NONE, GPIO_PIN_9);
    rcu_periph_clock_disable(RCU_USBFS);
    /* GPIOA is shared with UART/SWD: never deinitialize the entire port. */
    opened[port] = false;
}

bool arch_usb_port_vbus_sensing(uint8_t port)
{
    return port < PORT_COUNT && ports[port].vbus_sensing;
}

uint32_t arch_usb_port_lock(void)
{
    uint32_t saved = __get_PRIMASK();
    __disable_irq();
    __DMB();
    return saved;
}
void arch_usb_port_unlock(uint32_t saved)
{
    __DMB();
    __set_PRIMASK(saved);
}

/* The vendor driver needs short blocking PHY delays, including before SysTick
 * can run. DWT avoids consuming TIMER2 and does not reset a debugger's counter. */
void usb_udelay(const uint32_t usec)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    uint32_t cycles = SystemCoreClock / 1000000U;
    for(uint32_t i = 0; i < usec; ++i) {
        uint32_t start = DWT->CYCCNT;
        while((uint32_t)(DWT->CYCCNT - start) < cycles) { }
    }
}
void usb_mdelay(const uint32_t msec)
{
    for(uint32_t i = 0; i < msec; ++i) usb_udelay(1000U);
}
#endif /* ARCH_USB_MAP_TABLE */
