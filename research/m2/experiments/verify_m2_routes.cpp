// Deterministic Zephyr and UART stand-ins. All protocol code, bridge loops,
// callback and register requests are compiled from the staged DISARM copies.
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <functional>
#include <string>
#include <vector>
using std::isfinite;
using Bytes = std::vector<uint8_t>;
using atomic_t = int;
#define ATOMIC_INIT(x) (x)
int atomic_get(const int* p) {return *p;}
void atomic_set(int* p,int x){*p=x;}
void atomic_clear(int* p){*p=0;}
void atomic_inc(int* p){++*p;}
bool atomic_cas(int* p,int x,int y){if(*p!=x)return false;*p=y;return true;}
constexpr int K_NO_WAIT=0,K_FOREVER=-1;
int K_MSEC(int n){return n;}
struct k_mutex {bool locked=false;};
struct k_condvar {};
struct k_thread {};
using k_tid_t=int;
using k_thread_stack_t=char;
uint32_t now=0;
uint32_t k_uptime_get_32(){return now;}
uint32_t micros(){return now*1000;}
uint32_t millis(){return now;}
uint32_t sys_clock_cycle_get_32(){return now+234;}
std::function<void()> advance;
std::function<void(k_mutex*)> unlockHook,lockHook;
k_mutex* held=nullptr;
void k_mutex_init(k_mutex*){}
void k_condvar_init(k_condvar*){}
void k_condvar_broadcast(k_condvar*){}
int k_mutex_lock(k_mutex* m,int timeout){
    if (m==held) {assert(timeout==K_NO_WAIT);return -1;}
    assert(!m->locked);m->locked=true;
    if(lockHook)lockHook(m);
    return 0;
}
void k_mutex_unlock(k_mutex* m){
    assert(m->locked);m->locked=false;
    if(unlockHook)unlockHook(m);
}
void k_condvar_wait(k_condvar*,k_mutex* m,int){
    k_mutex_unlock(m); advance(); k_mutex_lock(m,0);
}
void k_msleep(int n){while(n-->0)advance();}
void k_yield(){advance();}
unsigned allocations=0,failAllocation=0;
char* k_thread_stack_alloc(unsigned,int){
    static char stub;
    return ++allocations==failAllocation ? nullptr : &stub;
}
int k_thread_create(k_thread*,char*,unsigned,void(*)(void*,void*,void*),
                    void*,void*,void*,int,int,int){return 1;}
void k_thread_name_set(int,const char*){}
void duckEnableRouterFifo(){}
struct Stream {
    Bytes tx;
    void begin(uint32_t){}
    int available(){return 0;}
    int read(){return -1;}
    void flush(){}
    void setTimeout(int){}
    size_t readBytes(uint8_t*,size_t){return 0;}
    void write(const uint8_t* b,size_t n){tx.insert(tx.end(),b,b+n);}
    explicit operator bool()const{return true;}
};
using HardwareSerial=Stream;
#include "bridge.h"
#include "protocol.h"
#include "m2_consume_trace.h"

HardwareSerial serial;
BridgeClass Bridge(serial);
constexpr int NUM_MOTORS=15;
k_mutex commandMu;
int bridgeReady=0, lastHostRxUs=0, bridgeReconnects=0, registeredSession=-1;
int bridgeFailures=0, bridgeStage=0, bridgeReadyUs=0, routeCheckedMs=0;
namespace m2rt { uint32_t pendingCount=0; }
uint32_t latestCommandRxUs=0,invalidCommands=0,commandSession=UINT32_MAX;
bool pending=false;
CommandPacket latest{};
m2consume::Log consumeLog;
#include "callbacks.inc"

struct Peer : ITransport {
    Bytes out;
    static void push(void* p,const uint8_t* b,size_t n){
        auto& bytes=static_cast<Peer*>(p)->out;
        bytes.insert(bytes.end(),b,b+n);
    }
    seriallink::Link link{push,this};
    RPCServer server{*this};
    void flush() override {}
    size_t read(uint8_t* b,size_t n) override {return link.read(b,n);}
    size_t read_byte(uint8_t& b) override {return read(&b,1);}
    size_t write(const uint8_t* b,size_t n) override {return link.write(b,n);}
    bool available() override {return link.available()>0;}
    void send(MsgPack::Packer& p){assert(write(p.data(),p.size())==p.size());}
    void respond(uint32_t id,bool ok){
        MsgPack::Packer p;
        p.serialize(MsgPack::arr_size_t(4),1,id,MsgPack::object::nil_t{},ok);
        send(p);
    }
    void command(uint32_t seq){
        CommandPacket cmd{};
        memcpy(cmd.magic,"DQC1",4);
        cmd.mode=DISARM;cmd.seq=seq;cmd.sourceUs=micros();
        const auto* start=reinterpret_cast<const uint8_t*>(&cmd);
        Bytes payload(start,start+sizeof(cmd));
        MsgPack::Packer p;
        p.serialize(MsgPack::arr_size_t(3),2,MsgPack::str_t("duck_command"),
                    MsgPack::arr_size_t(1),payload);
        assert(p.size()==98);send(p);
    }
};

struct End {};
#if CANDIDATE
// Exercise the same Cycle when the last response takes us past the deadline.
// Assertions below also check modulo-32-bit timing across wrap.
uint32_t clockMs=0;
bool published=false;
struct TestIO {
    uint32_t routeClock(){return clockMs;}
    int routeResult(uint32_t id){if(id==9)clockMs+=201;return 1;}
    void cancelRoute(uint32_t){}
    int submitRoute(uint32_t,bool,uint32_t i,uint32_t& id){id=i+1;return 0;}
};
void checkDeadline(){
    m2route::Cycle run;
    TestIO io;
    run.booted=true;
    auto pub=[](uint32_t,bool ok,uint32_t){published=ok;};
    const uint32_t base=UINT32_MAX-150;
    for(uint32_t i=0;i<=9;i++){
        clockMs=base+i;run.step(io,0,clockMs,pub);
    }
    assert(!published && run.id==9);
    clockMs=base+199;
    run.step(io,0,clockMs,pub);
    assert(!published && clockMs==base+400 && run.state==m2route::Cycle::Backoff);
    run.step(io,0,clockMs+249,pub);
    assert(run.state==m2route::Cycle::Backoff);
    run.step(io,0,clockMs+250,pub);
    assert(run.state==m2route::Cycle::Submit);
}
#endif
int main(int argc,char** argv){
    assert(argc==2);
    const std::string test=argv[1];
#if CANDIDATE
    if(test=="preempt"){
        checkDeadline();
        std::puts("1,preempt,199,400,0");
        return 0;
    }
#endif
    Peer peer;
    peer.link.begin(249,now);
    const bool boot=test.find("boot_")==0;
    if(test=="boot_stack_serial")failAllocation=1;
    if(test=="boot_stack_rpc")failAllocation=2;
    unsigned boots=0,installs=0;
    unsigned routeIndex=0,resetAt=0,stallAt=0,replyAt=0,oldId=0,sent=0,acks=0,requests=0;
    bool stall=false,expired=false,cut=false,injected=false,taken=false;
    bool refreshFailed=false,refreshRecovered=false;
    bool race=test=="read_reset" || test=="write_reset" || test=="take_reset";
    int firstArrival=-1,firstCallback=-1,readyAt=-1;
    advance=[&](){
        ++now;
        if(boot && now>=1500)throw End{};
        if(now>5000 || (resetAt && now-resetAt>=2000))throw End{};
        auto& io=*Bridge.getLinkTransport();
        auto& m=io.link;
        if(now==1 && test=="boot_early")++io.resets;
        if(boot && !bridgeSessionReady() && !installs)assert(!bridgeReady);
        if(!serial.tx.empty()){
            peer.link.onRx(serial.tx.data(),serial.tx.size(),now);
            serial.tx.clear();
        }
        if(!peer.out.empty()){
            m.onRx(peer.out.data(),peer.out.size(),now);
            peer.out.clear();
        }
        if(sent && firstArrival<0 && m.available()>=98) firstArrival=int(now);
        if(latestCommandRxUs && firstCallback<0)firstCallback=int(latestCommandRxUs/1000);
        if(resetAt && readyAt<0 && bridgeSessionReady())readyAt=now;
        if(resetAt && now-resetAt==205)expired=!bridgeSessionReady();
        if(test=="refresh" && readyAt>=0){
            if(now-uint32_t(readyAt)==1200)refreshFailed=!bridgeSessionReady();
            if(now-uint32_t(readyAt)>1200 && bridgeSessionReady())refreshRecovered=true;
        }
        if(resetAt && now-resetAt>=80)held=nullptr;
        m.poll(now);peer.link.poll(now);
        RPCRequest<> req;
        while(peer.server.get_rpc(req)){
            assert(req.unpack_request_headers());
            if(req.method==RESET_METHOD){
                ++boots;
                MsgPack::arr_size_t params;
                assert(req.unpacker.deserialize(params) && params.size()==0);
                if(test=="boot_drop" || (test=="boot_retry" && boots==1)) continue;
                peer.respond(req.msg_id,test!="boot_reject");
            }
            else if(req.method==SET_BUF_METHOD){
                MsgPack::arr_size_t args;
                uint32_t n=0;
                assert(req.unpacker.deserialize(args,n) && args.size()==1 && n==256);
            }else{
                assert(req.method==BIND_METHOD);
                if(!resetAt)++installs;
                MsgPack::arr_size_t args;
                MsgPack::str_t route;
                assert(req.unpacker.deserialize(args,route) && args.size()==1);
                if(resetAt){
                    if (route==names[0]) routeIndex=0;
                    assert(routeIndex<9 && route==names[routeIndex++]);
                    ++requests;
                }
                if(test=="refresh" && requests==14)continue;
                if(test=="every_lost" && stall && route=="duck_m2_page")continue;
                if(resetAt && !stall && route=="duck_m2_page"){
                    stall=true;
                    stallAt=now;
                    oldId=req.msg_id;
                    peer.command(++sent);
                    if(test=="reject"){peer.respond(oldId,false);++acks;}
                    else if(test=="wrong_id")peer.respond(oldId+99,true);
                    else if(test!="lost" && test!="every_lost")
                        replyAt=now+(test=="fast" || race?1:test=="late"?240:80);
                }else{
                    peer.respond(req.msg_id,true);
                    if(resetAt)++acks;
                }
            }
        }
        if(replyAt && now==replyAt){peer.respond(oldId,true);++acks;}
        if(stall && test=="backlog" && sent<15 && (now-stallAt)%20==0)peer.command(++sent);
    };
    bool started=false;
    try{started=Bridge.begin(115200,BridgeProtocol::Reliable);}
    catch(const End&){cut=true;}
    if(!started){
        assert(boot && !bridgeSessionReady() && !installs);
        if(CANDIDATE){
            assert(failAllocation && allocations==failAllocation && !Bridge.bridge_mutex.locked);
        }else{
            assert(cut && Bridge.bridge_mutex.locked);
            if(test=="boot_early")assert(!boots);
            if(test=="boot_retry" || test=="boot_drop")assert(boots==1);
            if(test=="boot_reject")assert(boots>1);
        }
    }else{
    auto install=[](const char* name,auto fn){
#if CANDIDATE
        assert(Bridge.installLocal(name,fn));
#else
        assert(Bridge.provide(name,fn));
#endif
    };
    install(names[0],receiveCommand);
    for(size_t i=1;i<9;i++)install(names[i],[](){return true;});
#if CANDIDATE
    assert(Bridge.startRoutes(publishRoutes));
    try{while(!bridgeSessionReady())Bridge.update();}
    catch(const End&){cut=true;}
#else
    bridgeReady=1;registeredSession=0;
#endif
    }
    if(boot){
        const auto& link=*Bridge.getLinkTransport();
        std::printf("%d,%s,%u,%u,%u,%u,%u,%d,%d\n",CANDIDATE,test.c_str(),now,boots,
                    installs,link.session(),link.acked_resets,Bridge.bridge_mutex.locked,bridgeSessionReady());
        if(test=="boot_ok" || (CANDIDATE && (test=="boot_early" || test=="boot_retry"))){
            assert(!cut && bridgeSessionReady() && installs==9 && link.session()==link.acked_resets);
            assert(boots==(test=="boot_retry"?2u:1u));
        }else{
            assert(!bridgeSessionReady() && !installs);
            if(CANDIDATE && !failAllocation)assert(boots>1 && cut && !Bridge.bridge_mutex.locked);
        }
        delete Bridge.server;delete Bridge.client;delete Bridge.getLinkTransport();return 0;
    }
    assert(!cut && installs==9);
    for(int i=0;i<5;++i)advance();
    assert(bridgeSessionReady());
    resetAt=now;
    ++Bridge.getLinkTransport()->resets; // established link, next logical session
    assert(!bridgeSessionReady());
    auto change=[&](){++Bridge.getLinkTransport()->resets;injected=true;};
    unlockHook=[&](k_mutex* mu){
        if(!injected && firstArrival>=0 && test=="read_reset" && !Bridge.bridge_mutex.locked &&
            mu==&Bridge.read_mutex)
            change();
    };
    lockHook=[&](k_mutex* mu){
        if(!injected && firstArrival>=0 && test=="write_reset" && mu==&commandMu)
            change();
    };
    const unsigned limit=test=="refresh"?1700:600;
    try {
        while(now-resetAt<limit){
            if(test=="busy" && !held && now-resetAt==1)held=&Bridge.getLinkTransport()->mutex;
            const auto before=now;
            Bridge.update();
            if(test=="take_reset" && pending && !injected){
                change();
                taken=consume();
            }
            if(injected){
                if(latestCommandRxUs) firstCallback=int(latestCommandRxUs/1000);
                break;
            }
            if(now==before)advance();
        }
    }catch(const End&){cut=true;}
    // Only exercise the old update path, not its separate readiness task.
    if(!CANDIDATE){readyAt=-1;expired=false;}
    std::printf("%d,%s,%u,%d,%d,%d,%u,%u,%u,%u,%u,%d,%d,%d,%d,%d\n",CANDIDATE,test.c_str(),
        stallAt,firstArrival,firstCallback,firstCallback<0?-1:firstCallback-firstArrival,
        requests,acks,sent,m2rt::pendingCount,invalidCommands,CANDIDATE?int(expired):-1,readyAt,cut,taken,bridgeReconnects);
    assert(stall && firstArrival>=0 && !invalidCommands);
    if(race){
        assert(injected && !bridgeSessionReady());
        if(test=="take_reset")assert(taken==!CANDIDATE && !pending);
        else if(CANDIDATE)assert(!pending && !lastHostRxUs && !m2rt::pendingCount);
        else assert(pending && lastHostRxUs && m2rt::pendingCount==1);
    }else if(CANDIDATE){
        assert(!cut && firstArrival==firstCallback && sent==m2rt::pendingCount);
        const bool retry=test=="lost" || test=="reject" || test=="late" || test=="wrong_id";
        if(test=="every_lost"){
            assert(expired && readyAt<0 && requests==10 && !bridgeSessionReady());
        }else{
            assert(bridgeSessionReady() && readyAt>=0 && routeIndex==9);
            if(retry)assert(expired && requests==14 && readyAt>=int(stallAt+250));
            else if(test=="refresh")assert(refreshFailed && refreshRecovered && requests==23);
            else assert(!expired && requests==9);
        }
        if(test=="busy")assert(stallAt>=resetAt+80);
    }else if(test=="lost"){
        assert(cut && !pending && firstCallback<0);
    }else{
        assert(!cut && firstCallback>=firstArrival && m2rt::pendingCount==sent);
        if(test=="delay" || test=="backlog")assert(firstCallback-firstArrival>=78);
        if(test=="late")assert(firstCallback-firstArrival>=238);
    }
    delete Bridge.server;
    delete Bridge.client;
    delete Bridge.getLinkTransport();
}
