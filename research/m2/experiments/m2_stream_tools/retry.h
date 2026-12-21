// One cooperative host thread only. No allocation, clock reads or IO in rtSend.
// A missing post-wait clock means the original loop short-circuited first.
#pragma once
#include <cstdio>
#include <cstdint>
#include <string>
namespace m2retry {
struct Gate {
    unsigned seq, channel, attempt, reason, preUs, newer, same, next;
    const char* result;
    uint32_t postUs;
    bool timed;
    bool before(bool retry) {
        result=retry ? "pending" : "before";
        return retry;
    }
    bool offline() { result="offline"; return true; }
    bool changed() { result="session"; return true; }
    uint32_t elapsed(uint32_t t) { timed=true; postUs=t; return t; }
    bool after(bool stop) {
        if(next) result="newer";
        else if(timed) result=stop ? "budget" : "again";
        return stop;
    }
};
constexpr unsigned capacity=32768;
static Gate rows[capacity], discarded;
static unsigned used, lost;
inline Gate& begin(unsigned seq,unsigned channel,unsigned attempt,unsigned reason) {
    Gate& row=used<capacity ? rows[used++] : (++lost,discarded);
    row={};
    row.seq=seq; row.channel=channel; row.attempt=attempt; row.reason=reason;
    return row;
}
inline bool save(const char* events) {
    auto* file=std::fopen((std::string(events)+".retry").c_str(),"wx");
    if(!file) return false;
    std::fprintf(file,"seq,channel,attempt,reason,pre_us,newer,same,result,post_us\n");
    for(unsigned i=0;i<used;++i) {
        const auto& g=rows[i];
        std::fprintf(file,"%u,%u,%u,%u,%u,%u,%u,%s,",g.seq,g.channel,g.attempt,
                     g.reason,g.preUs,g.newer,g.same,g.result);
        if(g.timed) std::fprintf(file,"%u",g.postUs);
        std::fputc('\n',file);
    }
    const bool ok=!std::ferror(file);
    return !std::fclose(file) && ok && !lost;
}
}
