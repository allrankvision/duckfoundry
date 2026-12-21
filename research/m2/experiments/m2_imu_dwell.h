// Host-only branch review. Stop at the first divergent output. A threshold
// on that tick still uses the same prior commanded trajectory.
struct Branch {
    Session state;
    uint32_t seq,at,imu;
    unsigned phase;
    bool masked=false;
    bool step(const Frame& f,bool on,bool start,const Session& base,const Outcome& normal){
        auto& c=state.cycle;
        int sampleGap=int((f.sample-c.origin)/1000)-c.balance.prev;
        int imuGap=int((f.imu-c.origin)/1000)-c.balance.prevIMU;
        auto trial=simulateTick(state,f,on,start);
        const bool same=trial.output==normal.output &&
            (!trial.output || !memcmp(trial.raw,normal.raw,sizeof trial.raw));
        const bool first=f.seq==seq;
#ifdef M2_CLOCK_REVIEW
        if(f.seq==seq+1)recordClock(f.seq,true,state,trial);
#endif
        if(first)masked=!base.cycle.quiet && c.quiet;
        const bool intact=c.quiet && c.quietAt==at && c.quietImu==imu;
        const unsigned dwell=intact && !first ?
            std::min(f.sample-c.origin-c.waitingUs-at,f.imu-imu):0;
        const char* event=nullptr;
        if(state.error)event="fault";
        else if(phase==Holding && c.rejected)event="rejected";
        else if(phase==Holding && c.fading)event="fade";
        else if(phase==Seated && state.phase==Releasing)event="release";
        else if(!intact)event="reset";
        else if(!same || state.phase!=base.phase || c.fading!=base.cycle.fading)event="diverge";
        if(!event)return true;
#ifndef M2_CLOCK_REVIEW
        std::cout<<seq<<" "<<phase<<" "<<masked<<" "<<f.seq<<" "<<event<<" "
                 <<dwell<<" "<<same<<" "<<state.error<<" "<<base.phase<<" "<<base.cycle.fading
                 <<" "<<sampleGap<<" "<<imuGap<<"\n";
#endif
        return false;
    }
};
