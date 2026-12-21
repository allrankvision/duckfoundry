// Host only. Real rt02 transport, in-memory UART and synthetic M2R1 pulse.
// No router, physical output, wall clock scheduling or live device.
#include "window_trace/platform.h"
#include "seriallink_transport.h"
#include "m2_guard_inbox.h"
#include "m2_poll_fence.h"
using namespace m2restart;
unsigned poll_entries=0;

struct Pair {
    HardwareSerial uart;
    SerialLinkTransport transport{uart};
    Frames pending;
    static void emit(void* ctx,const uint8_t* bytes,size_t n) {
        static_cast<Pair*>(ctx)->pending.emplace_back(bytes,bytes+n);
    }
    seriallink::Link peer{emit,this};
    void deliver() {
        for(auto& b:pending) uart.rx.insert(uart.rx.end(),b.begin(),b.end());
        pending.clear();
    }
    void tick() {
        deliver();
        drive();
        for(auto& b:uart.tx)peer.onRx(b.data(),b.size(),k_uptime_get_32());
        uart.tx.clear();
        peer.poll(k_uptime_get_32());
        simUs+=1000;
    }
    Pair() {
        simUs=0;
        transport.begin(115200,115200);
        peer.begin(223,0);
        for(int i=0;i<20;++i)tick();
        assert(transport.connected() && transport.session()==0);
        assert(peer.state()==seriallink::State::Established);
    }
    void send(const uint8_t* data,size_t n) {
        assert(peer.write(data,n)==n);
        peer.poll(k_uptime_get_32());
        deliver();
        drive();
    }
    void restart(unsigned nonce) {
        peer.begin(nonce,k_uptime_get_32());
        peer.poll(k_uptime_get_32());
        assert(!pending.empty());
        deliver();
    }
};

static void trial(unsigned phase,unsigned nonce,unsigned age) {
    Pair p;
    GuardInbox box;
    const auto base=simUs;
    auto fresh=[&]{
        const auto session=p.transport.session();
        return Context{simUs,{session,0,session==0},true,true};
    };
    Ticket ticket{{},fresh().link,{}};
    ticket.request.bytes[0]=2;
    assert(box.offer(fresh,true,2999,base,[](Id& id){
        id.bytes[0]=1; return true;
    },ticket.incarnation));
    assert(box.approve(fresh(),ticket));
    uint8_t packet[64]={'M','2','R','1'},rx[64]{};
    memcpy(packet+4,ticket.incarnation.bytes,16);
    memcpy(packet+20,ticket.request.bytes,16);
    const uint32_t words[]={0,0,1,2999,base,1,remoteUs};
    for(unsigned i=0;i<7;++i)
        for(unsigned j=0;j<4;++j)packet[36+i*4+j]=uint8_t(words[i]>>(8*j));
    p.send(packet,sizeof packet);
    assert(p.transport.read(rx,sizeof rx)==sizeof rx && !memcmp(rx,packet,sizeof rx));
    assert(box.receive(fresh,rx,sizeof rx));
#ifdef M2_RX_TRACE
    const auto snap=[] { return m2rx::trace().snapshot([]{return simUs;}); };
    const auto before=snap();
    assert(before.phase==m2rx::Done && before.session==0);
#endif
    ++simUs;
    // 0..4 baseline. With fence: 5 stalled, 6 reset polled, 7 normal,
    // 8 reset just after qualifying poll, 9 normal but poller stalled.
    // 10 incorrectly count a TX-only poll, 11 require a receive cycle.
    PollFence fence;
    if(phase && phase!=7 && phase!=8 && phase!=9)p.restart(nonce);
    auto bytes=p.uart.rx.size();
    simUs=base+age;
    if(phase==1)drive();
    Pulse pulse{};
    bool taken=box.take(fresh,3000,simUs,pulse);
    if(phase==2)drive();
    if(phase>=5){
        if(taken)fence.arm();
        if(phase>=6 && phase<=8)fence.cycle([]{drive();});
        if(phase==8){
            p.restart(nonce);
            bytes=p.uart.rx.size();
        }
        if(phase==10 || phase==11){
            const auto prior=poll_entries;
            auto write=[&]{
                const uint8_t marker=42;
                const auto before=p.uart.tx.size();
                assert(p.transport.write(&marker,1)==1);
                assert(p.uart.tx.size()>before && p.uart.rx.size()==bytes);
                assert(bytes==17 && p.transport.session()==0);
            };
            write();
            assert(poll_entries==prior+1);
            // Negative control: wrongly accept any poll as RX service.
            if(phase==10 && poll_entries>prior)fence.cycle([]{});
        }
        if(!fence.consume())box.revoke();
        assert(!fence.consume());
    }
#ifdef M2_RX_TRACE
    const auto atLaunch=snap();
    const bool polled=phase==1 || phase==2 || (phase>=6 && phase<=8);
    assert(atLaunch.cycle-before.cycle==unsigned(polled));
    assert(atLaunch.bytes-before.bytes==(phase==1 || phase==2 || phase==6 ? 17u : 0u));
    assert(atLaunch.session==(phase==1 || phase==2 || phase==6 ? 1u : 0u));
#endif
    Submission sub{};
    bool launched=box.launch(fresh,sub);
    if(phase==3)drive();
    uint64_t deadline=0;
    bool completed=box.complete(fresh,sub,true,deadline);
    if(phase==4 || phase==5 || phase==8 || phase>=10)drive();
    const unsigned session=p.transport.session();
#ifdef M2_RX_TRACE
    const auto after=snap();
    assert(after.phase==m2rx::Done && after.session==session);
    assert(after.bytes-before.bytes==bytes);
    if(bytes)assert(after.lastData==simUs && after.changed==simUs);
    if(phase==7)assert(after.lastData==before.lastData && after.end==simUs);
#endif
    // A later tick must still observe a reset after simulated confirmation.
    ++simUs;
    bool next=box.take(fresh,3001,simUs,pulse);
    std::printf("%u %u %u %zu %u %d %d %d %d\n",phase,nonce,age,bytes,
                session,taken,launched,completed,next);
}

#ifdef M2_RX_TRACE
static void splitRestart() {
    for(unsigned cut=1;cut<17;++cut){
        Pair p;
        auto snapshot=[] {return m2rx::trace().snapshot([]{return simUs;});};
        uint8_t payload[130]{},rx[130]{};
        auto before=snapshot();
        p.send(payload,sizeof payload);
        assert(p.transport.read(rx,sizeof rx)==sizeof rx);
        auto sent=snapshot();
        assert(sent.bytes-before.bytes>128 && sent.cycle==before.cycle+1);
        p.restart(224);
        auto& queue=p.uart.rx;
        assert(queue.size()==17);
        Bytes suffix(queue.begin()+cut,queue.end());
        queue.resize(cut);
        simUs+=1000;
        drive();
        auto partial=snapshot();
        assert(partial.bytes-sent.bytes==cut && !partial.session);
        queue.insert(queue.end(),suffix.begin(),suffix.end());
        simUs+=1000;
        drive();
        auto full=snapshot();
        assert(full.bytes-sent.bytes==17 && full.session==1 && full.changed==simUs);
    }
}
#endif

int main() {
#ifdef M2_RX_TRACE
    splitRestart();
#endif
    PollFence fence;
    fence.cycle([&]{fence.arm();});
    assert(!fence.consume()); // started before take

    for(unsigned age:{1000u,10000u,19999u,20000u,20001u})
        for(unsigned nonce:{223u,224u})
            for(unsigned phase=0;phase<=11;++phase)trial(phase,nonce,age);
    for(unsigned silence:{10u,75u,250u,3999u,4000u,4001u}) {
        Pair p;
        uint8_t marker=42,rx=0;
        p.send(&marker,1);
        assert(p.transport.read(&rx,1)==1 && rx==marker);
        for(unsigned i=0;i<silence;++i){
            simUs+=1000;
            drive(); // No delivery in either direction.
        }
#ifdef M2_RX_TRACE
        const auto row=m2rx::trace().snapshot([]{return simUs;});
        assert(row.phase==m2rx::Done && row.end==simUs && row.session==p.transport.session());
        assert(simUs-row.lastData==silence*1000);
        if(row.session)assert(row.changed-row.lastData==4000000);
#endif
        std::printf("quiet %u %u %d\n",silence,p.transport.session(),p.transport.connected());
    }
}
