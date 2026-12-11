/* EmbedTrace observer for an STM32F401/F411 Nucleo board (16 MHz HSI, no PLL).
 *
 * The observer is a SEPARATE board with its own supply. It watches the
 * target from outside, so a target reset or brown-out does not wipe the
 * record. Wiring (all observer pins 3.3 V; see docs/hardware.md):
 *
 *   PA1  ADC1_IN1   target VDD through 10k / 47k divider (4.0 V full scale)
 *   PA0  TIM2_ETR   target 32.768 kHz clock output (LSCO/MCO), counted
 *   PB0  input      target heartbeat GPIO
 *   PB1  input      monitored data-ready line
 *   PB4  EXTI4      target NRST, sensed through 1k (falling edge latched)
 *   PA10 USART1_RX  status bytes from the target at 115200 8N1
 *   PA2  USART2_TX  frame dump to the PC (ST-LINK virtual COM port)
 *
 * Status bytes from the target: bits 0-5 use the ET_F_* layout, so the
 * target reports its own reset cause (RCC_CSR at boot) and bus errors.
 *
 * Status: compile-checked only. Not flashed or measured on hardware.
 */
#include "embedtrace.h"
#include "stm32f4_regs.h"

#define CPU_HZ 16000000u

static et_detect det;
static et_recorder rec;
static volatile uint32_t ms;
static volatile uint8_t pending_status;    /* OR of target status bytes */
static uint32_t last_cnt;

/* Keeps a frozen window across an observer warm reset. Needs a
 * NOLOAD .noinit section in the linker script (see link.ld). */
__attribute__((section(".noinit"))) static et_persist saved;

/* ---- low-level setup ------------------------------------------------------ */
static void gpio_af(uint32_t base, unsigned pin, unsigned af)
{
    GPIO_MODER(base) = (GPIO_MODER(base) & ~(3u << (pin * 2u))) | (2u << (pin * 2u));
    volatile uint32_t *afr = pin < 8u ? &GPIO_AFRL(base) : &GPIO_AFRH(base);
    const unsigned sh = (pin & 7u) * 4u;
    *afr = (*afr & ~(0xFu << sh)) | ((uint32_t)af << sh);
}

static void setup(void)
{
    RCC_AHB1ENR |= (1u << 0) | (1u << 1);            /* GPIOA, GPIOB */
    RCC_APB1ENR |= (1u << 0) | (1u << 17);           /* TIM2, USART2 */
    RCC_APB2ENR |= (1u << 4) | (1u << 8) | (1u << 14); /* USART1, ADC1, SYSCFG */

    /* PA1 analog, PB0/PB1/PB4 inputs (reset state), pull-up on NRST sense */
    GPIO_MODER(GPIOA_BASE) |= 3u << (1u * 2u);
    GPIO_PUPDR(GPIOB_BASE) = (GPIO_PUPDR(GPIOB_BASE) & ~(3u << 8)) | (1u << 8);

    /* ADC1: channel 1, 84-cycle sampling (high-impedance divider), single conversion */
    ADC_CCR = 0;                                     /* PCLK2 / 2 */
    ADC1_SMPR2 = 4u << (1u * 3u);
    ADC1_SQR1 = 0;                                   /* one conversion */
    ADC1_SQR3 = 1u;
    ADC1_CR2 = ADC_CR2_ADON;

    /* TIM2: external clock mode 2 from ETR on PA0, free running 32-bit */
    gpio_af(GPIOA_BASE, 0, 1);
    TIM2_ARR = 0xFFFFFFFFu;
    TIM2_SMCR = TIM_SMCR_ECE;
    TIM2_EGR = 1u;
    TIM2_CR1 = 1u;

    /* EXTI4 <- PB4, falling edge. IMR set so PR latches; the NVIC line
     * stays disabled, we poll and clear PR from the tick. */
    SYSCFG_EXTICR2 = (SYSCFG_EXTICR2 & ~0xFu) | 1u;
    EXTI_FTSR |= 1u << 4;
    EXTI_IMR |= 1u << 4;

    /* USART1 RX on PA10 and USART2 TX on PA2, both 115200 at 16 MHz */
    gpio_af(GPIOA_BASE, 10, 7);
    gpio_af(GPIOA_BASE, 2, 7);
    USART_BRR(USART1_BASE) = 139u;                   /* 16e6 / 115200 = 138.9 */
    USART_CR1(USART1_BASE) = USART_CR1_UE | USART_CR1_RE;
    USART_BRR(USART2_BASE) = 139u;
    USART_CR1(USART2_BASE) = USART_CR1_UE | USART_CR1_TE;

    /* independent watchdog on the observer itself: ~250 ms */
    IWDG_KR = 0x5555u;
    IWDG_PR = 3u;                                    /* LSI / 32 -> ~1 kHz */
    IWDG_RLR = 250u;
    IWDG_KR = 0xCCCCu;

}

/* Started last, after the detector and recorder are initialised. Starting
 * it inside setup() let the ISR run on uninitialised state, and a trigger
 * that fired before et_rec_init() was wiped (found when running this image
 * in QEMU). */
static void start_sampling(void)
{
    SYST_RVR = CPU_HZ / 1000u - 1u;
    SYST_CVR = 0;
    SYST_CSR = 7u;                                   /* core clock, IRQ, enable */
}

/* Bounded wait: an ISR must never spin forever. On a timeout the previous
 * reading is reused and counted, so a dead ADC shows up instead of freezing
 * the observer. (Found by running this image in QEMU, whose ADC model never
 * sets EOC.)
 *
 * The bound must also fit the 1 ms tick. A conversion is 96 ADC clocks at
 * 8 MHz = 12 us = ~192 CPU cycles; one poll of the APB2 status register is
 * ~6 cycles, so 100 polls (~600 cycles, ~37 us) is about 3x the conversion
 * time and under 4% of the tick. The old bound of 2000 polls cost about a
 * whole tick when the ADC never answered: SysTick re-pended before the
 * handler returned, tail-chained forever and starved main(), so the frozen
 * window was never dumped (the flaky CI QEMU job). tests/test_qemu.py runs
 * the image at a fixed instruction rate to keep this in check. */
#define ADC_POLL_MAX 100u
static uint16_t last_adc = 4095u;
static volatile uint32_t adc_timeouts;

static uint16_t adc_read(void)
{
    ADC1_CR2 |= ADC_CR2_SWSTART;
    for (uint32_t i = 0; i < ADC_POLL_MAX; ++i) {
        if (ADC1_SR & ADC_SR_EOC) {
            last_adc = (uint16_t)(ADC1_DR & 0xFFFu);
            return last_adc;
        }
    }
    ++adc_timeouts;
    return last_adc;
}

/* ---- 1 kHz sampling tick ---------------------------------------------- */
void SysTick_Handler(void)
{
    et_sample s;
    s.tick = ++ms;
    s.adc = adc_read();                              /* ~12 us: (84 + 12) ADC clocks at 8 MHz */
    const uint32_t cnt = TIM2_CNT;
    const uint32_t edges = cnt - last_cnt;           /* wraps correctly */
    last_cnt = cnt;
    s.clk = edges > 255u ? 255u : (uint8_t)edges;

    uint8_t flags = pending_status & (uint8_t)ET_F_EVENTS;
    pending_status = 0;
    if (EXTI_PR & (1u << 4)) {                       /* NRST went low since last tick */
        EXTI_PR = 1u << 4;                           /* write 1 to clear */
        flags |= ET_F_RESET;
    }
    const uint32_t pins = GPIO_IDR(GPIOB_BASE);
    if (pins & (1u << 0))
        flags |= ET_F_HB;
    if (pins & (1u << 1))
        flags |= ET_F_GPIO;
    s.flags = flags;

    bool trig;
    const uint8_t mask = et_detect_step(&det, &s, &trig);
    et_rec_push(&rec, &s, mask, trig);
}

/* ---- main loop: collect status bytes, dump frozen windows ------------- */
static void uart2_put(uint8_t b)
{
    while (!(USART_SR(USART2_BASE) & USART_SR_TXE)) {
    }
    USART_DR(USART2_BASE) = b;
}

static void dump_window(void)
{
    static et_sample w[ET_CAPACITY];
    const uint16_t n = et_rec_window(&rec, w, ET_CAPACITY);
    uint8_t payload[ET_FRAME_PAYLOAD], frame[ET_FRAME_MAX];
    uint8_t seq = 0, used = 0;
    for (uint16_t i = 0; i < n; ++i) {
        et_pack_sample(&w[i], &payload[used]);
        used = (uint8_t)(used + 8u);
        if (used == ET_FRAME_PAYLOAD || i + 1u == n) {
            const size_t len = et_frame_encode(seq++, payload, used, frame);
            for (size_t j = 0; j < len; ++j)
                uart2_put(frame[j]);
            used = 0;
        }
    }
}

int main(void)
{
    const uint32_t cause = RCC_CSR;                  /* why did the OBSERVER reset? */
    RCC_CSR |= RCC_CSR_RMVF;
    setup();
    et_detect_init(&det, 1, ET_D_ALL);
    et_rec_init(&rec, ET_PRE_DEFAULT, true);

    /* a window frozen before an observer watchdog reset is sent first */
    if ((cause & (RCC_CSR_IWDGRSTF | RCC_CSR_SFTRSTF)) && et_persist_valid(&saved)) {
        for (uint16_t i = 0; i < saved.count; ++i) {
            uint8_t b[8];
            et_pack_sample(&saved.data[i], b);
            for (unsigned j = 0; j < 8u; ++j)
                uart2_put(b[j]);
        }
    }
    et_persist_clear(&saved);
    start_sampling();

    for (;;) {
        IWDG_KR = 0xAAAAu;
        if (USART_SR(USART1_BASE) & USART_SR_RXNE) {
            const uint8_t b = (uint8_t)USART_DR(USART1_BASE);
            ET_CRITICAL_ENTER();
            pending_status |= b;
            ET_CRITICAL_EXIT();
        }
        if (et_rec_state(&rec) == ET_FROZEN) {
            et_persist_save(&saved, &rec);           /* survive our own reset */
            dump_window();
            et_persist_clear(&saved);
            et_rec_release(&rec);
        }
    }
}
