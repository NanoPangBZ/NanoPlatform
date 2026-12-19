#include "arch/arch_init.h"
#include "arch_cfg.h"

#include "gd32f4xx.h"
#include "system_gd32f4xx.h"
#include "gd32f4xx_rcu.h"
#include "gd32f4xx_dma.h"

static void (*s_systick_handler)(void) = NULL;
static uint32_t s_tick_count = 0;

#ifdef ARCH_CK48M_PLLSAI_N
/* This profile uses the main PLL's HXTAL /25 input for PLLSAI as well.
 * Do not silently feed USB/SDIO with the main PLLQ's 400/9 MHz output.
 */
_Static_assert(ARCH_SYSTEM_CLOCK_HZ == 200000000U && HXTAL_VALUE == 25000000U,
               "PLLSAI CK48M profile requires the 200 MHz / 25 MHz clock profile");
_Static_assert((HXTAL_VALUE / 25U * ARCH_CK48M_PLLSAI_N) ==
               (48000000U * ARCH_CK48M_PLLSAI_P), "CK48M must be 48 MHz");

static void arch_ck48m_init(void)
{
    if((RCU_PLL & RCU_PLL_PLLSEL) != RCU_PLLSRC_HXTAL ||
       (RCU_PLL & RCU_PLL_PLLPSC) != 25U) {
        /* A different startup clock cannot safely use this profile. */
        while(1) {
        }
    }

    rcu_osci_off(RCU_PLLSAI_CK);
    if(rcu_pllsai_config(ARCH_CK48M_PLLSAI_N, ARCH_CK48M_PLLSAI_P,
                         ARCH_CK48M_PLLSAI_R) != SUCCESS) {
        while(1) {
        }
    }
    rcu_osci_on(RCU_PLLSAI_CK);
    if(rcu_osci_stab_wait(RCU_PLLSAI_CK) != SUCCESS) {
        /* Fail closed rather than continuing with an invalid USB clock. */
        while(1) {
        }
    }
    rcu_pll48m_clock_config(RCU_PLL48MSRC_PLLSAIP);
    rcu_ck48m_clock_config(RCU_CK48MSRC_PLL48M);
}
#endif

void arch_init(void)
{
#ifdef ARCH_CK48M_PLLSAI_N
    arch_ck48m_init();
#endif

    /* 初始化dma */
    rcu_periph_clock_enable(RCU_DMA1);

    /* setup systick timer for 1000Hz interrupts */
    if(SysTick_Config(SystemCoreClock / 1000U)) {
        /* capture error */
        while(1) {
        }
    }
    /* configure the systick handler priority */
    NVIC_SetPriority(SysTick_IRQn, 0x00U);
}

void arch_set_systick_handler(void (*handler)(void))
{
    s_systick_handler = handler;
}

uint32_t arch_get_tick(void)
{
    return s_tick_count;
}

void SysTick_Handler(void)
{
    s_tick_count++;
    if (s_systick_handler)
    {
        s_systick_handler();
    }
}


