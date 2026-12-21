#pragma once
// One local producer per process. The host requests a retrospective snapshot
// after submitting a primary. No file I/O or allocation on the measured path.
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <unistd.h>

namespace m2gap {
using Word = unsigned long long;
constexpr unsigned Depth = 512, Limit = 128;
enum Kind { Enqueue=1, Poll, Write, Frame, Receive };
struct Row { Word kind, a, b, c, d, e, f, g; };
struct Snapshot {
    Word key, count;
    Row rows[Depth];
};
struct Tape {
    int fd=-1;
    FILE* file=nullptr;
    const char* tag=nullptr;
    Word count=0, requests=0, frames=0;
    Row ring[Depth]{};
    Snapshot *saved=nullptr;
    void start(int reader,const char *name,const char *identity){
        tag=identity;
        if(reader<3 || fcntl(reader,F_SETFL,O_NONBLOCK))std::abort();
        fd=reader;
        file=std::fopen(name,"wx");
        if(!file)std::abort();
        saved=new Snapshot[Limit]();
    }
    void sample(){
        for(;;){
            uint32_t key;
            auto n=read(fd,&key,sizeof key);
            if(n<0 && errno==EINTR)continue;
            if(n<0 && (errno==EAGAIN || errno==EWOULDBLOCK))return;
            if(n!=sizeof key)std::abort();
            if(requests++ >= Limit)continue;
            auto& s=saved[requests-1];
            s.key=key;
            s.count=count;
            for(Word i=count>Depth?count-Depth:0;i<count;++i)
                s.rows[i%Depth]=ring[i%Depth];
        }
    }
    void put(Row r){
        ring[count++%Depth]=r;
        if(!(count%32))sample();
    }
    void frame(Word first, Word end){
        put({Frame, ++frames, first, end,0,0,0,0});
    }
    void finish(){
        if(fd<0)return;
        sample();
        const Word kept=requests>Limit?Limit:requests;
        std::fprintf(file,"M2G1,%s,%u,%u,%llu,%llu,%llu,%llu\n",
                     tag,Depth,Limit,requests,kept,count,frames);
        for(Word j=0;j<kept;++j){
            const auto& s=saved[j];
            const Word first=s.count>Depth?s.count-Depth:0;
            std::fprintf(file,"hit,%llu,%llu,%llu\n",s.key,first,s.count);
            for(Word i=first;i<s.count;++i){
                const auto& r=s.rows[i%Depth];
                std::fprintf(file,"%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu\n",
                  r.kind,r.a,r.b,r.c,r.d,r.e,r.f,r.g);
            }
        }
        if(std::ferror(file)||std::fclose(file))std::abort();
        delete[] saved;
        close(fd);
    }
};
}
