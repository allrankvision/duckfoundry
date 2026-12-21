// Offline, one cooperative host loop. The generated test header supplies
// the pinned DISARM sketch functions, real Bridge and protocol implementations.
#include "stream.inc"
#ifdef M2_RETRY_TRACE
#include "m2_stream_tools/retry.h"
#endif
#ifdef M2_ACK_TRACE
namespace seriallink {
// The cooperative peer uses the same host steady clock as the byte pacer.
struct Applied { uint32_t total, count; long long ns; };
static Applied applied[8192];
static unsigned used;
void traceAck(uint32_t total, uint32_t count) {
    const auto t=std::chrono::steady_clock::now().time_since_epoch();
    assert(used<8192);
    applied[used++]={total,count,std::chrono::duration_cast<std::chrono::nanoseconds>(t).count()};
}
static void dumpAcks(FILE* out) {
    const long long origin=std::chrono::duration_cast<std::chrono::nanoseconds>(zero.time_since_epoch()).count();
    fprintf(out,"applied_count,%u,%lld\n",used,origin);
    for(unsigned i=0;i<used;++i) {
        const auto& r=applied[i];
        fprintf(out,"applied,%u,%u,%lld\n",r.total,r.count,r.ns);
    }
}
}
#endif
#include <poll.h>
#include <unistd.h>
#include <thread>
#include <ctime>
#include "m2_stream_tools/gaps.h"

namespace {
using Bin = MsgPack::bin_t<uint8_t>;
FILE* events;
unsigned pages, reports, lastCycle, missed, reportReady;
uint32_t nextTick, lastSample;
m2link::Probe probe;

StateDelivery delivery{};
bool tagged, sampling, frozen, shadow;
#ifdef M2_ACK_TRACE
bool deferRead;
#endif
unsigned durationSec;
// Private short-window comparison. Never change the retry loop or payload.
unsigned diagnosticSlot, pauseReport = 150;
unsigned primaryRoom;
bool pendingDiagnostic;
const char* snapshotPath;
uint8_t sensors[64][72];
bool sensorReplay;
const char *stateMethod="duck_state";
uint32_t triggerSeq=0, serviceDelay=0, resumeService=0;
int triggerFd=-1;

// Private, cooperative simulator only. Raw offsets refer to the entire
// encoded byte stream (including ACKs, handshake and frame delimiters).
FILE *ingress=nullptr;
m2gap::Tape gaps;
uint64_t frameStart=0;
bool flushMain=false;
uint64_t written=0;
unsigned writeDelay=0,afterDelay=0;
bool pendingWriteDelay=false,armWriteDelay=false;

unsigned long long monoNs() {
    timespec t{};
    assert(!clock_gettime(CLOCK_MONOTONIC,&t));
    return 1000000000ULL*t.tv_sec+t.tv_nsec;
}

void flushSerial() {
    for (size_t i=0; i<serial.tx.size();) {
        if (pendingWriteDelay) {
            pendingWriteDelay=false;
            const auto before=monoNs();
            std::this_thread::sleep_for(std::chrono::milliseconds(writeDelay));
            fprintf(ingress,"prewrite,%llu,%llu\n",before,monoNs());
        }
        const auto begin=ingress || gaps.file ? monoNs() : 0;
        auto n=write(1,serial.tx.data()+i,serial.tx.size()-i);
        assert(n>0);
        if(ingress || gaps.file) {
            const auto end=monoNs();
            if(gaps.file){
                gaps.put({m2gap::Write,written,size_t(n),begin,end,0,0,0});
                for(ssize_t j=0;j<n;++j)if(!serial.tx[i+j]){
                    if(written+j>frameStart)gaps.frame(frameStart,written+j+1);
                    frameStart=written+j+1;
                }
            }
            if(ingress)fprintf(ingress,"txwrite,%llu,%zd,%llu,%llu\n",
                    static_cast<unsigned long long>(written),n,begin,end);
            written+=n;
        }
        i+=n;
    }
    serial.tx.clear();
}

void pollLink(uint32_t ms) {
    auto& link=Bridge.getLinkTransport()->link;
    if(!ingress && !gaps.file) { link.poll(ms); return; }
    // Each pump flushes prior bytes before polling. Capture every
    // batch so partial socket writes and split reads stay identifiable.
    assert(serial.tx.empty());
    const auto begin=micros();
    const auto before=monoNs();
    link.poll(ms);
    const auto after=monoNs();
    if(armWriteDelay && !serial.tx.empty()) {
        armWriteDelay=false;
        pendingWriteDelay=true;
    }
    if(gaps.file && !serial.tx.empty())
        gaps.put({m2gap::Poll,written,serial.tx.size(),begin,micros(),before,after,0});
    if(ingress && !serial.tx.empty())
        fprintf(ingress,"txpoll,%llu,%zu,%u,%u,%llu,%llu\n",
                static_cast<unsigned long long>(written),serial.tx.size(),
                begin,micros(),before,after);
}

unsigned k_sem_count_get(unsigned*) { return micros() >= nextTick; }

void pump() {
    auto& link = Bridge.getLinkTransport()->link;
    if (resumeService) {
        const uint32_t current=micros();
        now=current/1000;
        if (current<resumeService) {
#ifdef M2_ACK_TRACE
            if(deferRead) {
                flushSerial();
                pollLink(now);
            }
#endif
            return;
        }
        fprintf(events,"resume,%u\n",current);
        resumeService=0;
    }
    flushSerial();
    now = micros()/1000;
    assert(now < (durationSec ? durationSec*1000+90000 : 24000));
    pollfd fd{0, POLLIN, 0};
    while (poll(&fd, 1, 0) > 0) {
        uint8_t buf[1024];
        auto n = read(0, buf, sizeof(buf));
        assert(n > 0);
#ifdef M2_TRACE_DECODE
        decodeTrace::readAt=micros();
#endif
        link.onRx(buf, n, now);
    }
    pollLink(now);
    assert(link.state() != seriallink::State::Closed);
}

void beforeWrite(uint32_t seq, unsigned channel, unsigned attempt, uint32_t t) {
    auto* io = Bridge.getLinkTransport();
    auto& link = io->link;
    m2window::Snapshot s{};
    link.capture(s, io->session(), t, link.writable(), bridgeSessionReady());
    if (diagnosticSlot == 154 && channel == 0) primaryRoom = s.bytes;
    auto& p = s.progress;
    if(triggerSeq && seq>=3000 && (durationSec ? !frozen : seq<=3063))
        fprintf(events,"progress,%u,%u,%u,%u,%u,%u,%u,%u\n",t,seq,channel,attempt,
                p.polls,p.pollMs,s.retransmits,s.sentFrames);
    fprintf(events, "try,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u", t,seq,channel,attempt,
            s.bytes,s.queue&255,(s.queue>>8)&255,(s.queue>>16)&255,p.acknowledged,
            p.ackMs,p.credits,p.creditMs);
}

#ifdef M2_SHARE_TAIL
static bool pairTrial = false;
static unsigned lastWaitUs = 0, lastWaitCalls = 0;
#endif
void report(const StatePacket& state) {
    const auto bootReportSeq = state.seq;
    if (diagnosticSlot && state.seq == 3000) {
        assert(triggerSeq == 3032 || triggerSeq == 3033);
        reports = pauseReport - (triggerSeq - 3000);
    }
    if (diagnosticSlot && state.seq >= 3000 && state.seq <= 3063)
        fprintf(events, "phase,%u,%u,%u\n", state.seq, reports, diagnosticSlot);
    const bool poweredSnapshot = false;
    // rtSend, including the retry tests and elapsed budgets, from the staged source.
    #include "send.inc"
    Bin bytes;
    bytes.resize(sizeof(state)+6);
    memcpy(bytes.data(), &state, sizeof(state));
    bytes[sizeof(state)+1]=0xf0; // idle posture, capability bits
    if (!rtSend(0,stateMethod,bytes)) {
#if INCIDENT
        if (m2rt::recording) incident.reject(bootReportSeq);
#endif
        return;
    }
    // Isolate handoff timing without touching retries or command processing.
    if(gaps.file)gaps.put({m2gap::Enqueue,state.seq,micros(),monoNs(),0,0,0,0});
    if(ingress) {
        const auto elapsed=micros();
        fprintf(ingress,"enqueued,%u,%u\n",state.seq,elapsed);
        if(state.seq==triggerSeq && writeDelay) armWriteDelay=true;
        if(flushMain && !resumeService) {
            flushSerial();
            pollLink(micros()/1000);
            flushSerial();
        }
        if(state.seq==triggerSeq && afterDelay) {
            const auto before=monoNs();
            std::this_thread::sleep_for(std::chrono::milliseconds(afterDelay));
            fprintf(ingress,"postmain,%llu,%llu\n",before,monoNs());
        }
    }
    // The optional host workload needs parseable synthetic idle packets.
    auto aux = [&](unsigned channel, const char* name, size_t n) {
        Bin data;
        data.resize(n);
        if (shadow) {
            auto *p = data.data();
            auto header = [&](const char *magic) { memcpy(p, magic, 4); };
            auto number = [&]() { memcpy(p+4, &state.seq, 4); };
            switch (channel) {
            case 2: header("DQB1"); break;
            case 3:
                header("DQE1"); number();
                for (unsigned i=8; i<n; i+=14) p[i]=p[i+2]=1;
                break;
            case 4:
                header("DQO2");
                p[4]=reports%500==17 ? 1 : reports%500==29 ? 2 : 3;
                memcpy(p+8, &state.seq, 4);
                break;
            case 5:
                header("DQJ1"); number(); p[15]=(reports%500-104)/20;
                for (unsigned i=16; i<n; i+=10) { p[i]=16; p[i+1]=1; }
                break;
            case 7: header("DQR2"); p[4]=255; p[5]=127; break;
            case 10: {
                header("DQD4");
                const uint32_t mv=8000;
                memcpy(p+4+16*4, &mv, 4);
                break;
            }
            case 11:
                header("DQV1"); number(); memcpy(p+8, &state.sampleUs, 4);
                p[12]=255; p[13]=127; memset(p+14, 80, 15);
                break;
            case 12: p[0]=255; p[1]=127; break;
            }
        }
#ifdef M2_SHARE_TAIL
        auto& link = Bridge.getLinkTransport()->link;
        const unsigned before = link.sharedTails;
        const unsigned pairs = link.sharedPairs;
        if (pairTrial && channel == 6) {
            memcpy(data.data(), &state.seq, 4);
            for (unsigned j=4;j<n;++j) data[j]=uint8_t(state.seq+j);
        }
        if (channel == 10) memcpy(data.data(), &state.seq, 4);
        const bool accepted = rtSend(channel,name,data);
        if (pairTrial && channel == 6)
            fprintf(events,"pair_split,%u,%u,%u\n",state.seq,accepted,link.sharedPairs-pairs);
        if (channel == 10)
            fprintf(events,"tail,%u,%u,%u\n",state.seq,accepted,link.sharedTails-before);
#else
        rtSend(channel,name,data);
#endif
    };
    const unsigned slot = reports%500;
    if (slot == 47) aux(2,"duck_boot_survey",244);
    if (slot == 73 && !k_sem_count_get(&reportReady)) aux(3,"duck_boot_error",218);
    if ((slot==17 || slot==29 || slot==87) && !k_sem_count_get(&reportReady))
        aux(4,"duck_reply_origin",152);
    if (slot>=104 && slot<=384 && slot%20==4 && !k_sem_count_get(&reportReady))
        aux(5,"duck_boot_settings",216);
    if (reports%100 == 53) aux(6,"duck_pair",248);
    if (reports%20 == 6) aux(7,"duck_raw",38);
    // Failed primaries do not advance reports. Fixed slots only move
    // report 150. The pair-aware schedule repeats every 100 reports.
    bool diagnosticDue = diagnosticSlot && diagnosticSlot != 154 && reports >= 150 && reports <= 152
        ? reports==diagnosticSlot : !(reports%10);
    // Private fixture: leave the periodic pair (53) clear, then allow
    // one extra report if the successful primary saw a nonempty queue.
    if (diagnosticSlot == 154 && reports % 100 == 50) {
        pendingDiagnostic = true;
        diagnosticDue = false;
    }
    if (pendingDiagnostic && reports % 100 >= 54 &&
        (primaryRoom == 1024 || reports % 100 == 55)) {
        diagnosticDue = true;
        pendingDiagnostic = false;
    }
    if (diagnosticDue) aux(10,"duck_diagnostics",108);
    if (!(++reports%100)) aux(11,"duck_voltage",29);
    if (reports%100 == 96) aux(12,"duck_boot_pd",32);
}

void onCommand(Bin data) {
    const auto was = m2rt::pendingCount;
#ifdef M2_TRACE_DECODE
    assert(data.size()==sizeof(CommandPacket));
    unsigned command;
    memcpy(&command,data.data()+4,4);
    decodeTrace::note(decodeTrace::Callback,command,was,data.size());
#endif
    receiveCommand(data);
    assert(m2rt::pendingCount == was+1 && latest.mode == DISARM && !invalidCommands);
    fprintf(events,"rx,%u,%u,%u,%u\n", latestCommandRxUs,latest.seq,latest.sourceUs,was);
}

#ifdef M2_SEGMENTS
std::array<uint8_t,100> bind(Bin data) {
    const auto result = bindCapture(data);
    assert(!memcmp(result.data(),"M2I2",4) && !tagged);
#else
uint32_t bind(Bin data) {
    const auto result = bindCapture(data);
    assert(result == m2capture::Magic && !tagged);
#endif
    tagged = true;
    fprintf(events,"bind,%u\n",micros());
    return result;
}

m2page::Reply page(Bin request) {
    const auto answer = m2page::read(request);
    ++pages;
    assert(m2page::get(request.data()+20) == pages);
    fprintf(events,"page,%u,%u\n",micros(),pages);
    return answer;
}

// No actuation. A taken DISARM is observed at the sample check. The source
// of the previous command is checked first, even when a replacement arrived.
void freeze() {
#ifdef M2_SHARE_TAIL
    if (lastWaitUs) fprintf(events,"last_wait_calls,%u\n",lastWaitCalls);
#endif
    m2rt::recording=false;
    atomic_set(&linkFrozen,1);
    atomic_set(&detailFrozen,1);
    frozen=true;
    auto* raw=fopen(snapshotPath,"wx");
    assert(raw && atomic_get(&consumeLog.sealed));
    unsigned end=m2capture::Offset+m2capture::Width;
#if INCIDENT
    end += m2incident::Header + m2incident::Width*incident.count;
#endif
    for(unsigned i=135;i<end;++i) {
        const uint32_t word=readCapture(i);
        assert(fwrite(&word,4,1,raw)==1);
    }
    assert(!fclose(raw));
#ifdef M2_SEGMENTS
    // Simulated startup bytes are distinct from the host trial tag.
    auto* gates=fopen((std::string(snapshotPath)+".segments").c_str(),"wx");
    assert(gates);
    const auto* tag=m2boot::id;
    for(unsigned i=0;i<m2gates::Header+gateLog.count*m2gates::Width;++i) {
        auto word=gateLog.read(i,windowLog,tag);
        assert(fwrite(&word,4,1,gates)==1);
    }
    assert(!fclose(gates));
    auto* identity=fopen((std::string(snapshotPath)+".link").c_str(),"wx");
    assert(identity);
    for(unsigned i=0;i<m2identity::Words;++i){
        auto word=m2identity::log().read(i,tag);
        assert(fwrite(&word,4,1,identity)==1);
    }
    assert(!fclose(identity));
#endif
}

bool finishTick(uint32_t, uint32_t, uint32_t, bool, uint32_t, uint32_t, bool);
#if INCIDENT
uint32_t observedTake;
#endif
bool tick(uint32_t index) {
    const uint32_t start=micros();
    const bool imuFresh=true, needsBefore=false, imuNeedsDisarm=false;
    static bool haveCommand=false;
    static uint32_t acceptedSeq=0, lastCommandUs=0;
    uint32_t seq=index-1; // The sketch increments seq after taking the command.
#ifdef M2_TRACE_DECODE
    decodeTrace::note(decodeTrace::BeforeTake,index,Bridge.getLinkTransport()->link.available(),m2rt::pendingCount);
#endif
    #include "take.inc"
#ifdef M2_TRACE_DECODE
    decodeTrace::note(decodeTrace::AfterTake,index,receivedBatch,got?acceptedSeq:0);
#endif
#if INCIDENT
    observedTake = pickedUs;
#endif
    return finishTick(index, start, receivedBatch, got, acceptedSeq, lastCommandUs, haveCommand);
}

bool finishTick(uint32_t seq, uint32_t take, uint32_t batch, bool got,
                uint32_t acceptedSeq, uint32_t lastCommandUs, bool haveCommand) {
    if (got && !latest.sourceUs) {
        fprintf(events,"stop,%u,%u,%u\n",take,latest.seq,batch);
        return false;
    }
    const bool online = bridgeSessionReady();
    const uint32_t sample = micros(), dt = lastSample ? sample-lastSample : TICK_US;
    lastSample = sample;
    const uint32_t check = micros();
    if (sampling && seq>=3000 && !frozen) {
        m2rt::sample(batch,seq,got?acceptedSeq:0,got);
        m2rt::recording=true;
    }
    const bool closing=durationSec && !frozen && probe.begun &&
        check-probe.m[m2link::Started]>=durationSec*1000000u;
    if (sampling && seq>=3000 && (!durationSec || !frozen)) {
        // The accelerated wire sequence jumps over the unused middle of the run.
        // Count actual observations here and map the first fault back below.
#if INCIDENT
        if (!frozen) {
            // No servo bus in this fixture. The two identical stamps are a
            // placeholder, never a measurement of physical DISARM or UART time.
            incident.push({seq,take,observedTake,sample,sample,sample,check,
                           batch,got?acceptedSeq:0,got?latest.sourceUs:0,got?latestCommandRxUs:0,
                           probe.command,probe.source,probe.adopted,
                           (probe.seen ? 1u:0u)|(got ? 2u:0u)|(online ? 4u:0u),
                           uint32_t(registeredSession),uint32_t(bridgeReconnects),0},durationSec ? closing : seq==3063);
            linkProbe.m[m2link::LastSeq]=seq;
        }
#endif
        probe.sample({3000u+probe.m[m2link::Ticks],check,sample,sample,dt,check-take,true,online,false,got,
                      latest.seq,latest.sourceUs,latestCommandRxUs,0,0,0,invalidCommands});
    }
    fprintf(events,"tick,%u,%u,%u,%u,%u,%u,%u,%d,%d\n",take,seq,sample,check,batch,
            got?latest.seq:0,got?latest.sourceUs:0,int(online),int(sampling && seq>=3000 && (!durationSec || !frozen)));
    if (closing) {
        if (durationSec==1800) assert(probe.sealed);
        // Match rt02: include the closing take, exclude its outbound reports.
        freeze();
        fprintf(events,"seal,%u,%u,%u,%u,%u\n",seq,check,probe.m[m2link::Elapsed],
            probe.m[m2link::Ticks],unsigned(probe.sealed));
        assert(!fflush(events));
    }
    if (!online) return true;
    StatePacket state{};
    memcpy(state.magic,"DQS2",4);
    state.version=2; state.flags=0xe1; state.servoMask=0x7fff;
    if (shadow) state.acc[2]=-16384;
    if (sensorReplay && seq>=3000 && seq<=3063) {
        static_assert(sizeof(state.acc)+sizeof(state.gyro)+sizeof(state.angle)==72);
        memcpy(state.acc,sensors[seq-3000],sizeof(state.acc));
        memcpy(state.gyro,sensors[seq-3000]+6,sizeof(state.gyro));
        memcpy(state.angle,sensors[seq-3000]+12,sizeof(state.angle));
    }
    state.seq=seq; state.sampleUs=state.imuUs=sample;
    state.commandSeq=acceptedSeq; state.commandAgeUs=haveCommand?take-lastCommandUs:UINT32_MAX;
    state.periodUs=dt;
    if (seq==triggerSeq) {
        const auto t=micros();
        if(serviceDelay)resumeService=t+serviceDelay;
        if(triggerFd>=0)assert(write(triggerFd,"P",1)==1);
        fprintf(events,"trigger,%u,%u,%u\n",t,seq,resumeService);
    }
    report(state);
    return true;
}
} // namespace

int main(int argc,char** argv) {
    snapshotPath=argv[3];
    unsigned dispatchLead=0;
    if (const char *lead=std::getenv("M2_PRIVATE_DISPATCH_LEAD")) {
        assert(!strcmp(lead,"0") || !strcmp(lead,"1") || !strcmp(lead,"12"));
        dispatchLead=std::stoi(lead);
    }
    if (const char *slot=std::getenv("M2_PRIVATE_DIAGNOSTIC_SLOT"); slot && *slot) {
        assert(!strcmp(slot,"150") || !strcmp(slot,"151") || !strcmp(slot,"152") || !strcmp(slot,"154"));
        diagnosticSlot=std::stoi(slot);
        if (const char *count = std::getenv("M2_PRIVATE_PAUSE_REPORT")) {
            pauseReport = std::stoi(count);
            assert(pauseReport == 149 || pauseReport == 150 || pauseReport == 153 || pauseReport == 154);
        }
    }
#ifdef M2_SEGMENTS
    auto path=std::string(snapshotPath);
    auto* seed=fopen((path.substr(0,path.rfind('/')+1)+"startup.bin").c_str(),"rb");
    uint8_t pair[32];
    assert(seed && fread(pair,1,sizeof pair,seed)==sizeof pair && fgetc(seed)==EOF);
    assert(!fclose(seed));
    m2boot::publish(0,pair);
    assert(atomic_get(&m2boot::ready));
#endif
    if(argc>=10 && !strcmp(argv[argc-4],"--gap-trace")){
        gaps.start(std::stoi(argv[argc-3]),argv[argc-2],argv[argc-1]);
        argc-=4;
    }
    if(argc>=10 && !strcmp(argv[argc-5],"--ingress")) {
        ingress=fopen(argv[argc-4],"wx");
        assert(ingress);
        afterDelay=std::stoul(argv[argc-3]);
        writeDelay=std::stoul(argv[argc-2]);
        flushMain=std::stoul(argv[argc-1])==1;
        assert(afterDelay<=150 && writeDelay<=150 && !(afterDelay && writeDelay));
        argc-=5;
    }
    if (argc==12) {
        assert(!strcmp(argv[10],"--sustain"));
        durationSec=std::stoul(argv[11]);
        assert(durationSec>=1 && durationSec<=1800);
        argc-=2;
    }
    if (argc==11) {
        auto *file=fopen(argv[--argc],"rb");
        assert(file && fread(sensors,1,sizeof(sensors),file)==sizeof(sensors));
        assert(fgetc(file)==EOF && !ferror(file) && !fclose(file));
        sensorReplay=true;
    }
    if (argc==6 || argc==10) {
        assert(!strcmp(argv[--argc],"shadow"));
        shadow=true;
    }
    assert(argc==5 || argc==9);
    if(argc==9){
        stateMethod=argv[5];
        assert(!strcmp(stateMethod,"duck_state") || !strcmp(stateMethod,"dqs"));
        triggerSeq=std::stoul(argv[6]);
        const auto delay=std::stoul(argv[7]);
        triggerFd=std::stoi(argv[8]);
        assert(triggerSeq>=3004 && triggerSeq<=3042 && delay<=150 &&
               (triggerFd==-1 || (triggerFd>=3 && !delay)));
        serviceDelay=delay*1000;
#ifdef M2_ACK_TRACE
        auto* flag=std::getenv("M2_PRIVATE_RX_ONLY");
        deferRead=flag && !strcmp(flag,"1");
#endif
    }
    const unsigned rate = std::stoul(argv[1]), gate = std::stoul(argv[2]);
    events=fopen(argv[4],"wx");
    assert(events);
#ifdef M2_ACK_TRACE
    if(deferRead)fprintf(events,"rx_only,%u\n",serviceDelay);
#endif
    if(ingress) fprintf(ingress,"ingress,%d,%u,%u,%llu\n",int(flushMain),afterDelay,writeDelay,monoNs());
    advance=[](){
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
        pump();
    };
    assert(Bridge.begin(2000000,BridgeProtocol::Reliable));
    assert(Bridge.installLocal(names[0],onCommand));
    assert(Bridge.installLocal(names[1],[](){return true;}));
    assert(Bridge.installLocal(names[2],readCapture));
    assert(Bridge.installLocal(names[3],bind));
    assert(Bridge.installLocal(names[4],page));
    for(size_t i=5;i<9;i++) assert(Bridge.installLocal(names[i],[](){return true;}));
    assert(Bridge.startRoutes(publishRoutes));
    auto& link=Bridge.getLinkTransport()->link;
#ifdef M2_SHARE_TAIL
    if (const char* us=std::getenv("M2_PRIVATE_LAST_WAIT"); us && strcmp(us,"0")) {
        assert(!strcmp(us,"1000") || !strcmp(us,"400"));
        lastWaitUs=std::stoi(us);
        fprintf(events,"last_wait,%u\n",lastWaitUs);
    }
    if (const char* policy=std::getenv("M2_PRIVATE_PAIR_POLICY"); policy && *policy) {
        assert(!strcmp(policy,"original") || !strcmp(policy,"split"));
        pairTrial=true;
        link.splitPair=!strcmp(policy,"split");
        fprintf(events,"pair_policy,%d\n",int(link.splitPair));
    }
    const char* openTail=std::getenv("M2_PRIVATE_OPEN_TAIL");
    if (openTail && !strcmp(openTail,"0")) {
        link.allowOpenTail=false;
        fprintf(events,"no_open_tail,1\n");
    }
    const char* full=std::getenv("M2_PRIVATE_FULL_TAIL");
    if (full && !strcmp(full,"1")) {
        link.allowFullTail=true;
        fprintf(events,"full_tail,1\n");
    }
#endif
    while(!bridgeSessionReady() || link.baudRate()!=rate) Bridge.update();
    fprintf(stderr,"READY %u %u\n",micros(),rate);
    pollfd start{int(gate),POLLIN,0};
    const char* order=std::getenv("M2_PRIVATE_PICK_ORDER");
    const bool inspect=order && *order, early=inspect && !strcmp(order,"early");
    assert(!inspect || early || !strcmp(order,"original"));
    uint32_t seq=0;
    for (;;) {
        pump();
        if (Bridge.cycle.state==m2route::Cycle::Ready && lastCycle!=Bridge.cycle.since) {
            lastCycle=Bridge.cycle.since;
            fprintf(events,"registered,%u,%u,%d\n",micros(),lastCycle,bridgeReconnects);
        }
        if (!nextTick && poll(&start,1,0)>0) {
            char c;
            assert(read(gate,&c,1)==1 && c=='G');
            nextTick=micros();
        }
        if (nextTick && micros()>=nextTick) {
            while(micros()-nextTick>=TICK_US) {++missed; nextTick+=TICK_US;}
            nextTick+=TICK_US;
            if (!sampling && tagged && poll(&start,1,0)>0) {
                char c;
                assert(read(gate,&c,1)==1 && c=='S');
                sampling=true;
                if (!durationSec) {
                    if (dispatchLead) fprintf(events,"dispatch_lead,%u,%u\n",dispatchLead,seq);
                    seq=2998-dispatchLead;
                }
            }
            if (!durationSec && sampling && !frozen && seq==3063) {
                // End the 64-tick instrumented window, skip the rest of the
                // 30-minute idle run. Continue actual traffic throughout readout.
                freeze();
                seq=183349;
            }
            // Private cooperative fixture only. One non-repeated update
            // for the isolated fixed-size DISARM notification. Do not
            // replace a pending command or change the control deadline.
            if(inspect && sampling && seq>=2999 && seq<3063) {
                const auto at=micros();
                const auto bytes=link.available();
                const unsigned pending=m2rt::pendingCount;
                const bool attempt=early && bytes==98 && !pending;
                if(attempt) Bridge.update();
                const auto end=micros();
                const unsigned ready=m2rt::pendingCount;
                if (!tick(++seq)) break;
                fprintf(events,"pick_order,%u,%u,%zu,%u,%d,%u,%u\n",
                        seq,at,bytes,pending,int(attempt),end,ready);
            } else if (!tick(++seq)) break;
        }
        Bridge.update();
    }
    using namespace m2link;
    auto* m=probe.m;
    fprintf(events,"summary,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u\n",
            pages,missed,m[Ticks],m[Packets],m[MaxSource],m[MaxAdopted],m[SourceExpired],
            m[InvalidSource],m[SequenceErrors],m[Faults],m[FirstTick]+(!durationSec && m[FirstTick]>=3064 ? 183350-3064 : 0),m[FirstBits],
            link.stats().rxErrors,link.stats().retransmits,Bridge.pendingReply.expired,
            link.baudRate(),m[MaxPeriod]);
    if(ingress) assert(!fclose(ingress));
    gaps.finish();
#ifdef M2_TRACE_DECODE
    auto* reads=fopen((std::string(argv[4])+".decode").c_str(),"wx");
    assert(reads);
    decodeTrace::dump(reads);
    assert(!fclose(reads));
#endif
    assert(!fclose(events));
#ifdef M2_ACK_TRACE
    auto* ackLog=fopen((std::string(argv[4])+".ack").c_str(),"wx");
    assert(ackLog);
    seriallink::dumpAcks(ackLog);
    assert(!ferror(ackLog) && !fclose(ackLog));
#endif
#ifdef M2_RETRY_TRACE
    assert(m2retry::save(argv[4]));
#endif
    delete Bridge.server;
    delete Bridge.client;
    delete Bridge.getLinkTransport();
}
