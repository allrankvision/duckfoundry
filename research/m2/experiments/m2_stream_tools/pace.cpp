// Steady-state full duplex. fd0 = Go socketpair, fd1 = MCU socketpair.
#include <algorithm>
#include <array>
#include <chrono>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
#include <ctime>
#include <fcntl.h>
#include <sys/event.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "frame.h"
#include "gaps.h"
using namespace std;
using ns=long long;
static auto start=chrono::steady_clock::now();
static ns now(){return chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now()-start).count();}
static volatile sig_atomic_t stopped=0;
static void stop(int){stopped=1;}
static constexpr size_t cap=8192;
// Reassemble only bytes actually written to the other socket. The two time
// intervals use the same monotonic clock. Never write payloads to the log.
static bool observe=false, ingress=false;
static m2gap::Tape gaps;
static int holdRead=0;
static ns monoNs(){
    timespec t{};
    if(clock_gettime(CLOCK_MONOTONIC,&t))abort();
    return 1000000000LL*t.tv_sec+t.tv_nsec;
}
struct Frames {
    array<uint8_t,seriallink::maxEncodedFrameSize(256)> encoded{};
    size_t len=0;
    ns firstIn=0,firstOut=0;
    bool byte(const char* direction,uint8_t value,ns arrival,ns before,ns after,size_t pos,bool upstream){
        if(!len){firstIn=arrival;firstOut=before;}
        if(value){
            if(len==encoded.size())return false;
            encoded[len++]=value;
            return true;
        }
        if(!len){
            // Link::emit can insert a leading zero while changing rates.
            if(ingress && upstream)fprintf(stderr,"delimiter,%zu\n",pos);
            return true;
        }
        uint8_t raw[seriallink::rawFrameSize(256)];
        seriallink::Frame frame{};
        if(seriallink::decodeFrame(encoded.data(),len,raw,sizeof raw,frame)!=seriallink::DecodeResult::Ok)
            return false;
        if(ingress && upstream)
            fprintf(stderr,"slice,%zu,%zu\n",pos-len,len+1);
        if(gaps.file && upstream)gaps.frame(pos-len,pos+1);
        fprintf(stderr,"wire,%s,%lld,%lld,%lld,%lld,%u,%u,%u,%u,%zu\n",
                direction,firstIn,arrival,firstOut,after,unsigned(frame.type),
                unsigned(frame.seq),unsigned(frame.ack),unsigned(frame.wnd),frame.len);
#ifdef M2_ACK_TRACE
        // Only connection parameters from CRC-checked handshake frames.
        // Never record application data. Direction names the receiver.
        if(frame.type==seriallink::FrameType::Syn || frame.type==seriallink::FrameType::SynAck){
            seriallink::SynParams p{};
            if(!seriallink::parseSyn(frame.payload,frame.len,frame.type==seriallink::FrameType::SynAck,p))
                return false;
            fprintf(stderr,"hello,%s,%u,%u,%u,%u,%u,%u\n",direction,unsigned(frame.type),
                    unsigned(p.nonce),unsigned(p.echo),unsigned(p.maxPayload),unsigned(p.window),unsigned(p.baudRates));
        }
        if(!upstream && (unsigned(frame.type)==1 || unsigned(frame.type)==2))
            fprintf(stderr,"endbyte,%lld,%lld\n",before,after);
#endif
        len=0;
        return true;
    }
};
struct Flow{
    Frames frames;
    int src,dst;
    ns pause,end,step;
    const char* name;
    array<unsigned char,cap> bytes{};
    array<ns,cap> arrived{},ideal{},due{};
    size_t readN=0,sent=0,peak=0,burst=0,limit;
    ns extra=0,residence=0,lastIdeal=0,lastDue=0;
    bool eof=false,shut=false;
    Flow(int fd,ns at,ns duration,int baud,const char* label):
      src(fd),dst(1-fd),pause(at*1000000),end((at+duration)*1000000),
      step((10000000000LL+baud-1)/baud),name(label),limit(max(1LL,200000/step)){}
    size_t count()const{return readN-sent;}
    // Freeze the wire clock during a requested output stall. No credit accrues.
    ns active(ns t)const{return t-clamp(t-pause,0LL,end-pause);}
    ns wall(ns t)const{return t>=pause?t+end-pause:t;}
    bool input(ns selectStart,ns awake){
        const bool watching=(ingress || gaps.file) && src==1;
        if(watching && holdRead){
            const ns t=monoNs();
            this_thread::sleep_for(chrono::milliseconds(holdRead));
            fprintf(stderr,"preread,%lld,%lld\n",t,monoNs());
            holdRead=0;
        }
        const ns begin=watching?monoNs():0;
        size_t i=readN%cap;
        ssize_t n=recv(src,bytes.data()+i,min(cap-i,cap-count()),0);
        if(n<0)return errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR;
        if(!n){eof=true;return true;}
        ns t=now();
        if(watching && gaps.file)
            gaps.put({m2gap::Receive,readN,size_t(n),m2gap::Word(selectStart),m2gap::Word(awake),
                      m2gap::Word(begin),m2gap::Word(monoNs()),m2gap::Word(t)});
        if(watching && ingress)
            fprintf(stderr,"ingress,%zu,%zd,%lld,%lld,%lld,%lld,%lld\n",
                    readN,n,selectStart,awake,begin,monoNs(),t);
        for(ssize_t j=0;j<n;++j){
            arrived[i+j]=t;
            ideal[i+j]=lastIdeal=max(lastIdeal,t)+step;
            due[i+j]=lastDue=max(lastDue,active(t))+step;
        }
        readN+=n;peak=max(peak,count());return true;
    }
    ns next()const{
        size_t goal=min(count(),limit);
        ns target=due[(sent+goal-1)%cap];
        if(target>=pause && due[sent%cap]<pause)target=due[sent%cap];
        return wall(target);
    }
    bool output(){
        ns t=now();
        if(t>=pause && t<end)return true;
        size_t i=sent%cap,n=0;
        while(n<limit && n<count() && i+n<cap && due[i+n]<=active(t))++n;
        if(!n)return true;
        ssize_t k=send(dst,bytes.data()+i,n,0);
        if(k<0)return errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR;
        if(!k)return false;
        ns done=now();
        if(observe)for(ssize_t j=0;j<k;++j)
            if(!frames.byte(name,bytes[i+j],arrived[i+j],t,done,sent+j,src==1))return false;
        extra=max(extra,done-ideal[i]);residence=max(residence,done-arrived[i]);
        sent+=k;burst=max(burst,size_t(k));
        return true;
    }
    void report()const{
        fprintf(stderr,"pace %s bytes=%zu read=%zu peak_queue_B=%zu max_extra_us=%.3f max_residence_us=%.3f max_send_B=%zu pending=%zu\n",name,sent,readN,peak,extra/1000.,residence/1000.,burst,count());
    }
};
int main(int argc,char** argv){
#ifdef M2_ACK_TRACE
    fprintf(stderr,"epoch,%lld\n",static_cast<long long>(chrono::duration_cast<chrono::nanoseconds>(start.time_since_epoch()).count()));
#endif
    if(argc>5 && string(argv[argc-4])=="--gap-trace"){
        gaps.start(stoi(argv[argc-3]),argv[argc-2],argv[argc-1]);
        argc-=4;
    }
    if(argc>1 && string(argv[argc-1])=="--ingress"){ingress=true;--argc;}
    if((argc==7||argc==10)&&string(argv[argc-1])=="trace"){observe=true;--argc;}
    if(((ingress||gaps.file)&&!observe)||(argc!=6&&argc!=9))return 2;
    int pulse=-1,flow=-1,hold=0;
    if(argc==9){
        pulse=atoi(argv[6]); flow=atoi(argv[7]); hold=atoi(argv[8]);
        if(pulse<3||pulse>=FD_SETSIZE||flow<0||flow>(ingress?2:1)||hold<1||hold>150)return 2;
    }
    long v[5];for(int i=0;i<5;++i){char* end=nullptr;v[i]=strtol(argv[i+1],&end,10);if(!*argv[i+1]||*end||v[i]<0||v[i]>86400000)return 2;}
    if(v[0]!=115200&&v[0]!=1000000&&v[0]!=2000000)return 2;
    signal(SIGPIPE,SIG_IGN);signal(SIGTERM,stop);signal(SIGINT,stop);
    for(int fd:{0,1}){
        sockaddr_un peer{};socklen_t n=sizeof peer;
        int kind=0;socklen_t len=sizeof kind;
        if(getpeername(fd,(sockaddr*)&peer,&n)||peer.sun_family!=AF_UNIX||
           getsockopt(fd,SOL_SOCKET,SO_TYPE,&kind,&len)||kind!=SOCK_STREAM||
           fcntl(fd,F_SETFL,fcntl(fd,F_GETFL)|O_NONBLOCK))return 2;
    }
    Flow f[2]={{0,v[1],v[2],int(v[0]),"to_cpp"},{1,v[3],v[4],int(v[0]),"to_go"}};
    int kq=kqueue();if(kq<0)return 2;
    for(int fd:{0,1}){
        struct kevent ev;
        EV_SET(&ev,fd,EVFILT_READ,EV_ADD|EV_CLEAR,0,0,nullptr);
        if(kevent(kq,&ev,1,nullptr,0,nullptr)<0)return 2;
    }
    ns deadline=0;int status=0;
    while(!stopped){
        ns t=now(),wake=t+50000000;
        fd_set rd,wr;FD_ZERO(&rd);FD_ZERO(&wr);
        if(pulse>=0)FD_SET(pulse,&rd);
        for(auto& a:f){
            if(a.eof&&!deadline)deadline=t+1500000000;
            if(a.eof&&!a.count()&&!a.shut){shutdown(a.dst,SHUT_WR);a.shut=true;}
            if(!a.eof&&a.count()<cap)FD_SET(a.src,&rd);
            if(a.count()){
                if(a.count()==cap&&!deadline){
                    struct kevent events[2];timespec zero{};
                    int n=kevent(kq,nullptr,0,events,2,&zero);
                    for(int i=0;i<n;i++)if(events[i].flags&(EV_EOF|EV_ERROR))deadline=t+1500000000;
                }
                if(t>=a.pause&&t<a.end)wake=min(wake,t+1000000);
                ns next=(t>=a.pause&&t<a.end)?a.end:a.next();
                if(next<=t)FD_SET(a.dst,&wr);
                else wake=min(wake,next);
            }
        }
        if(f[0].shut&&f[1].shut)break;
        if(deadline&&t>=deadline){status=3;break;}
        timeval timeout{0,int((wake-t+999)/1000)};
        const ns selectStart=ingress||gaps.file?monoNs():0;
        if(select(max(2,pulse+1),&rd,&wr,nullptr,&timeout)<0){if(errno==EINTR)continue;status=4;break;}
        const ns awake=ingress||gaps.file?monoNs():0;
        if(pulse>=0&&FD_ISSET(pulse,&rd)){
            char c;
            if(read(pulse,&c,1)!=1||c!='P'){status=5;break;}
            pulse=-1;
            if(flow==2)holdRead=hold;
            else {
                auto& a=f[flow];
                a.pause=now();a.end=a.pause+hold*1000000LL;
                fprintf(stderr,"wire_pause %s start_ns=%lld end_ns=%lld pending_B=%zu\n",a.name,a.pause,a.end,a.count());
            }
        }
        for(auto& a:f){
            if((FD_ISSET(a.dst,&wr)&&!a.output())||(FD_ISSET(a.src,&rd)&&!a.input(selectStart,awake))){status=4;break;}
        }
        if(status)break;
    }
    for(auto& a:f)a.report();
    fprintf(stderr,"pace rate=%ld elapsed_ms=%.3f status=%d\n",v[0],now()/1e6,status);
    gaps.finish();
    return status;
}
