/* Force-included before every source in the STM32 build (-include).
 * Masks interrupts around the few main-loop writes the ISR also touches. */
#ifndef ET_PORT_CONFIG_H
#define ET_PORT_CONFIG_H
#define ET_CRITICAL_ENTER() __asm volatile("cpsid i" ::: "memory")
#define ET_CRITICAL_EXIT() __asm volatile("cpsie i" ::: "memory")
#endif
