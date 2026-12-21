#pragma once
#include <stdint.h>

// One MCU clock. Single-writer snapshot, inspect only after the writer
// stops. Missing stages stay missing, including when a port never returns.
namespace m2output {
enum Stage : unsigned { Begin, Computed, Consumed, Lock, Locked, Write,
                        Written, Flush, Flushed, Count };
struct FrameTime {
    uint32_t seq, sample, imu, time[Count];
    uint32_t count, bytes;
    bool invalid;
    void mark(Stage stage,uint32_t now){
        if(invalid || count!=stage || now-(count?time[count-1]:sample)>=0x80000000u){
            invalid=true;
            return;
        }
        time[count++]=now;
    }
    bool complete() const {return !invalid && count==Count;}
    bool fullWrite() const {return complete() && bytes==113;}
};
static_assert(sizeof(FrameTime)<=64,"bounded frame");
}
