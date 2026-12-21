// MuJoCo only. The input is a schedule of source ages, never packet contents.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Host simulation only
#endif
#define model_create original_create
#define model_destroy original_destroy
#define model_step original_step
#include "m2_model_session.cpp"
#undef model_create
#undef model_destroy
#undef model_step
#include "m2_exit_session.h"
#include <cassert>

namespace {
using namespace m2exit;
struct Trial : Session {
    Gate gate{Bounds{12000000,16000000,true}}; // Hypothetical, never commissioned.
    unsigned ages[64]{}, elapsed=0, seq=0, prev=0, since=0, delay=0;
    unsigned trip=0, joins=0, decision=0, later=0, release=0, verified=0;
    bool timer=false, fixed=false;
};
}
extern "C" Trial* model_create(){return new Trial{};}
extern "C" void model_destroy(Trial* t){delete t;}
extern "C" void configure(Trial* t,const unsigned* ages,unsigned delay,bool timer,bool fixed){
    memcpy(t->ages,ages,sizeof t->ages);
    t->delay=delay;
    t->timer=timer;
    t->fixed=fixed;
}
extern "C" void audit(Trial* t,unsigned* out){
    const auto& e=t->gate.policy.evidence();
    unsigned data[]={t->elapsed,t->trip,t->joins,t->decision,t->later,t->release,
                     t->verified,unsigned(e.revoked),unsigned(e.hard),e.at,e.sourceAge};
    memcpy(out,data,sizeof data);
}

extern "C" bool model_step(Trial* t,unsigned seq,unsigned sample,unsigned imu,unsigned now,
                           const float* input,int flags,int* state,uint16_t* out){
    Inputs x{now,sample,imu,stageOf(t->phase)};
    x.on=flags&1;
    x.localOk=x.link=x.independentStop=x.energyOk=true;
    x.pathOk=x.stage!=Stage::Stand || t->entry.feet.flat;
    x.lowDwell=t->phase==Settling && t->offStarted &&
               sample-t->offAt>=3000000 && imu-t->offImu>=3000000;
    if(x.lowDwell){x.offMask=0x7fff;x.restoredMask=0x3fff;}
    if(!t->since && t->phase==Holding)t->since=now;
    bool active=t->since && now-t->since>=t->delay && t->elapsed<64;
    if(t->timer && t->seq && !t->trip){
        unsigned left=t->gate.policy.remaining(t->prev);
        if(now-t->prev>=left)
            assert(t->gate.policy.alarm(t->prev+left,x.stage,true)==Alarm::Revoked);
    }
    t->prev=now;
    // Outside the window, use a regular 50 Hz stream. Its last pre-window
    // source predates the first captured source even across the join.
    unsigned age=active ? t->ages[t->elapsed++] :
                 !t->seq ? 30000 : now%20000 ? UINT32_MAX : t->elapsed==64 ? 0 : 30000;
    bool received=age!=UINT32_MAX;
    Intent msg{1,t->seq+1,now-age};
    if(received)++t->seq;
    auto d=t->gate.begin(*t,x,received?&msg:nullptr);
    if(t->trip){
        assert(d!=Decision::External && t->cycle.rejected);
        if(active && received)++t->later;
    }
    if(d!=Decision::External){
        if(!t->trip)t->trip=t->elapsed+2999;
        flags&=1;
        if(d==Decision::StartReturn)++t->joins;
    }
    uint16_t proposal[15]{};
    bool wrote=original_step(t,seq,sample,imu,now,input,flags,state,proposal);
    // Same transition as the controller model's fixed-seat ablation.
    if(t->fixed && x.stage==Stage::Down && t->phase==Seated)t->cycle.relax=false;
    d=t->gate.finish(*t,x);
    if(d==Decision::Trip){
        state[0]=Fault;state[1]=t->error;state[2]=t->completed;
        wrote=false;
    }
    if(wrote)memcpy(out,proposal,sizeof proposal);
    if(t->trip && !x.on && !t->release)t->release=now;
    if(d==Decision::RejectedOff && t->error==25)t->verified=now;
    assert(!t->trip || !t->completed);
    t->decision=unsigned(d);
    return wrote;
}
