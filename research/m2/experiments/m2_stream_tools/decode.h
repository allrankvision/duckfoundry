// Disposable single-threaded DISARM simulator. No logging I/O on the measured path.
namespace decodeTrace {
struct Record { unsigned kind, at, a, b, c; };
static Record rows[16384];
static unsigned count;
enum Kind { Ready=1, Decode, Callback, BeforeTake, AfterTake };
static unsigned readAt;
static void note(Kind kind,unsigned a,unsigned b,unsigned c) {
    assert(count < sizeof(rows)/sizeof(rows[0]));
    rows[count++]={unsigned(kind),micros(),a,b,c};
}
static void dump(FILE* out) {
    for(unsigned i=0;i<count;++i){
        const auto& r=rows[i];
        fprintf(out,"decode,%u,%u,%u,%u,%u,%u\n",i,r.kind,r.at,r.a,r.b,r.c);
    }
}
}
namespace seriallink {
void traceIncoming(const uint8_t* bytes, size_t available) {
    static const uint8_t prefix[]="\x93\x02\xac" "duck_command" "\x91\xc4\x50" "DQC1";
    static_assert(sizeof(prefix)-1==22);
    assert(!memcmp(bytes,prefix,sizeof(prefix)-1));
    unsigned cmd;
    memcpy(&cmd,bytes+22,4);
    decodeTrace::note(decodeTrace::Ready,cmd,available,decodeTrace::readAt);
}
}
