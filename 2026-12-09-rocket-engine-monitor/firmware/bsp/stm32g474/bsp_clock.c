/*
 * bsp_clock.c : CMSIS system file (SystemInit, SystemCoreClock) and the
 * REMS-DAQ-01 clock tree, bare metal register code.
 *
 * Clock tree (all values checked against ST sources named below):
 *
 *   HSE 16 MHz --/M=4--> 4 MHz --xN=80--> VCO 320 MHz --/R=2--> SYSCLK 160 MHz
 *                                                    \--/Q=4--> 80 MHz FDCAN
 *   HSI48 48 MHz, trimmed by CRS on USB SOF ------------------> USB FS
 *   HSI16 16 MHz ---------------------------------------------> I2C2 kernel
 *   HCLK = PCLK1 = PCLK2 = 160 MHz (AHB, APB1, APB2 dividers 1)
 *   ADC12: synchronous HCLK/4 = 40 MHz (ADC CCR.CKMODE, set in hal_stm32.c)
 *
 * Limits, from stm32g4xx_hal_driver/Src/stm32g4xx_ll_utils.c (lines 44..68):
 *   PLL VCO input 2.66 .. 16 MHz      ours 4 MHz     ok
 *   PLL VCO output 64 .. 344 MHz      ours 320 MHz   ok
 *   SYSCLK max 170 MHz in range 1     ours 160 MHz   ok
 *   Range 1 normal mode max 150 MHz (stm32g4xx_hal_pwr_ex.c line 133..135),
 *   so 160 MHz needs range 1 BOOST mode (PWR_CR5.R1MODE = 0).
 *   Flash latency, boost mode: 4 WS for 136 < HCLK <= 170 MHz
 *   (ll_utils.c table at line 230 and LL_SetFlashLatency).
 *   PLLN valid 8..127 (stm32g4xx_hal_rcc.h IS_RCC_PLLN_VALUE, line 3287).
 *   Field encodings PLLM = M-1, PLLR/PLLQ = (R/2)-1: __HAL_RCC_PLL_CONFIG
 *   (stm32g4xx_hal_rcc.h line 3017).
 *
 * Switch sequence follows HAL_RCC_ClockConfig (stm32g4xx_hal_rcc.c around
 * line 815): raise flash latency first, go through HCLK = SYSCLK/2 when
 * the PLL output exceeds 80 MHz, switch, then restore HCLK = SYSCLK/1.
 * The 1 us dwell at /2 comes from the reference manual as remembered, not
 * from a local source: UNVERIFIED (harmless if not required).
 *
 * If the crystal does not start within 100 ms the PLL is fed from HSI16
 * instead (also 16 MHz, same factors, same 160 MHz). CAN bit timing is then
 * only as good as HSI16 (unverified tolerance, see README). bsp_clock_hse_ok()
 * reports which source is in use.
 */
#include <stdbool.h>
#include <stdint.h>
#include "stm32g4xx.h"
#include "board.h"
#include "bsp.h"

/* CMSIS system variables (system_stm32g4xx.h). Reset value: HSI16. */
uint32_t SystemCoreClock = BRD_HSI16_HZ;
const uint8_t AHBPrescTable[16] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6, 7, 8, 9};
const uint8_t APBPrescTable[8]  = {0, 0, 0, 0, 1, 2, 3, 4};

extern uint32_t _svectors; /* linker script: start of .isr_vector */

static bool s_hse_ok;

#define PLL_M 4u
#define PLL_N 80u
#define PLL_R 2u
#define PLL_Q 4u

_Static_assert(BRD_HSE_HZ / PLL_M >= 2660000u && BRD_HSE_HZ / PLL_M <= 16000000u,
               "PLL VCO input out of 2.66..16 MHz");
_Static_assert((BRD_HSE_HZ / PLL_M) * PLL_N >= 64000000u &&
               (BRD_HSE_HZ / PLL_M) * PLL_N <= 344000000u,
               "PLL VCO output out of 64..344 MHz");
_Static_assert((BRD_HSE_HZ / PLL_M) * PLL_N / PLL_R == BRD_SYSCLK_HZ, "SYSCLK");
_Static_assert((BRD_HSE_HZ / PLL_M) * PLL_N / PLL_Q == BRD_PLLQ_HZ, "PLLQ");
_Static_assert(PLL_N >= 8u && PLL_N <= 127u, "PLLN range");
_Static_assert(BRD_SYSCLK_HZ > 136000000u && BRD_SYSCLK_HZ <= 170000000u,
               "flash latency below assumes the 4 WS boost band");

void SystemInit(void)
{
    /* FPU access is enabled in Reset_Handler before this call. */
    SCB->VTOR = (uint32_t)&_svectors;
    __DSB();
}

void SystemCoreClockUpdate(void)
{
    uint32_t sysclk;
    switch (RCC->CFGR & RCC_CFGR_SWS) {
    case RCC_CFGR_SWS_HSE:
        sysclk = BRD_HSE_HZ;
        break;
    case RCC_CFGR_SWS_PLL: {
        uint32_t cfg = RCC->PLLCFGR;
        uint32_t in  = ((cfg & RCC_PLLCFGR_PLLSRC) == RCC_PLLCFGR_PLLSRC_HSE) ? BRD_HSE_HZ
                                                                            : BRD_HSI16_HZ;
        uint32_t m   = ((cfg & RCC_PLLCFGR_PLLM) >> RCC_PLLCFGR_PLLM_Pos) + 1u;
        uint32_t n   = (cfg & RCC_PLLCFGR_PLLN) >> RCC_PLLCFGR_PLLN_Pos;
        uint32_t r   = (((cfg & RCC_PLLCFGR_PLLR) >> RCC_PLLCFGR_PLLR_Pos) + 1u) * 2u;
        sysclk = (in / m) * n / r;
        break;
    }
    default:
        sysclk = BRD_HSI16_HZ;
        break;
    }
    SystemCoreClock = sysclk >> AHBPrescTable[(RCC->CFGR & RCC_CFGR_HPRE) >> RCC_CFGR_HPRE_Pos];
}

bool bsp_clock_hse_ok(void)
{
    return s_hse_ok;
}

/* Busy wait until (reg & mask) == want, at most `cycles` core cycles. */
static bool wait_bits(volatile uint32_t *reg, uint32_t mask, uint32_t want, uint32_t cycles)
{
    uint32_t t0 = DWT->CYCCNT;
    while ((*reg & mask) != want) {
        if ((DWT->CYCCNT - t0) > cycles) {
            return false;
        }
    }
    return true;
}

static void spin_cycles(uint32_t cycles)
{
    uint32_t t0 = DWT->CYCCNT;
    while ((DWT->CYCCNT - t0) < cycles) {
    }
}

bool bsp_clock_init(void)
{
    /* Cycle counter first: every timeout below is measured with it. */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0u;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;

    /* PWR clock, then disable the UCPD dead battery pull downs on PB4/PB6
     * (PWR_CR3.UCPD_DBDIS, stm32g474xx.h lines 10811 to 10813; same write as
     * HAL_PWREx_DisableUCPDDeadBattery). PB4 is LED_RUN, PB6 is FDCAN2_TX. */
    RCC->APB1ENR1 |= RCC_APB1ENR1_PWREN;
    (void)RCC->APB1ENR1;
    PWR->CR3 |= PWR_CR3_UCPD_DBDIS;

    /* Voltage range 1 (reset value), then boost mode: R1MODE = 0. */
    if ((PWR->CR1 & PWR_CR1_VOS) != PWR_CR1_VOS_0) {
        PWR->CR1 = (PWR->CR1 & ~PWR_CR1_VOS) | PWR_CR1_VOS_0;
        (void)wait_bits(&PWR->SR2, PWR_SR2_VOSF, 0u, BRD_HSI16_HZ / 1000u);
    }
    PWR->CR5 &= ~PWR_CR5_R1MODE;

    /* HSE crystal, 100 ms start up budget at 16 MHz HSI. */
    RCC->CR |= RCC_CR_HSEON;
    s_hse_ok = wait_bits(&RCC->CR, RCC_CR_HSERDY, RCC_CR_HSERDY, BRD_HSI16_HZ / 10u);
    if (!s_hse_ok) {
        RCC->CR &= ~RCC_CR_HSEON;
    }

    /* Main PLL: M=4, N=80, R=2 (SYSCLK), Q=4 (FDCAN). P unused. */
    RCC->CR &= ~RCC_CR_PLLON;
    (void)wait_bits(&RCC->CR, RCC_CR_PLLRDY, 0u, BRD_HSI16_HZ / 1000u);
    RCC->PLLCFGR = (s_hse_ok ? RCC_PLLCFGR_PLLSRC_HSE : RCC_PLLCFGR_PLLSRC_HSI) |
                   ((PLL_M - 1u) << RCC_PLLCFGR_PLLM_Pos) |
                   (PLL_N << RCC_PLLCFGR_PLLN_Pos) |
                   (((PLL_R / 2u) - 1u) << RCC_PLLCFGR_PLLR_Pos) | RCC_PLLCFGR_PLLREN |
                   (((PLL_Q / 2u) - 1u) << RCC_PLLCFGR_PLLQ_Pos) | RCC_PLLCFGR_PLLQEN;
    RCC->CR |= RCC_CR_PLLON;
    if (!wait_bits(&RCC->CR, RCC_CR_PLLRDY, RCC_CR_PLLRDY, BRD_HSI16_HZ / 100u)) {
        /* A PLL that does not lock is a hardware fault; retry from reset. */
        NVIC_SystemReset();
    }

    /* Flash: 4 wait states (boost band 136..170 MHz), prefetch, caches.
     * Raised before the frequency goes up, read back before continuing. */
    FLASH->ACR = (FLASH->ACR & ~FLASH_ACR_LATENCY) | FLASH_ACR_LATENCY_4WS |
                 FLASH_ACR_PRFTEN | FLASH_ACR_ICEN | FLASH_ACR_DCEN;
    (void)wait_bits(&FLASH->ACR, FLASH_ACR_LATENCY, FLASH_ACR_LATENCY_4WS, 1000u);

    /* HCLK = SYSCLK/2 during the switch (target above 80 MHz), APB /1. */
    RCC->CFGR = (RCC->CFGR & ~(RCC_CFGR_HPRE | RCC_CFGR_PPRE1 | RCC_CFGR_PPRE2)) |
                RCC_CFGR_HPRE_DIV2;
    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_PLL;
    if (!wait_bits(&RCC->CFGR, RCC_CFGR_SWS, RCC_CFGR_SWS_PLL, BRD_HSI16_HZ / 100u)) {
        NVIC_SystemReset();
    }
    spin_cycles(160u); /* >= 1 us at HCLK 80 MHz before going to /1 */
    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_HPRE) | RCC_CFGR_HPRE_DIV1;
    SystemCoreClockUpdate();

    /* HSI48 for USB, trimmed by the CRS against USB start of frame.
     * CRS reset values are kept: RELOAD 0xBB7F (47999) and FELIM 0x22
     * (stm32g4xx_hal_rcc_ex.h lines 505, 514); SYNCSRC = USB SOF
     * (CRS_CFGR_SYNCSRC_1, line 473). */
    RCC->CRRCR |= RCC_CRRCR_HSI48ON;
    (void)wait_bits(&RCC->CRRCR, RCC_CRRCR_HSI48RDY, RCC_CRRCR_HSI48RDY, BRD_SYSCLK_HZ / 100u);
    RCC->APB1ENR1 |= RCC_APB1ENR1_CRSEN;
    (void)RCC->APB1ENR1;
    CRS->CFGR = (CRS->CFGR & ~CRS_CFGR_SYNCSRC) | CRS_CFGR_SYNCSRC_1;
    CRS->CR |= CRS_CR_AUTOTRIMEN | CRS_CR_CEN;

    /* Kernel clock muxes (stm32g4xx_hal_rcc_ex.h):
     *   USART2 = PCLK1      RCC_USART2CLKSOURCE_PCLK1 = 0         line 249
     *   I2C2   = HSI16      RCC_I2C2CLKSOURCE_HSI = I2C2SEL_1     line 320
     *   FDCAN  = PLL Q      RCC_FDCANCLKSOURCE_PLL = FDCANSEL_0   line 375
     *   USB    = HSI48      RCC_USBCLKSOURCE_HSI48 = 0            line 394
     *   ADC12  = none, ADC uses HCLK/4 (RCC_ADC12CLKSOURCE_NONE)  line 403 */
    RCC->CCIPR = (RCC->CCIPR & ~(RCC_CCIPR_USART2SEL | RCC_CCIPR_I2C2SEL | RCC_CCIPR_FDCANSEL |
                                 RCC_CCIPR_CLK48SEL | RCC_CCIPR_ADC12SEL)) |
                 RCC_CCIPR_I2C2SEL_1 | RCC_CCIPR_FDCANSEL_0;

    return s_hse_ok;
}
