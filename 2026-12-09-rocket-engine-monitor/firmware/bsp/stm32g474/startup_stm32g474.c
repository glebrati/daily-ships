/*
 * startup_stm32g474.c : vector table and reset handler, written in C.
 *
 * Vector order: copied entry by entry from ST's GCC template
 *   cmsis_device_g4/Source/Templates/gcc/startup_stm32g474xx.s
 * and cross checked against IRQn_Type in stm32g474xx.h (IRQ 0 WWDG up to
 * IRQ 101 FMAC, slot 85 reserved). 16 core entries + 102 IRQ entries.
 *
 * Reset sequence: FPU on (CPACR CP10/CP11), copy .data, zero .bss,
 * SystemInit() (VTOR), run init arrays, main().
 * Every handler not defined elsewhere is a weak alias of Default_Handler,
 * which records the fault in .noinit and resets the MCU (bsp.h).
 */
#include <stdint.h>
#include "stm32g4xx.h"
#include "bsp.h"

extern uint32_t _estack;
extern uint32_t _sidata, _sdata, _edata, _sbss, _ebss;
extern void (*__preinit_array_start[])(void);
extern void (*__preinit_array_end[])(void);
extern void (*__init_array_start[])(void);
extern void (*__init_array_end[])(void);

int  main(void);
void Reset_Handler(void);
void Default_Handler(void);

#define WEAK_DEFAULT __attribute__((weak, alias("Default_Handler")))

void NMI_Handler(void) WEAK_DEFAULT;
void HardFault_Handler(void) WEAK_DEFAULT;
void MemManage_Handler(void) WEAK_DEFAULT;
void BusFault_Handler(void) WEAK_DEFAULT;
void UsageFault_Handler(void) WEAK_DEFAULT;
void SVC_Handler(void) WEAK_DEFAULT;
void DebugMon_Handler(void) WEAK_DEFAULT;
void PendSV_Handler(void) WEAK_DEFAULT;
void SysTick_Handler(void) WEAK_DEFAULT;
void WWDG_IRQHandler(void) WEAK_DEFAULT;
void PVD_PVM_IRQHandler(void) WEAK_DEFAULT;
void RTC_TAMP_LSECSS_IRQHandler(void) WEAK_DEFAULT;
void RTC_WKUP_IRQHandler(void) WEAK_DEFAULT;
void FLASH_IRQHandler(void) WEAK_DEFAULT;
void RCC_IRQHandler(void) WEAK_DEFAULT;
void EXTI0_IRQHandler(void) WEAK_DEFAULT;
void EXTI1_IRQHandler(void) WEAK_DEFAULT;
void EXTI2_IRQHandler(void) WEAK_DEFAULT;
void EXTI3_IRQHandler(void) WEAK_DEFAULT;
void EXTI4_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel1_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel2_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel3_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel4_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel5_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel6_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel7_IRQHandler(void) WEAK_DEFAULT;
void ADC1_2_IRQHandler(void) WEAK_DEFAULT;
void USB_HP_IRQHandler(void) WEAK_DEFAULT;
void USB_LP_IRQHandler(void) WEAK_DEFAULT;
void FDCAN1_IT0_IRQHandler(void) WEAK_DEFAULT;
void FDCAN1_IT1_IRQHandler(void) WEAK_DEFAULT;
void EXTI9_5_IRQHandler(void) WEAK_DEFAULT;
void TIM1_BRK_TIM15_IRQHandler(void) WEAK_DEFAULT;
void TIM1_UP_TIM16_IRQHandler(void) WEAK_DEFAULT;
void TIM1_TRG_COM_TIM17_IRQHandler(void) WEAK_DEFAULT;
void TIM1_CC_IRQHandler(void) WEAK_DEFAULT;
void TIM2_IRQHandler(void) WEAK_DEFAULT;
void TIM3_IRQHandler(void) WEAK_DEFAULT;
void TIM4_IRQHandler(void) WEAK_DEFAULT;
void I2C1_EV_IRQHandler(void) WEAK_DEFAULT;
void I2C1_ER_IRQHandler(void) WEAK_DEFAULT;
void I2C2_EV_IRQHandler(void) WEAK_DEFAULT;
void I2C2_ER_IRQHandler(void) WEAK_DEFAULT;
void SPI1_IRQHandler(void) WEAK_DEFAULT;
void SPI2_IRQHandler(void) WEAK_DEFAULT;
void USART1_IRQHandler(void) WEAK_DEFAULT;
void USART2_IRQHandler(void) WEAK_DEFAULT;
void USART3_IRQHandler(void) WEAK_DEFAULT;
void EXTI15_10_IRQHandler(void) WEAK_DEFAULT;
void RTC_Alarm_IRQHandler(void) WEAK_DEFAULT;
void USBWakeUp_IRQHandler(void) WEAK_DEFAULT;
void TIM8_BRK_IRQHandler(void) WEAK_DEFAULT;
void TIM8_UP_IRQHandler(void) WEAK_DEFAULT;
void TIM8_TRG_COM_IRQHandler(void) WEAK_DEFAULT;
void TIM8_CC_IRQHandler(void) WEAK_DEFAULT;
void ADC3_IRQHandler(void) WEAK_DEFAULT;
void FMC_IRQHandler(void) WEAK_DEFAULT;
void LPTIM1_IRQHandler(void) WEAK_DEFAULT;
void TIM5_IRQHandler(void) WEAK_DEFAULT;
void SPI3_IRQHandler(void) WEAK_DEFAULT;
void UART4_IRQHandler(void) WEAK_DEFAULT;
void UART5_IRQHandler(void) WEAK_DEFAULT;
void TIM6_DAC_IRQHandler(void) WEAK_DEFAULT;
void TIM7_DAC_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel1_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel2_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel3_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel4_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel5_IRQHandler(void) WEAK_DEFAULT;
void ADC4_IRQHandler(void) WEAK_DEFAULT;
void ADC5_IRQHandler(void) WEAK_DEFAULT;
void UCPD1_IRQHandler(void) WEAK_DEFAULT;
void COMP1_2_3_IRQHandler(void) WEAK_DEFAULT;
void COMP4_5_6_IRQHandler(void) WEAK_DEFAULT;
void COMP7_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_Master_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIMA_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIMB_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIMC_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIMD_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIME_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_FLT_IRQHandler(void) WEAK_DEFAULT;
void HRTIM1_TIMF_IRQHandler(void) WEAK_DEFAULT;
void CRS_IRQHandler(void) WEAK_DEFAULT;
void SAI1_IRQHandler(void) WEAK_DEFAULT;
void TIM20_BRK_IRQHandler(void) WEAK_DEFAULT;
void TIM20_UP_IRQHandler(void) WEAK_DEFAULT;
void TIM20_TRG_COM_IRQHandler(void) WEAK_DEFAULT;
void TIM20_CC_IRQHandler(void) WEAK_DEFAULT;
void FPU_IRQHandler(void) WEAK_DEFAULT;
void I2C4_EV_IRQHandler(void) WEAK_DEFAULT;
void I2C4_ER_IRQHandler(void) WEAK_DEFAULT;
void SPI4_IRQHandler(void) WEAK_DEFAULT;
void FDCAN2_IT0_IRQHandler(void) WEAK_DEFAULT;
void FDCAN2_IT1_IRQHandler(void) WEAK_DEFAULT;
void FDCAN3_IT0_IRQHandler(void) WEAK_DEFAULT;
void FDCAN3_IT1_IRQHandler(void) WEAK_DEFAULT;
void RNG_IRQHandler(void) WEAK_DEFAULT;
void LPUART1_IRQHandler(void) WEAK_DEFAULT;
void I2C3_EV_IRQHandler(void) WEAK_DEFAULT;
void I2C3_ER_IRQHandler(void) WEAK_DEFAULT;
void DMAMUX_OVR_IRQHandler(void) WEAK_DEFAULT;
void QUADSPI_IRQHandler(void) WEAK_DEFAULT;
void DMA1_Channel8_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel6_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel7_IRQHandler(void) WEAK_DEFAULT;
void DMA2_Channel8_IRQHandler(void) WEAK_DEFAULT;
void CORDIC_IRQHandler(void) WEAK_DEFAULT;
void FMAC_IRQHandler(void) WEAK_DEFAULT;

typedef void (*isr_t)(void);
typedef struct {
    uint32_t *initial_sp;
    isr_t     vector[117];
} vector_table_t;

_Static_assert(sizeof(vector_table_t) == (16u + 102u) * 4u,
               "vector table must hold 16 core + 102 IRQ entries");

__attribute__((section(".isr_vector"), used))
const vector_table_t g_vector_table = {
    &_estack,
    {
    Reset_Handler,
    NMI_Handler,
    HardFault_Handler,
    MemManage_Handler,
    BusFault_Handler,
    UsageFault_Handler,
    0,
    0,
    0,
    0,
    SVC_Handler,
    DebugMon_Handler,
    0,
    PendSV_Handler,
    SysTick_Handler,
    WWDG_IRQHandler,                  /* IRQ   0 */
    PVD_PVM_IRQHandler,               /* IRQ   1 */
    RTC_TAMP_LSECSS_IRQHandler,       /* IRQ   2 */
    RTC_WKUP_IRQHandler,              /* IRQ   3 */
    FLASH_IRQHandler,                 /* IRQ   4 */
    RCC_IRQHandler,                   /* IRQ   5 */
    EXTI0_IRQHandler,                 /* IRQ   6 */
    EXTI1_IRQHandler,                 /* IRQ   7 */
    EXTI2_IRQHandler,                 /* IRQ   8 */
    EXTI3_IRQHandler,                 /* IRQ   9 */
    EXTI4_IRQHandler,                 /* IRQ  10 */
    DMA1_Channel1_IRQHandler,         /* IRQ  11 */
    DMA1_Channel2_IRQHandler,         /* IRQ  12 */
    DMA1_Channel3_IRQHandler,         /* IRQ  13 */
    DMA1_Channel4_IRQHandler,         /* IRQ  14 */
    DMA1_Channel5_IRQHandler,         /* IRQ  15 */
    DMA1_Channel6_IRQHandler,         /* IRQ  16 */
    DMA1_Channel7_IRQHandler,         /* IRQ  17 */
    ADC1_2_IRQHandler,                /* IRQ  18 */
    USB_HP_IRQHandler,                /* IRQ  19 */
    USB_LP_IRQHandler,                /* IRQ  20 */
    FDCAN1_IT0_IRQHandler,            /* IRQ  21 */
    FDCAN1_IT1_IRQHandler,            /* IRQ  22 */
    EXTI9_5_IRQHandler,               /* IRQ  23 */
    TIM1_BRK_TIM15_IRQHandler,        /* IRQ  24 */
    TIM1_UP_TIM16_IRQHandler,         /* IRQ  25 */
    TIM1_TRG_COM_TIM17_IRQHandler,    /* IRQ  26 */
    TIM1_CC_IRQHandler,               /* IRQ  27 */
    TIM2_IRQHandler,                  /* IRQ  28 */
    TIM3_IRQHandler,                  /* IRQ  29 */
    TIM4_IRQHandler,                  /* IRQ  30 */
    I2C1_EV_IRQHandler,               /* IRQ  31 */
    I2C1_ER_IRQHandler,               /* IRQ  32 */
    I2C2_EV_IRQHandler,               /* IRQ  33 */
    I2C2_ER_IRQHandler,               /* IRQ  34 */
    SPI1_IRQHandler,                  /* IRQ  35 */
    SPI2_IRQHandler,                  /* IRQ  36 */
    USART1_IRQHandler,                /* IRQ  37 */
    USART2_IRQHandler,                /* IRQ  38 */
    USART3_IRQHandler,                /* IRQ  39 */
    EXTI15_10_IRQHandler,             /* IRQ  40 */
    RTC_Alarm_IRQHandler,             /* IRQ  41 */
    USBWakeUp_IRQHandler,             /* IRQ  42 */
    TIM8_BRK_IRQHandler,              /* IRQ  43 */
    TIM8_UP_IRQHandler,               /* IRQ  44 */
    TIM8_TRG_COM_IRQHandler,          /* IRQ  45 */
    TIM8_CC_IRQHandler,               /* IRQ  46 */
    ADC3_IRQHandler,                  /* IRQ  47 */
    FMC_IRQHandler,                   /* IRQ  48 */
    LPTIM1_IRQHandler,                /* IRQ  49 */
    TIM5_IRQHandler,                  /* IRQ  50 */
    SPI3_IRQHandler,                  /* IRQ  51 */
    UART4_IRQHandler,                 /* IRQ  52 */
    UART5_IRQHandler,                 /* IRQ  53 */
    TIM6_DAC_IRQHandler,              /* IRQ  54 */
    TIM7_DAC_IRQHandler,              /* IRQ  55 */
    DMA2_Channel1_IRQHandler,         /* IRQ  56 */
    DMA2_Channel2_IRQHandler,         /* IRQ  57 */
    DMA2_Channel3_IRQHandler,         /* IRQ  58 */
    DMA2_Channel4_IRQHandler,         /* IRQ  59 */
    DMA2_Channel5_IRQHandler,         /* IRQ  60 */
    ADC4_IRQHandler,                  /* IRQ  61 */
    ADC5_IRQHandler,                  /* IRQ  62 */
    UCPD1_IRQHandler,                 /* IRQ  63 */
    COMP1_2_3_IRQHandler,             /* IRQ  64 */
    COMP4_5_6_IRQHandler,             /* IRQ  65 */
    COMP7_IRQHandler,                 /* IRQ  66 */
    HRTIM1_Master_IRQHandler,         /* IRQ  67 */
    HRTIM1_TIMA_IRQHandler,           /* IRQ  68 */
    HRTIM1_TIMB_IRQHandler,           /* IRQ  69 */
    HRTIM1_TIMC_IRQHandler,           /* IRQ  70 */
    HRTIM1_TIMD_IRQHandler,           /* IRQ  71 */
    HRTIM1_TIME_IRQHandler,           /* IRQ  72 */
    HRTIM1_FLT_IRQHandler,            /* IRQ  73 */
    HRTIM1_TIMF_IRQHandler,           /* IRQ  74 */
    CRS_IRQHandler,                   /* IRQ  75 */
    SAI1_IRQHandler,                  /* IRQ  76 */
    TIM20_BRK_IRQHandler,             /* IRQ  77 */
    TIM20_UP_IRQHandler,              /* IRQ  78 */
    TIM20_TRG_COM_IRQHandler,         /* IRQ  79 */
    TIM20_CC_IRQHandler,              /* IRQ  80 */
    FPU_IRQHandler,                   /* IRQ  81 */
    I2C4_EV_IRQHandler,               /* IRQ  82 */
    I2C4_ER_IRQHandler,               /* IRQ  83 */
    SPI4_IRQHandler,                  /* IRQ  84 */
    0,                                /* IRQ  85 */
    FDCAN2_IT0_IRQHandler,            /* IRQ  86 */
    FDCAN2_IT1_IRQHandler,            /* IRQ  87 */
    FDCAN3_IT0_IRQHandler,            /* IRQ  88 */
    FDCAN3_IT1_IRQHandler,            /* IRQ  89 */
    RNG_IRQHandler,                   /* IRQ  90 */
    LPUART1_IRQHandler,               /* IRQ  91 */
    I2C3_EV_IRQHandler,               /* IRQ  92 */
    I2C3_ER_IRQHandler,               /* IRQ  93 */
    DMAMUX_OVR_IRQHandler,            /* IRQ  94 */
    QUADSPI_IRQHandler,               /* IRQ  95 */
    DMA1_Channel8_IRQHandler,         /* IRQ  96 */
    DMA2_Channel6_IRQHandler,         /* IRQ  97 */
    DMA2_Channel7_IRQHandler,         /* IRQ  98 */
    DMA2_Channel8_IRQHandler,         /* IRQ  99 */
    CORDIC_IRQHandler,                /* IRQ 100 */
    FMAC_IRQHandler,                  /* IRQ 101 */
    }
};

/* Keep loops as loops: the reset handler runs before .data and .bss are
 * valid, so it must not be turned into memcpy/memset library calls. */
__attribute__((used, optimize("no-tree-loop-distribute-patterns")))
void Reset_Handler(void)
{
    /* CP10 and CP11 full access (FPU), before any float instruction. */
    SCB->CPACR |= (3UL << 20) | (3UL << 22);
    __DSB();
    __ISB();

    uint32_t *src = &_sidata;
    for (uint32_t *dst = &_sdata; dst < &_edata; ) {
        *dst++ = *src++;
    }
    for (uint32_t *dst = &_sbss; dst < &_ebss; ) {
        *dst++ = 0u;
    }

    SystemInit();

    for (void (**f)(void) = __preinit_array_start; f < __preinit_array_end; f++) {
        (*f)();
    }
    for (void (**f)(void) = __init_array_start; f < __init_array_end; f++) {
        (*f)();
    }

    (void)main();
    for (;;) {
        __NOP();
    }
}

/* ---------------------------------------------------------- faults */
__attribute__((section(".noinit"))) volatile bsp_fault_record_t bsp_fault_record;

void bsp_fault_entry(const uint32_t *frame);

/* Called with the exception stack frame (r0 r1 r2 r3 r12 lr pc xpsr). */
__attribute__((used, noreturn))
void bsp_fault_entry(const uint32_t *frame)
{
    bsp_fault_record.ipsr  = __get_IPSR();
    bsp_fault_record.lr    = frame[5];
    bsp_fault_record.pc    = frame[6];
    bsp_fault_record.cfsr  = SCB->CFSR;
    bsp_fault_record.hfsr  = SCB->HFSR;
    bsp_fault_record.mmfar = SCB->MMFAR;
    bsp_fault_record.bfar  = SCB->BFAR;
    bsp_fault_record.magic = BSP_FAULT_MAGIC;

    /* Stop here when a debugger is attached, else reset and keep
     * measuring. The reset cause will read as software reset. */
    if ((CoreDebug->DHCSR & CoreDebug_DHCSR_C_DEBUGEN_Msk) != 0u) {
        __BKPT(0);
    }
    NVIC_SystemReset();
}

/* Pick MSP or PSP from EXC_RETURN bit 2 and pass the frame along. */
__attribute__((naked))
void Default_Handler(void)
{
    __asm volatile(
        "tst   lr, #4          \n"
        "ite   eq              \n"
        "mrseq r0, msp         \n"
        "mrsne r0, psp         \n"
        "b     bsp_fault_entry \n");
}
