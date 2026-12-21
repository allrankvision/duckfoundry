// Real native ring with deterministic records and requests at wrap, end and overflow.
#include "m2_stream_tools/gaps.h"
#include <cassert>
#include <cstring>

int main(int argc, char** argv) {
    assert(argc == 3);
    int fds[2];
    assert(!pipe(fds));
    m2gap::Tape tape;
    tape.start(fds[0],argv[1],"native");
    const auto ask=[&](uint32_t seq) {
        assert(write(fds[1],&seq,sizeof seq)==sizeof seq);
    };
    for(unsigned i=1;i<=585;++i) {
        if(i==512) ask(3008);
        if(i==526) ask(3010);
        if(i==527) ask(3013);
        if(i%2) tape.frame(i,i+1);
        else tape.put({m2gap::Enqueue,i,i*10,i*2,0,0,0,0});
    }
    // These last requests are only visible to finish().
    const unsigned n=std::strcmp(argv[2],"overflow")==0?m2gap::Limit:1;
    for(unsigned i=0;i<n;++i) ask(3100+i);
    tape.finish();
    close(fds[1]);
}
