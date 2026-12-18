// One fixed-duration, read-only observation. Publish only after freezing all counters.
static m2local::Entry localEntry;
static atomic_t localDone = ATOMIC_INIT(0);
static uint32_t localWords[22] = {};
static uint32_t readLocalResult(uint32_t i) {
  if(i>=22 || !atomic_get(&localDone))return 0;
  return localWords[i];
}
static void localObserve(const StatePacket& s,bool healthy,const VoltagePacket& voltage){
  using namespace m2local;
  if(s.seq<3000 || atomic_get(&localDone))return;
  auto& m=localWords;
  uint32_t begin=micros();
  Frame f{};
  f.sample=s.sampleUs; f.imu=s.imuUs; f.seq=s.seq;
  memcpy(f.acc,s.acc,sizeof f.acc);memcpy(f.gyro,s.gyro,sizeof f.gyro);
  memcpy(f.q,s.angle,sizeof f.q);
  for(int i=0;i<15;++i)
    if(voltage.deciV[i]<75 || voltage.deciV[i]>86)healthy=false;
  f.healthy=healthy && s.flags==0xe1 && s.servoMask==32767;
  localEntry.sample(f);
  uint32_t now=micros();
  State decision=localEntry.finish(now);
  ++m[1]; ++m[2+decision];
  uint32_t elapsed=now-begin;
  m[8]+=elapsed;
  if(elapsed>m[9])m[9]=elapsed;
  if(now-s.imuUs>m[10])m[10]=now-s.imuUs;
  if(s.periodUs>m[11])m[11]=s.periodUs;
  if(now-s.imuUs>20000)++m[12];
  if(!f.healthy)++m[13];
  if(localEntry.error && !m[14]){ m[14]=s.seq; m[15]=localEntry.error; }
  if(m[1]==1){m[16]=s.seq; m[17]=s.overruns; m[18]=s.reportDrops;}
  if(m[1]==6000){
    m[0]=0x4d320001; m[17]=s.overruns-m[17]; m[18]=s.reportDrops-m[18];
    m[19]=s.seq;
    m[20]=uint32_t(localEntry.feet.tilt[0]*1000.f+.5f);
    m[21]=uint32_t(localEntry.feet.tilt[1]*1000.f+.5f);
    atomic_set(&localDone,1);
  }
}
