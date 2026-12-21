// One offline single-threaded stream, synthetic MCU clock. No hardware calls.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>
#include "protocol.h"

using std::isfinite;
namespace MsgPack { template<class T> using bin_t=std::vector<T>; }
namespace m2rt { uint32_t pendingCount=0; }
constexpr unsigned NUM_MOTORS=15;
static CommandPacket latest{};
static bool pending=false;
static uint32_t now, latestCommandRxUs, invalidCommands, lastHostRxUs;
static uint32_t micros(){return now;}
static void atomic_set(uint32_t *dst,uint32_t value){*dst=value;}
static bool bridgeSessionReady(){return true;}
static void k_mutex_lock(int*,int){}
static void k_mutex_unlock(int*){}
static int commandMu;
constexpr int K_FOREVER=0;
#include "receive.inc"

int main(){
    bool haveCommand=false;
    uint32_t acceptedSeq=0,lastCommandUs=0;
    unsigned start,count;
    while(scanf("%u %u",&start,&count)==2){
        if(count>32)return 2;
        for(unsigned i=0;i<count;i++){
            MsgPack::bin_t<uint8_t> raw(sizeof(CommandPacket));
            now=start-count+i;
            for(auto &b:raw){
                unsigned v;
                if(scanf("%2x",&v)!=1)return 3;
                b=uint8_t(v);
            }
            receiveCommand(raw);
        }
        now=start;
        #include "take.inc"
        StatePacket s{};
        #include "echo.inc"
        if(bad || receivedBatch!=count || got!=bool(count))return 4;
        printf("%u %u %u %u %u\n",receivedBatch,got?cmd.seq:0,
               got?cmd.sourceUs:0,s.commandSeq,s.commandAgeUs);
    }
    return feof(stdin)?0:5;
}
