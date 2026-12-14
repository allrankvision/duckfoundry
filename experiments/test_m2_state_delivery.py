import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_state_delivery import REPORT, WRITE
from m2_status_survey import decode


class StateDelivery(unittest.TestCase):
    def test_v4(self):
        data=bytearray(228)
        struct.pack_into("<H11I", data, 182,4,*range(11))
        r=decode(data)["delivery"]
        self.assertEqual(r["last_rejected"],3)
        self.assertEqual(r["recovered"],10)
        self.assertEqual(r["short_write"],8)
        for invalid in (data[:200],data[:227],data+bytes(1)):
            with self.assertRaises(ValueError):
                decode(invalid)

    def test_transport_decisions(self):
        src = r"""
#include <cassert>
#include <cstdint>
#include <cstddef>
#define K_MSEC(x) x
int mutex,reportReady,notifyDrops,sleeps;
bool pending = false;
void k_msleep(int ms) {assert(ms==1); ++sleeps; if(pending) reportReady=1;}
int k_mutex_lock(int*,int) {return mutex;}
void k_mutex_unlock(int*) {}
int k_sem_count_get(int*) {return reportReady;}
bool bridgeSessionReady() {return true;}
struct Link {
  int space=10, writes=0, n=5;
  size_t writable(){return space;}
  size_t write(const uint8_t*, size_t) {++writes;return n;}
} link;
bool ready(){return true;}
uint32_t session(){return 42;}
bool packet(const uint8_t* data, size_t len, uint32_t expectedSession, uint8_t* reason){
""" + WRITE + r"""
}
struct BridgeStub {
  int calls=0; uint8_t failure=0; bool rotate=false;
  BridgeStub* getLinkTransport(){return this;}
  uint32_t session(){return 42+(rotate && calls);}
  bool tryNotify(const char*,int,uint8_t* reason,const uint32_t* expected=nullptr){
    ++calls;
    if(calls==1){*reason=failure;return !failure;}
    assert(expected && *expected==42);
    return true;
  }
} Bridge;
struct {int failures[5],attempted,recovered;} delivery;
bool report(bool poweredSnapshot){
    int bytes=1;
""" + REPORT + r"""
       return false;
    }
    return true;
}
int main(){
  uint8_t r=0;
  mutex=1;assert(!packet(nullptr,5,42,&r)&&r==2);
  mutex=0;assert(!packet(nullptr,5,40,&r)&&r==4);
  link.space=3;assert(!packet(nullptr,5,42,&r)&&r==3);
  assert(link.writes==0);
  link.space=6;link.n=2;assert(!packet(nullptr,5,42,&r)&&r==5&&link.writes==1);
  link.n=5;assert(packet(nullptr,5,42,&r)&&!r&&link.writes==2);
  for (int code=1;code<=5;++code) {
    Bridge.failure=code;
    Bridge.calls=0; assert(!report(true)&&Bridge.calls==1);
    Bridge.calls=0; reportReady=1; assert(!report(false)&&Bridge.calls==1);
    Bridge.calls=0; reportReady=0; Bridge.rotate=true;assert(!report(false)&&Bridge.calls==1);
    Bridge.calls=0; Bridge.rotate=false;assert(report(false)==(code<=3));
    assert(Bridge.calls==(code<=3?2:1));
  }
  assert(delivery.attempted==3&&delivery.recovered==3&&sleeps==1);
  pending=true; Bridge.calls=0; Bridge.failure=3;
  assert(!report(false)&&sleeps==2&&Bridge.calls==1&&delivery.attempted==3);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            binary=Path(tmp)/"check"
            subprocess.run(["c++","-std=c++17","-x","c++","-","-o",str(binary)],
                           input=src,text=True,check=True)
            subprocess.run([str(binary)],check=True)
