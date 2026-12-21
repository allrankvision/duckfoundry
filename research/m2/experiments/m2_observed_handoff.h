#pragma once
#include "m2_restart_guard.h"
#include "m2_tx_stream.h"

// Single serialized guard owner. The producer publishes the last local
// stage; only a separate trusted completion can establish execution.
// No hardware timer or independent energy cutoff is provided here.
namespace m2restart {
class ObservedHandoff {
 public:
  enum class Stop { None, GuardRejected, Order, Expired, Clock, Missing, Fault, Incomplete };
 private:
  Guard& guard_;
  const txstream::StreamPage& page_;
  txstream::Key expected_;
  uint64_t edge_=0, last_=0, due_=0;
  bool active_=false;
  Stop stop_=Stop::None;
  bool fail(Stop why){
    if(stop_==Stop::None)stop_=why;
    guard_.revoke();
    // Retain the pending boundary and original stop cause for diagnostics.
    return false;
  }
 public:
  ObservedHandoff(Guard& guard,const txstream::StreamPage& page,uint32_t run)
      :guard_(guard),page_(page),expected_{run,0,0}{}
  ObservedHandoff(const ObservedHandoff&)=delete;
  ObservedHandoff& operator=(const ObservedHandoff&)=delete;
  Stop stop() const{return stop_;}
  // First invalid time, never an assurance that output has ceased.
  uint64_t deadline() const{return active_?edge_:due_;}
  bool check(uint64_t now){
    if(stop_!=Stop::None)return false;
    if(now<last_)return fail(Stop::Clock);
    last_=now;
    if(deadline() && now>=deadline())return fail(Stop::Expired);
    if(guard_.retired())return fail(Stop::GuardRejected);
    return true;
  }
  bool launch(const Context& x,Submission& sent,txstream::Key& key){
    sent={};key={};
    if(!check(x.now))return false;
    if(active_ || !expected_.run || expected_.serial==UINT32_MAX)return fail(Stop::Order);
    if(!guard_.launch(x,sent))return fail(Stop::GuardRejected);
    expected_={expected_.run,expected_.serial+1,sent.frame};
    key=expected_;
    active_=true;
    edge_=sent.confirmBefore;
    return check(x.now);
  }
  // Read the page here, not a caller's cached snapshot. Re-sample the
  // continuous local clock and binding *after* reading shared memory.
  template<class FreshContext>
  bool complete(const Context& before,const Submission& receipt,bool confirmed,
                FreshContext fresh){
    if(!check(before.now))return false;
    if(!active_)return fail(Stop::Order);
    txstream::View view{};
    const bool matched=page_.read(expected_,view);
    Context after=fresh();
    if(!check(after.now))return false;
    if(!before.link.matches(after.link) || !before.healthy)return fail(Stop::GuardRejected);
    if(!matched)return fail(Stop::Missing);
    if(view.reason || view.mask)return fail(Stop::Fault);
    if(view.stage!=txstream::Returned)return fail(Stop::Incomplete);
    // Returned is immutable for this key. Revalidate publication after
    // fresh(): a suspended observer may have missed even a slot reuse.
    // This does not replace exclusive launch ownership or a hardware cutoff.
    if(!page_.stillPublished(expected_.serial))return fail(Stop::Missing);
    uint64_t next=0;
    if(!guard_.complete(after,receipt,confirmed,&next))return fail(Stop::GuardRejected);
    due_=next;
    active_=false;
    return true;
  }
};
}
