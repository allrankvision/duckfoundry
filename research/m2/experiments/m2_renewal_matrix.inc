// Exercise previous-source expiry independently of incoming packet freshness.
int main(){
  for(int route:{1,2})for(uint32_t origin:{0u,0xffff0000u}){
    Owner clean(route,origin);
    clean.reach(5);
    clean.tick(DISARM);
    assert(!clean.measuredSeat.engaged() && !powered);
    for(unsigned phase:{7u,1u,2u,3u,4u})for(unsigned action=0;action<10;++action){
      Owner probe(route,0);
      probe.reach(phase);
      // Place the last good pulse at UINT32_MAX-4999, then cross wrap.
      Owner o(route,origin ? 0u-probe.t-15000u : 0u);
      o.reach(phase);
      auto& s=o.measuredSeat;
      // Put the next sequence at UINT32_MAX before the challenge.
      if(origin){
        o.number=o.acceptedSeq=UINT32_MAX-1;
      }
      const unsigned age=action<=2?14999+action:15000;
      o.tick(POSTURE_CYCLE,false,false,false,age);
      assert(!s.fault());
      if(origin)assert(o.t==UINT32_MAX-4999u);
      if(action<=2 || action==8 || action==9)
        for(int i=0;i<5;++i)o.tick(-1);
      assert(!s.fault());
      if(action==3)++o.number;
      if(action==4)--o.number;
      const unsigned before=o.writes;
      const uint32_t prior=o.acceptedSeq;
      // Repeat/regress the old source, or make the incoming sample stale.
      const unsigned incoming=action==5?25000:action==6?25001:action==7?75000:10000;
      o.tick(action==8?DISARM:action==9?-1:int(POSTURE_CYCLE),false,false,false,incoming);
      const bool failed=s.fault();
      const unsigned reason=s.lastFailure>>8;
      const bool accepted=o.acceptedSeq!=prior;
      const unsigned immediate=o.writes-before;
      if(M2_STICKY){
        assert(failed==(action!=0));
        assert(accepted==(action==0));
        if(failed)assert(!powered && !immediate);
      }
      if(failed){
        for(int i=0;i<20;++i)o.tick(POSTURE_CYCLE);
        assert(!s.recovering());
        o.tick(DISARM);
        for(int i=0;i<50;++i)o.tick(POSTURE_CYCLE);
        if(M2_STICKY){
          assert(!powered && s.fault() && (s.lastFailure>>8)==reason);
          assert(before==o.writes && prior==o.acceptedSeq);
          for(auto gain:gains)assert(gain==5);
        }
      }
      std::cout<<"renew "<<route<<" "<<origin<<" "<<phase<<" "<<action<<" "
               <<failed<<" "<<reason<<" "<<accepted<<" "<<immediate<<" "
               <<o.writes-before<<"\n";
    }
  }
}
