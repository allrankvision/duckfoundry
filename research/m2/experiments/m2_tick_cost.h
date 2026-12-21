#pragma once
#include <stdint.h>

// Single writer. Read only after the surrounding DISARM trial has frozen.
namespace m2cost {
constexpr uint32_t Magic=0x4d324b31, First=3000, Count=2004, Offset=4066;
constexpr unsigned Period=10000, Header=10, Width=11, Slots=10, Words=Header+Slots*Width;
struct Row {
    uint32_t seq,start,begin,end,check,finish,deadline,seen,source,stats,ready;
    uint32_t skipped() const {
        return slack()>0 ? 0 : (finish-deadline)/Period+1;
    }
    int32_t remaining() const {
        return int32_t(deadline+skipped()*Period-ready);
    }
    int32_t slack() const {return int32_t(deadline-finish);}
    uint32_t age() const {return check-source;}
};
struct Trace {
    Row rows[Slots]{};
    uint32_t count=0, seen=0, late=0, expired=0, noSleep=0, crossed=0;
    bool broken=false;
    void record(const Row& r) {
        const auto total=r.finish-r.start;
        if (broken || count>=Count || r.seq!=First+count ||
            total>=0x80000000u || r.begin-r.start>r.end-r.start ||
            r.end-r.start>r.check-r.start || r.check-r.start>r.stats-r.start ||
            r.stats-r.start>total || total>r.ready-r.start ||
            r.ready-r.start>=0x80000000u ||
            r.seen>1 || (r.seen ? r.age()>=0x80000000u : (seen||r.source)) ||
            r.deadline-r.finish==0x80000000u) {
            broken=true;
            return;
        }
        if (!count || r.end-r.begin>rows[0].end-rows[0].begin) rows[0]=r;
        if (!count || r.check-r.start>rows[1].check-rows[1].start) rows[1]=r;
        if (!count || r.finish-r.check>rows[2].finish-rows[2].check) rows[2]=r;
        if (!count || total>rows[3].finish-rows[3].start) rows[3]=r;
        if (!count || r.slack()<rows[4].slack()) rows[4]=r;
        if (r.seen) {
            if (!seen++ || r.age()>rows[5].age()) rows[5]=r;
            if (r.age()>=75000 && !expired++) rows[7]=r;
        }
        if (r.slack()<=0 && !late++) rows[6]=r;
        if (!count || r.finish-r.stats>rows[8].finish-rows[8].stats) rows[8]=r;
        if (!count || r.remaining()<rows[9].remaining()) rows[9]=r;
        if (r.remaining()<=0) ++noSleep;
        if (r.slack()<=0 && int32_t(r.deadline-r.stats)>0) ++crossed;
        ++count;
    }
    uint32_t read(unsigned i) const {
        if (broken || count!=Count || i>=Words) return 0;
        if (i<Header) {
            const uint32_t h[]={Magic,Words,First,count,seen,late,expired,Width,noSleep,crossed};
            return h[i];
        }
        i-=Header;
        const auto& r=rows[i/Width];
        const uint32_t v[]={r.seq,r.start,r.begin,r.end,r.check,r.finish,r.deadline,r.seen,r.source,r.stats,r.ready};
        return v[i%Width];
    }
};
}
