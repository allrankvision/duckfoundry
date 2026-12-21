#pragma once
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline exclusive queue fixture only
#endif
#include "m2_restart_guard.h"

namespace m2tx {
// Freeze the approved raw goals before invoking the separate archived encoder.
// One queue and one non-reentrant writer. Never reset or resume after a veto.
// This is not an independent inhibit, actuator receipt, or motion approval.
class Goal {
  const m2restart::Submission submission_;
  uint8_t expected_[113]={255,255,254,109,131,42,6};
  unsigned used_=0;
  bool failed_=false;
  bool fail(){failed_=true;return false;}
 public:
  bool quarantine(){return fail();}
  Goal(const m2restart::Submission& s,const uint16_t (&raw)[15]):submission_(s){
    for(unsigned j=0;j<15;++j){
      if(raw[j]>4095)failed_=true;
      const auto at=7+7*j;
      expected_[at]=10*(1+j/5)+j%5;
      expected_[at+1]=uint8_t(raw[j]);
      expected_[at+2]=uint8_t(raw[j]>>8);
    }
    unsigned sum=0;
    for(unsigned i=2;i<112;++i)sum+=expected_[i];
    expected_[112]=uint8_t(~sum);
  }
  // Compare the entire initial queue, then each actual driver slice.
  // Advance only by bytes the simulated driver accepted.
  bool matches(const m2restart::Submission& s,const uint8_t* queue,size_t size,
               const uint8_t* slice,size_t n){
    if(failed_ || !queue || !slice || !n || size!=113-used_ || n>size ||
       s.frame!=submission_.frame || s.command!=submission_.command ||
       s.sample!=submission_.sample || s.confirmBefore!=submission_.confirmBefore ||
       !(s.incarnation==submission_.incarnation) || !(s.request==submission_.request) ||
       (!used_ && memcmp(queue,expected_,size)) ||
       memcmp(slice,expected_+used_,n))return fail();
    return true;
  }
  bool advance(int accepted,size_t offered){
    if(failed_ || accepted<=0 || size_t(accepted)>offered || offered>113-used_)
      return fail();
    used_+=unsigned(accepted);
    return true;
  }
};
}
