// Included in the control task translation unit, after the bus and survey APIs.
// A boot accepts a single authenticated request. DISARM and link loss take
// precedence over all commands. There is no host-supplied joint target.
namespace duckbus {
using namespace m2local;
static Runtime runtime(holdOnlyBuild);
static bool begun=false,done=false,drive=false;
static unsigned phase=0,reason=0,readChannel=0,offChannel=15;
static uint32_t words[40]{},since=0,initialOverruns=0,initialWrites=0;
static uint16_t anchor[15]{}, preload[15]{};
static atomic_t report[40];
static uint32_t readResult(uint32_t i){
  return i<40?uint32_t(atomic_get(report+i)):0;
}
static void release(){
  setTorqueEnable(false);
  if(drive)offChannel=0;
  drive=false;
}
static void trip(unsigned why){
  if(!reason)reason=why;
  release();runtime.stop(reason);phase=8;
}
static bool torque(int i,bool on){
  uint8_t value=2;
  return readServoByte(MOTOR_IDS[i],ADDR_TORQUE,value,2) && value==unsigned(on);
}
static bool sameGoal(int i){
  uint8_t lo=0,hi=0;
  return readServoGains(MOTOR_IDS[i],lo,hi,ADDR_GOAL_POS,2) &&
         uint16_t(hostWord(lo,hi))==anchor[i];
}
static void output(const uint16_t* raw,uint32_t& writes){
  k_mutex_lock(&motorsMu,K_FOREVER);
  for(int i=0;i<15;++i){
    motors[i].desPos=raw[i];
    motors[i].desAngleDeg=(2047-int(raw[i]))*tick;
  }
  syncWriteGoalsFromDesPos();
  k_mutex_unlock(&motorsMu);
  Serial1.flush();++writes;
}
static void serviceGain(Transaction tx,uint32_t& writes){
  if(tx.op==Op::None)return;
  unsigned i=tx.channel;
  uint8_t id=MOTOR_IDS[i],kp=0,kd=0;
  bool off=!drive && torque(i,false);
  bool ok=off;
  if(ok && tx.op==Op::SetLive)ok=sameGoal(i);
  if(ok && (tx.op==Op::SetLive || tx.op==Op::RestoreAndRead)){
    uint8_t bytes[]={ADDR_TEMP_KP,tx.kp,tx.kd};
    scsWriteBuf(id,3,bytes,sizeof bytes,true);
    Serial1.flush();
    if(tx.op==Op::RestoreAndRead)k_sleep(K_USEC(350));
  }
  if(ok && tx.op!=Op::SetLive)ok=readServoGains(id,kp,kd,ADDR_TEMP_KP,2);
  if(ok && tx.op==Op::VerifyOff && i==14 && kp==5 && kd==10){
    for(int j=0;j<15;++j)preload[j]=anchor[j]=motors[j].fbPos;
    output(anchor,writes);
  }
  if(ok && tx.op==Op::ReadLive && i==13)ok=sameGoal(14);
  ok=ok && busShort==initialWrites;
  runtime.reply(micros(),tx.op,i,ok,off,kp,kd);
  if(!ok || (tx.op!=Op::SetLive && (kp!=tx.kp || kd!=tx.kd))){
    if(!words[15])words[15]=(unsigned(tx.op)<<24)|(i<<16)|(kp<<8)|kd;
    trip(54);
  }else if(tx.op==Op::RestoreAndRead)++words[11];
  else if(tx.op==Op::ReadLive)++words[10];
}
static bool pendingStop(){
  k_mutex_lock(&commandMu,K_FOREVER);
  bool stop=pending && latest.mode==DISARM;
  k_mutex_unlock(&commandMu);
  return stop || !bridgeSessionReady();
}
static void step(const StatePacket& s,bool valid,bool got,const CommandPacket& cmd,uint32_t& writes){
  const bool pulse=got && cmd.mode==POSTURE_CYCLE;
  const uint32_t begin=micros();
  if(!begun && pulse){
    begun=true;since=begin;initialOverruns=s.overruns;initialWrites=busShort;
    words[1]=s.seq;
  }
  if(!begun || done){release();return;}
  const Session& session=runtime.guard().session;
  // Reserve the entire cycle watchdog window plus unloading before arming.
  if(!holdOnlyBuild && session.phase==Idle && !drive && begin-since>=171000000u)trip(67);
  if(got && !pulse)trip(50);
  // Snapshot the same replies used by the guard. A later unloaded packet
  // must not overwrite the first failure or the minimum powered voltage.
  if(!reason){
    uint32_t faults=(!valid?1u:0u) | (!probeHealthy()?2u:0u) |
      (!bridgeSessionReady()?4u:0u) | (!(s.flags&1)?8u:0u) |
      ((s.flags&28)?16u:0u) | (s.servoMask!=32767?32u:0u) |
      (s.overruns!=initialOverruns?64u:0u) | (busShort!=initialWrites?128u:0u) |
      (begin-since>(holdOnlyBuild?9000000u:225000000u)?256u:0u);
    unsigned low=255,lowID=0,high=0,hot=0;
    for(unsigned i=0;i<15;++i){
      if(!(pairValid & (1u<<i))){faults|=512;continue;}
      unsigned v=survey.liveVoltage[i],temp=survey.liveTemp[i];
      if(v<low){low=v;lowID=MOTOR_IDS[i];}
      if(v>high)high=v;
      if(temp>hot)hot=temp;
      if(v<75)faults|=1024;
      if(v>86)faults|=2048;
      if(temp<5 || temp>=45)faults|=4096;
    }
    if(drive && pairValid==32767 && (!words[34] || low<words[32])){
      words[32]=low;words[33]=lowID;words[34]=s.seq;
    }
    if(faults){
      trip(51);
      words[35]=faults;words[36]=s.seq;words[37]=lowID;
      words[38]=low;words[39]=(hot<<8)|high;
    }
  }
  Frame f{};
  f.seq=s.seq; f.sample=s.sampleUs; f.imu=s.imuUs; f.healthy=!reason;
  memcpy(f.acc,s.acc,sizeof f.acc);memcpy(f.gyro,s.gyro,sizeof f.gyro);memcpy(f.q,s.angle,sizeof f.q);
  Intent intent{pulse?cmd.seq:0,pulse?cmd.sourceUs:0,pulse && cmd.target[1]==1.f,pulse && cmd.target[1]==2.f};
  // An unloaded joint can settle while configuring gains. Re-read any changed
  // goal with torque confirmed off, one per tick. Never add a tolerance to
  // the first powered goal or rebase the 11-tick drift limit.
  bool verified=true;
  if(!drive && !reason && runtime.prepared() && session.phase==Idle){
    for(int j=0;j<15;++j){
      uint16_t q=motors[j].fbPos;
      if(anchor[j]==q)continue;
      verified=false;
      if(q>4095 || abs(int(preload[j])-q)>11 || !torque(j,false)){trip(65);break;}
      writeSingleGoalRaw(MOTOR_IDS[j],q); Serial1.flush(); ++writes;
      k_sleep(K_USEC(350));
      anchor[j]=q;
      if(!sameGoal(j) || busShort!=initialWrites)trip(66);
      break;
    }
  }
  runtime.sample(f,micros(),drive,!reason,pulse?&intent:nullptr,verified);
  uint16_t raw[15]{};
  Transaction tx{};
  Action action=runtime.consume(micros(),drive,tx,raw);
  if(action==Action::Trip && !reason)trip(session.error?session.error:52);
  if(action==Action::CaptureHold || action==Action::Reference){
    bool first=action==Action::CaptureHold;
    if(first==drive || pendingStop())trip(53);
    for(int j=0;j<15 && !reason;++j){
      if(raw[j]>4095 || abs(int(raw[j])-motors[j].fbPos)*tick>4 ||
         ((first || holdOnlyBuild) && raw[j]!=anchor[j]))trip(55);
    }
    if(!reason && (!session.timely(micros()) || !runtime.watchdog(micros())))trip(56);
    if(!reason){
      output(raw,writes);
      if(busShort!=initialWrites || !session.timely(micros()) || pendingStop())trip(57);
      else if(first){
        setTorqueEnable(true);drive=true;readChannel=0;++words[6];
      }
      if(!reason && (!torque(readChannel,true) || busShort!=initialWrites))trip(58);
      if(!reason){
        readChannel=(readChannel+1)%15;
        ++words[7];
        if(first)words[16]=s.seq;
      }
    }
  }else{
    if(action==Action::Unload && drive){
      if(words[7]<15*words[6])trip(59);
      else {release();++words[8];words[17]=s.seq;}
    }else release();
    if(offChannel<15 && torque(offChannel,false)){
      ++offChannel;++words[9];
    }
    serviceGain(tx,writes);
  }
  if(runtime.fault() && !reason)trip(60);
  uint32_t age=micros()-s.imuUs;
  if(age>words[12])words[12]=age;
  if(drive && age>20000)trip(61);
  if(!reason){
    switch(session.phase){
      case Holding:phase=2;break;
      case Descending:phase=3;break;
      case Seated:phase=4;break;
      case Settling:case Releasing:phase=9;break;
      case Idle:case Starting:phase=7;break;
      default:phase=1;
    }
    if(session.completed==(holdOnlyBuild?1u:5u)){
      if(!runtime.clean() || drive || offChannel!=15 ||
          words[9]!=15*session.completed || words[11]!=14*session.completed ||
          words[10]!=words[11] || words[6]!=session.completed || words[8]!=words[6])trip(62);
      else {done=true;phase=5;}
    }
  }
  words[0]=buildTag;words[2]=s.seq;words[3]=phase;words[4]=reason;words[5]=session.completed;
  words[13]=session.error;words[14]=runtime.clean() && !drive && offChannel==15;
  words[18]=session.entry.result;words[19]=s.overruns-initialOverruns;words[20]=busShort-initialWrites;
  words[21]=session.cycle.checks;words[22]=writes;words[23]=session.phase;
  words[24]=session.entry.error;words[25]=pairValid;words[26]=s.servoMask;
  words[27]=uint32_t(survey.alarms);words[28]=survey.mismatch;
  words[29]=s.periodUs;words[30]=s.sampleUs-s.imuUs;
  if(micros()-begin>words[31])words[31]=micros()-begin;
  for(int j=0;j<40;++j)atomic_set(report+j,words[j]);
  if(reason && words[14])done=true;
}
} // namespace duckbus
