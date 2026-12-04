/* The handful of STM32F4 registers the observer uses, written out by hand
 * instead of pulling in CMSIS, so every address can be checked against
 * RM0090 / RM0368 (STM32F401) while reading the code.
 *
 * Status: compile-checked with arm-none-eabi-gcc. NOT run on hardware yet. */
#ifndef STM32F4_REGS_H
#define STM32F4_REGS_H
#include <stdint.h>

#define REG32(addr) (*(volatile uint32_t *)(uintptr_t)(addr))

/* RCC: 0x4002 3800 */
#define RCC_BASE 0x40023800u
#define RCC_AHB1ENR REG32(RCC_BASE + 0x30u)
#define RCC_APB1ENR REG32(RCC_BASE + 0x40u)
#define RCC_APB2ENR REG32(RCC_BASE + 0x44u)
#define RCC_CSR REG32(RCC_BASE + 0x74u)
#define RCC_CSR_RMVF (1u << 24)
#define RCC_CSR_BORRSTF (1u << 25)
#define RCC_CSR_PINRSTF (1u << 26)
#define RCC_CSR_PORRSTF (1u << 27)
#define RCC_CSR_SFTRSTF (1u << 28)
#define RCC_CSR_IWDGRSTF (1u << 29)
#define RCC_CSR_WWDGRSTF (1u << 30)
#define RCC_CSR_LPWRRSTF (1u << 31)

/* GPIO */
#define GPIOA_BASE 0x40020000u
#define GPIOB_BASE 0x40020400u
#define GPIO_MODER(b) REG32((b) + 0x00u)
#define GPIO_PUPDR(b) REG32((b) + 0x0Cu)
#define GPIO_IDR(b) REG32((b) + 0x10u)
#define GPIO_AFRL(b) REG32((b) + 0x20u)
#define GPIO_AFRH(b) REG32((b) + 0x24u)

/* ADC1 and the common block */
#define ADC1_BASE 0x40012000u
#define ADC1_SR REG32(ADC1_BASE + 0x00u)
#define ADC1_CR2 REG32(ADC1_BASE + 0x08u)
#define ADC1_SMPR2 REG32(ADC1_BASE + 0x10u)
#define ADC1_SQR1 REG32(ADC1_BASE + 0x2Cu)
#define ADC1_SQR3 REG32(ADC1_BASE + 0x34u)
#define ADC1_DR REG32(ADC1_BASE + 0x4Cu)
#define ADC_CCR REG32(0x40012304u)
#define ADC_SR_EOC (1u << 1)
#define ADC_CR2_ADON (1u << 0)
#define ADC_CR2_SWSTART (1u << 30)

/* TIM2 counts external clock edges on ETR (external clock mode 2) */
#define TIM2_BASE 0x40000000u
#define TIM2_CR1 REG32(TIM2_BASE + 0x00u)
#define TIM2_SMCR REG32(TIM2_BASE + 0x08u)
#define TIM2_EGR REG32(TIM2_BASE + 0x14u)
#define TIM2_CNT REG32(TIM2_BASE + 0x24u)
#define TIM2_ARR REG32(TIM2_BASE + 0x2Cu)
#define TIM_SMCR_ECE (1u << 14)

/* EXTI / SYSCFG: the pending bit latches a falling edge on the target's
 * NRST line even if we only look at it once per millisecond */
#define EXTI_IMR REG32(0x40013C00u)
#define EXTI_FTSR REG32(0x40013C0Cu)
#define EXTI_PR REG32(0x40013C14u)
#define SYSCFG_EXTICR2 REG32(0x40013800u + 0x0Cu)

/* IWDG: the observer watches itself too */
#define IWDG_KR REG32(0x40003000u)
#define IWDG_PR REG32(0x40003004u)
#define IWDG_RLR REG32(0x40003008u)

/* USART1 (status bytes from the target), USART2 (dump to the PC) */
#define USART1_BASE 0x40011000u
#define USART2_BASE 0x40004400u
#define USART_SR(b) REG32((b) + 0x00u)
#define USART_DR(b) REG32((b) + 0x04u)
#define USART_BRR(b) REG32((b) + 0x08u)
#define USART_CR1(b) REG32((b) + 0x0Cu)
#define USART_SR_RXNE (1u << 5)
#define USART_SR_TXE (1u << 7)
#define USART_CR1_RE (1u << 2)
#define USART_CR1_TE (1u << 3)
#define USART_CR1_UE (1u << 13)

/* SysTick */
#define SYST_CSR REG32(0xE000E010u)
#define SYST_RVR REG32(0xE000E014u)
#define SYST_CVR REG32(0xE000E018u)

#endif
