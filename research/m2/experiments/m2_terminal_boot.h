#pragma once
#include <stdint.h>
#include <string.h>
#if defined(__ZEPHYR__)
#include <zephyr/random/random.h>
#endif

// One writer per sketch startup. Never block a command, control or RPC thread.
namespace m2boot {
static atomic_t ready=ATOMIC_INIT(0);
static uint8_t id[16];
inline bool varied(const uint8_t *p) {
    for(unsigned i=1;i<16;++i) if(p[i]!=p[0])return true;
    return false;
}
inline void publish(int error,const uint8_t *pair) {
    if(error || atomic_get(&ready) || !varied(pair) || !varied(pair+16) ||
       !memcmp(pair,pair+16,16))return;
    memcpy(id,pair,16);
    atomic_set(&ready,1);
}
#if defined(__ZEPHYR__)
K_THREAD_STACK_DEFINE(nonceStack,4096);
static struct k_thread worker;
static void mint(void*,void*,void*) {
#if CONFIG_CSPRNG_ENABLED && CONFIG_HARDWARE_DEVICE_CS_GENERATOR && \
    CONFIG_ENTROPY_STM32_RNG && !defined(CONFIG_TEST_CSPRNG_GENERATOR)
    uint8_t pair[32]{};
    const int error=sys_csrand_get(pair,sizeof(pair));
    publish(error,pair);
#endif
}
static void start() {
    k_thread_create(&worker,nonceStack,K_THREAD_STACK_SIZEOF(nonceStack),
                    mint,nullptr,nullptr,nullptr,8,0,K_NO_WAIT);
    asm volatile("nop" ::: "memory");
}
#endif
}
