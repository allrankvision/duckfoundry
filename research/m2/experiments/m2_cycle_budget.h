#pragma once
#include <atomic>
#include <stdint.h>

// One writer until the last ready timestamp has been aggregated on the
// following tick. The link freeze can precede that timestamp.
namespace m2budget {
constexpr uint32_t Offset=5396,Words=40,Magic=0x4d324a31,First=3000,Period=10000;
struct Row {
    uint32_t seq,deadline,start,readStart,sample,check,workEnd,stats,finish,ready;
    int32_t slack() const {return int32_t(deadline-ready);}
    int32_t wake() const {return int32_t(start-(deadline-Period));}
    uint32_t tail() const {return ready-check;}
};
static_assert(sizeof(Row)==40);
struct Trace {
    Row rows[3]{};
    uint32_t count=0,late=0,split=0,combined=0,expected=0;
    bool broken=false;
    std::atomic<uint32_t> sealed{0};
    void record(const Row& r,bool last){
        if(broken || sealed.load())return;
        uint32_t span=r.ready-r.start;
        if(r.seq!=First+count || (count && r.deadline!=expected) ||
           span>=0x80000000u || r.readStart-r.start>r.sample-r.start ||
           r.sample-r.start>r.check-r.start || r.check-r.start>r.workEnd-r.start ||
           r.workEnd-r.start>r.stats-r.start || r.stats-r.start>r.finish-r.start ||
           r.finish-r.start>span || int64_t(r.wake())+span>=0x80000000LL ||
           r.wake()<=-int32_t(Period)){
            broken=true;return;
        }
        expected=r.deadline+Period;
        if(int32_t(r.deadline-r.finish)<=0)
            expected+=((r.finish-r.deadline)/Period+1)*Period;
        if(!count || r.slack()<rows[0].slack())rows[0]=r;
        if(!count || r.tail()>rows[1].tail())rows[1]=r;
        if(!count || r.wake()>rows[2].wake())rows[2]=r;
        // Sensitivity only. Existing broadcast included in the sampled path.
        late+=r.slack()<=0;
        split+=r.slack()<=4820;
        combined+=r.slack()<=6010;
        ++count;
        if(last)sealed.store(1);
    }
    uint32_t read(unsigned i,const uint8_t* boot,uint32_t finalSeq)const{
        if(!sealed.load() || i>=Words || First+count-1!=finalSeq)return 0;
        if(i<6){
            const uint32_t h[]={Magic,First,count,late,split,combined};
            return h[i];
        }
        if(i<10){
            const auto b=boot+4*(i-6);
            return b[0]|(uint32_t(b[1])<<8)|(uint32_t(b[2])<<16)|(uint32_t(b[3])<<24);
        }
        const auto& r=rows[(i-10)/10];
        const uint32_t v[]={r.seq,r.deadline,r.start,r.readStart,r.sample,r.check,
                            r.workEnd,r.stats,r.finish,r.ready};
        return v[i%10];
    }
};
}
