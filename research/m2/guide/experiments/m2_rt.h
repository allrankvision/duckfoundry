// DISARM-only link bench. Each writer owns disjoint words. Freeze before reading.
// 0..7 are control words, 8..12 are transport words. Rows 13..77 = 13 x 5.
// Up to 12 first failures on the main channel, then 4 final rejects on any channel.
namespace m2rt {
constexpr uint32_t Magic=0x4d325131u, Words=142, Row=13, Cells=5;
static uint32_t m[Words]={};
static uint32_t pendingCount=0;  // commandMu only
static bool recording=false;    // report task only
static uint32_t nextEvent=0, nextLoss=0;
inline void sample(uint32_t batch, uint32_t seq, uint32_t cmd, bool got) {
  m[0]=Magic;
  m[1]+=batch;
  if(got) ++m[2];
  if(batch>1) {
    m[3]+=batch-1;
    if(!m[4]) {m[4]=seq; m[5]=cmd; m[6]=batch;}
  }
  if((batch!=0)!=got) ++m[7];
}
inline bool retry(uint8_t reason, bool primary, unsigned attempts, uint32_t elapsed,
                  bool newer, bool same) {
  if(newer || !same || reason<1 || reason>3) return false;
  return primary ? attempts<4 && elapsed<3400 : reason==3 && attempts<3 && elapsed<2700;
}
inline void report(uint32_t seq, unsigned ch, unsigned tries, bool ok, uint8_t first,
                   uint8_t last, uint32_t firstRoom, uint32_t lastRoom, uint32_t bytes,
                   uint32_t geometry, uint32_t cost) {
  if(!recording || ch>=13) return;
  if(geometry) {
    if(!m[8]) m[8]=geometry;
    if(m[8]!=geometry) ++m[9];
  }
  if(cost>m[10]) m[10]=cost;
  uint32_t *r=m+Row+Cells*ch;
  ++r[0];r[1]+=ok;r[2]+=(tries-1);r[3]+=(first==3);r[4]+=(tries>1 && ok);
  auto log=[&](unsigned i) {
    uint32_t *p=m+78+i*4;
    p[0]=seq;
    p[1]=ch|(tries<<8)|(uint32_t(first)<<16)|(uint32_t(last)<<24);
    p[2]=firstRoom|(lastRoom<<16);p[3]=bytes|(cost<<16);
  };
  if(!ch && first) {++m[11]; if(nextEvent<12)log(nextEvent++);}
  if(!ok) {++m[12]; if(nextLoss<4)log(12+nextLoss++);}
}
}
