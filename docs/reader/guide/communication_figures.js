// Timing examples use one clock per interval. Diagram positions in event flows
// convey ordering only. The 75 ms check concerns the feedback used by a command.
register("1.1","哪一段反馈需要在本机闭环？","UNO Q 起坐实验版 · 数据流示意 · 2026-12-18",[
  ["控制分工",s=>{
    const {w,small,ink,muted,blue,green,orange,box,txt,arrow,line,dot}=s;
    s.height(243);
    const a=w*.2,b=w*.8;
    txt(a,20,"板载 Linux",ink,"middle",14,600);
    txt(b,20,"MCU",green,"middle",14,600);
    line(w/2,40,w/2,225,s.rule,1,"3 4");
    txt(a,50,"限时动作意图",blue);
    arrow(a+14,67,b-14,67,blue);
    dot(b,67,4,blue);
    box(w*.54,89,w*.455,120,green,9,.08);
    txt(b,111,"本地反馈",green);
    txt(b,181,"关节目标",green);
    arrow(b+24,130,b+24,159,green);arrow(b-24,159,b-24,130,green);
    txt(b,145,"10 ms",ink,"middle",11,600);
    txt(a,125,"任务管理",ink);
    arrow(w*.53,168,a+4,168,orange);
    txt(a,192,"状态回传",orange);
    txt(w/2,227,"控制周期与主机消息独立",muted,"middle",12);
  },"MCU 每 10 ms 用本地反馈计算关节目标。换到 RK3566 后，仍需验证执行端在满载时的延迟和独立停机能力。"]
]);

register("1.2","主状态变了，IMU 快照也换了吗？","卸力实测与起坐回放 · 2026-12-21",[
  ["采样时序",s=>{
    const {w,small,txt,box,arrow,dot,line,blue,orange,muted}=s;
    s.height(232);
    const p=w/3,x=i=>(i+.5)*p,f=small?11:13;
    txt(0,18,"控制拍",muted,"start",12);arrow(55,18,w-6,18,muted);
    box(2,40,p*2-4,114,orange,8,.075);
    [[3409,1.052],[3410,11.050],[3411,.973]].forEach(([id,age],i)=>{
      const c=i===1?orange:blue;
      txt(x(i),61,"帧 "+id,c,"middle",f,600);
      dot(x(i),84,4,c);
      txt(x(i),136,i===1?"复用 A":i===0?"快照 A":"新快照",c,"middle",f,500);
      txt(x(i),206,age.toFixed(3)+" ms",c,"middle",f,600);
    });
    arrow(x(0),92,x(0),115,blue);arrow(x(0)+7,88,x(1)-6,116,orange);
    arrow(x(2),92,x(2),115,blue);
    line(0,164,w,164);
    txt(0,180,"主状态采样时的 IMU 年龄",muted,"start",12);
  },"相邻两帧都引用 MCU 时间戳 36,443,094 µs。第 3410 帧的 IMU 样本已过去 11.050 ms，单看状态序号无法发现复用。时间戳来自读取完成，不能直接确定芯片内部转换时刻，见 4.1。"],
  ["两轮对照",s=>{
    s.height(179);
    s.txt(0,19,"每 30,000 拍内的重复对数",s.muted,"start",12);
    const values=[1375,1304,1315,1387,1314,1535],p=(s.w-44)/6;
    ["rt01","rt02"].forEach((name,i)=>{
      const y=81+i*58;
      s.txt(0,y,name,s.ink,"start",12,600);
      values.forEach((v,k)=>{
        const x=44+p*(k+.5);
        if(!i)s.txt(x,46,"段 "+(k+1),s.muted,"middle",11);
        s.box(x-p*.46,y-17,p*.92,34,i?s.orange:s.green,4,i?v/6800:.08);
        s.txt(x,y,i?v:0,s.ink,"middle",s.small?11:13,500);
      });
    });
  },"只统计帧号连续的相邻对。首轮 0 / 180,000，第二轮 8,230 / 179,998。末段有一次缺帧，剔除了跨缺口的比较。即使年龄低于 20 ms，接管首个带力样本仍须独立检查是否更新。"],
  ["哪些窗读到旧样本",s=>{
    const {w,txt,ink,muted,orange,blue,box}=s;
    s.height(192);
    txt(0,15,"rt02 · 1,799 个完整窗口",muted,"start",12);
    const k=w*1713/1799;
    box(0,41,k,17,orange,1,.83);
    box(k,41,w-k,17,blue,1,.83);
    txt(0,84,"窗内重复 1,713",orange,"start",12,600);
    txt(w,84,"无重复 86",blue,"end",12,600);
    s.line(0,110,w,110,s.rule);
    txt(0,136,"153700–153799 帧 · 5 对重复",muted,"start",12);
    txt(0,164,"快照年龄 0.124–11.140 ms",ink,"start",13,600);
  },"按序号分成不重叠的 100 拍窗口。剔除缺第 157155 帧的一窗。这里计出现相邻重复时间戳的窗口数，不能解释为样本重复率。年龄按 MCU 主状态时刻减 IMU 读完时刻。"],
  ["回显不变时，IMU 还在更新吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(344);
    txt(0,16,"同号回显的 36 个间隔仅重复一次",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"整段",muted,"middle",11);txt(b,50,"同号段",muted,"middle",11);
    [["相邻间隔", "2003", "36"], ["重复次数", "140", "1"], ["回显起点", "9774 帧", "10786 帧"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"按 IMU 读完时间相同计数",muted,"start",11);
    txt(0,215,"状态与 IMU 读完时间差 · MCU 微秒",ink,"start",11);
    txt(0,239,"75 至 10952 · 中位 668",blue,"start",12,600);
    line(0,256,w,256,s.rule);
    txt(0,279,"启动分支回放 · 1794 对",ink,"start",12,600);
    txt(0,304,"下一拍给出参考",ink,"start",11);txt(w,304,"1656",blue,"end",12,600);
    txt(0,328,"重复读数触发故障 16",ink,"start",11);txt(w,328,"138",orange,"end",12,600);
  },"卸力旧数据，假设下一拍已上力。另计准备流程后，138 例中 39 例按预定拍启动，99 例到该拍尚未启动。退出见 3.2。另有 209 对未启动。不能估计真机故障率。2004 帧。跨两拍时只有 1722 / 2002 逐拍更新。同号段取 10786–10822。时间戳仍在更新，无法据此判断芯片内部转换时间。"],
  ["重复一拍会改变哪些动作",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(233);
    txt(0,16,"离线回放 · 单独替换一拍 IMU",ink,"start",12,600);
    [["首个带力拍","6 / 6 拒绝输出"],["保持期间","109 / 7472 改变目标"],["转入下降","2 次留在保持"],["下降期间","0 / 3604 改变目标"],["坐稳转卸力","6 / 6 仍给坐姿目标"]].forEach(([stage,result],i)=>{
      const y=48+i*31;
      txt(0,y,stage,ink,"start",11);
      txt(w,y,result,i===3?blue:orange,"end",11,600);
    });
    s.line(0,192,w,192,s.rule);
    txt(0,218,"只比较当拍，未测实际卸力要多等多久。",muted,"start",11);
  },"接管第一拍和坐稳转卸力都要求新样本。这里比较的是程序输出，未模拟后续运动。"],
  ["旧样本会让站稳提前达标吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(253);
    txt(0,15,"yaw02 · 角速度模（度 / 秒）",ink,"start",11,600);
    const y=v=>122-28*v;
    s.line(0,y(2),w,y(2),s.rule);
    txt(w,y(2)-6,"阈值 2",muted,"end",10);
    [0.69,2.90,0.64].forEach((v,i)=>{
      const x=w*(i+.5)/3,c=i===1?orange:blue;
      s.box(x-15,y(v),30,122-y(v),c,3,.8);
      txt(x,y(v)-8,v.toFixed(2),c,"middle",11,600);
      txt(x,139,String(8452+i),muted,"middle",11);
    });
    txt(0,161,"帧号 · 仅中间一拍越限",muted,"start",11);
    s.line(0,173,w,173,s.rule);
    txt(0,193,"原记录判满 10 秒",ink,"start",11);
    txt(w,193,"第 9454 帧",blue,"end",11,600);
    txt(0,216,"模拟复用上一拍",ink,"start",11);
    txt(w,216,"第 9360 帧",orange,"end",11,600);
    txt(0,240,"按 MCU 采样时刻，模拟判定提前 0.94 秒。",muted,"start",11);
  },"模拟把 8453 帧替换为上拍 IMU 后，控制器沿用之前的计时起点。独立复核要求每拍有新样本，仍到 9454 帧才满足。另有 454 个模拟分支在下一拍报错 23，均有间隔超过 20 毫秒。"],
  ["整毫秒会漏掉哪些间隔",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(311);
    txt(0,16,"历史七轮 · 静稳且每拍更新的最长时间",ink,"start",11,600);
    const x=66,scale=(w-x-64)/11;
    s.line(x+scale*10,44,x+scale*10,151,s.rule);
    txt(x+scale*10,35,"10 秒",muted,"middle",10);
    [["charge05",3.63],["charge11",2.73],["其余五轮",10.289994]].forEach(([name,n],i)=>{
      const y=63+i*36,c=i===2?blue:orange;
      txt(0,y,name,ink,"start",11);
      s.box(x,y-11,n*scale,12,c,3,.8);
      txt(w,y,i===2?"> 10 秒":n.toFixed(2)+" 秒",c,"end",11,600);
    });
    s.line(0,160,w,160,s.rule);
    txt(0,183,"charge05 第 4964 帧 · IMU 更新间隔",ink,"start",11);
    txt(0,207,"原始 20.242 毫秒，取整后相减为 20 毫秒。",muted,"start",11);
    s.line(0,224,w,224,s.rule);
    txt(0,247,"坐姿段连续更新 · 目标 3 秒",ink,"start",11,600);
    txt(0,271,"charge05 约 2.67 秒，charge11 约 2.02 秒",orange,"start",11);
    txt(0,296,"缺少连续观测不能证明机体失稳。",muted,"start",11);
  },"其余五轮按最短一轮画。两段有重复的旧记录分别出现 27、66 次间隔超过 20 毫秒但整毫秒仍通过的情况。未更改保护。"],
  ["刷新时间能定位计算瓶颈吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(328);
    txt(0,15,"yaw02 第 8453 帧 · MCU 微秒",ink,"start",11,600);
    txt(0,42,"IMU 读完",muted,"start",11);
    txt(w,42,"刷新返回",muted,"end",11);
    const x=w*5341/7141;
    s.box(0,52,x-1,16,blue,3,.8);
    s.box(x+1,52,w-x-1,16,orange,3,.8);
    txt(x/2,87,"到状态采样 5341",blue,"middle",11,600);
    txt((x+w)/2,87,"1800",orange,"middle",11,600);
    txt(0,117,"放大后段 · 两种模拟分配",ink,"start",11,600);
    [100,400].forEach((us,i)=>{
      const y=137+30*i;
      const left=w*.35,split=(w-left)*us/1800;
      txt(0,y+10,"计算 "+us,ink,"start",11);
      s.box(left,y,split,12,blue,2,.8);
      s.box(left+split+1,y,w-left-split-1,orange,2,.8);
    });
    txt(0,205,"余下时间含取用、取锁、写入和刷新。",muted,"start",11);
    txt(0,226,"两种都符合记录，实际计算耗时未知。",muted,"start",11);
    s.line(0,241,w,241,s.rule);
    txt(0,262,"卸力候选 · 可分开记录写入、刷新和取锁",ink,"start",11,600);
    txt(0,285,"模拟归档 · 早期冻结后仍留取拒发前后帧。",muted,"start",11);
    txt(0,308,"通知迟 7 拍留全，迟 8 拍已覆盖。",ink,"start",11);
  },"原始事件只给出总时长。两种模拟均能复现目标回显。刷新返回不能证明舵机收到目标。"],
  ["同一重力不同计数",s=>m2Comparison(s,"1 g 的原始计数",[["DQS2 v2 · ±2 g", "16,384", 1], ["DQS2 v3 · ±8 g", "4,096", 0.25]],"旧比例会把新版 1 g 算成 0.25 g"),
    "合成标准帧。18 对官方标准帧按版本换算一致，54 次参考解码通过。旧版 C++ 融合在 0.25 g 人造阶跃输入下连跑 100 拍未报错，重力方向未修正。成功返回无法排除量程错误。只覆盖官方单帧，未改变 M2 扩展协议，也未验证快照重复或头摆。"],
  ["量程进融合",s=>m2Comparison(s,"同为 +4096 计数 · 重力方向 X 分量",[["版本 2", "0", 0], ["版本 3", "0.997516", 0.997516]],"从负 Z 方向转为 X 轴输入 · 100 拍"),
    "历史回放与合成输入。原 MCU 融合代码在本机编译，分别按 16384 和 4096 计数每 g 换算。yaw01 的 4,277 帧按版本 2 回放与原结果一致。原轨迹重量化到版本 3 网格，状态无差异，单位重力向量差最大 0.000122。两组偏置各测 606 拍和 60 个无效输入，错版、比例冲突、饱和等触发锁停。相同整数在两个量程下可能产生不同方向估计。重量化只检验量化误差，未取得新版传感器数据。"],
  ["扩展帧与混版",s=>m2Comparison(s,"M2 扩展帧解码",[["版本 2 与原版一致", "4,277 帧", 1], ["异常输入均锁停", "586 例", 1]],"版本 3 为假设格式 · 未取得原始抓包"),
    "归档重建和合成输入。按 yaw01 归档重建 4,277 帧，解码结果与旧版相同，包括 144 次看门狗标志。未存字段按说明补值。另用 120 对合成输入覆盖 246、265、267 B 布局、10 种姿态阶段和 4 种膝部有效位。586 个畸形或混版样本均拒绝并锁停解码器。版本 3 仅为隔离候选。协议尚无实际 M2 扩展定义，不能据此上线或认定控制链已锁停。"],
  ["同一记录三种时序",s=>m2Comparison(s,"读任务提前 500 微秒后的重复对数",[["仅可见或补 300", "140 对", 1], ["补 1 微秒", "2 对", 0.014285714285714285]],"三种假设 · 另有成本和发布延迟"),
    "卸力存档与假设回放。静止实测 2004 帧，相邻重复 140 对。仅可见读完时刻、在长间隔内相对状态时刻补 1 或 300 微秒三组假设，都能重建原记录。模拟增加 70 微秒开销、晚 100 微秒发布、提前 150 微秒取样，再把读任务提前 500 微秒，2002 对中分别重复 140、2、140 对。另只增 320 微秒开销时，第一组第 10823 帧样本年龄达 20302 微秒。现有记录无法预测同步读取能消除多少重复。超过 20 ms 的反例是模拟结果。低通效果尚未验证。"],
  ["低通会改变静稳判断吗",s=>m2Comparison(s,"2°/秒门槛 · 超限帧数",[["原角速度", "229 帧", 1], ["软件低通后", "160 帧", 0.6986899563318777], ["原超限变为达标", "71 帧", 0.31004366812227074], ["原达标变为超限", "2 帧", 0.008733624454148471]],"六段共 7,472 帧 · 100 Hz 软件对照 · 非芯片实测"),
    "历史站立回放。在 100 Hz 记录上试用 24.2 Hz 一阶低通。yaw01 第 4660 帧从 2.107 降至 1.900°/秒。站立开始即替换角速度，yaw01 和 yaw02 第三轮分别在第 5387 和 13407 帧提前开始撤出平衡修正，此前各拍目标一致。静稳判断改变并不能证明机身更稳。这里只改陀螺仪输入，未模拟芯片内部采样或加速度滤波。"]
]);

function agePanel(s,delayed){
  const {w,small,txt,box,line,dot,blue,green,red,muted}=s;
  s.height(247);
  const x=t=>18+(w-36)*t/84,stop=delayed?80.003:70.018;
  txt(0,16,"MCU 相对时间（ms）",muted,"start",12);
  for(const t of [0,20,40,60,75,80]){
    if(t!==80 || !small)txt(x(t),42,t,t===75?red:muted,"middle",11);
    line(x(t),55,x(t),195,t===75?red:s.rule,t===75?1.6:1,"3 4");
  }
  txt(x(0),75,"依据 3404",blue,"start",12,600);
  box(x(0),91,x(stop)-x(0),13,blue,3,.82);
  if(delayed)box(x(75),91,x(stop)-x(75),13,red,2,1);
  dot(x(stop),97,4,delayed?red:blue);
  txt(x(71),121,delayed?"≥ 80.003 ms":"70.018 ms",delayed?red:blue,"end",13,600);
  txt(x(20.022),147,"指令 1400 已沿用",green,"start",12,500);
  box(x(20.022),161,x(stop)-x(20.022),12,green,3,.78);
  txt(x(71),189,delayed?"≥ 59.981 ms":"49.996 ms",green,"end",13,600);
  txt(w/2,224,delayed?"第 3412 拍 · 旧依据过期":"第 3411 拍 · 还剩 4.982 ms",delayed?red:green,"middle",small?13:15,600);
}
register("2.1","指令仍有效，依据为什么可能先过期？","实测时序重建、回放与离线联调 · 2026-12-21",[
  ["实测",s=>agePanel(s,false),"实际检查时，旧反馈比指令沿用时间早了约 20 ms。随后登记新指令 1401，实测没有过期。"],
  ["假设晚一拍",s=>agePanel(s,true),"只在回放中把 1401、1402 同时推迟一拍。即使顺序完整，先检查的旧反馈也会超过 75 ms。"],
  ["下行少采纳一次",s=>{
    const {w,small,txt,box,muted,red,orange}=s;
    s.height(270);
    txt(0,15,"假设回放 · MCU 旧依据年龄下界（ms）",muted,"start",12);
    const x=t=>65+(w-121)*(t-70)/25;
    [70,75,85,95].forEach(t=>txt(x(t),40,t,t===75?red:muted,"middle",11));
    const trials=[[1495,90.007],[1496,80.035],[2153,80.151],
                  [1400,89.944],[1401,80.003],[1402,80.053],[1641,79.999],[60004,79.916]];
    trials.forEach(([cmd,age],i)=>{
      const y=62+i*23+(i>=3?9:0),c=i<3?s.blue:orange;
      txt(0,y,cmd,c,"start",12,600);
      box(x(70),y-5,x(age)-x(70),10,c,2,.76);
      txt(w,y,age.toFixed(3),s.ink,"end",small?11:12,500);
    });
    s.line(x(75),50,x(75),239,red,1.5,"3 3");
    txt(0,255,"rt01 · 3 处",s.blue,"start",12,600);
    txt(w,255,"rt02 · 5 处",orange,"end",12,600);
  },"左列是分别跳过的卸力指令编号。每轮遍历 89,998 个内部采纳点，固定其余时刻与来源。只列下一次采纳前下界已达到 75 ms 的位置。按当拍工作时长补算上界后，没有跨阈值的未定位置。实测为零过期，图中次数不能换算为故障率。漏采纳 1495 或 1400 时，原 MCU 计数分别在第 3576、3410 拍首次越限，早于图中检查点一拍。另行假设主动跳过整个派发时隙，固定后续采纳时这两处旧依据年龄相同，但没有已发指令跳号。"],
  ["同拍到的新包",s=>{
    const {w,txt,box,line,muted,green,red,ink}=s;
    s.height(208);
    txt(0,16,"第 3016 拍 · 反馈年龄（ms）",muted,"start",12);
    const x=t=>w*t/100;
    [[80.05,"旧指令",red],[10.05,"新指令",green]].forEach(([age,label,c],i)=>{
      const y=60+i*62;
      txt(0,y-14,label,c,"start",12,600);
      box(0,y,w,12,s.rule,3,.65);
      box(0,y,x(age),12,c,3,.86);
      txt(w,y+6,age.toFixed(2),c,"end",12,650);
    });
    line(x(75),45,x(75),150,red,1.5,"3 3");
    txt(x(75),35,"75",red,"middle",12,600);
    txt(w/2,178,"新依据及时，旧依据已超期",ink,"middle",13,600);
  },"从 3010 起连续缺 5 帧，换成从 3011 起缺 5 帧，最老只有 70.05 ms。146 组模拟中有 12 组在旧依据过期的同一拍收到及时新包。不能据此设定容许缺帧数。"],
  ["新指令到时还来得及吗",s=>{
    const {w,txt,box,line,muted,blue,red,green}=s;
    s.height(224);
    txt(0,15,"第 158 拍 · 反馈年龄（ms）",muted,"start",12);
    const x=w*75/90;
    [["旧指令引用第 150 帧",80.05,red],["新指令引用第 153 帧",50.05,blue]].forEach(([name,age,c],i)=>{
      const y=63+i*66;
      txt(0,y-19,name,s.ink,"start",12,550);
      txt(w,y-19,age.toFixed(2),c,"end",13,650);
      box(0,y-6,w,12,s.rule,3,.52);
      box(0,y-6,w*age/90,12,c,3,.88);
      line(x,y-11,x,y+11,red,1.5);
    });
    txt(0,162,"0",muted,"start",12);
    txt(x,162,"75 ms 上限",red,"middle",12,600);
    txt(w/2,199,"新指令已到，旧依据仍超时 5.05 ms",red,"middle",12,600);
  },"模拟从第 0 拍开始，每拍 10 ms。旧指令依据时刻为 1500 ms。新指令在 1576.5 ms 取出，1580.05 ms 检查时先核对旧依据。同拍换新无法抹去这次过期。实机两轮卸力均未出现这一情况。"],
  ["读完了就能继续用吗",s=>{
    const {w,txt,box,green,muted,red}=s;
    s.height(212);
    txt(0,14,"每组 12 轮 · 上下行分别暂停",muted,"start",12);
    const a=w*.49,b=w*.81;
    txt(0,49,"暂停时长",muted,"start",12);
    txt(a,49,"读回完成",s.ink,"middle",12,600);
    txt(b,49,"旧依据过期",s.ink,"middle",12,600);
    [[25,12,0],[65,12,12],[95,0,12]].forEach(([ms,n,m],i)=>{
      let y=81+i*33;
      txt(0,y,ms+" ms",s.ink,"start",12,600);
      [n,m].forEach((v,k)=>{
        const c=k?(m?red:green):(n?green:muted),x=k?b:a;
        box(x-w*.135,y-12,w*.27,24,c,4);
        txt(x,y,v+" 轮",c,"middle",12,600);
      });
    });
    s.line(0,171,w,171,s.rule);
    txt(w/2,193,"读回看主机 · 指令时效看 MCU",muted,"middle",12);
  },"主机和模拟 MCU 使用各自的单调时钟。读回期暂停 65 ms 的 12 轮都读完了，但 MCU 检查时，旧指令引用的反馈最老达到 89.2 至 100.2 ms，超过 75 ms。暂停时长不能直接当作允许的失联时间。"],
  ["状态全收就来得及吗",s=>{
    const {w,txt,blue,orange,muted,ink,box}=s;
    s.height(200);
    txt(0,15,"只暂停主机处理 · 两批均未漏帧",ink,"start",12,600);
    txt(0,41,"旧反馈达到 75 ms 的拍数",muted,"start",12);
    [["首批",25,27],["复测",26,25]].forEach(([name,a,b],i)=>{
      const y=72+i*68;
      txt(0,y+12,name,ink,"start",12,600);
      [[a,blue,"262 B"],[b,orange,"255 B"]].forEach(([value,c,label],j)=>{
        const r=y+j*25;
        txt(39,r,label,c,"start",12);
        box(83,r-5,(w-114)*value/30,10,c,2,.8);
        txt(w,r,value+"",ink,"end",12,600);
      });
    });
  },"每根柱子汇总 8 轮，每轮 64 拍。旧指令引用的反馈可能先过期，即使同一拍有新指令可取也要检查。暂停位置在主机收到数据之后、发布状态之前。"],
  ["后一帧等在哪儿",s=>{
    const {w,txt,blue,orange,muted,ink,box}=s;
    s.height(212);
    txt(0,15,"同一轮 · 1 Mbps · 暂停处理 65 ms",muted,"start",12);
    txt(0,44,"3032 帧 · 回调停留",ink,"start",12,600);
    txt(w,44,"67.24 ms",blue,"end",12,600);
    box(0,57,w*67.243/75,10,blue,2,.85);
    txt(0,94,"3033 帧 · 等待执行",ink,"start",12,600);
    txt(w,94,"57.15 ms",orange,"end",12,600);
    box(0,107,w*57.150/75,10,orange,2,.85);
    s.line(0,140,w,140,s.rule);
    txt(0,163,"64 帧全到，仍有 3 拍过期",ink,"start",13,600);
    txt(0,190,"当时还在用第 3030 帧的反馈",muted,"start",12);
  },"第 3033 帧提交时，前一帧的回调还没结束。两个区间有重叠，不能相加。等待包括提交和调度开销。四轮处理停顿中，下一帧都等得最久。过期拍数由模拟 MCU 单独复算。"],
  ["慢在哪一步更要紧",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(208);
    txt(0,15,"主状态都收齐了 · 各 512 帧",muted,"start",12);
    const a=w*.56,b=w*.87;
    txt(a,48,"推理漏拍",muted,"middle",12);txt(b,48,"反馈过期",muted,"middle",12);
    [["无停顿",0,0],["暂停推理",30,0],["暂停接收",0,39]].forEach(([name,n,m],i)=>{
      const y=78+34*i;
      txt(0,y,name,ink,"start",12,600);
      [n,m].forEach((k,j)=>{
        const x=j?b:a,c=j?orange:blue;
        box(x-28,y-14,56,27,c,4,k ? .12 : .04);
        txt(x,y,k+" 拍",k?c:muted,"middle",12,600);
      });
    });
    s.line(0,170,w,170,s.rule);
    txt(0,192,"接收停顿时，卸力少发 28 个时隙",ink,"start",12,600);
  },"两组均设定暂停 65 或 95 ms。推理调度按主机 20 ms 周期计漏拍。旧依据按模拟 MCU 10 ms 一拍计过期，两列不能相加。推理等待时允许其他线程运行，未测 CPU 饱和或实机性能。"],
  ["这条指令有多新",s=>{
    const {w,txt,ink,muted,blue,red,box,line}=s;
    s.height(236);
    txt(0,16,"各时钟单独计时 · 毫秒",muted,"start",12);
    const cut=w*.75;
    [["主机 · 应用收到至决定",.217],["主机 · 入队至决定",83.806],["板端 · 采样至取用检查",99.251]].forEach(([title,val],i)=>{
      const y=46+i*54,c=val<75?blue:red;
      txt(0,y,title,ink,"start",12,550);
      txt(w,y,val.toFixed(3),c,"end",13,650);
      box(0,y+12,w,10,s.rule,3,.5);
      box(0,y+12,Math.max(2,w*val/100),10,c,2,.9);
      line(cut,y+6,cut,y+28,red,1.4);
    });
    txt(0,207,"0",muted,"start",12);
    txt(cut,207,"75 ms 上限",red,"middle",12,600);
  },"接收上一帧时模拟持锁计算 95 ms。第 3033 帧入队后等了 83.578 ms 才启动回调，而派发只等锁 0.205 ms。三行起点不同，不相加。不能据此判定实机首因。"],
  ["晚了 36 微秒会怎样",s=>{
    const {w,txt,ink,muted,blue,red,box}=s;
    s.height(218);
    txt(0,15,"以第 87881 拍取指为零点",muted,"start",12);
    const x=9;
    [["0","本拍取指，尚无新指令",ink],["+36","收到第 43936 号",blue],["+10,548","下一拍取指",blue],["+10,549","旧依据已过期",red]].forEach(([us,label,c],i)=>{
      const y=48+i*35;
      if(i<3)s.line(x,y,x,y+35,s.rule,2);
      box(x-4,y-4,8,8,c,4,.95);
      txt(22,y,us,c,"start",12,600);
      txt(99,y,label,c,"start",12,550);
    });
    s.line(0,175,w,175,s.rule);
    txt(0,196,"相对时刻 · 微秒 · 非等距",muted,"start",12);
  },"第 87882 拍检查时，旧指令 43935 的依据为 79.818 ms，新指令 43936 的依据仅 20.319 ms。先检查旧依据，不能用新到的指令抹去超时。这里是本机模拟，未接舵机。"],
  ["回收内存时一定会停吗",s=>{
    const {w,txt,muted,blue,orange,box}=s;
    s.height(199);
    txt(0,15,"相邻两次提交间隔 ≥ 20 ms",muted,"start",12);
    const a=w*8/22;
    box(0,34,a-1,38,orange,4,.15);box(a+1,34,w-a-1,38,blue,4,.12);
    txt(a/2,58,"8 次",orange,"middle",14,600);txt((a+w)/2,58,"14 次",blue,"middle",14,600);
    txt(a/2,93,"同时回收",orange,"middle",12);txt((a+w)/2,93,"没有重叠",blue,"middle",12);
    s.line(0,112,w,112,s.rule);
    txt(0,136,"两次回收时间相近",s.ink,"start",12,600);
    txt(0,159,"54.207 ms",muted,"start",12);txt(w,159,"一拍过期",s.red,"end",12,600);
    txt(0,182,"53.975 ms",muted,"start",12);txt(w,182,"仍提交 5 次",blue,"end",12,600);
  },"上一轮连续模拟中，第 87874 帧之后有 64.471 ms 没有提交，期间发生内存回收。另一次回收时间相近，却没有过期。回调起止间隔包括等待时间，不能直接算作程序停顿。"],
  ["少花时间回收，写入更快吗",s=>{
    const {w,txt,muted,blue,orange,box}=s;
    s.height(195);
    txt(0,15,"本机离线 · 单位 ms",muted,"start",12);
    [["完整回收 · 墙钟中位",10.275,0.365],["重建记录 · CPU 均值",86.5,97.5]].forEach(([name,x,y],i)=>{
      const v=40+83*i;
      txt(0,v,name,s.ink,"start",12,600);
      [x,y].forEach((n,k)=>{
        const z=v+22+22*k,c=k?blue:orange;
        txt(0,z,k?"预分配":"列表",c,"start",12);
        box(47,z-10,(w-104)*n/Math.max(x,y),11,c,2,.6);
        txt(w,z,String(n),c,"end",12,600);
      });
    });
  },"两项分别按较大值画满。方法名逐条保存的列表和预分配原型重建了同一批数据。回收缩短，建表消耗的 CPU 时间变长。这里没有复现原来的线程交错，不能换算成每帧提速。"],
  ["回收少了，过期也少了吗",s=>{
    const {w,txt,muted,ink,blue,orange}=s;
    s.height(230);
    const a=w*.62,b=w*.88;
    txt(0,16,"两轮都未通过",s.red,"start",12,600);
    txt(a,45,"原记录",blue,"middle",12);txt(b,45,"预分配",orange,"middle",12);
    [["回收次数","1,003","1"],["最长空档 ms","64.5","92.9"],["旧依据过期拍","1","4"],["新采纳过期次","0","1"]].forEach(([label,n,m],i)=>{
      const y=74+i*31;
      txt(0,y,label,ink,"start",12);txt(a,y,n,blue,"middle",13,600);txt(b,y,m,orange,"middle",13,600);
    });
    s.line(0,188,w,188,s.rule);
    txt(0,211,"第二轮连续四拍过期",s.red,"start",12,600);
  },"回收和相邻提交间隔按主机单调时钟统计，过期由模拟 MCU 单独判断。预分配后最长空档内没有回收，另有一次新采纳的过期与旧依据过期发生在同一拍。两轮后台负载未隔离，无法据此推断因果。"],
  ["两轮最长等待出在同一段吗",s=>{
    const {w,txt,line,dot,ink,muted,orange,blue}=s;
    s.height(218);
    txt(0,15,"从哪一步开始等",ink,"start",12,600);
    txt(w,15,"毫秒",muted,"end",11);
    const k=(w-12)/100;
    [["第一轮 · 限速器送完到主机提交",54.37,56.76,blue],["第二轮 · 入队到限速器读入",82.74,84.74,orange]].forEach(([label,l,h,c],i)=>{
      const y=45+77*i;
      txt(0,y,label,ink,"start",12);
      line(6,y+21,w-6,y+21,s.rule);
      line(6,y+21,6+k*l,y+21,c,5);
      line(6+k*l,y+21,6+k*h,y+21,c,2);
      dot(6+k*h,y+21,3,c);
      txt(0,y+44,l+"–"+h+" ms",c,"start",12,600);
    });
    txt(0,201,"同批时钟速率一致时的估计范围",muted,"start",11);
  },"两轮长空档都发生在相邻帧之间。第一轮第 87875 帧在限速器出口后等，第二轮第 7876 帧在入口前等。各段按同批事件先后推算，不能确定具体阻塞点。"],
  ["同样的停顿，究竟等在哪一步",s=>{
    const {w,txt,line,ink,blue,orange,muted}=s;
    s.height(223);
    txt(0,15,"三个独立窗口 · 第 3032 帧",ink,"start",12,600);
    [["入队后等轮询",90.320,"90.320",blue],["轮询后等写出",90.368,"90.368",blue],["写出后等读取",92.162,"≥ 92.162",orange]].forEach(([label,n,m,c],i)=>{
       const y=49+i*46;
       txt(0,y,label,ink,"start",12);txt(w,y,m+" ms",c,"end",12,600);
       line(3,y+17,w-3,y+17,s.rule,4);line(3,y+17,3+(w-6)*n/105,y+17,c,4);
    });
    txt(0,191,"12 次触发 · 24 个主状态",ink,"start",12,600);
    txt(0,211,"两端的记录都与全量日志吻合",muted,"start",11);
  },"每次只暂停一处，各条不能相加。轮询等待用模拟端时钟，写和读用两个进程共用的单调时钟。读前下界算到接收调用开始。"],
  ["没过期，为什么还没通过",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(203);
    txt(0,15,"第三轮仍有 6 次周期超限",ink,"start",12,600);
    const a=w*.48,b=w*.69,c=w*.90;
    [[a,"第一轮"],[b,"第二轮"],[c,"第三轮"]].forEach(([x,l])=>txt(x,50,l,muted,"middle",11));
    [["旧反馈过期 · 拍",1,4,0],["新采纳过期 · 次",0,1,0],["最长周期 · ms","38.735","83.866","31.322"]].forEach(([label,...ns],i)=>{
      const y=81+i*31;txt(0,y,label,ink,"start",11);
      ns.forEach((n,j)=>txt([a,b,c][j],y,String(n),Number(n)>0?orange:blue,"middle",11,600));
    });
    s.line(0,162,w,162,s.rule);
    txt(0,187,"反馈时限 75 ms  ·  周期上限 20 ms",muted,"start",11);
  },"三轮周期都超限。负载和记录方式不同，不能把最后一轮无过期归功于改动。"],
  ["收齐 2004 帧，为什么还要查",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(209);
    txt(0,16,"第一次导出前后 · 均无缺帧",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"截点前",muted,"middle",11);txt(b,50,"截点后",muted,"middle",11);
    [["采样最长 ms", "10.489", "10.441"], ["回调最长 ms", "21.994", "181.399"], ["漏调度 · 次", "0", "18"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"同一指令回显了 37 帧，跨度约 360 ms",muted,"start",11);
  },"按首个快照末帧 10779 分段。MCU 采样间隔变化很小，Linux 回调间隔变长。首个快照后的异常与导出时间相近，原因待验证。"],
  ["刚收到的反馈有多旧",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(190);
    txt(0,16,"第 10787 帧 · 两段时间分开看",ink,"start",12,600);
    [["采样到解码后取时","至少 330.35 ms",330.35,orange],["取时到记录","8.23 ms",8.23,blue]].forEach(([name,value,n,color],i)=>{
      const y=50+58*i;
      txt(0,y,name,ink,"start",11);txt(w,y,value,color,"end",11,600);
      line(4,y+18,4+(w-8)*n/330.35,y+18,color,6);
    });
    txt(0,168,"假设短时相对速率差不超过 1%",muted,"start",11);
  },"只从主机解码后开始计时会漏掉先前积压。时钟假设未独立校准，不能由此推断指令已采用该帧。"],
  ["卸力指令 4968 能引用哪一帧",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(421);
    txt(0,16,"10784 帧赶得上首次回显吗？",ink,"start",12,600);
    [["MCU · 采样到首次回显","20.001 ms",20.001,blue],["Linux · 解码后取时到记录","157.499 ms",157.499,orange]].forEach(([name,value,n,color],i)=>{
      const y=50+58*i;
      txt(0,y,name,ink,"start",11);txt(w,y,value,color,"end",11,600);
      line(4,y+18,4+(w-8)*n/157.499,y+18,color,6);
    });
    txt(0,168,"仅比较时长，两段起点不同",muted,"start",11);
    line(0,186,w,186,s.rule);
    txt(0,209,"4968 → 4969 · MCU 时钟（毫秒）",ink,"start",12,600);
    [["同号回显跨度","359.995"],["写入待处理槽间隔","349.999 – 389.969"],["控制任务取走间隔","359.994 – 379.849"]].forEach(([label,value],i)=>{
      txt(0,235+i*27,label,ink,"start",11);
      txt(w,235+i*27,value,i?orange:blue,"end",11,600);
    });
    txt(0,323,"仍缺 Linux 发出时刻，单程延迟未知",muted,"start",11);
    line(0,344,w,344,s.rule);
    txt(0,366,"12 月 17 日独立对照 · 1,192 对指令",ink,"start",12,600);
    txt(0,394,"Linux 调用间隔上界",ink,"start",11);
    txt(w,394,"最大 59.799 ms",blue,"end",11,600);
  },"解码晚于采样，记录后才能引用。假设时钟连续、短时速率差在 10% 内且编号唯一，若指令引用反馈，最新可能是 10783 帧。另用 4962 号诊断与本窗反馈配对，按 ±10% 估算，写槽间隔与两次回调停顿分别至少重合 135 和 138 毫秒。17 日有逐条派发记录，不能用来补齐 20 日的调用时刻。12 月 21 日本机模拟，调用内暂停时通知耗时至少 90 毫秒，调用外暂停时不到 14 微秒。两组各 28 次，尚未在板端验证。"],
  ["哪一步能发现反馈过期",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(416);
    txt(0,16,"取用时过期的 20 条 · 累计识别",ink,"start",12,600);
    [["主机派发前估算",9,blue],["模拟 MCU 接收",13,blue],["模拟 MCU 取用",20,orange]].forEach(([name,n,color],i)=>{
      const y=46+44*i;
      txt(0,y,name,ink,"start",11);txt(w,y,n+" / 20",color,"end",11,600);
      line(4,y+13,4+(w-8)*n/20,y+13,color,6);
    });
    txt(0,184,"接收后又有 7 条达到 75 ms",muted,"start",11);
    line(0,201,w,201,s.rule);
    txt(0,224,"独立模拟 · 来源年龄（毫秒）",ink,"start",12,600);
    txt(0,249,"交付条件",muted,"start",11);
    txt(w*.68,249,"写入",muted,"end",11);txt(w,249,"采纳",muted,"end",11);
    [["延后 6 拍",64,65.1],["延后 7 拍",66,75.1],["延后 8 拍",84,85.1]].forEach(([name,a,b],i)=>{
      const y=274+25*i;
      txt(0,y,name,ink,"start",11);txt(w*.68,y,String(a),a>=75?orange:blue,"end",11,600);
      txt(w,y,String(b),b>=75?orange:blue,"end",11,600);
    });
    line(0,343,w,343,s.rule);
    txt(0,365,"两轮内存模拟 · 8 条通知均在派发内",ink,"start",12,600);
    txt(0,392,"21 被覆盖 · 22 采纳 · 23、24 来源在窗后",muted,"start",11);
  },"主机只用当时已发布的反馈，按 1% 时钟余量估算。低下界仍可能漏判。下表另取 12 月 21 日模拟，延后 7 拍时，29 条在槽内等了 9.1 毫秒。另一组只等 1.1 毫秒，写入时已达 74 毫秒，采纳时同样过期。两轮内存模拟中，匹配写槽的 4 条编码用时 3125 至 4917 纳秒，通知用时 2000 至 2875 纳秒。未测真实桥接。未修改卸力和保护逻辑。"],
  ["换入新指令前旧反馈是否仍有效",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(273);
    txt(0,16,"同一拍采样时的反馈年龄",ink,"start",12,600);
    [["旧指令依据",80.244,orange],["新指令依据",20.039,blue]].forEach(([name,n,color],i)=>{
      const y=48+54*i;
      txt(0,y,name,ink,"start",11);txt(w,y,n+" ms",color,"end",11,600);
      line(3,y+16,3+(w-6)*n/90,y+16,color,6);
    });
    const x=3+(w-6)*75/90;
    line(x,55,x,132,ink,1.5);
    txt(x,148,"75 ms",ink,"middle",11);
    txt(0,178,"旧依据已过期，候选保护停止",muted,"start",11);
    txt(0,208,"归档姿态会话 · 104 个模拟窗",ink,"start",11,600);
    txt(0,233,"原顺序 62 窗超时，先查旧依据 64 窗",orange,"start",11);
    txt(0,255,"两次分歧都在第 3040 拍",ink,"start",11);
  },"104 轮中两轮在旧依据首次过期的同拍收到新鲜指令。上图按采样时刻。归档会话按周期起点复算，同一轮早 1 微秒。模拟停止不证明实际断能。"],
  ["换入新指令后还要查旧反馈吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(170);
    txt(0,15,"替换后再等 5 ms",ink,"start",12,600);
    [["旧依据","70 → 75 ms",orange],["新依据","50 → 55 ms",blue]].forEach(([name,value,color],i)=>{
      const y=50+43*i;
      txt(0,y,name,ink,"start",11);txt(w,y,value,color,"end",12,600);
      line(3,y+12,3+(w-6)*(i?55:75)/75,y+12,color,5);
    });
    txt(0,143,"旧依据达到时限，拒绝写入",muted,"start",11);
  },"延迟 4,999 µs 时仍允许调用。再多 1 µs 就达到 75 ms。这里只验证合成时序。"],
  ["来包恢复后会自动继续吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(220);
    txt(0,15,"35 组回放 · 旧反馈年龄（毫秒）",ink,"start",11,600);
    const x=t=>10+(w-20)*(t-72)/12;
    line(x(72),75,x(84),75,muted,1);
    line(x(75),52,x(75),91,orange,2);
    txt(x(75),42,"时限 75",orange,"middle",11,600);
    line(x(76.539),75,x(80.888),75,blue,8);
    txt(x(78.7),106,"76.539–80.888",blue,"middle",11,600);
    txt(0,133,"蓝色为首次发现超时的范围",muted,"start",11);
    txt(0,167,"随后 672 次来包，恢复许可 0 次",ink,"start",11,600);
    txt(0,193,"另 5 组起点不完整，单列",muted,"start",11);
  },"离线回放。3 组在接收时发现，32 组在采样时发现。保留原包到达次序，身份与许可为合成输入。未测真机断能。"],
  ["连缺三帧还能继续吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(247);
    txt(0,15,"46 组回放 · 通过 / 过期 / 覆盖",ink,"start",11,600);
    [[0,11,7,0],[1,4,0,2],[2,4,0,2],[3,3,3,0],[5,0,10,0]].forEach(([lost,a,b,c],i)=>{
      const y=39+i*36;
      txt(0,y,"缺 "+lost+" 帧",ink,"start",11);
      txt(w,y,[a,b,c].join(" / "),ink,"end",11,600);
      let x=3;
      [[a,blue],[b,orange],[c,muted]].forEach(([n,color])=>{
        const end=x+(w-6)*n/18;
        if(n)line(x,y+12,end,y+12,color,7);
        x=end;
      });
    });
    txt(0,227,"缺帧数不能单独决定是否继续",ink,"start",11,600);
  },"本机模拟 · 蓝色通过，橙色旧依据过期，灰色同拍覆盖。按首次停止原因计数。各组停顿位置、时长不同，不能据此设定允许缺帧数。"],
  ["截止前收到，为什么仍然过期",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(232);
    txt(0,15,"7 组错过取用 · 以最后取用为零点",ink,"start",11,600);
    const x=t=>6+(w-12)*t/6000;
    [[32,5138],[87,4685],[1719,3797],[1818,2593],[2654,3169],[2987,1759],[3913,1109]].forEach(([late,left],i)=>{
      const y=40+19*i;
      s.line(x(0),y,x(late),y,orange,6);
      s.line(x(late),y,x(late+left),y,blue,6);
      s.line(x(late),y-5,x(late),y+5,ink,1);
    });
    [0,2,4,6].forEach(t=>txt(x(t*1000),182,String(t),muted,"middle",11));
    txt(0,206,"橙色 · 到包前",orange,"start",11);
    txt(w,206,"蓝色 · 距截止",blue,"end",11);
    txt(0,227,"模拟 MCU 时钟 · 毫秒",muted,"start",11);
  },"每行一组，黑线为下一条指令到达时刻。蓝段虽有剩余时间，但已没有能在原期限内完成交接的下一拍。另 13 组收到时已过期。"],
  ["最后取用前，本机写完了吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(158);
    txt(0,15,"14 组到期 · 相对模拟 MCU 最后取用",ink,"start",11,600);
    [[6,6,2],[5,6,3]].forEach((counts,i)=>{
      const y=45+48*i;
      txt(0,y+4,i?"±5%":"±1%",muted,"start",11);
      let x=48;
      counts.forEach((n,j)=>{
        const dx=(w-52)*n/14;
        s.line(x,y,x+dx-3,y,[blue,orange,muted][j],8);
        txt(x+dx/2,y+21,String(n),ink,"middle",11,600);
        x+=dx;
      });
    });
    txt(0,148,"提前写完",blue,"start",11);
    txt(w/2,148,"开始写已晚",orange,"middle",11);
    txt(w,148,"未知",muted,"end",11);
  },"按主机与模拟 MCU 的钟速比偏差分两行。放宽到 ±5% 后，一组无法确认是否提前写完。其余 5 组提前写完仍未赶上取用。"],
  ["错过取用时，指令走到了哪一步",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(219);
    txt(0,15,"14 组到期 · 最后取用时的进度",ink,"start",11,600);
    ["回调尚未提交","回调排队中","提交时刻不确定","未到下行限速器","限速器中","已发出，等收包"].forEach((label,i)=>{
      const n=[6,1,1,2,3,1][i],y=42+i*26;
      txt(0,y+4,label,ink,"start",11);
      s.line(105,y,105+(w-134)*n/6,y,i<3?orange:blue,7);
      txt(w,y+4,n+" 组",ink,"end",11);
    });
    txt(0,211,"橙 · 回调尚未开始",orange,"start",11);
    txt(w,211,"蓝 · 本机已写完",blue,"end",11);
  },"无驱动模拟，允许两钟速比偏差 5%。双向传输记录收紧了上图的时间范围，原来 3 组时序不定的记录中，2 组回调晚，1 组本机已写完。"],
  ["数据已到，取用前处理一次有用吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(204);
    txt(0,15,"过期组数 · 每种顺序各 6 组",ink,"start",11,600);
    [["无停顿",0,0],["上行暂停",5,1],["确认写暂停",6,5]].forEach(([name,a,b],i)=>{
      const y=40+i*46;
      txt(0,y+11,name,ink,"start",11);
      [a,b].forEach((v,j)=>{
        const yy=y+j*16,color=j?blue:orange;
        if(v)s.line(84,yy,84+(w-117)*v/6,yy,color,7);
        txt(w,yy+4,v+"/6",color,"end",11);
      });
    });
    txt(0,191,"橙 · 原顺序",orange,"start",11);
    txt(w,191,"蓝 · 取用前处理",blue,"end",11);
  },"本机模拟，暂停 45 毫秒。不同轮的调度有差异。另取 5 组在第 3037 拍提前处理的通过记录，只延迟该条交付，下一拍全部过期。"],
  ["双线程交接会多等一拍吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(192);
    txt(0,15,"刻意同时进入 · 两种方案各 5 万次",ink,"start",11,600);
    [["冲突即停",4414,33751,11835],["单槽交接",1574,48426,0]].forEach(([label,a,b,c],i)=>{
      const y=40+63*i;
      txt(0,y,label,ink,"start",11,600);
      txt(w,y,"当拍 "+a+" · 下一拍 "+b,muted,"end",10);
      let x=0;
      [a,b,c].forEach((n,j)=>{
        const dx=w*n/50000;
        if(n)s.line(x,y+16,x+dx,y+16,[blue,muted,orange][j],8);
        x+=dx;
      });
      txt(0,y+37,"冲突停机 "+c+" 次",orange,"start",11);
    });
    txt(0,175,"蓝 · 当拍",blue,"start",11);
    txt(w/2,175,"灰 · 下一拍",muted,"middle",11);
    txt(w,175,"橙 · 停机",orange,"end",11);
  },"本机双线程，单条指令竞争，普通编译。下一拍是测试中的取用顺序，不代表实际等待了 10 毫秒。另有 56 组归档保序回放，两种方案的首停拍都与原保护相同。"],
  ["控制停住后，何时发现过期",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(233);
    txt(0,15,"Mac 实测 · 截止后延迟（毫秒）",ink,"start",11,600);
    const groups=[[9476,6222,9154,6480,9972,9018,7317,2069,8866,8606,3977,7958,40,6584,2002,9019,7795,1038,2110,468,5321,7418,9029,3679,9989,907,2193,6477,10002,9985],[1889,8488,705,4988,6242,3710,6744,5129,1105,4202,2212,8465,2449,2892,4670,8464,6580,714,487,1600,3163,5693,5101,4147,3855,8461,2041,8468,0,6531]];
    groups.forEach((data,i)=>{
      const y=98+103*i,color=i?blue:orange,dx=(w-24)/30;
      txt(0,y-60,i?"提前等待再查钟":"普通休眠",color,"start",11,600);
      txt(w,y-60,i?"中位 4.175":"中位 6.951",muted,"end",11);
      [0,5,10].forEach(n=>txt(13,y-4.7*n+3,String(n),muted,"end",10));
      data.forEach((us,j)=>{
        const x=22+dx*(j+.5);
        s.line(x,y,x,y-us*.0047,color,Math.min(6,dx*.62));
      });
      s.line(20,y,w,y,muted,1);
    });
    txt(0,226,"每组 30 次 · 按组内测量顺序",muted,"start",11);
  },"交替运行两种等待策略，测量从模拟输出截止到主机观察到撤销的时间。下图中一次差值为 0 微秒。仅为主机调度观察，未测实体卸力。"],
  ["下一条何时发",s=>m2Comparison(s,"19 例旧依据达到 75 ms",[["晚于前拍取用", "4 例", 0.21052631578947367], ["先后未定", "15 例", 0.7894736842105263]],"时钟速率比假设 ±5%"),
    "历史卸力复核。四轮历史记录中，下一拍采样时前拍所用依据达到 75 ms 共 19 例。按两端时钟速率比 ±1% 假设，6 例后继指令开始调用晚于前拍取用，放宽至 ±5% 仍有 4 例。未证明这条指令原本应在前拍取用。不能据此归责 Linux 或 MCU。"],
  ["间隔正常就能证明新鲜吗",s=>m2Comparison(s,"用采样间隔筛查 · 未识别的过期样本",[["起始即慢", "200 / 200", 1], ["突然变慢", "125 / 150", 0.833], ["逐渐变慢", "126 / 126", 1]],"延迟上限 100 毫秒 · 最近半秒记录 · 每两帧检查一次"),
    "合成时序。连续输入从一开始就晚 100 毫秒，采样和接收间隔仍然正常。中途突然增加同样延迟，间隔法识别了前 25 次，早期参照离开半秒窗口后又漏过 125 次。间隔可以发现突变，无法单独保证反馈年龄低于 75 毫秒。"],
  ["回显能限定反馈年龄吗",s=>m2Comparison(s,"主机提交开始时 · 本轮最大年龄上界",[["rt01", "37.635 ms", 0.5018], ["rt02", "51.082 ms", 0.6811], ["时效门槛", "75 ms", 1]],"主机每个 MCU 微秒至少经过 950 纳秒 · 同次启动"),
    "卸力归档复算与合成反例。两轮各 89,999 条指令，沿用最近半秒已回显指令的发送时刻。第 78274 条开始提交时，来源 157154 的年龄上界为 25.294 毫秒。仅约束主机提交时刻。合成固定延迟中，200 次过期都没有当成新鲜。只暂停回显时，124 次实际新鲜也无法确认。"],
  ["替换指令何时赶不上",s=>m2Comparison(s,"旧反馈首次过期 · 64 轮",[["提交时已过期", "54 轮", 0.84375], ["提交早、到达晚", "8 轮", 0.125], ["先后未知", "2 轮", 0.03125]],"104 轮人为设定负载 · 40 轮未触发 · 时效 75 ms"),
    "模拟卸力与保护回放。将回显编号、主机提交和 MCU 取指对齐。按短时钟速差不超过 5% 等假设，54 轮开始提交时旧反馈已过期。8 轮在最后一次可及时接替的取指前开始提交，却在之后才到，全是模拟下行暂停。另 2 轮无法判定提交先后。3,117 条指令中，4 条新反馈提交时年龄上界不足 12 毫秒，收到时已超 96 毫秒。它们都晚于首次保护。分组比例取决于注入条件，不能推断真机故障占比。"],
  ["旧指令比迟到的新指令先过期吗",s=>m2Comparison(s,"保护触发时 · 36 个故障窗",[["指令生效最长", "71.81 ms", 0.8757317073170732], ["反馈有效期限", "75 ms", 0.9146341463414634], ["反馈年龄最短", "78.12 ms", 0.9526829268292684]],"Mac 单调时钟 · 旧反馈已过期，指令生效时间仍在限内"),
    "本机持续取指模拟。分别在分包、回调排队和读取前暂停 95 毫秒，省去随后 12 个反馈包，接收端继续取指。旧反馈在暂停后第 6 拍过期。原版和轻量各 12 次在第 10 拍取到过期新来源，间隔校正拦下全部 12 次。第 6 拍已先触发退出。即使主机拦下过期新来源，旧来源也不会恢复有效。第一批模拟停发时也停止取指，直到第 13 拍才看到过期，不能用它推断首次触发时刻。"],
  ["哪段时间的余量最小",s=>m2Comparison(s,"75 毫秒时限 · 最小余量",[["第一轮前 10 秒", "4.936 ms", 0.41133333333333333], ["第一轮此后", "≥11.022 ms", 0.9185], ["第二轮前 10 秒", "4.982 ms", 0.4151666666666667], ["第二轮此后", "≥11.315 ms", 0.9429166666666666]],"MCU 时钟 · 从第 3000 帧起算 · 仍按全程验收"),
    "真机卸力归档复核。两轮独立调度记录各约 30 分钟。用每拍采样、工作耗时和板端峰值复算，只有第 3577、3411 拍分别能达到 70.064、70.018 毫秒。第二轮缺失的 157155 只算上界。更早两版程序在测量前 10 秒有 6 拍过期，此后仍有 13 拍。10 秒是回看分段，不能作为跳过保护或排除样本的理由。两轮独立调度记录没有过期，均缺乏再承受一整拍延迟的余量。"]
]);

register("2.2","主状态在哪一步没发出去？","卸力存档复核与离线联调 · 2026-12-21",[
  ["收发与缺帧",s=>{
    const {w,small,txt,box,line,dot,arrow,blue,orange,red,muted}=s;
    const L=small?55:125,p=(w-L)/3,x=i=>L+(i+.5)*p,f=small?11:13;
    s.height(346);
    txt(0,19,"MCU 时间",muted,"start",12);arrow(76,19,w-7,19,muted);
    box(x(1)-p*.49,32,p*.98,187,red,8,.066);
    for(let i=0;i<3;i++){
      const X=x(i),lost=i===1,c=lost?red:blue;
      txt(X,51,157154+i,lost?red:s.ink,"middle",small?13:16,600);
      txt(X,73,["0 ms","约 10 ms","20 ms"][i],muted,"middle",f);
      if(lost){
        dot(X,96,4,blue).setAttribute("fill-opacity",".5");
        arrow(X,103,X,121,blue);
        txt(X,137,small?"0 B × 2":"两次均为 0 B",red,"middle",f,600);
        txt(X,155,"4.099 ms",red,"middle",f);
        line(X,167,X,175,red,1.5,"3 3");
        line(X-4,176,X+4,184,red,2);line(X+4,176,X-4,184,red,2);
      }else{
        dot(X,96,4,c);arrow(X,104,X,125,c);
        txt(X,141,"发出",c,"middle",f,500);arrow(X,157,X,184,c);
      }
      txt(X,202,lost?"缺帧":"收到",c,"middle",f,600);
    }
    [[51,"控制拍","控制拍"],[96,"主状态","IMU＋关节"],[140,"发送","Bridge 发送"],[202,"Linux","Linux 收包"],[270,"发令","Linux 发卸力指令"],[320,"回显","MCU 回显"]]
      .forEach(([y,short,long])=>txt(0,y,small?short:long,s.ink,"start",f,500));
    line(x(0),225,x(2),225,muted);for(const i of [0,2])line(x(i),221,x(i),229,muted);
    txt(x(1),242,"收包相隔 12.445 ms",muted,"middle",f);
    arrow(x(0)-9,214,x(0)-9,262,orange);
    dot(x(0),277,4,orange);
    txt(x(0)+4,264,"引用反馈 157154",s.ink,"start",f);
    arrow(x(0)+9,278,x(2)-5,314,orange);
    txt(x(1),317,"指令 78274",orange,"middle",f,600);
    dot(x(2),319,4,orange);txt(x(2),336,small?"157156":"帧 157156",muted,"middle",f);
  },"MCU 两次尝试都没有可写空间，主状态 157155 缺失。该帧时刻只按周期估计。指令 78274 在 157156 正常回显。两端分别计时，不能据此计算单向延迟。"],
  ["为何是 0 B",s=>{
    const {w,small,txt,box,blue,orange,red,green,muted}=s;
    const col=i=>w*(.44+i*.23),f=small?11:13;
    s.height(262);
    txt(0,16,"内存双端 · 窗口 4 段，每段 256 B",muted,"start",12);
    txt(0,51,"限制条件",muted,"start",f);
    ["排队","发送游标","对端额度"].forEach((name,i)=>txt(col(i),51,name,muted,"middle",f));
    [["尚未轮询",4,0,4],["确认未返回",4,4,4],["对端未读",0,0,0]].forEach(([name,...v],i)=>{
      const y=86+i*43,c=[blue,orange,green][i];
      box(0,y-17,w,34,c,4,.09);
      txt(7,y,name,c,"start",f,600);
      v.forEach((n,k)=>txt(col(k),y,n+" 段",c,"middle",f,600));
    });
    txt(w/2,216,"三组均连续两次剩 0 B",red,"middle",14,600);
    txt(w/2,240,"恢复处理后可写 1024 B",muted,"middle",12);
  },"排队数含已发段。发送游标记录当前窗口内的发送进度，重传会重置。前两行仅看排队和对端额度仍无法区分。三组连接均已建立，短至 255 B 也写不进去。Skydive 用公开接口复现三组。现场没有同一时刻的完整记录，尚不能判定第 157155 帧属于哪一组。"],
  ["重试救回了什么",s=>{
    const {w,txt,box,blue,green,red,muted}=s;
    s.height(250);
    txt(0,17,"主状态首发空间不足 · 每格 1 帧",muted,"start",12);
    // In chronological order within each run, 2 = source and adoption echo,
    // 1 = source, 0 = neither, -1 = missing. No metric time axis.
    const cell=(w-46)/8;
    [[2,2,2,1,2,0,2,2],[2,0,2,2,0,0,-1]].forEach((values,k)=>{
      const y=62+k*51;
      txt(0,y,"rt0"+(k+1),s.ink,"start",13,600);
      values.forEach((v,i)=>{
        const c=[red,muted,blue,green][v+1];
        box(46+i*cell,y-17,cell-3,34,c,4,.12);
        txt(46+(i+.5)*cell-1,y,["×","·","引","双"][v+1],c,"middle",13,600);
      });
    });
    [["双","被引用且记录采纳",9,green],["引","仅被引用",1,blue],
     ["·","未见这两种用途",4,muted],["×","最终缺失",1,red]].forEach(([key,label,count,c],i)=>{
      const y=154+i*25;
      txt(4,y,key,c,"start",13,600);
      txt(30,y,label,s.ink,"start",12);
      txt(w-2,y,count+" 帧",c,"end",12,600);
    });
  },"两轮共 15 次首发受阻，重试救回 14 帧。被引用的 10 帧若换回前帧，原时隙都会拒绝。另 4 帧也可能携带诊断。日志中 2 Mbps 为固定值，无法据此认定提高线速能救回最后一帧。"],
  ["少一帧的代价",s=>{
    const {w,txt,box,small,blue,red,muted}=s;
    s.height(270);
    txt(0,16,"固定时序回放 · MCU 旧源年龄下界",muted,"start",12);
    txt(w*.59,50,"rt01 · 1495",s.ink,"middle",small?11:14,600);
    txt(w*.87,50,"rt02 · 1400",s.ink,"middle",small?11:14,600);
    [["原始引用",70.044,69.999],["强制换前帧",80.010,80.000],["下行漏采纳",90.007,89.944]].forEach(([name,a,b],i)=>{
      const y=87+i*45,c=i?red:blue;
      box(0,y-18,w,36,c,5,.09);
      txt(8,y,name,c,"start",small?11:13,600);
      [a,b].forEach((v,k)=>txt(w*(.59+k*.28),y,v.toFixed(3),c,"middle",small?12:14,600));
    });
    txt(w/2,222,"单位 ms · 达到 75 即超期",red,"middle",13,600);
    txt(w/2,246,"原时隙检查拒绝两次换帧",s.orange,"middle",12);
  },"两组实测均无过期。第二行仅作算术对照，替换帧与上次来源属于同一已用时隙，原调度器拒绝。第三行独立跳过一次采纳，继续沿用旧指令。不能据此预测真实丢帧后的调度。"],
  ["预留两段的代价",s=>{
    const {w,txt,box,small,blue,green,muted,orange}=s;
    s.height(495);
    txt(0,16,"方案示意 · 确认尚未返回，窗口 4 段",muted,"start",12);
    const unit=w/4;
    ["现行包长","给下拍主状态留空间"].forEach((name,k)=>{
      const y=49+80*k;
      txt(0,y,name,s.ink,"start",13,600);
      for(let j=0;j<4;j++){
        const c=j<2?blue:k?green:orange;
        box(j*unit,y+14,unit-3,35,c,4,.12);
        txt((j+.5)*unit-1,y+31,j<2?"主状态":k?"预留":"配对",c,"middle",small?11:13,600);
      }
    });
    txt(w/2,203,"须跟踪配对消息最长等待时间",orange,"middle",small?12:14,600);
    s.line(0,221,w,221,s.rule);
    txt(0,245,"模拟 · 54 窗交替比较诊断发送方式",s.ink,"start",11,600);
    [["共用尾段","从不","仅满队","始终允许"],["149 诊断送达","0/6","6/6","6/6"],["150 过期拍数","2","2","1"],["1 M 晚一拍","0/18","0/18","3/18"],["2 M 晚一拍","1/18","1/18","0/18"]].forEach(([label,...values],i)=>{
      const y=271+i*28;
      txt(0,y,label,muted,"start",11);
      values.forEach((v,j)=>txt(w*(.48+.26*j),y,v,!i?muted:j===1?blue:s.ink,"end",11,600));
    });
    s.line(0,401,w,401,s.rule);
    txt(0,425,"错过下一拍 · 原组 / 提前 1 拍 / 提前 12 拍",s.ink,"start",11,600);
    txt(0,451,"固定窗口内",muted,"start",11);
    txt(w,451,"23 / 1 / 1 条",blue,"end",11,600);
    txt(0,476,"启动后、窗口前",muted,"start",11);
    txt(w,476,"另有 7 / 8 / 26 条",orange,"end",11,600);
  },"模拟跳号起点改变。固定窗口各 576 条，两组新增窗口的晚到都在 3014 帧。窗口前的统计长度不同，从跳号起统一看 64 帧，晚到 30/594、9/576、27/594。原组 18 个无暂停窗，23 条中 20 条集中在窗口前四帧。5 条已收齐但取指后才开始解码。前批另有 5 条早于取指离开限速器、晚 47–117 微秒登记，当时没有读入记录，不能认定是同一原因。149 和 150 是开始暂停下行 65 毫秒时的报告计数，过期按每窗旧依据统计。晚一拍指无暂停时未赶上下一次取指，1 M、2 M 分别指 1、2 Mbps。1 Mbps 始终允许追加时，采样至发令中位数从分发的 5.10 增到 6.25 毫秒。2 Mbps 仅满队组也出现 9.32 毫秒才发令的反例。上图是配对消息的空间示意。主状态 262 B 和配对反馈 263 B 各占两段。如果一直保留两段，配对消息可能长期发不出。候选须在确认后重查剩余空间，并检查下一拍主状态和辅助消息的时效。"],
  ["相同读数的反例",s=>{
    const {w,txt,box,muted,blue,orange,small}=s;
    s.height(237);
    txt(0,14,"内存双端 · 同一模型锁下的快照",muted,"start",12);
    txt(0,47,"排队 / 发送游标 / 对端额度（段）",s.ink,"start",13,600);
    [["4 / 0 / 4","入队后未轮询","收到 NAK 后重传",blue],["0 / 0 / 0","对端未读取","已读空，额度尚未回传",orange]].forEach(([v,a,b,c],i)=>{
      const y=68+i*70;
      box(0,y,w,60,c,5,.09);
      txt(w*.17,y+30,v,c,"middle",small?12:14,600);
      txt(w*.35,y+19,a,s.ink,"start",12);
      txt(w*.35,y+41,b,s.ink,"start",12);
    });
    txt(w/2,221,"还要看重传、确认及额度变化",muted,"middle",13);
  },"早期 7 个合成场景、22 次整包尝试。此处在处理回包后、下一次轮询前观测。发送游标为零也可能已发过。两次可写都为 0 B 的另一例，中间曾恢复到 1024 B。需保留状态变化，现场第 157155 帧尚无法归因。"],
  ["重传前后",s=>{
    const {w,txt,box,muted,green,blue,orange,small}=s;
    s.height(237);
    txt(0,15,"原传输循环 · 内存双端 · 单位为段",muted,"start",12);
    const col=i=>w*(.45+i*.22),f=small?11:13;
    ["排队","发送游标","累计重传"].forEach((t,i)=>txt(col(i),48,t,muted,"middle",f));
    [["未轮询",4,0,0],["回包暂扣",4,4,0],["收到 NAK",4,4,4]].forEach(([name,...v],i)=>{
      const y=81+i*42,c=[blue,green,orange][i];
      box(0,y-17,w,34,c,4,.09);
      txt(7,y,name,c,"start",12,600);
      v.forEach((n,j)=>txt(col(j),y,n,c,"middle",13,600));
    });
    txt(w/2,203,"三组均余 0 B · 游标相同仍需查重传",s.ink,"middle",small?12:14,600);
    txt(w/2,225,"未取得锁时，可写空间记为未知",muted,"middle",12);
  },"上一图在收到否定应答后、再次轮询前取样，发送游标为 0。原驱动在同一把锁里接收后立刻轮询，解锁后游标已回到 4。仅凭游标会误判。此处是单独注入的故障，未追溯到现场第 157155 帧。"],
  ["诊断会漏记吗",s=>{
    const {w,txt,box,muted,blue,orange,red}=s;
    s.height(238);
    txt(0,15,"拒发与重试记录 · 条数",muted,"start",12);
    [["rt01 计数推算",45,blue],["rt02 计数推算",35,blue],["合成压力测试",104,orange]].forEach(([label,n,c],i)=>{
      const y=47+i*51;
      txt(0,y,label,s.ink,"start",12);
      txt(w,y,n+" 条",c,"end",13,600);
      box(0,y+11,w,10,muted,3,.1);
      box(0,y+11,w*Math.min(n,96)/104,10,c,3,.84);
      if(n>96)box(w*96/104,y+11,w*8/104,10,red,2,.9);
      s.line(w*96/104,y+8,w*96/104,y+25,s.ink,1.4);
    });
    txt(w,192,"容量 96 条",muted,"end",12);
    txt(w/2,220,"超出 8 条 · 拒收整批证据",red,"middle",13,600);
  },"板端第 97 条起记为溢出。加上 64 拍取指和 64 次写入，全部写满双读需 6,208 次，15 秒均摊约 2.416 ms，实测待做。另有主机漏记反例，见「封存前谁还在写」。"],
  ["封存前谁还在写",s=>{
    const {w,txt,box,green,red,muted}=s;
    s.height(211);
    txt(0,16,"主机离线对照 · 每组重复 50 次",muted,"start",12);
    const span=w/3;
    ["第 1 条已写入","第 2 条等锁","写完后读回"].forEach((v,i)=>txt(span*(i+.5),56,v,muted,"middle",12));
    [["旧版","提前封存","仅 1 条",red],["修订版","拒绝封存","共 2 条",green]].forEach(([label,during,end,c],i)=>{
      const y=91+47*i;
      box(0,y-17,w,34,c,4,.085);
      [label,during,end].forEach((t,j)=>txt(span*(j+.5),y,t,c,"middle",12,600));
    });
    txt(0,187,"同号仍可能跨启动，不能据此验收",s.ink,"start",12,550);
  },"两条记录分属两个线程。旧版封存时看不到正在等锁的第二条。修订版把等锁和解锁后写入都计入未完成工作，导出前先校验，写盘后再逐字节比对。实际采集时仍需证明生产线程已停止。"],
  ["提速能救回吗",s=>{
    const {w,txt,box,muted,green,orange,red,ink}=s;
    s.height(218);
    txt(0,16,"主状态最长读出时间（ms）",muted,"start",12);
    const cols=[.15,.5,.85];
    ["停读","1 Mbps","2 Mbps"].forEach((v,i)=>txt(w*cols[i],47,v,muted,"middle",12));
    [[0,3,2,green],[12,12,12,orange],[25,25,25,red]].forEach(([pause,lo,hi,c],i)=>{
      const y=78+i*39;
      box(0,y-16,w,32,c,4,.075);
      [pause,lo,hi].forEach((v,j)=>txt(w*cols[j],y,String(v),j?c:ink,"middle",13,600));
    });
    txt(w/2,196,"停读 25 ms · 两档各漏 6 / 300 帧",red,"middle",12,600);
  },"每 1 ms 轮询。按虚拟时钟从生成计到接收应用读出，只统计成功包。停读 12 ms 时两档均靠第 4 次尝试救回 3 帧。停读 25 ms 时拒发还剩 256 B，历史现场为 0 B。未测实机线速。"],
  ["记录来自同一轮吗",s=>{
    const {w,txt,box,blue,green,muted,orange}=s;
    s.height(212);
    txt(0,16,"M2B1 · 卸力诊断",muted,"start",12);
    [["开始前","写入单轮标记",blue],["发送时","同一把锁内读取速率",blue],["读回后","复核标记、会话和重连",green]].forEach(([label,value,c],i)=>{
      const y=53+i*44;
      box(0,y-18,w,36,c,5,.075);
      txt(10,y,label,c,"start",12,600);
      txt(w-10,y,value,s.ink,"end",12);
    });
    txt(w/2,187,"写满双读 6,237 次 · 真机耗时未知",orange,"middle",12,600);
  },"内存双端协商 115,200、1,000,000 和 2,000,000 bit/s，取锁后各读对 6 次。未取锁时记为未知。标记用于排查串批，不能单独证明物理启动，也不能授权动作。"],
  ["换成 C++ 会更快吗",s=>{
    const {w,txt,box,blue,green,muted,ink}=s;
    s.height(205);
    txt(0,16,"每帧计时之和 · 99 分位（µs）",muted,"start",12);
    [["Python","5.626–5.918",5.918,blue],["C++","0.126",.126,green]].forEach(([name,value,hi,c],i)=>{
      const y=51+i*57;
      txt(0,y,name,c,"start",13,600);
      txt(w,y,value,ink,"end",13,600);
      box(0,y+13,w,10,s.rule,3,.55);
      box(0,y+13,w*hi/6,10,c,3,.84);
    });
    txt(w/2,164,"每轮 179,999 帧 · 四轮交替",muted,"middle",12);
    txt(w/2,188,"未计板上排队、调度和传输",s.orange,"middle",12,600);
  },"每帧先加解码、记录和必要的编码耗时，再取分位数。条长为四轮中的最高值。C++ 只处理正常帧，很多读数低于时钟分辨率。不能据此推算精确倍数或判定缺帧根因。"],
  ["等窗口全空值得吗",s=>{
    const {w,txt,box,blue,green,red,muted}=s;
    s.height(232);
    txt(0,15,"收到的条数 · 各 162 次机会",muted,"start",12);
    [["配对后的下一帧主状态",74,150],["配对消息",114,6]].forEach(([name,a,b],i)=>{
      const y=44+i*83;
      txt(0,y,name,s.ink,"start",12,600);
      [[a,"原策略",blue],[b,"等全空",b>a?green:red]].forEach(([v,label,c],j)=>{
        const r=y+23+j*22;
        txt(0,r,label,muted,"start",12);
        box(52,r-5,(w-90)*v/162,10,c,2,.8);
        txt(w,r,String(v),c,"end",12,600);
      });
    });
    txt(w/2,215,"主状态多收 76 条，配对少收 108 条",red,"middle",12,600);
  },"配对消息包含舵机状态和传送记录。54 组模拟中，让它等到窗口恢复 1024 B，最多等 4 ms。剩下的 6 条也更慢。未加入下行指令，保留原策略。"],
  ["加入下行指令之后",s=>{
    const {w,txt,box,blue,green,red,muted}=s;
    s.height(215);
    txt(0,15,"主状态缺帧 · 各 27,000 帧",muted,"start",12);
    [["仅协议回程",700,blue],["加卸力指令",715,red]].forEach(([label,n,c],i)=>{
      const y=49+39*i;
      txt(0,y,label,s.ink,"start",12);
      box(79,y-6,(w-119)*n/750,12,c,3,.82);
      txt(w,y,String(n),c,"end",13,600);
    });
    s.line(0,112,w,112,s.rule);
    [["新增缺帧",57,red],["恢复收到",42,green]].forEach(([label,n,c],i)=>{
      const x=w*(i?0.75:0.25);
      txt(x,137,label,muted,"middle",12);
      txt(x,164,String(n),c,"middle",19,650);
    });
    txt(w/2,196,"按同一拍核对 · 合计多缺 15 帧",s.ink,"middle",12,600);
  },"每组 5 秒。两档模拟线速，采用相同的停读和轮询设置。加下行后按收到的状态重新选帧，辅助发送时机也会变化。只有 3 组改变了缺帧位置，不能推算现场发生率。"],
  ["读回能赶上吗",s=>{
    const {w,txt,box,line,blue,red,muted}=s;
    s.height(222);
    txt(0,15,"6,237 次往返 · 最少传输时间（秒）",muted,"start",12);
    const width=w-117;
    const x=71+width*15/20;
    [["115.2 k",18.928],["1 M",2.181],["2 M",1.090]].forEach(([label,n],i)=>{
      const y=69+i*35,c=i?blue:red;
      txt(0,y,label,muted,"start",12);
      box(71,y-6,width*n/20,12,c,2,.83);
      txt(w,y,n.toFixed(2),c,"end",12,600);
    });
    txt(x,41,"15 秒",red,"middle",12,600);
    line(x,50,x,155,red,1.3,"4 3");
    txt(w/2,176,"速率单位 bit/s · 尚未计调度与等待",muted,"middle",12);
    txt(w/2,202,"最低档超时，其余两档待测",s.ink,"middle",12,600);
  },"仅估算原路径逐字请求与响应串行往返的下界，假设 8N1。现有归档无法拆出单次耗时。每批 40 字的候选已在本机验证 163 次调用。板端时效仍未知。"],
  ["分批读回会漏检吗",s=>{
    const {w,txt,box,muted,blue,green,red}=s;
    s.height(237);
    txt(0,15,"满载时的往返次数 · 含双读和复验",muted,"start",12);
    [["逐字读",6237,"6,237",blue],["分批读",163,"163",green]].forEach(([label,n,value,c],i)=>{
      const y=50+i*38;
      txt(0,y,label,s.ink,"start",12);
      box(52,y-5,w-104,10,s.rule,2,.55);
      box(52,y-5,(w-104)*n/6237,10,c,2,.85);
      txt(w,y,value,c,"end",13,650);
    });
    s.line(0,113,w,113,s.rule);
    txt(0,137,"正常返回",muted,"start",12);
    txt(w,137,"全部 6,237 个值一致",green,"end",12,600);
    txt(0,167,"停止刷新",muted,"start",12);
    txt(w,167,"第 24 页拒收整轮",red,"end",12,600);
    txt(w/2,205,"当时反馈年龄 77.7 ms，超过 75 ms",red,"middle",12,600);
    txt(w/2,226,"本机单调时钟 · 板端时间待测",muted,"middle",12);
  },"每批至多 40 个数。给每个应答增加约 3 ms 等待，本机完整读回一次用时约 0.76 秒。另一轮停止刷新反馈，取到第 24 页后放弃整轮。板上限时仍为 15 秒，未做实机验收。"],
  ["读回卡住还能发停止吗",s=>{
    const {w,txt,box,muted,green,red,blue}=s;
    s.height(220);
    txt(0,15,"模拟服务能否收到卸力通知",muted,"start",12);
    const a=w*.56,b=w*.87;
    txt(a,48,"共用连接",blue,"middle",12,600);
    txt(b,48,"独立连接",green,"middle",12,600);
    [["等回复","收到",green],["发送锁被占","释放后收到",red],["读回断线","丢失",red]].forEach(([label,state,c],i)=>{
      const y=80+37*i;
      txt(0,y,label,s.ink,"start",12);
      box(a-w*.15,y-13,w*.30,26,c,4);
      txt(a,y,state,c,"middle",12,600);
      box(b-w*.13,y-13,w*.26,26,green,4);
      txt(b,y,"收到",green,"middle",12,600);
    });
    s.line(0,182,w,182,s.rule);
    txt(w/2,204,"客户端已分开 · 下游仍可能共用",muted,"middle",12,600);
  },"本机单调时钟。人为占住发送锁约 90 ms，共用连接要等解锁。分开后，第 80 页未回复时控制连接仍送达，整轮读回取消。只测到本机模拟服务，尚未验证 MCU 采纳。"],
  ["分开连接后还会排队吗",s=>{
    const {w,txt,box,muted,red,green}=s;
    s.height(210);
    txt(0,14,"暂停一处传输，观察另一条连接",muted,"start",12);
    const a=w*.57,b=w*.87;
    txt(0,50,"暂停位置",muted,"start",12,600);
    txt(a,50,"卸力通知",s.ink,"middle",12,600);
    txt(b,50,"后续状态",s.ink,"middle",12,600);
    [["写向读回端","送达","等待"],["写向 MCU","等待","未测"]].forEach(([name,x,z],i)=>{
      const y=84+i*44;
      txt(0,y,name,s.ink,"start",12,600);
      [x,z].forEach((word,k)=>{
        const c=word==="等待"?red:word==="送达"?green:muted;
        const center=k?b:a;
        box(center-w*.13,y-14,w*.26,28,c,4);
        txt(center,y,word,c,"middle",12,600);
      });
    });
    s.line(0,160,w,160,s.rule);
    txt(w/2,184,"两条连接仍共用写向 MCU 的通道",muted,"middle",12,600);
  },"两版路由代码各做 25 次本机转发测试。人为暂停 80 ms，用主机单调时钟观察。另做 27 组联调，读至第 80 页时暂停板端回复，9 次卸力通知均被模拟控制端取出。设备版本和串口耗时待核实。"],
  ["读完一页会漏掉什么",s=>{
    const {w,txt,box,green,muted,red}=s;
    s.height(231);
    txt(0,15,"第 36 页 · 主机反馈中断又恢复",muted,"start",12);
    const l=11,span=w-22,x=t=>l+span*t/104;
    txt(l,50,"上次接收",s.ink,"start",12,600);
    txt(w-l,50,"恢复接收",s.ink,"end",12,600);
    box(l,69,x(75)-l,14,green,2,.8);
    box(x(75),69,x(103.623)-x(75),14,red,2,.8);
    [[0,"0","start"],[75,"75","middle"],[103.623,"103.6","end"]].forEach(([a,label,align])=>{
      s.line(x(a),64,x(a),89,s.ink);
      txt(x(a),104,label,s.ink,align,12,600);
    });
    txt(w/2,131,"距上次接收的时间 · ms",muted,"middle",12);
    s.line(0,149,w,149,s.rule);
    [["只在读页前后检查","漏检"],["逐次检查发布间隔","拒收"]].forEach(([label,result],i)=>{
      txt(l,174+i*32,label,s.ink,"start",12);
      txt(w-l,174+i*32,result,i?green:red,"end",12,600);
    });
  },"原始记录中，两次接收相隔 103.623 ms，后一次状态在该页返回前发布。新版保留首次超期。读回期暂停 95 ms 的 12 次测试全部拒收，8 次发现中间的空档，4 次检查时已过期。"],
  ["失败后记录还会变吗",s=>{
    const {w,txt,red,blue,muted,green}=s;
    s.height(223);
    txt(0,15,"旧版 · 20 次都在返回后改写",red,"start",12,600);
    stages(s,[["接收","已检查",blue],["读回失败","已经返回",red],["写入","新增超限",red]],66);
    s.line(0,104,w,104,s.rule);
    txt(0,126,"修订 · 5 次返回后记录均不变",green,"start",12,600);
    stages(s,[["接收","已检查",blue],["写入","记录超限",blue],["读回失败","保留首错",green]],175);
  },"固定交错顺序，接收线程在检查后暂停，读回调用同时失败。修订后等正在提交的记录完成再结束读回，不等控制器锁。两版调用都失败，不能据此推算实际发生频率。"],
  ["哪一程在等",s=>{
    const {w,txt,box,blue,orange,muted,ink}=s;
    s.height(215);
    txt(0,14,"最长停留时间 · 毫秒",muted,"start",12);
    [["暂停上行",96.33,1.14],["暂停下行",2.88,92.10]].forEach(([name,data,ack],i)=>{
      const y=39+i*91;
      txt(0,y,name,ink,"start",13,600);
      txt(w,y,"14 轮",muted,"end",12);
      [["数据",data,blue],["确认",ack,orange]].forEach(([key,value,c],j)=>{
        const r=y+25+j*24;
        txt(0,r,key,c,"start",12,600);
        box(38,r-5,(w-95)*value/100,10,c,2,.8);
        txt(w,r,value.toFixed(2),ink,"end",12,600);
      });
    });
  },"复测中有拒发的 28 轮。每次取最早发出却未确认的段，配对首次覆盖它的确认帧。各自从首字节进入算到末字节送出，两个最大值不一定在同一轮。有 5 轮等待的是上一帧的段。现场还缺这组记录。"],
  ["日志配错会怎样",s=>{
    const {w,txt,blue,green,red,muted,ink}=s;
    s.height(204);
    txt(0,14,"同为 1 Mbps · 下行暂停 65 ms",muted,"start",12);
    txt(0,42,"确认帧最长停留",ink,"start",13,600);
    [["原记录","61.008 ms",blue],["换入另一轮","0.268 ms",red]].forEach(([name,value,c],i)=>{
      txt(0,70+i*28,name,c,"start",12);
      txt(w,70+i*28,value,c,"end",14,600);
    });
    s.line(0,118,w,118,s.rule);
    txt(0,142,"复测 · 按轮核对 5 份文件",ink,"start",13,600);
    txt(0,168,"118 份不同，全部拦截",green,"start",12,600);
    txt(0,190,"2 份完全相同，无法区分出处",muted,"start",12);
  },"首批记录缺少采集时的文件摘要，互换不同触发帧的日志就能改变判断。第二批记录采集时的文件摘要，保留首批原件。摘要不能核对时刻。再对照发布时刻和实际暂停区间，16 组回调错移与 64 组线路时间反例全部被拦截。"],
  ["过期和缺帧谁在前",s=>{
    const {w,txt,blue,orange,ink,muted,box}=s;
    s.height(188);
    txt(0,14,"暂停路由读取 95 ms · 首次出现",muted,"start",12);
    const step=(w-63)/3;
    [3038,3039,3040].forEach((num,i)=>{
      const x=63+step*(i+.5);
      txt(x,45,String(num),muted,"middle",12,600);
      [1,2].forEach((rate,j)=>{
        const y=78+42*j,late=i===(j?0:2),refused=i===1;
        const color=late?orange:refused?blue:muted;
        box(x-step/2+2,y-15,step-4,30,color,4,(late||refused) ? .12 : .04);
        txt(x,y,late?"过期":refused?"拒发":"·",color,"middle",12,600);
      });
    });
    txt(0,78,"1 Mbps",ink,"start",12,600);
    txt(0,120,"2 Mbps",ink,"start",12,600);
    txt(0,164,"同一帧拒发，先后顺序却相反",ink,"start",12,600);
  },"两批都在 3032 拍开始暂停。3039 表示主状态最终没发出去的帧号。过期指旧指令依据第一次达到 75 ms 的拍号。只标首次，空位不表示已经恢复。这里没有测真实板端速率。"],
  ["补齐缺帧会怎样",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(191);
    txt(0,15,"按实际收帧顺序重建输入",muted,"start",12);
    txt(0,45,"全部 2,504 次吻合",blue,"start",15,600);
    s.line(0,65,w,65,s.rule);
    txt(0,86,"误补漏收帧 · 输入改变的次数",muted,"start",12);
    [74,88].forEach((n,i)=>{
      const y=118+36*i;
      txt(0,y,(i?95:65)+" ms 组",ink,"start",12);
      box(66,y-6,(w-116)*n/90,12,orange,3,.76);
      txt(w,y,n+" 次",ink,"end",12,600);
    });
  },"取历史加速度、角速度及关节角进行离线回放。刻意补入未收到的帧后，14 轮缺帧组的滤波输入都出现差异。74 和 88 计入受影响的观测向量，不能当作缺帧数。"],
  ["哪段计算耽误了派发",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(216);
    txt(0,15,"每组 512 帧都已收到",muted,"start",12);
    const a=w*.55,b=w*.86;
    txt(a,47,"漏发时隙",muted,"middle",12);txt(b,47,"旧依据过期",muted,"middle",12);
    [["无注入",0,0],["推理前计算",0,0],["接收计算",28,36],["接收持锁",28,37]].forEach(([name,n,m],i)=>{
      const y=77+34*i;
      txt(0,y,name,ink,"start",12,550);
      [n,m].forEach((k,j)=>{
        const x=j?b:a,c=j?orange:blue;
        box(x-28,y-14,56,27,c,4,k ? .14 : .04);
        txt(x,y,k+(j?" 拍":" 次"),k?c:muted,"middle",12,600);
      });
    });
  },"每轮只在一个位置增加 65 或 95 ms 线程计算时间。漏发按主机 20 ms 时隙计，旧依据过期按模拟 MCU 10 ms 控制拍计。推理前计算还漏了 30 个推理周期。未测板上实际性能。"],
  ["记录满了先保留什么",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(211);
    txt(0,16,"合成压力 · 每格为保留行数",muted,"start",12);
    const a=w*.56,b=w*.86;
    txt(a,44,"主状态",blue,"middle",12,600);txt(b,44,"辅助",orange,"middle",12,600);
    [["按时间写满",3,93],["固定分区",18,30],["共用容量",18,78]].forEach(([name,n,m],i)=>{
      const y=76+i*35;
      txt(0,y,name,ink,"start",12,550);
      [n,m].forEach((k,j)=>{
        const x=j?b:a,c=j?orange:blue;
        box(x-26,y-14,52,26,c,4,.11);
        txt(x,y,k+"",c,"middle",13,600);
      });
    });
    s.line(0,170,w,170,s.rule);
    txt(0,192,"三种方案都有遗漏，均不验收",s.red,"start",12,600);
  },"按 rt02 主异常构造 18 行，另加 1,080 行辅助失败。共享容量允许整组收回辅助记录，主异常可查，但可能挤光辅助证据。逐次回收后若主组最终放不下，刚让出的辅助记录也可能丢失。原型尚未接入板端。"],
  ["读不回来是缺帧吗",s=>{
    const {w,txt,ink,blue,red,muted,box}=s;
    s.height(222);
    txt(0,15,"434 行异常与重试明细",muted,"start",12);
    const split=w*96/434;
    box(0,38,split,18,blue,3,.85);
    box(split+2,38,w-split-2,18,red,3,.72);
    txt(0,78,"保留 96 行",blue,"start",12,600);
    txt(w,78,"溢出 338 行",red,"end",12,600);
    [["第 18048 帧","首次超出容量"],["第 55182 帧","主状态最终拒发"],["第 6 页","读回被拒绝"]].forEach(([a,b],i)=>{
      const y=110+i*37;
      s.line(0,y-15,w,y-15,s.rule);
      txt(0,y+4,a,ink,"start",12,550);
      txt(w,y+4,b,ink,"end",12,550);
    });
  },"保留的 96 行没有主状态异常。本机另存的逐次记录能复算七组主异常，六组重试成功。用原版分页函数复放，溢出标志会拒绝第六页。未保存原始应答字节，未用本机日志替代读回。"],
  ["96 行能留下哪些异常",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(194);
    txt(0,15,"434 行异常与重试 · 容量 96 行",muted,"start",12);
    const a=w*.62,b=w*.91;
    txt(a,43,"原顺序",muted,"middle",12);txt(b,43,"主优先",muted,"middle",12);
    [["保留主状态",0,16,blue],["保留辅助",96,78,orange],["遗漏总数",338,340,s.red]].forEach(([name,x,y,c],i)=>{
      const v=71+i*30;
      txt(0,v,name,ink,"start",12);txt(a,v,x+"",c,"middle",13,600);txt(b,v,y+"",c,"middle",13,600);
    });
    s.line(0,149,w,149,s.rule);txt(0,172,"两种都缺记录，不能验收",s.red,"start",12,600);
  },"仅重放帧号、通道、尝试序号和原因。原来未记录的时刻仍未知。主状态优先时少留 18 行辅助，多留 16 行主异常。剩下两格放不下下一整组。首个遗漏的辅助组在第 15548 拍。"],
  ["能查到就等于送到了吗",s=>{
    const {w,txt,ink,muted,blue,box}=s;
    s.height(190);
    txt(0,15,"每轮 64 拍 · 共 12 轮",muted,"start",12);
    ["主状态","辅助"].forEach((name,i)=>{
      const y=30+i*65;
      box(0,y,w,55,blue,5,.07);
      txt(10,y+21,name,ink,"start",13,600);
      txt(10,y+43,"留下 "+[165,29][i]+" 行",blue,"start",12);
      txt(w-10,y+43,"拒发 "+[54,7][i]+" 组",s.red,"end",12,600);
    });
    txt(0,180,"异常记录无遗漏，仍有拒发",ink,"start",12,600);
  },"1、2 Mbps 模拟速率下分别作对照和五种 95 ms 暂停。异常和重试按尝试计行，最终拒发按消息计组。同一消息可能尝试多次。逐次日志、两次分页与冻结副本一致。未触发溢出，只作诊断。"],
  ["缺帧处等得最久吗",s=>{
    const {w,txt,muted,blue,orange,box}=s;
    s.height(199);
    txt(0,16,"相邻两次提交间隔 · ms",muted,"start",12);
    [["缺第 107362 帧",6.337],["缺第 167598 帧",8.460],["7875 → 7876，帧号连续",92.893]].forEach(([n,k],i)=>{
      const y=42+i*49,c=i===2?orange:blue;
      txt(0,y,n,s.ink,"start",12);txt(w,y,k.toFixed(3),c,"end",12,600);
      box(0,y+10,w*k/92.893,10,c,3,.63);
    });
    txt(0,186,"最长空档没有缺帧",orange,"start",12,600);
  },"本机限速 2 Mbps。两次主状态最终拒发时，模拟端均只有 256 B 可写，消息为 262 B。最长空档位于另外两帧之间。788 行异常和重试中有 692 行未存入原记录区，分页读取被拒。"],
  ["提前写出，拒发少了吗",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(218);
    const a=w*.62,b=w*.88;
    txt(0,15,"每组 28 窗",ink,"start",12,600);
    txt(a,15,"常规",blue,"middle",12);txt(b,15,"提前",orange,"middle",12);
    [["最终拒发 · 帧",87,87],["旧依据过期 · 拍",127,121],["新采纳过期 · 次",20,20]].forEach(([label,n,m],i)=>{
      const y=49+i*34;
      txt(0,y,label,ink,"start",12);txt(a,y,n,blue,"middle",13,600);txt(b,y,m,orange,"middle",13,600);
    });
    s.line(0,137,w,137,s.rule);
    txt(0,159,"无注入 · 第 3032 帧入队到轮询",muted,"start",11);
    txt(0,187,"1.53–1.58 毫秒 → 1 微秒",ink,"start",13,600);
  },"无注入时，提前轮询缩短了目标帧等待。加入 82 毫秒暂停的 48 窗全部出现过期。两种模拟速率都是短窗，不能从总数推断实机改善概率。"],
  ["少算一个字节会怎样",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(206);
    txt(0,15,"总长相同，等待位置却变了",ink,"start",12,600);
    const a=w*.63,b=w*.89;
    txt(a,50,"原始",blue,"middle",12);txt(b,50,"错位",orange,"middle",12);
    [["前包 · 字节","13","12"],["后包 · 字节","266","267"],["写前 · 毫秒","80.055","0.045"]].forEach(([label,n,m],i)=>{
      const y=83+i*29;
      txt(0,y,label,ink,"start",12);txt(a,y,n,blue,"middle",12,600);txt(b,y,m,orange,"middle",12,600);
    });
    s.line(0,162,w,162,s.rule);
    txt(0,185,"长窗再核对两端各自记录的边界",muted,"start",11);
  },"只把前包尾部一个字节算到后包，旧版便把写前停顿归到了写后。新版拒收这个反例，原 56 窗结果不变。"],
  ["异常记录满了，哪些还能查",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(200);
    txt(0,15,"主状态相关记录 · 共 39 行",ink,"start",12,600);
    [["原记录",5,orange],["优先保留",39,blue]].forEach(([label,n,color],i)=>{
      const y=58+i*37;
      txt(0,y,label,ink,"start",11);s.line(69,y-4,w-51,y-4,s.rule,9);
      s.line(69,y-4,69+(w-120)*n/39,y-4,color,9);txt(w,y,n+" / 39",color,"end",12,600);
    });
    s.line(0,122,w,122,s.rule);
    txt(0,149,"代价 · 辅助记录仍漏 630 行",orange,"start",12,600);
    txt(0,178,"仅回放分配次序，缺失内容无法恢复",muted,"start",11);
  },"候选保住主状态的 39 行，仍漏掉 217 组辅助信息。读页失败要单独处理。"],
  ["拒发时，确认包到了哪里",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(404);
    txt(0,15,"确认前三段的包 · 限速器内约 3.13 ms",ink,"start",12,600);
    s.line(6,49,6,150,s.rule,2);
    [["限速器已读到确认包","尝试前至少 2.98 ms",blue],["新帧被拒发","4 段待确认 · 可写 0 B",orange],["成功转发前取时","拒发结束至少 95 µs 后",blue]].forEach(([label,value,color],i)=>{
      const y=53+i*50;
      s.line(2,y-4,10,y-4,color,7);
      txt(22,y,label,ink,"start",12,600);txt(22,y+18,value,color,"start",11);
    });
    s.line(0,188,w,188,s.rule);
    txt(0,211,"示意非等距 · 假设相对速率差 ≤ 0.1%",muted,"start",11);
    s.line(0,231,w,231,s.rule);
    txt(0,255,"另一组模拟 · 1 Mbps · 第 3033 帧",ink,"start",11,600);
    txt(0,277,"Router 接收至确认写完 · 毫秒",muted,"start",11);
    [["356–357",0.221,blue],["358",10.193,orange]].forEach(([name,v,c],i)=>{
      const y=304+i*29;
      txt(0,y,name,ink,"start",11);
      s.line(62,y-4,62+(w-115)*v/10.193,y-4,c,6);
      txt(w,y,v.toFixed(3),ink,"end",11,600);
    });
    txt(0,362,"段 358 等待生成确认就用了 10.173 毫秒",ink,"start",11);
    txt(0,386,"写完不代表板端已处理",muted,"start",11);
  },"下图使用 Router 同一时钟，各组从各自首段接收起算。上图累计确认已经进入限速器。跨钟先后基于短窗无跳变和速率假设，不能解释实机第 157155 帧。"],
  ["有预算，为什么还没重试",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(209);
    txt(0,16,"三轮有四帧最终拒发",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"下一拍到期",muted,"middle",11);txt(b,50,"预算用尽",muted,"middle",11);
    [["帧号", "106662", "55182"], ["退出耗时 µs", "1593", "4374"], ["同类共计", "2 帧", "2 帧"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"主状态预算 3400 µs · 每类举一例",muted,"start",11);
  },"106662 让出执行后已到下一拍，仍有预算。55182 跨过预算。该结论依赖模拟循环，不用于解释实机第 157155 帧。"],
  ["重试在哪一步用完预算",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(230);
    txt(0,15,"第三次被拒 · 累计用时（微秒）",ink,"start",12,600);
    const x=t=>w*t/5100;
    txt(x(3400),45,"预算 3400",muted,"middle",11);
    s.line(x(3400),52,x(3400),155,muted,1,"3 3");
    [["让出执行前",2768,3347,blue],["恢复后",3933,4915,orange]].forEach(([label,a,b,color],i)=>{
      const y=75+i*55;
      txt(0,y,label,ink,"start",11);
      txt(w,y,a+"–"+b,color,"end",11,600);
      s.line(0,y+18,w,y+18,muted,1);
      s.line(x(a),y+18,x(b),y+18,color,6);
    });
    txt(0,184,"1 和 2 Mbps 各漏 15 帧",ink,"start",12,600);
    txt(0,211,"30 帧均在恢复后越过预算",muted,"start",11);
  },"本机模拟，每档六个窗口。暂停链路服务、上行、下行 65 毫秒各漏 5 帧。基线、路由和处理函数三组无缺帧。图示为 30 帧的最小至最大值。实机缺帧原因待查。"],
  ["重试前处理过确认吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(524);
    txt(0,15,"恢复用例 · 模拟板端时钟（微秒）",ink,"start",12,600);
    s.line(58,48,58,136,muted,1);
    [["27000","首次受阻 · 可写 0 字节",orange],["28000","累计确认推进 4 段",blue],["29000","可写 1024 字节 · 重试成功",blue]].forEach(([t,label,color],i)=>{
      const y=52+i*44;
      txt(0,y,t,muted,"start",11);
      s.line(53,y-4,63,y-4,color,4);
      txt(72,y,label,color,"start",11,600);
    });
    s.line(0,163,w,163,s.rule);
    txt(0,188,"重试可写空间 · 主状态需要 262 字节",ink,"start",12,600);
    [["模拟帧号","3039","5001"],["累计确认推进","0 段","1 段"],["排队段数","0 → 0","4 → 3"],["对端额度","1 → 8","4 → 4"],["可写字节","256 → 1024","0 → 256"],["重试结果","成功","差 6 字节"]].forEach((row,i)=>{
      const y=218+i*27;
      txt(0,y,row[0],i?ink:muted,"start",11);
      txt(w*.54,y,row[1],i?blue:muted,"middle",11,550);
      txt(w*.86,y,row[2],i?orange:muted,"middle",11,550);
    });
    txt(0,383,"实机第 157155 帧仍待查",muted,"start",11);
    s.line(0,401,w,401,s.rule);
    txt(0,424,"两次接收，末次为空 · 合成反例",ink,"start",11,600);
    txt(0,447,"唯一非空接收相对写入取锁的完成时间",muted,"start",11);
    [["提前 1 微秒","时间相容",blue],["迟到 1 微秒","归档矛盾",orange]].forEach(([name,label,color],i)=>{
      const y=474+27*i;
      txt(0,y,name,ink,"start",11);txt(w,y,label,color,"end",11,600);
    });
  },"同一微秒内无法判定先后。上图是模拟板端时钟。左列来自 1 Mbps 路由暂停试验，额度恢复足以救回。右列为 X1 合成归档，确认推进后仍缺 6 字节。唯一一次接收在写入取锁后才完成的矛盾记录已拒绝。主机发出确认的时间仍需另测。"],
  ["同样漏五帧，停在哪里",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(343);
    txt(0,15,"早期对照 · 暂停 65 毫秒 · 每窗 64 拍",ink,"start",12,600);
    txt(0,45,"暂停位置",muted,"start",11);
    txt(w,45,"拒发时最早一段",muted,"end",11);
    [["链路服务","排队未发"],["上行传输","尚未送达主机"],["主机写回","已生成确认，尚未写回"],["下行传输","确认还在回程"],["板端读取","已送到，尚未处理"]].forEach(([a,b],i)=>{
      const y=73+i*27;
      txt(0,y,a,ink,"start",11);
      txt(w,y,b,blue,"end",11,600);
    });
    s.line(0,200,w,200,s.rule);
    txt(0,222,"两档速率每窗都漏 5 帧",orange,"start",12,600);
    txt(0,250,"新模拟 · 链路服务暂停 · 各漏 6 帧",ink,"start",11,600);
    [["首次",1],["复测",0]].forEach(([label,n],i)=>{
      const y=276+24*i;
      txt(0,y,label,muted,"start",11);
      for(let j=0;j<3;j++)s.line(46+j*25,y-4,64+j*25,y-4,j<n?blue:s.rule,9);
      txt(w,y,"排队 3 段 · 已发 "+n+" 段",ink,"end",11);
    });
    txt(0,330,"复测 36 次拒发时，队列中各段均未发出",orange,"start",11,600);
  },"本机模拟 1 与 2 Mbps，五处分别暂停，共 10 窗。早期另 6 窗未漏帧。下图对比两批新模拟第 3033 至 3038 拍，蓝色为已发。复测时可写 256 B，包长 262 B。独立进程对照又见第 3033 拍主状态先取得 512 B，辅助消息随后受阻，该窗仅漏 5 帧。另在 Router 写回前暂停，确认生成至开始写入的峰值为 65.48 至 67.15 ms。实机根因未知。"],
  ["缺帧前主机已解码上一帧吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(230);
    txt(0,15,"以第 157154 帧采样为零点 · 毫秒",ink,"start",11,600);
    const x=t=>12+(w-24)*t/20;
    txt(x(10),48,"缺帧采样 9.358–10.642",orange,"middle",11,600);
    s.line(x(0),76,x(20),76,muted,1);
    s.line(x(9.358),76,x(10.642),76,orange,8);
    [0,20].forEach(t=>txt(x(t),95,String(t),muted,"middle",11));
    [[8.5,"假设一 · 解码 8.5"],[16,"假设二 · 解码 16"]].forEach(([t,label],i)=>{
      const y=119+i*29;
      s.line(x(t),80,x(t),y-5,blue,1,"3 3");
      txt(i?w:x(t),y+9,label,blue,i?"end":"middle",11);
    });
    txt(0,190,"两个顺序都符合归档的时间约束",ink,"start",11,600);
    txt(0,212,"橙色为推算范围，蓝色为假设",muted,"start",11);
  },"rt02 真机卸力归档。假设相对速率差不超过 0.15% 且时钟连续。蓝色表示 Linux 解码第 157154 帧的两个可行时刻，不代表确认包或拒发时刻。"],
  ["编号绕回后还能对上同一段吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(554);
    txt(0,14,"同一连接 · 从 0 开始编号",ink,"start",11,600);
    [0.23,0.73].forEach((v,i)=>{
      const x=w*v;
      txt(x,46,i?"绕回后 · 模拟实测":"绕回前 · 举例",muted,"middle",11);
      txt(x,75,i?"累计入队 356":"累计入队 100",i?blue:ink,"middle",12,600);
      s.line(x,86,x,109,muted,1);
      txt(x,131,"下一编号 100",orange,"middle",12,600);
    });
    txt(0,169,"只看线上编号会混淆两次发送",ink,"start",11,600);
    txt(0,193,"核对双向握手，再按累计段数区分",muted,"start",11);
    s.line(0,211,w,211,s.rule);
    txt(0,234,"rt02 回放 · 约 30 分钟",ink,"start",12,600);
    const split=w*401758/524288;
    s.line(4,255,split-4,255,blue,9);
    s.line(split+4,255,w-4,255,orange,9);
    txt(0,280,"通知 401,758 段",blue,"start",11,600);
    txt(w,280,"余 122,530 段",orange,"end",11,600);
    txt(0,304,"容量 524,288 段 · 未计其他通信",muted,"start",11);
    s.line(0,322,w,322,s.rule);
    txt(0,345,"合成对照 · 两组都没缺帧",ink,"start",12,600);
    txt(0,370,"首发成功",muted,"start",11);
    txt(w,370,"0 次拒发",blue,"end",11,600);
    txt(0,394,"重试送达",muted,"start",11);
    txt(w,394,"2 次拒发 · 查 5 段",orange,"end",11,600);
    s.line(0,410,w,410,s.rule);
    txt(0,433,"本机模拟 · 何时停止",ink,"start",12,600);
    txt(0,458,"MCU 启动值变化",muted,"start",11);
    txt(w,458,"仅停止 · 0 页",orange,"end",11,600);
    txt(0,482,"Router 实例变化",muted,"start",11);
    txt(w,482,"保留原件，不合并",orange,"end",11,600);
    txt(0,506,"同次开机换预检",muted,"start",11);
    txt(w,506,"不查历史",orange,"end",11,600);
    txt(0,530,"Router 关闭历史",muted,"start",11);
    txt(w,530,"绑定前停止",orange,"end",11,600);
  },"本机模拟。线上编号每 256 段重复，累计数量是段数。原 26 组通过，另 10 组有额外段，已排除。保留 2 组缺快照反例。原 20 组双端编号一致。另 24 窗模拟核对 14,385 段确认。新 12 窗按编号提取 35 段，均与完整记录相符。另用合成归档核对重试，第 3001 帧最终送达，仍保留两次拒发。M2Q1 演练读回 115 页，重复查询不占用绑定。M2X1 增至 117 页，接收页逐字改错 40 次均被拒。模拟启动值变化拦住周期指令，Router 换实例不合并。同次开机换预检，212 B 原件与标签不符。另 12 窗取得 64 B 历史头，37 段复核一致。关闭历史后，同版程序拒绝查询。rt02 缺帧后约 258 秒仅主状态就超过 5 万段，旧容量 1,024 段。六组长窗回放均绕回，首段覆盖后整组查询被拒。现场余量待测。"],
  ["注册占了一段，腾出来够用吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(211);
    txt(0,14,"可写空间和包长 · 字节",ink,"start",11,600);
    const x=n=>8+(w-22)*n/262;
    [["腾出一段后",256,blue],["原包",262,orange],["短包",255,muted]].forEach(([label,n,c],i)=>{
      const y=42+i*46;
      txt(0,y,label+"  "+n,ink,"start",11);
      s.line(8,y+14,x(n),y+14,c,8);
    });
    s.line(x(256),46,x(256),163,ink,1,"2 3");
    txt(0,189,"原包还差 6 字节，短包能放下",ink,"start",11,600);
  },"本机模拟 · 原包 163 次拒发时有一个注册段在队。蓝色为保持额度和其余队列项不变的推算。能放下不保证及时送达。"],
  ["收到确认时，上层读完了吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(210);
    txt(0,15,"最小回报额度 · 段（每段 256 字节）",ink,"start",11,600);
    const x=n=>6+(w-12)*n/8;
    [["上层暂停读取",1,orange],["暂停写回确认",6,blue]].forEach(([label,n,c],i)=>{
      const y=50+i*54;
      txt(0,y,label,ink,"start",11);txt(w,y,n+" 段",c,"end",11,600);
      line(x(0),y+16,x(8),y+16,muted,1);
      line(x(0),y+16,x(n),y+16,c,7);
      line(x(2),y+7,x(2),y+25,ink,1);
    });
    txt(0,161,"竖线为主状态包所需的 2 段",ink,"start",11,600);
    txt(0,188,"额度充足时，确认仍可能晚到",muted,"start",11);
  },"本机模拟 · 两档速率各暂停 65 毫秒，最低回报额度一致。仅表示对端回报的窗口，发送端还有本地队列限制。"],
  ["现有记录能看出 Router 版本吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(678);
    txt(0,16,"候选源码能提供哪些信息",ink,"start",11,600);
    [["查询版本","两版均有",blue],["串口累计统计","仅 471d48f27ef3",blue],["逐段确认时刻","两版均缺",orange]].forEach(([label,value,c],i)=>{
      const y=51+i*39;
      txt(0,y,label,ink,"start",11);txt(w,y,value,c,"end",11,600);
      line(0,y+12,w,y+12,muted,0.5);
    });
    txt(0,177,"实机运行版本待核对",muted,"start",11);
    line(0,193,w,193,s.rule);
    txt(0,216,"本地历史候选 · 文件标记缺几项",ink,"start",11,600);
    [["原版",5],["仅记录连接",3],["短时计时",2],["逐段历史（两份）",0]].forEach(([name,n],i)=>{
      const y=243+i*34;
      txt(0,y,name,ink,"start",11);txt(w,y,n+" / 6",n?orange:blue,"end",11,600);
      line(3,y+9,w-3,y+9,s.rule,4);
      if(n)line(3,y+9,3+(w-6)*n/6,y+9,orange,4);
    });
    txt(0,381,"标记齐全仍需核对运行时响应",muted,"start",11);
    line(0,397,w,397,s.rule);
    txt(0,421,"同进程重连 · 本机回放",ink,"start",11,600);
    txt(0,446,"原连接 12 次匹配，重连 12 次弃用",blue,"start",11);
    txt(0,471,"停止后读回 · 2 份归档与原件一致",ink,"start",11,600);
    txt(0,495,"读前换连接 2 次未发，读后换 2 次弃用",orange,"start",11);
    line(0,514,w,514,s.rule);
    txt(0,538,"应用侧查询前 · 12 月 21 日模拟",ink,"start",11,600);
    txt(0,559,"身份未核实 10 次，发出查询 0 次",blue,"start",11);
    txt(0,580,"连接稳定 2 次，归档均一致",orange,"start",11);
    line(0,594,w,594,s.rule);
    txt(0,615,"独立进程模拟 · 到达 / 采纳 / 停止覆盖",ink,"start",11,600);
    [["读完退出", "340 / 335 / 5"],["读 32 B 后退出","330 / 329 / 1"]].forEach(([name,n],i)=>{
      txt(0,639+i*23,name,ink,"start",11);txt(w,639+i*23,n,blue,"end",11,600);
    });
  },"正常与缺帧各测五种身份异常，均未发查询。此前 7 组命名空间模拟，三方相同 1 组、不同 2 组、实例变化 2 组、无法核实 2 组。独立进程两组各 12 窗，24 次停止均采纳。12 份残片不计入逐段历史。此前同一进程的两个客户端核对 34 段历史，内容相符。340 条到达，336 条采纳，4 条由停止覆盖。观察端关闭后原连接继续收发，12 次停止均被模拟 MCU 采纳。三方指检查进程、Router 和容器主进程。备份能确认挂载，现场进程关系仍未知。停止后回放正常和缺帧两份模拟回执，六次均保留原始采集。前一批模拟进程号不变，使用 Bridge 0.5.0 在应答后重连。未验证现场 Linux 进程身份。文件标记为 471d48f 原版及本地扩展，5 份 ARM64 文件各核对两套启动参数。上半部分为本机源码对照 · 0.11.0 和 471d48f27ef3。后者在启用串口时注册统计查询。没有调用设备接口。"],
  ["累计统计会漏掉停读吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(231);
    txt(0,15,"能确认超过 1 KiB 的起点组合",ink,"start",11,600);
    [[5,10,10],[10,20,20],[20,12,40],[50,0,100]].forEach(([ms,n,total],i)=>{
      const y=44+i*40;
      txt(0,y,ms+" 毫秒间隔",ink,"start",11);
      txt(w,y,n+" / "+total,ink,"end",11,600);
      line(3,y+12,w-3,y+12,muted,1);
      if(n)line(3,y+12,3+(w-6)*n/total,y+12,n===total?blue:orange,7);
    });
    txt(0,211,"采样越稀，越容易漏掉这次停顿",muted,"start",11);
  },"两次 65 毫秒停读的本机回放。每隔 1 毫秒换一个采样起点，条长表示检出比例。各起点共用原记录，不能当作独立试验或现场概率。"],
  ["确认还差一段",s=>m2Comparison(s,"模拟第 5001 帧 · 需 262 B",[["首次可写", "0 B", 0], ["重试可写", "256 B", 0.9770992366412213]],"累计确认 21 → 22 · 仍需到 23"),
    "离线模拟。M2J2 模拟第 5001 帧的累计确认从 21 推进至 22。两次可写 0、256 B，均放不下 262 B。保持窗口和额度不变时还需确认到 23。Router 曾写出覆盖 23 的确认，其与 MCU 锁内检查的顺序未知。实机 157155 仍未归因。"],
  ["能确认运行中的 Router 吗",s=>m2Comparison(s,"包版本不能确认运行程序",[["服务处于活动状态", "2 / 2 次", 1], ["磁盘程序诊断标记", "0 / 6 项", 0]],"运行文件、串口参数和确认时刻未知"),
    "真机只读与本机源码对照。服务处于活动状态，软件包标为 0.11.0。两次核对均在启动参数处停止，程序名与预期不符，也无法确认进程和磁盘指向同一文件。磁盘程序可见版本标记，未见六项诊断标记。未查询通信历史。无法确认服务实际版本。原固件请求可靠模式，不能据包版本推断协商速率，也不能据此解释此前的缺帧。"],
  ["缺帧之前慢了多少",s=>m2Comparison(s,"Linux 解码间隔减 MCU 采样间隔",[["157154 · 下帧缺失", "+7.210 ms", 0.721], ["6954 · 下帧首发成功", "+8.536 ms", 0.8536]],"同轮配对时隙 · 间隔差不等于单程延迟"),
    "卸力实测存档复算。复核 12 月 19 日两轮记录。用窗口内 120 份电压快照和成功发送数还原每百次的排程。rt02 的 157154 帧安排了配对反馈，该轮 1800 条配对反馈均成功入队。157153 到 157154 的 MCU 采样间隔为 9.888 毫秒，Linux 解码间隔为 17.098 毫秒。同轮 6954 帧也有配对反馈，间隔差更大，下一帧首次发送成功。两轮共 359994 个可比位置。前一帧间隔差至少 2 毫秒的有 41847 个，包含全部 15 次首发受阻，也包含 41832 次首次成功。前后帧号能对齐，尚不能判断解码与拒发的先后。不能据此自动丢帧或停机。"],
  ["三段能救回下一帧吗",s=>{
    const {w,small,ink,muted,blue,green,orange,box,txt}=s;
    const fs=small?11:13, step=(w-8)/4;
    s.height(212);
    txt(w/2,14,"模拟 · 每格最多 256 B",ink,"middle",fs+1,600);
    for(const [y,name,parts,free] of [[42,"原排法",["256","6","256","7"],"确认一段后余 256 B"],[112,"三段方案",["256","6 + 7","256","空"],"确认一段后余 512 B"]]){
      txt(6,y,name,ink,"start",fs,600);
      txt(w-6,y,free,muted,"end",fs);
      parts.forEach((label,i)=>{
        const color=label==="空"?green:label==="6 + 7"?orange:i<2?blue:muted;
        box(6+i*step,y+10,step-4,28,color,4,.15);
        txt(4+(i+.5)*step,y+24,label,ink,"middle",fs,600);
      });
    }
    txt(w/2,173,"两组均假设对端读完首段再确认",ink,"middle",fs);
    txt(w/2,194,"没有确认时，两组都放不下下一帧",muted,"middle",fs);
  },
    "原库内存双端模拟。主状态 262 B，配对反馈 263 B。保留两个消息名与内容，把配对消息开头 7 B 接到主状态尾部。原库双端 78 组收发及 3 组确认丢失后的重传均逐字节一致。对端读完并确认首段后，原排法可写 256 B，新排法 512 B，下一帧主状态可以入队。只确认首段而不读，或尚无确认，新排法仍只剩 256 B。省下一段有条件地改善余量。样例中到主状态所在段结束，编码字节从 283 增到 290。暂未证明真机有这次确认，也未验证并发和指令延迟。第 157155 帧原因仍未知。"],
  ["省一段为何少了空间",s=>m2Comparison(s,"正常时 · 下一拍主状态可写空间",[["四段 · 8 窗", "1024 B", 1], ["三段 · 8 窗", "768 B", 0.75]],"默认确认等待 10 ms · 1 和 2 Mbps"),
    "Go Router 与模拟 MCU。主状态与配对反馈共 525 B。原排法四段，试验排法三段。第 3032 拍正常组中，配对末段离开限速器到覆盖它的确认进入反向限速器，中位数由 0.016 增到 8.131 毫秒。三段的最后一段在下一拍仍待确认。另将模拟 Router 确认等待从 10 改为 2 毫秒，三段组 4 窗都恢复到 1024 B，但窗口内独立确认数中位数从 70.5 增至 80。原库通常每两段触发一次确认。省下一段也会改变确认时机。下行暂停 65 毫秒时，三段多出的 256 B 仍放不下主状态，两种排法每窗都漏 6 帧。现场版本和第 157155 帧根因未定。"],
  ["最后一次等待要缩短吗",s=>m2Comparison(s,"13 ms 暂停 · 每组 4 窗缺帧合计",[["末次等 1000 µs", "4 帧", 1], ["末次等 400 µs", "3 帧", 0.75]],"12 ms 暂停时反向 · 分别漏 0 和 1 帧"),
    "原排法与模拟下行暂停。原排法 24 窗。仅在第三次因空间不足而获准重试时改变等待，保留四次尝试与 3400 微秒预算。一例模拟串口在首次尝试后 3090 微秒送达确认，3154 微秒处理，3172 微秒第四次尝试成功。另一例确认在 3414 微秒才到，第四次尝试也没救回。65 毫秒暂停时两组各缺 24 帧。缩短等待只在确认赶上检查时有用。两组短暂停顿合计各缺 4 帧。模拟 MCU 在同一线程处理收发，不能推断真机轮询节奏。"],
  ["Router 是怎样启动的",s=>m2Comparison(s,"服务和主进程的串口设置",[["起始速率", "115,200 bit/s", 0.0576], ["协商上限", "2,000,000 bit/s", 1]],"ttyHS1 · auto · 两个设置值都不是实测速率"),
    "19:45 真机只读。服务的启动进程号与主进程一致，启动参数逐字节相同。串口 /dev/ttyHS1，协议 auto。服务指定的程序名与软件包默认名称不同。默认路径下的文件摘要和 18:18 相同，含起始速率字样，未见协议和速率上限选项字样。确认了启动配置。程序名仅留分类，现有权限未能核实进程文件或应用容器与 Router 是否共享进程命名空间。包版本 0.11.0 无法证明活动程序的版本。未查通信历史。"],
  ["串口一直是起始速率吗",s=>m2Comparison(s,"命令到首次回显 · 同一 Linux 单调时钟",[["115200 最少需", "27.78 ms", 1], ["rt01 最短", "9.160 ms", 0.33], ["rt02 最短", "8.916 ms", 0.321]],"80 B 指令与至少 240 B 回显 · 假设未压缩 8N1"),
    "12 月 19 日真机归档复算。各 90,000 对从 Linux 开始提交卸力命令到首次回显该编号的接收时间。每端放宽 4 微秒，再将间隔放宽 5%。仍分别有 89,926 和 89,939 次短于 115200 所需时间。按同样算法，230400 也有反例。在上述假设下，两批均不能全程固定在 115200。最低限度的报文预算无法区分 1 和 2 Mbps。记录来自旧批次，不能认定今天的实际协商速率或解释 157155 缺帧。"],
  ["解码完还赶得上下一拍吗",s=>m2Comparison(s,"相对第 157154 帧采样 · MCU 时钟",[["取指最晚", "8.364 ms", 0.8364], ["解码最早", "8.525 ms", 0.8525]],"2 Mbps 假设 · 时钟速率差 ≤1% · 当拍完整回复"),
    "卸力归档条件复算。按图中假设并缩短 5% 线时，第 157154 帧在 Linux 解码完时，下一拍取指已过去至少 161 微秒。指令 78274 在第 157156 帧采纳。此时只压缩解码后的耗时也赶不上该拍。放宽钟速差至 5% 或不计舵机回包耗时，先后关系无法确定。不能据此解释两次可写 0 B。"]
]);

register("2.4","发出、收到和采纳为什么要分开计数？","单槽示意、卸力存档与离线联调 · 2026-12-21",[
  ["换源后还剩多久",s=>{
    const {w,txt,box,red,muted,small,orange}=s;
    s.height(253);
    txt(0,16,"Linux 单调时钟 · 间隔（ms）",muted,"start",12);
    const left=46,scale=(w-left-55)/15;
    const x=ms=>left+ms*scale;
    txt(0,49,"指令",muted,"start",11);
    txt(x(14),49,"14 ms",red,"middle",11,600);
    [[21160,13.680521],[45632,5.818804],[37238,12.506834]].forEach(([k,ms],i)=>{
      const y=79+i*41;
      txt(0,y,k,s.ink,"start",small?11:13);
      box(left,y-6,ms*scale,12,s.blue,3,.8);
      box(x(ms),y-6,(14-ms)*scale,12,orange,1,.32);
      txt(w,y,ms.toFixed(3),s.ink,"end",12,600);
    });
    s.line(x(14),60,x(14),184,red,1.5,"3 3");
    txt(w/2,206,"候选帧记录到下一次原发送入口",muted,"middle",small?11:13);
    txt(w/2,233,"10 处均不足 14 ms",red,"middle",14,600);
  },"固定其他日志时间，分别隐藏一个重试后被引用的状态。蓝色为可用间隔上限，橙色为不足部分。图中列 3 例。若改用后继状态且两条都发，下一次发送必须重排。14 ms 限制的是两次决策。另两例 1495、1400 的等待结果仍未定。见「等待会影响几次发送」和「跳过一次派发」。"],
  ["假设同拍抵达",s=>{
    const {w,small,txt,blue,orange,red,muted}=s;
    s.height(227);
    txt(0,18,"原代码片段 · 模拟 MCU 时钟 · µs",muted,"start",12);
    txt(w/2,52,"写入 41 在 199900，写入 42 在 200101",s.ink,"middle",small?11:14,600);
    [["200100","先取 41","下拍取 42",blue],["200102","只取 42","41 被覆盖",orange]].forEach(([at,a,b,c],i)=>{
      const y=99+i*45;
      s.box(0,y-18,w,36,c,5,.09);
      txt(9,y,"取指 "+at,c,"start",small?11:13,600);
      txt(w*.53,y,a,c,"middle",small?11:13,600);
      txt(w-8,y,b,c,"end",small?11:13,600);
    });
    txt(w/2,196,"两次写入相同，取指相差 2 µs",red,"middle",small?12:15,600);
  },"卸力分支的离线交错对照。两种顺序都能读到第二包的最新心跳，但只有后取指时第一包被覆盖。回调、取指、心跳和后续探针打点需要分别记录。实际抢占概率未知。"],
  ["第二轮实测",s=>{
    s.height(203);
    s.txt(0,18,"诊断窗口 · 30 分钟",s.muted,"start",12);
    stages(s,[["有效回调","90,000",s.blue],["覆盖","0",s.green],["采纳","90,000",s.green]],84);
    s.box(0,137,s.w,48,s.orange);
    s.txt(s.w/2,161,"时隙漏发 1 次 · 推理漏调度 9 次",s.orange,"middle",s.small?12:14,500);
  },"采纳序号连续，主机仍漏掉一次调度。未派发的时隙与派发后未采纳的指令要分别统计。"],
  ["实际派发间隔",s=>{
    const {w,txt,box,orange,small,muted}=s;
    s.height(404);
    txt(0,16,"Linux 发送入口 · 复核下限 14 ms",muted,"start",12);
    [[14,"12.120"],[19,"13.216"]].forEach(([pairs,minimum],i)=>{
      const y=55+55*i;
      txt(0,y,"rt0"+(i+1),s.ink,"start",12,600);
      txt(w,y,"最小 "+minimum+" ms",orange,"end",13,600);
      box(0,y+13,w,9,s.muted,3,.12);
      box(0,y+13,w*pairs/20,9,orange,3,.85);
      txt(w*.37,y,pairs+" 对",s.ink,"middle",small?12:13,600);
    });
    txt(0,160,"0",muted,"start",11);
    txt(w,160,"20 对",muted,"end",11);
    txt(w/2,181,"间隔小于 14 ms 的相邻派发",muted,"middle",12);
    s.line(0,201,w,201,s.rule);
    txt(0,226,"另做主机模拟 · 每组 320 个时隙",s.ink,"start",11,600);
    [["起算点","短通知间隔","漏发"],["决定发送","16 对","0 条"],["发送返回","0 对","15 条"]].forEach(([label,a,b],i)=>{
      const y=254+31*i;
      txt(0,y,label,i?s.ink:muted,"start",11);
      txt(w*.57,y,a,i===1?orange:muted,"middle",11,600);
      txt(w,y,b,i===2?orange:muted,"end",11,600);
    });
    txt(0,350,"原版最短入口间隔 14.045 ms",s.ink,"start",11,600);
    txt(0,376,"最短通知间隔却只有 0.619 ms",orange,"start",11,600);
  },"下图是复跑，统计模拟延迟后内存通知间隔不足 14 毫秒的对数。两组各有 16 次延迟，首批从返回计时少发 16 条。未测 MCU 采纳。上图两轮各漏一个卸力时隙。两轮采纳都没有跳号。用同一复核器检查后，两轮均明确阻断短间隔。14 ms 在旧调度中约束的是决定发送的时刻。"],
  ["等待会影响几次发送",s=>{
    const {w,txt,box,blue,orange,muted,small}=s;
    s.height(246);
    txt(0,14,"回放 · Linux 单调时钟 · 毫秒",muted,"start",12);
    const left=48,scale=(w-left-47)/9;
    [[45632,8.181196,1.079665],[66700,6.556214,.945238],[34133,4.430882,1.745980]].forEach(([id,next,second],j)=>{
      const y=53+j*55;
      txt(0,y+10,id,s.ink,"start",small?11:13,600);
      [next,second].forEach((v,k)=>{
        const pos=y+19*k,color=k?orange:blue;
        box(left,pos-5,v*scale,10,color,3,.86);
        txt(left+v*scale+6,pos,v.toFixed(3),color,"start",12,600);
      });
    });
    txt(0,205,"蓝 · 下一次发送",blue,"start",12,600);
    txt(w,205,"橙 · 再下一次",orange,"end",12,600);
    txt(w/2,232,"相对原发送入口的最小推迟量",muted,"middle",12);
  },"分别隐藏 10 个被引用的重试帧，等待后继，保留每次派发及决策间隔。10 处下一次发送都得延后，图中 3 处还会影响再下一次。只给出必要下界。实际解锁、选帧与采纳可能再变。"],
  ["跳过一次派发",s=>{
    const {w,txt,box,green,red,muted}=s;
    s.height(236);
    txt(0,14,"假设回放 · MCU 旧依据年龄（ms）",muted,"start",12);
    const x=v=>v*w/100;
    [["10 个重试位置 · 最大上界",63.704,green],["1495 · 下界",90.007,red],["1400 · 下界",89.944,red]].forEach(([name,v,c],i)=>{
      const y=47+54*i;
      txt(0,y,name,s.ink,"start",12);
      txt(w,y,v.toFixed(3),c,"end",13,600);
      box(0,y+13,x(v),10,c,2,.83);
      s.line(x(75),y+9,x(75),y+28,red,2);
    });
    txt(x(75),204,"75 到期",red,"middle",12,600);
    txt(w/2,224,"固定下一次原采纳时刻",muted,"middle",12);
  },"仅省去对应派发，其他采纳不动。10 处未越限，再延后两拍有 9 处确定越限。另两处压力例在原下次采纳前一拍已越限。两种边界分开读，不能据此开放跳帧。"],
  ["新帧能赶上吗",s=>{
    const {w,txt,line,dot,muted,ink,green,red,small}=s;
    s.height(254);
    txt(0,15,"指令 45633 · 模拟 MCU 时间 · µs",muted,"start",12);
    const x=v=>15+(v+125)*(w-30)/175;
    line(x(0),45,x(0),180,muted,1.2,"4 3");
    txt(x(0),34,"取指 0",muted,"middle",12);
    [["派发先取锁 · 91848",-99,"提前 99",green],["接收先取锁 · 91849",25,"晚 25",red]].forEach(([name,t,label,c],i)=>{
      const y=89+68*i;
      txt(0,y-24,name,ink,"start",small?12:14,550);
      line(x(-125),y,x(50),y,s.rule,2);
      line(x(0),y,x(t),y,c,4);
      dot(x(t),y,5,c);
      txt(x(t),y+20,label,c,"middle",12,600);
    });
    txt(w/2,211,"前者被采纳，后者被 45634 覆盖",ink,"middle",small?12:14,600);
    txt(w/2,237,"假设相位 6 ms · 回调延迟 5.2 ms",muted,"middle",12);
  },"虚拟时钟对照。接收先拿锁，主机引用更新的反馈，发送也更晚。改变时钟相位后两种顺序可能都赶上，或都错过。两组都没有超过 75 ms，只有后一组采纳跳号。实机先后关系仍待测。"],
  ["没超时也会跳号",s=>{
    const {w,txt,box,line,blue,orange,muted,red}=s;
    s.height(206);
    txt(0,16,"首次跳号时的旧依据年龄（ms）",muted,"start",12);
    const x=t=>w*t/86;
    [[50.05,"少收一条",blue],[60.05,"按序迟到 40 ms",orange]].forEach(([age,label,c],i)=>{
      const y=68+i*58;
      txt(0,y-17,label,c,"start",12,600);
      box(0,y,x(age),11,c,3,.82);
      txt(x(age)+6,y+6,age.toFixed(2),c,"start",12,600);
    });
    line(x(75),45,x(75),148,red,1.5,"3 3");
    txt(x(75),33,"75",red,"middle",12,600);
    txt(w/2,178,"第二组发 31 · 收 31 · 采纳 30",s.ink,"middle",12,600);
  },"第二组恢复后按序送到，但在控制循环取指前发生覆盖。整段最老 70.05 ms，仍低于 75 ms。指令顺序和反馈年龄要分别核对。"],
  ["送到后有几条被覆盖",s=>{
    const {w,txt,box,blue,muted,green,red}=s;
    s.height(602);
    txt(0,15,"35 轮成功导出 · 每轮记录 64 拍",muted,"start",12);
    [["回调与主机派发相符","1,089 条",blue],["控制循环取用","1,083 条",green],["取用前被覆盖","6 条",red]].forEach(([k,n,c],i)=>{
      const y=53+43*i;
      box(0,y-16,w,32,c,4);
      txt(10,y,k,s.ink,"start",12);
      txt(w-10,y,n,c,"end",13,600);
    });
    txt(w/2,184,"另 1 轮主机日志未通过，未计入",muted,"middle",12);
    s.line(0,207,w,207,s.rule);
    txt(0,230,"另做双端模拟 · 第 3038 拍 · 毫秒",s.ink,"start",11,600);
    [["派发策略","取用前","取用后"],["原调度","81.436","20.598"],["返回后等候","80.427","60.543"]].forEach(([name,a,b],i)=>{
      const y=260+i*32;
      txt(0,y,name,i?s.ink:muted,"start",11);
      txt(w*.62,y,a,i?red:muted,"end",11,600);
      txt(w,y,b,i?blue:muted,"end",11,600);
    });
    txt(0,356,"两组旧依据都超过 75 毫秒",red,"start",11,600);
    txt(0,382,"上一拍取用后，延迟包才到达",s.ink,"start",11);
    txt(0,405,"分别晚 84 和 1741 微秒",muted,"start",11);
    s.line(0,425,w,425,s.rule);
    txt(0,450,"复核 36 窗 · 旧依据过期的 38 拍",s.ink,"start",11,600);
    [["没有新包",25,red],["换入未过期依据",12,blue],["换入过期依据",1,red]].forEach(([name,n,c],i)=>{
      const y=479+i*32;
      txt(0,y,name,s.ink,"start",11);
      box(112,y-6,(w-152)*n/25,10,c,2,.82);
      txt(w,y,n+" 拍",c,"end",11,600);
    });
    txt(0,579,"换入新依据也不能补回过期的授权",red,"start",11,600);
  },"末图复用 20 窗和写前复查 16 窗。模拟编号从 1 开始时，9 窗过期退出，11 窗覆盖退出，16 窗走完。中表是另外 20 窗中的两个过期样本，按模拟 MCU 时钟计算反馈年龄。1 Mbps，主机请求暂停 36 毫秒，实测分别为 43.663 和 45.053 毫秒。上图采样期暂停的 36 轮都读回了板端记录，1 轮停止时末次派发检查无效。35 轮中 6 次覆盖均在下行暂停时出现。其余 3,060 次派发不在配对窗口内，去向另查。"],
  ["停止后还会派发吗",s=>{
    const {w,txt,box,blue,green,muted,orange}=s;
    s.height(238);
    txt(0,16,"自然出现的 1 轮 · 相对停止返回",muted,"start",12);
    stages(s,[["停止返回","0 微秒",blue],["再次检查","+22.7 微秒",orange],["拒绝","未发送",green]],69);
    s.line(0,109,w,109,s.rule);
    txt(0,134,"模拟对端 · 共 36 轮",muted,"start",12);
    box(0,150,w*29/36,16,green,3,.85);
    box(w*29/36+2,150,w*7/36-2,16,orange,2,.85);
    txt(0,187,"只取停止 29 轮",green,"start",12,600);
    txt(w,187,"替代上一条 7 轮",orange,"end",12,600);
    txt(w/2,218,"均取到停止，未验证实物卸力",s.ink,"middle",12,600);
  },"16 轮自然调度中有 1 轮在停止返回后检查。另 16 轮刻意延后，各拒绝一次。4 轮读页时停止，均取消读回。36 轮中有 7 轮同一拍收到两条指令，只取最后的停止。旧版 2 份失效日志仍拒绝。"],
  ["短包能让指令赶上吗",s=>{
    const {w,txt,blue,red,green,ink,muted}=s;
    s.height(420);
    const a=w*.66,b=w*.91;
    txt(0,15,"每组 48 轮",muted,"start",12);
    txt(a,15,"262 B",blue,"middle",12,600);
    txt(b,15,"255 B",ink,"middle",12,600);
    [["状态未发 · 帧",122,86,green],["旧依据过期 · 拍",128,118,ink],["新依据过期 · 拍",14,12,ink],["取指前覆盖 · 条",0,8,red]].forEach(([name,left,right,c],i)=>{
      const y=48+i*35;
      s.line(0,y-18,w,y-18,s.rule);
      txt(0,y,name,ink,"start",12);
      txt(a,y,String(left),blue,"middle",14,600);
      txt(b,y,String(right),c,"middle",14,600);
    });
    txt(0,193,"两组各有 30 轮旧依据过期",muted,"start",12,600);
    s.line(0,212,w,212,s.rule);
    txt(0,234,"另测短包 · 每组 6 窗",ink,"start",11,600);
    txt(a,257,"原调度",blue,"middle",11,600);
    txt(b,257,"等回显",ink,"middle",11,600);
    [["取用前覆盖 · 条",3,0,green],["旧依据过期 · 拍",4,6,red],["未用时隙 · 个",2,4,ink]].forEach(([name,left,right,c],i)=>{
      const y=282+i*26;
      txt(0,y,name,ink,"start",11);
      txt(a,y,String(left),blue,"middle",12,600);
      txt(b,y,String(right),c,"middle",12,600);
    });
    s.line(0,352,w,352,s.rule);
    txt(0,376,"终止卸力 · 24 窗模拟",ink,"start",12,600);
    txt(0,401,"接收到取用 1.364 至 11.358 毫秒",muted,"start",12);
  },"末行采用模拟 MCU 时钟。24 份原件通过，24 份多计反例均被拒绝。未测物理断能。上表每组 3,072 拍。短包只缩短方法名，少漏 36 帧，首批与第二批各有 8 条取用前覆盖。下表是另一次模拟。等待采纳回显后没有覆盖，旧依据过期仍在。继续使用原包长和重试策略。"],
  ["第 157155 帧能留下吗",s=>{
    const {w,txt,blue,green,orange,ink,muted,box}=s;
    s.height(202);
    txt(0,14,"合成输入 · 在 157155 帧拒发",muted,"start",12);
    txt(0,46,"157129",ink,"start",12);
    txt(w,46,"157168",ink,"end",12);
    const dx=w/40;
    for(let i=0;i<40;i++)box(i*dx,62,dx-1,23,i===26?orange:i===27?green:blue,1,i===26||i===27?1:.34);
    txt(0,112,"157155",orange,"start",13,600);
    txt(72,112,"报告线程最终拒发",ink,"start",12);
    txt(0,140,"157156",green,"start",13,600);
    txt(72,140,"控制线程看到标记",ink,"start",12);
    s.line(0,159,w,159,s.rule);
    txt(0,183,"保留触发前 27 拍和之后 12 拍",ink,"start",12,600);
  },"这次借用历史帧号测试记录范围。第 3000–3063 拍的原明细不变。新增窗口只保存首次异常附近最多 40 拍。末尾来不及记录的拒发另查发送日志。未还原现场取指。"],
  ["推理暂停时谁还在发",s=>{
    const {w,txt,ink,muted,blue,green}=s;
    s.height(414);
    txt(0,14,"只计在暂停区间内完成的派发",muted,"start",12);
    stages(s,[["独立派发","33 条",blue],["模拟接收","33 条",blue],["随后采纳","33 条",green]],68);
    s.line(0,121,w,121,s.rule);
    txt(0,145,"另看 56 轮全程",muted,"start",12);
    txt(0,169,"4,932 条收到，4,923 条取用",ink,"start",12,600);
    txt(0,191,"余下 9 条在末段被停止指令覆盖",muted,"start",12);
    s.line(0,209,w,209,s.rule);
    txt(0,233,"另做分段回放 · 各 12 次 · 中位数 (ms)",ink,"start",11,600);
    txt(0,256,"每次请求暂停 12 ms，按实际时间核对",muted,"start",11);
    [["推理调用",18.192],["写记录取锁",18.047],["提交判断取锁",18.045]].forEach(([label,n],i)=>{
      const y=286+i*32;
      txt(0,y,label,ink,"start",11);
      s.line(92,y-4,92+(w-152)*n/20,y-4,blue,5);
      txt(w,y,n.toFixed(3),ink,"end",11,600);
    });
    txt(0,380,"36 次暂停均落在预期区间",ink,"start",11,600);
    txt(0,401,"不能反推现场等待原因",muted,"start",11);
  },"下图按本机单调时钟计时，暂停分别放在推理返回前、写记录和提交判断两次取锁处。上图派发线程独立选取最新可用反馈。33 条均为卸力指令，靠指令号和反馈来源核对后续采纳，不能断言采纳也在主机暂停区间内。主机和模拟 MCU 各用自己的时钟。"],
  ["什么时候查过期",s=>{
    const {w,txt,ink,muted,blue,red,box}=s;
    s.height(706);
    txt(0,16,"20 次过期中，当时能发现几次？",muted,"start",12);
    const left=96,right=w-32;
    [["应用收到",0],["主机入队",1],["板端收到",13],["取用检查",20]].forEach(([name,n],i)=>{
      const y=50+36*i;
      txt(0,y,name,ink,"start",12,550);
      box(left,y-6,right-left,11,s.rule,3,.5);
      if(n)box(left,y-6,(right-left)*n/20,11,blue,2,.83);
      txt(w,y,n+"",ink,"end",13,600);
    });
    txt(0,199,"有 7 次在最后的等待中过期",red,"start",12,600);
    s.line(0,219,w,219,s.rule);
    txt(0,244,"另外 4 窗 · 主机请求暂停 80 毫秒",ink,"start",11,600);
    [["策略","超龄写出","旧依据过期"],["沿用决定","2 / 2","每窗 5 拍"],["写前复查","0 / 2","每窗 5 拍"]].forEach(([name,a,b],i)=>{
      const y=273+31*i;
      txt(0,y,name,i?ink:muted,"start",11);
      txt(w*.57,y,a,i?blue:muted,"end",11,600);
      txt(w,y,b,i?red:muted,"end",11,600);
    });
    txt(0,367,"拦住超龄发送，旧依据仍会过期",red,"start",11,600);
    s.line(0,390,w,390,s.rule);
    txt(0,414,"占住发送锁 · 周期包实际发出次数",ink,"start",11,600);
    [["本机对照","旧版","新版"],["仍有效","8 / 8","8 / 8"],["已请求停止","8 / 8","0 / 8"],["等锁过期","4 / 4","0 / 4"]].forEach(([label,a,b],i)=>{
      const y=441+i*27;
      txt(0,y,label,i?ink:muted,"start",11);
      txt(w*.68,y,a,i>1?red:ink,"end",11);
      txt(w,y,b,i?blue:muted,"end",11,600);
    });
    txt(0,554,"取消周期包后，终止包仍要等待解锁",red,"start",11,600);
    s.line(0,574,w,574,s.rule);
    txt(0,598,"本机缓冲区满 · 新版终止包送达",ink,"start",11,600);
    [["拒发后排空","4 / 4",blue],["持续堵塞","0 / 4",red]].forEach(([label,count,color],i)=>{
      const y=626+27*i;
      txt(0,y,label,ink,"start",11);
      txt(w,y,count,color,"end",11,600);
    });
    txt(0,682,"周期包及时退出，仍可能发不出终止包",red,"start",11,600);
  },"末表为 Mac 本机试验，填入 8192 字节，发送超时设为 200 毫秒。持续堵塞时终止约 202 毫秒后失败。未测物理卸力。上方等锁表各 20 次。带采集和精简记录的新版各另做 20 次，结论相同。已请求停止者单列，不与超时重复统计。中表为双端模拟，主机接收至首次写入和板端采样至取用前分别计时，界限均为 75 毫秒。上图前两行分别从应用接收、任务入队算到主机决定，后两行从板端采样算到收到指令或取用检查。7 次到达后又等了 8.49–10.49 ms。各行是同一批事件，不能相加。"],
  ["最后一帧去了哪里",s=>{
    const {w,txt,ink,blue,muted,box}=s;
    s.height(204);
    txt(0,15,"以停止调用返回为零点 · 毫秒",muted,"start",12);
    [["−7.37","183360 帧回调已启动"],["0","停止调用返回"],["+1.96","183361 帧入队"],["+2.01","回调启动，未发布"]].forEach(([t,label],i)=>{
      const y=48+34*i;
      txt(0,y,t,blue,"start",12,650);
      txt(74,y,label,ink,"start",12,550);
      if(i===1)s.line(0,y+16,w,y+16,s.rule);
    });
    txt(0,191,"停止后无新状态发布或派发",s.green,"start",12,600);
  },"第 183361 帧在测量结束后、停止指令被模拟端取用之前发出。主机调度回调时停止已返回，未进入发布。该帧保留在队列记录里。模拟端收到并取用零来源停止指令，不证明真实卸力。"],
  ["派发没有跳号，为什么还会晚",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(586);
    txt(0,15,"第 7876 帧附近 · ms",muted,"start",12);
    [["模拟端相邻采样",83.866],["限速器相邻输入",92.700],["主机相邻派发",102.092]].forEach(([n,v],i)=>{
      const y=45+i*28;
      txt(0,y,n,ink,"start",12);txt(w,y,v.toFixed(3),orange,"end",13,600);
    });
    s.line(0,120,w,120,s.rule);
    txt(0,143,"同一条指令 3938",ink,"start",12,600);
    txt(0,169,"提交到派发判断",muted,"start",12);txt(w,169,"0.193",blue,"end",13,600);
    txt(0,196,"取用时反馈年龄",muted,"start",12);txt(w,196,"89.390",s.red,"end",13,600);
    s.line(0,217,w,217,s.rule);
    txt(0,246,"另查三处实测 · 锁内记录至派发 (ms)",ink,"start",12,600);
    [["过期拍","原来源","最新记录"],["75610","34.118","1.492"],["3540","57.684","1.086"],["24322","50.218","40.021"]].forEach(([k,a,b],i)=>{
      const y=271+i*25;
      txt(0,y,k,i?ink:muted,"start",11);
      txt(w*.53,y,a,i?ink:muted,"middle",11);
      txt(w,y,b,i===3?orange:i?blue:muted,"end",11,600);
    });
    txt(0,379,"固定时序回放 · 19 拍中仍有 5 拍过期",orange,"start",11,600);
    s.line(0,402,w,402,s.rule);
    txt(0,426,"原记录 · 后继派发已错过上一拍取用",ink,"start",11,600);
    [["直接按接收先后",3],["每微秒至少 900 ns",4],["每微秒至少 990 ns",6]].forEach(([label,n],i)=>{
      const y=455+32*i;
      txt(0,y,label,muted,"start",11);
      s.line(120,y-4,w-51,y-4,s.rule,6);
      s.line(120,y-4,120+(w-171)*n/19,y-4,i?orange:blue,6);
      txt(w,y,n+" / 19",ink,"end",11,600);
    });
    txt(0,547,"各行含前一行 · 时钟换算为假设",muted,"start",11);
    txt(0,570,"13 拍仍无法定位",ink,"start",11,600);
  },"末图取四批卸力存档，按 MCU 微秒至 Linux 纳秒的最低换算率回看半秒内记录，另留 5 微秒。上表为旧指令，末图查后继指令。上方三个间隔来自不同观察点，不能相加。模拟端采样取 7876 到 7877，限速器入口取 7875 到 7876，派发来源取 7874 到 7876。限速器读到 7876 后用 1.649 ms 转完。主机按收到数据的时间判断，会漏掉此前的等待。下表取 Linux 上同一派发入口与两条反馈锁内记录之差。第一行来自完整查询，后两行来自轻量查询。仅在卸力回放中假设选择最新反馈，不能直接给动作换源。"],
  ["读完的反馈还来得及用吗",s=>{
    const {w,txt,ink,muted,red,blue}=s;
    s.height(431);
    txt(0,15,"第 3034 拍取用第 3032 帧",ink,"start",12,600);
    txt(0,45,"反馈年龄 · 模拟端毫秒",muted,"start",11);
    const x=n=>6+n*(w-12)/105;
    s.line(x(0),86,x(105),86,s.rule,4);
    s.line(x(0),86,x(75),86,blue,4);
    s.line(x(75),66,x(75),106,red,1.5);
    s.line(x(89.635),86,x(99.671),86,red,8);
    txt(x(0),109,"0",muted,"start",11);
    txt(x(75)-5,109,"75 ms 时限",red,"end",11);
    txt(w,65,"实际",red,"end",11);
    txt(0,149,"89.635–99.671 ms",red,"start",15,600);
    txt(0,181,"提前读完，4 次取用仍全部过期",ink,"start",12);
    s.line(0,207,w,207,s.rule);
    txt(0,232,"另查 1474 · Linux 派发入口为 0 ms",ink,"start",11,600);
    [["3535 锁内打点","−1.086"],["3536 解码后打点","−0.507"],["1474 派发","0"],["3536 锁内打点","+1.742"]].forEach(([label,v],i)=>{
      const y=261+26*i;
      txt(0,y,label,i===2?blue:ink,"start",11);
      txt(w,y,v,i===2?blue:ink,"end",11,600);
    });
    txt(0,375,"回放 · 原版取 3532，独立卸力取 3535",ink,"start",11,600);
    txt(0,402,"13 条后继指令中 11 条可选更新反馈",muted,"start",11);
  },"下方时刻来自轻量组卸力实测，来源选择为独立空时隙模拟，未复现实际等待时长。上方主状态入队后模拟线程暂停 82 毫秒。提前发送的两段都在恢复前读完，取用仍须等待控制线程。时序按同帧核对，反馈年龄仅用模拟端时钟。"],
  ["查长间隔会漏掉哪一帧",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(215);
    txt(0,15,"12 次提交间隔达到 20 毫秒",ink,"start",12,600);
    const left=Math.min(w*.55,148);
    [["采样时已拉开",5],["单次发送尝试较长",1],["入队后等待轮询",3],["读入后才到门槛",3]].forEach(([label,n],i)=>{
      const y=48+i*26,x=left+(w-left-30)*n/5;
      txt(0,y,label,ink,"start",11);s.line(left,y-4,x,y-4,blue,7);
      txt(w-1,y,n+" 次",ink,"end",11,600);
    });
    s.line(0,147,w,147,s.rule);
    txt(0,172,"另一次跳号 · 少了第 106662 帧",orange,"start",12,600);
    txt(0,195,"前后只隔 10.296 毫秒，单查时长会漏掉",muted,"start",11);
  },"按每次记录中能看见的等待分组。不同阶段会重叠，不能把等待全部相加。"],
  ["回调间隔里，哪一段最长",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(209);
    txt(0,16,"两次回调间隔 · 毫秒",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"至 10785",muted,"middle",11);txt(b,50,"至 10786",muted,"middle",11);
    [["解码后至记录", "157.499", "180.571"], ["到下次回调", "5.262", "0.828"], ["合计", "162.761", "181.399"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"两段均用同一时钟，未测网络传输",muted,"start",11);
  },"第一段从上一帧解码后取时到锁内记录取时。里面有等待也有处理，不能把整段当成等锁。"],
  ["分小块就能避免等待吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(209);
    txt(0,16,"分组后请求暂停 50 µs · 中位数",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"整包",muted,"middle",11);txt(b,50,"每 32 帧",muted,"middle",11);
    [["最长空档 ms", "8.545", "1.568"], ["编码耗时 ms", "8.564", "11.906"], ["输出内容", "原样", "逐字一致"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"仅拆分并请求暂停 0 µs 没有改善",muted,"start",11);
  },"Mac 每组 32 次，另一个线程尝试每毫秒取时。只计编码期间的空档。没有验证板端、网络或真实派发。"],
  ["中途导出会打断观测吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(222);
    txt(0,14,"模拟线程最迟唤醒 · 毫秒",ink,"start",12,600);
    txt(0,36,"只在末尾导出",blue,"start",11);
    txt(w*.5,36,"中途加一次",orange,"start",11);
    [["观测窗内",0.62,22],["末尾读回",20.75,22.63]].forEach(([label,a,b],i)=>{
      const y=59+i*72;
      txt(0,y,label,ink,"start",11,600);
      [a,b].forEach((v,j)=>{
        const x=(w-52)*v/24,c=j?orange:blue;
        s.box(0,y+11+j*20,x,11,c,2,.86);
        txt(x+5,y+17+j*20,v.toFixed(2),c,"start",11,600);
      });
    });
    txt(0,207,"每组 12 轮的中位数 · 末尾仍有延迟",muted,"start",11);
  },"在 Mac 回放两份快照。中途导出时，12 轮窗内最长唤醒延迟都与编码重叠。原控制器锁内的状态计算由缓存代替，不能据此判定板端原因。"],
  ["最后一次读回后，回调间隔还会变长吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(231);
    txt(0,14,"最近 1,000 次回调间隔的最大值 · 毫秒",ink,"start",12,600);
    [[11777,181.399],[11905,202.817],[11956,202.817]].forEach(([seq,v],i)=>{
      const y=43+31*i,c=i===1?orange:blue,l=(w-122)*v/210;
      txt(0,y,String(seq),ink,"start",11);
      s.box(49,y-7,l,14,c,2,.87);
      txt(55+l,y,v.toFixed(3),c,"start",11,600);
    });
    txt(0,136,"11777 至 11905 帧 · 漏 12 个调度时隙",ink,"start",11);
    const x=w*85/128;
    s.box(0,149,x-1,24,orange,2,.19);s.box(x,149,w-x,24,blue,2,.13);
    txt(x/2,161,"85 个间隔含新峰值",ink,"middle",11,600);
    txt((x+w)/2,161,"43 个可核对",ink,"middle",11);
    txt(0,194,"11905 至 11956 帧 · 再漏 2 个时隙",ink,"start",11);
    txt(0,216,"滚动峰值保留，无法据此判断再次发生",muted,"start",11);
  },"序号和接收数一致。第 11777 至 11862 帧之间缺 84 帧明细，覆盖 85 个相邻间隔。新峰值位于其中，具体帧和原因未知。"],
  ["导出时新来的反馈还能留下吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(217);
    txt(0,14,"起点 10779 至 11777 · 保留 999 帧",ink,"start",12,600);
    txt(0,39,"两次长间隔均可复算 · 漏 18 个时隙",muted,"start",11);
    txt(0,70,"Mac 各阶段耗时中位数 · 毫秒",ink,"start",12,600);
    [["锁内复制",0.015],["锁外核对",3.171],["紧凑编码",0.197]].forEach(([name,v],i)=>{
      const y=99+i*30,c=i===1?orange:blue,l=(w-135)*v/3.2;
      txt(0,y,name,ink,"start",11);
      s.box(71,y-7,Math.max(1,l),14,c,1,.85);
      txt(76+l,y,v.toFixed(3),c,"start",11);
    });
    txt(0,196,"末次快照后的明细仍然缺失",muted,"start",11);
  },"复用已有缓存，锁内最多取 4,096 条事件引用。图示为第二轮 32 次回放，混入模拟事件。实机上的恢复时刻和调度开销仍待核对。"],
  ["收尾变快，为什么还会漏调度",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(233);
    txt(0,15,"收尾处理耗时中位数 · 毫秒",ink,"start",12,600);
    txt(0,38,"重新解析整包",orange,"start",11);
    txt(w*.53,38,"保留起点帧",blue,"start",11);
    [[18.49,1.37],[17.24,1.50]].forEach((values,i)=>{
      const y=64+i*53;
      txt(0,y+9,i?"第二轮":"第一轮",ink,"start",11);
      values.forEach((v,j)=>{
        const l=(w-99)*v/19,c=j?blue:orange;
        s.box(50,y-6+19*j,l,12,c,1,.88);
        txt(55+l,y+19*j,v.toFixed(2),c,"start",11);
      });
    });
    txt(0,168,"两轮合计 · 保留起点帧",ink,"start",11,600);
    txt(0,190,"收尾漏 0 个控制时隙，整窗仍漏 3 个",ink,"start",11);
    txt(0,213,"不读取的对照组整窗漏 0 个",muted,"start",11);
  },"每轮每组 6 窗。收尾从响应生成后等待约 250 毫秒开始计时。保留起点避免重解析，整份响应仍在前段生成。这里只测本机线程及内存接收端。"],
  ["哪种读回方式更少打断调度",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(226);
    txt(0,15,"漏掉的调度时隙 · 每组 18 窗合计",ink,"start",12,600);
    const x=w*.58,y=w*.86;
    txt(0,45,"读回方式",muted,"start",11);
    txt(x,45,"控制",muted,"middle",11);
    txt(y,45,"卸力派发",muted,"middle",11);
    [["不读取",0,0],["立即编码",4,2],["延后整包",9,4],["延后分段",0,0]].forEach(([name,a,b],i)=>{
      const h=72+i*27;
      txt(0,h,name,ink,"start",11);
      txt(x,h,String(a),a?orange:blue,"middle",12,600);
      txt(y,h,String(b),b?orange:blue,"middle",12,600);
    });
    txt(0,186,"每 32 帧分段 · 编码多用约 3 至 4 毫秒",ink,"start",11);
    txt(0,209,"仅在 Mac 上对照，板端结果仍未知",muted,"start",11);
  },"延后整包的遗漏全部出现在收尾阶段。分段组本次没有观察到遗漏。每轮的窗口来自同一进程内的连续试验，不能据此估算实机故障率。"],
  ["分段编码能消除锁等待吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(226);
    txt(0,15,"漏掉的控制时隙 · 每格 8 窗合计",ink,"start",12,600);
    const x=[w*.47,w*.69,w*.9];
    ["不读","整包","分段"].forEach((v,j)=>txt(x[j],45,v,muted,"middle",11));
    [["无注入",0,2,0],["仅计算",0,4,0],["持锁计算",5,12,10]].forEach(([name,...values],i)=>{
      const h=76+i*30;
      txt(0,h,name,ink,"start",11);
      values.forEach((v,j)=>txt(x[j],h,String(v),v?orange:blue,"middle",12,600));
    });
    txt(0,175,"两种负载均消耗约 30 毫秒 CPU 时间",ink,"start",11);
    txt(0,201,"持锁时即使不读也会漏调度",muted,"start",11);
  },"仅计算和持锁计算使用相同的模拟负载。整包与分段均在观测后编码。每个导出窗都保留跨编码反馈。实机根因未确定。"],
  ["发送还没返回，接收线程能拿到锁吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(327);
    txt(0,15,"反馈线程从尝试到取得锁 · 毫秒",ink,"start",12,600);
    txt(0,43,"发送线程暂停位置 · 每组 4 次",muted,"start",11);
    [["通知返回前","93.236 至 100.183",orange],["控制步骤返回后","0.004 至 0.019",blue]].forEach(([label,value,c],i)=>{
      const y=75+34*i;
      txt(0,y,label,ink,"start",11);txt(w-1,y,value,c,"end",12,600);
    });
    txt(0,148,"另查 104 轮模拟 · 取锁最长 0.095 毫秒",ink,"start",11);
    txt(0,183,"双向通信 · 解除堵塞前处理完的反馈",ink,"start",12,600);
    [["发送持锁","0 / 54",orange],["锁外发送","54 / 54",blue]].forEach(([label,value,c],i)=>{
      const y=211+27*i;
      txt(0,y,label,ink,"start",11);
      s.box(75,y-10,w-149,9,muted,2,.18);
      if(i)s.box(75,y-10,w-149,9,blue,2,.9);
      txt(w-1,y,value,c,"end",12,600);
    });
    txt(0,277,"锁外发送仍阻塞约 133 至 138 毫秒",orange,"start",11,600);
    txt(0,302,"反馈能先处理，停止仍需等发送返回",ink,"start",11);
  },"模拟端只收卸力指令。两组都在接收线程开始尝试取锁后暂停发送线程。等待包括同步标记和调度开销。下图另用 Bridge 0.5.0 与本机套接字，每组 6 轮写入堵塞。计时为主机单调时钟，未连接实机。"],
  ["停止时能撤回还没写出的包吗",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(265);
    txt(0,16,"本机独立连接 · 对端实际收到的包",ink,"start",12,600);
    [["正常 · 5 轮","普通和终止"],["停止后恢复 · 10 轮","仅终止"],["普通包过期后恢复 · 5 轮","仅终止"],["持续堵塞 · 15 轮","均未收到"],["断开 · 5 轮","均未收到"]].forEach(([label,value],i)=>{
      const y=51+i*30;
      txt(0,y,label,ink,"start",11);
      txt(w-1,y,value,i<3?blue:orange,"end",11,600);
    });
    txt(0,204,"持续堵塞时，约 75 至 76 毫秒报告失败",orange,"start",11);
    txt(0,230,"普通包和终止包都只请求卸力",muted,"start",11);
    txt(0,253,"主机停止等待，设备状态仍未知",ink,"start",11,600);
  },"主机单调时钟，从停止请求开始计时。只取消还在等待的普通包，写入后无法撤回。独立非阻塞发送实验，没有经过实机路由和控制循环。"],
  ["重连后能接收，就能发出停止吗",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(630);
    txt(0,16,"自动重连 · 对端收到终止包的轮数",ink,"start",12,600);
    const x=w*.61,z=w*.88;
    txt(0,53,"旧发送报错时机",muted,"start",11);
    txt(x,53,"原版",muted,"middle",11);
    txt(z,53,"核对连接",muted,"middle",11);
    ["重连前","重连后"].forEach((label,i)=>{
      const y=86+i*32;
      txt(0,y,label,ink,"start",12);
      txt(x,y,i?"0 / 4":"4 / 4",i?orange:blue,"middle",12,600);
      txt(z,y,"4 / 4",blue,"middle",12,600);
    });
    txt(0,156,"原版先清掉新连接标志，仍能接收反馈",orange,"start",11);
    txt(0,183,"实验版仅处理当前连接的报错",ink,"start",11);
    txt(0,222,"另测旧反馈 · 触发普通卸力包的轮数",ink,"start",12,600);
    txt(0,246,"来源",muted,"start",11);
    txt(x,246,"原版",muted,"middle",11);
    txt(z,246,"核对来源",muted,"middle",11);
    ["断线前已缓存","回调延迟约 3 秒"].forEach((label,i)=>{
      const y=274+i*29;
      txt(0,y,label,ink,"start",11);
      txt(x,y,i?"8 / 8":"0 / 8",i?orange:blue,"middle",12,600);
      txt(z,y,"0 / 8",blue,"middle",12,600);
    });
    txt(0,342,"派发获准后快速重连 · 旧包到达新连接",ink,"start",12,600);
    txt(0,368,"直接发送 4 / 4，写入前复核 0 / 4",orange,"start",11,600);
    txt(0,398,"本机模拟路由 · 未核实板端版本",muted,"start",11);
    s.line(0,422,w,422,s.rule);
    txt(0,445,"新对端实收 · 各组 2 次",ink,"start",12,600);
    [["重连场景","旧版","修复后"],["编码后重连 · 旧周期包","2","0"],["周期写失败 · 终止包","0","2"],["终止写失败 · 新控制器卸力","0","2"]].forEach(([label,old,now],i)=>{
      const y=471+29*i;
      txt(0,y,label,ink,"start",11);
      txt(w*.76,y,old,i?orange:muted,"end",11);
      txt(w,y,now,i?blue:muted,"end",11,600);
    });
    txt(0,588,"另 6 次更换连接均未沿用旧停止证据",ink,"start",11);
    txt(0,613,"本机对端收包不能确认物理卸力",muted,"start",11);
  },"末表前两行来自 16 次周期发送对照。编码后更换连接时应拦住旧周期包，旧写迟报错时仍应允许终止卸力。末行来自另外 16 次终止包重连对照。新控制器发 11，旧控制器发 1。旧连接写成功后迟返、停止前重连、停止返回后重连各测两次。上图利用旧写锁复现两种先后顺序。16 轮均重新注册成功，重连后首个普通卸力包都送达。中段另用 rt02 控制器比较八轮。重连后旧回调进入控制器时，原逻辑只从此时开始计龄。实验版同时核对入队时间和来源连接。末组模拟快速重连，写前复核返回时距入队约 8.5 毫秒，单看 75 毫秒时限无法识别连接替换。未测 MCU 采纳。"],
  ["编号相同，就是刚才那次发送吗",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(409);
    txt(0,16,"同一个 101，来自两次不同尝试",ink,"start",12,600);
    const x=w*.50,z=w*.84;
    [["来源帧","编号","结果"],["3000","101","未写出"],["3006","101","对端收到"]].forEach(([label,n,out],i)=>{
      const y=50+30*i;
      txt(0,y,label,i?ink:muted,"start",11);
      txt(x,y,n,i?ink:muted,"middle",11);
      txt(z,y,out,i===1?orange:i?blue:muted,"middle",11,600);
    });
    txt(0,146,"24 次拒发中，20 次编号被新包复用",orange,"start",11,600);
    txt(0,181,"模拟 MCU · 取用 3006 后回显 101",ink,"start",11);
    txt(0,207,"下一拍没有新包，仍回显 101",ink,"start",11);
    txt(0,244,"要核对写入结果、来源和取用拍",blue,"start",11,600);
    s.line(0,263,w,263,s.rule);
    txt(0,290,"另查历史实测 · 19 拍旧反馈过期",ink,"start",12,600);
    txt(0,318,"下一编号被跳过",muted,"start",11);
    txt(w-1,318,"2 拍",orange,"end",12,600);
    txt(0,343,"下一编号未跳过",muted,"start",11);
    txt(w-1,343,"17 拍",ink,"end",12,600);
    txt(0,377,"其中 3 拍，主机开始派发时",ink,"start",11);
    txt(0,398,"上一拍的反馈已经回到主机",ink,"start",11);
  },"28 轮本机对照，实验端写入与对端字节逐包核对。回放 28 包，分拍取用 28 次，同轮集中到一拍取用 24 次。这组回放未测现场采纳。下方另核对四批真机记录。两次跳过指向同一编号。三处 Linux 派发入口比上一拍反馈的锁内打点晚 1.688 至 3.883 毫秒。"],
  ["五处过期，哪里还能提前发送",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(399);
    txt(0,16,"固定相邻发送 · 可插入的卸力心跳",ink,"start",12,600);
    txt(0,43,"历史组别与过期拍",muted,"start",11);
    txt(w,43,"可用来源或限制",muted,"end",11);
    [["完整 3590","3584 帧"],["完整 105572","105566 帧"],["轻量 3539","3532 帧"],["轻量 24321","无空闲时隙"],["轻量 24323","间隔差 8.209 ms"]].forEach(([label,out],i)=>{
      const y=70+i*26;
      txt(0,y,label,ink,"start",11);
      txt(w,y,out,i<3?blue:orange,"end",11,600);
    });
    txt(0,208,"假设预留 0.5 ms，新增发送用 1 ms",muted,"start",11);
    txt(0,235,"最后两处需同时调整相邻发送",ink,"start",11,600);
    txt(0,260,"预留 2 ms 时，联合调整也排不下",orange,"start",11);
    txt(0,284,"仅看主机时间，未验证板端取用",muted,"start",11);
    txt(0,319,"整批重排 · 36 万个时隙漏 10 个",ink,"start",12,600);
    txt(0,347,"时间上界 · 24322 拍仅 8.69 ms",blue,"start",11);
    txt(0,374,"多等 12 ms，3540 拍反而迟到",orange,"start",11,600);
  },"按 Linux 锁内反馈记录和发送入口、返回时间回放。相邻两次之间留 14 毫秒。联合调整只尝试移动 11877 和 11878，并在其间增加一份独立卸力心跳。允许并发接收时才满足图中 1 毫秒预算。下半图改为只用已到达反馈重排四批卸力发送。时间为取用上界减发送入口，按毫秒取近似值。历史 360116 次取用耗时上界最小约 8.86 毫秒。上界不是实测耗时。额外等 10 毫秒可换用 24315 帧，但漏发增至 15 个。等 12 毫秒时，3540 拍已晚 1.22 毫秒。"],
  ["轻量查询",s=>m2Comparison(s,"后台控制权检查 · P99",[["完整状态", "40.791 µs", 1], ["轻量状态", "6.166 µs", 0.1512]],"两组各 10,000 次 · 无回调竞争"),
    "Mac 离线计时。合成卸力空闲输入，交错各一万次。完整与轻量查询的 P99 为 40.791、6.166 µs，P99.9 为 46.625、11.625 µs。1,152 组状态对照保留原判断，包括堵转退让和踢腿到期。本机单线程成本下降，不能解释实机约 203 ms 的回调间隔。"],
  ["并发查询",s=>m2Comparison(s,"后台检查耗时 · P99",[["原版", "1.739 ms", 1], ["轻量查询", "0.292 ms", 0.168]],"每组 4 次 · 输入到提交仍约 7.9 ms"),
    "Mac 并发回放。同一静止记录前 600 帧，四种组合各回放四次。影子控制仅向内存提交卸力指令。单换轻量查询后，后台检查 P99 四轮均下降，接收回调 P99 从 400 到 485 µs，计划输入至提交 P99 从 7.924 到 7.936 ms。仅限频及两项合用各有一次提交间距小于 14 ms，源帧各隔 20 ms。各组未漏槽。轻量查询节省后台持锁时间，未见提交加速。这里没有 MCU 取用时刻，也不能解释现场 203 ms 间隔。"],
  ["首次动作准备",s=>m2Comparison(s,"等待超过 210 ms 的次数",[["原版", "8 / 16", 0.5], ["预热限频", "9 / 16", 0.5625]],"合成输入 · 准备门槛 200 ms · 每拍 20 ms"),
    "Mac 准备状态机。使用原主机循环和起坐模型，隔离动作准备与首次计算。空闲预热入口从 334 次降至 34 次。每组 16 次的等待最大值为 220.46 和 221.98 ms，首次计算最大值为 0.915 和 2.017 ms。首个目标全部一致。取消、无有效反馈、无预热和锁忙均未放行。两组等待集中在 200 和 220 ms 附近。限频没有显示首次动作收益。板载姿态路径跳过预热，未执行实物起坐。"],
  ["轻量查询与保护",s=>m2Comparison(s,"原版与单文件候选的结果一致性",[["动作与控制权", "360 / 360", 1], ["心跳边界", "18 / 18", 1]],"Mac 合成输入 · 未运行实物控制"),
    "主机隔离回归。每组由 61 份主机脚本和模型组成，候选仅改 motion_access.py。对照 8 类入口、45 种条件，动作结果含取消 102 次、受阻 2 次和失败 8 次。普通语音移动在反馈年龄达到 150 ms 时取消，回显年龄超过 150 ms 才取消。另测起坐心跳的 IMU、站稳、坐稳证据在 75 ms 前后及计时回绕。状态转换相同。后台的 150 ms 判断不能替代起坐的 75 ms 检查。未验证完整应用、现场时延或物理退出。"],
  ["相邻派发与采纳",s=>m2Comparison(s,"调用间隔不足 10 ms · 523 对",[["两条直接可见", "471 对", 0.9005736137667304], ["前条被跳过", "51 对", 0.09751434034416825]],"另 1 对含推断 · 入口间距不代表取用间距"),
    "历史卸力实测复核。早期两组主机派发不足 10 ms 的 523 对中，471 对均直接看到两条采纳，另 1 对含推断，51 对前条跳过。5 对同源均双采纳。编号 2679 被跳过，距下一条入口仍有 14.593 ms。rt 和 rt02 各漏 1 个派发时隙，均无采纳跳号。不能按入口间距合并。对 2679，若两条按序在相邻取用间写槽覆盖，按 ±5% 时钟速率与打点容差，写槽间隔至少缩短 150 µs。没有同号入槽记录，不能断定覆盖。"],
  ["现场版本与线程",s=>m2Comparison(s,"应用 Python 线程允许的 CPU",[["进程一", "24 可用全核 · 1 只用核 0", 1], ["进程二", "9 可用核 2–3", 0.36]],"线程允许集 · 非实时负载"),
    "原程序只读核对。原程序 100 份文件和 48 处预期空缺与 M2J2 清单两次相符。另四个后台查询相关源文件匹配基线。两个 Python 进程各有 25 和 9 个线程，除主线程外未识别具体角色。Router 核对返回 ValueError，虚拟环境中两项依赖均未找到归属记录。清单匹配无法证明加载版本。不能确认核 0 上的线程身份。未查到安装归属不等于依赖不存在，M2J2 未部署。"],
  ["能指认哪条被覆盖吗",s=>m2Comparison(s,"按来源和锁内次序复核模拟回执",[["旧夹具通过", "0 / 2", 0], ["修正后通过", "2 / 2", 1]],"仅模拟 · 实机 2679 的去向仍未知"),
    "本机双端模拟。旧版两份模拟记录中，21、22 号指令在来源反馈生成之前写入。现已拒收。修正后 MCU 模拟时钟在 120、20120 微秒采样，26000、29000 微秒写入，第 3003 拍取用 22。另复核 24 个模拟窗口，3 次跳号都能找到被覆盖的同号写入。早期记录只覆盖第 3000 至 3063 拍。后段仅凭批量计数无法指认实机第 5955 拍附近的 2679 号。下行跳号与上行缺帧分开判断。"],
  ["同一微秒谁先写",s=>{
    const {w,small,txt,blue,orange,green,muted,ink}=s;
    s.height(238);
    const size=small?11:13;
    txt(w/2,14,"第 5955 拍 · 模拟锁内事件顺序",ink,"middle",size+1,600);
    txt(4,39,"被覆盖 · 先写 2679",orange,"start",size,600);
    stages(s,[["写 2679","事件 2957",orange],["写 2680","事件 2958",blue],["取 2680","事件 2959",green]],80);
    txt(4,128,"迟到 · 取用后才写 2679",orange,"start",size,600);
    stages(s,[["写 2680","事件 2957",blue],["取 2680","事件 2958",green],["写 2679","事件 2959",orange]],169);
    txt(w/2,221,"MCU 均为 100 微秒 · 间距只表示先后",muted,"middle",size);
  },
    "本机模拟与离线编译。保留早期记录，另用 64 个事件追踪第 3063 拍后首次跳号，最多再留 8 拍。模拟第 5955 拍时，2679 的写入与取用都标为 MCU 时钟 100 微秒，锁内次序区分被覆盖和迟到。45 组构造中 25 组异常拒绝判定。另将 24 个模拟窗口的拍号平移 2900，原有 3 次覆盖全部复现。两表重叠 36 拍时检出 1 微秒差异。未见写入只能说明保留窗口没有记录。历史实机 2679 仍未知。UNO Q 候选编译通过，较 J2 多用 2852 B 静态内存，未部署。"],
  ["查询变快了吗",s=>m2Comparison(s,"后台查询持锁 P99 · 微秒",[["原版", "1593", 1], ["单文件候选", "233", 0.14630706524981146]],"反馈回调 P99 · 354 → 357 微秒"),
    "Mac 并发回放。各 61 份文件，仅改 motion_access.py。四组交错对照，每轮重放 2004 帧静止反馈。四组后台持锁 P99 都下降，合并后从 1593 降到 233 微秒。两版各 7812 次反馈进入锁区间中，分别有 5 次、0 次与已记录的后台持锁重叠。最长进入用时 545 和 726 微秒，都没有重叠。反馈回调 P99 从 354 变为 357 微秒。计划发布至内存提交 P99 从 7.65 变为 7.81 毫秒。当前仅证实局部持锁缩短，未证明板端时延改善。计时含 Python 记账。"],
  ["停止后还能读多少",s=>m2Comparison(s,"200 毫秒内收齐记录的条件数",[["原格式 · 27 次", "30 / 64", 0.46875], ["紧凑格式 · 17 次", "46 / 64", 0.71875]],"另读一次终态页 · 模拟条件数并非成功率"),
    "本机模拟与离线编译。只在停止通知返回、同号停止指令被采纳且没有后续或重复命令时尝试双读。64 条记录从 468 个字缩到 276 个字，45 组边界构造逐字还原一致。虚拟终态响应 5 毫秒、后续各 10 毫秒时，原格式需 275 毫秒，紧凑格式需 175 毫秒。超时丢弃不完整诊断，保留终态观察。时间差超过 65535 微秒时拒绝紧凑记录。候选已通过 UNO Q 编译。模拟只测停止后的取证流程，不能证明本次请求送达或舵机实际卸力，未测真实链路开销。"],
  ["缺帧和跳号能分开吗",s=>{
    const {w,small,txt,blue,orange,green,muted,ink}=s;
    s.height(242);
    const size=small?11:13;
    txt(w/2,14,"本机模拟 · 按 MCU 拍号核对",ink,"middle",size+1,600);
    txt(4,39,"上行 · 第 5001 帧拒发",orange,"start",size,600);
    stages(s,[["需发送","262 B",blue],["首次可写","0 B",orange],["重试可写","256 B",orange]],80);
    txt(4,128,"下行 · 第 5003 拍覆盖",blue,"start",size,600);
    stages(s,[["写入 24","事件 2007",blue],["写入 25","事件 2008",blue],["取用 25","事件 2009",green]],169);
    txt(w/2,222,"对照组无拒发，同样跳过 24",muted,"middle",size);
  },
    "本机线程与模拟端。两组都注入下行覆盖，只有一组注入上行拒发。第 5001 帧需要 262 B，注入拒发时两次可写空间分别为 0 B、256 B。两组第 5003 拍都先写入 24 再写入 25，最终取用 25。早期记录只到 3015 拍，后段窗口独立核对 5000、5001 拍，检出起点相差 1 微秒的反例。两种现象可以分别识别。停止后沿原连接先读终态，两个完整样本各追加 17 次读取。三组诊断异常只保留终态，不判定覆盖。另两组未见终态或出现后续指令，均未追加读取。仅验证模拟记录，实机 2679 的去向和实际卸力仍未知。"],
  ["轻量查询会改变保护吗",s=>m2Comparison(s,"合并诊断后 · 两版结果一致",[["状态转换", "360 / 360", 1], ["时效边界", "18 / 18", 1]],"含 75 毫秒边界 · 未测实机延迟"),
    "离线打包对照。固定同一份卸力诊断与停止保护，只在主机替换 motion_access.py。租约和语音检查改用轻量查询。两版 360 组状态转换与原程序离线结果一致，含故障取消、失去反馈和避障。18 组心跳检查覆盖 74999、75000、75001 微秒及计数回绕。另用诊断包独立复核七组模拟停止记录，缺少模块时拒绝从开发目录补入。候选保留原预热和线程分配。两版合并检查未接设备，不能由此推断板端更快或实物已卸力。此前后台持锁缩短时，反馈回调未同步变快。"],
  ["读完还能误报成功吗",s=>m2Comparison(s,"读完 120 页后 · 模拟停止异常",[["停止异常被识别", "4 / 4 组", 1], ["错误签发成功凭据", "0 / 4 组", 0]],"外设与通信为模拟 · 未验证真机卸力"),
    "真机只读与离线故障注入。容器系统目录选查文件与 App Bricks 0.13.1（4 份）、Router Bridge 0.5.0（7 份）一致。固定这四份框架源码，本机模拟组件停止失败、语音关闭失败、外设异常和超时。每组读满 120 页，仅发一次停止请求，其后没有新指令，均未签发成功凭据。正常对照读完 117 页后成功。现场主程序 25 条线程中 24 条允许用 CPU 0–3，一条只允许用 CPU 0。语音 9 条均允许用 CPU 2–3。仍未知实际加载版本和 50 Hz 控制线程身份。离线结果仅验证凭据处理。"],
  ["新指令及时就够了吗",s=>m2Comparison(s,"旧依据过期的 88 拍 · 75 ms 时限",[["没有新指令", "32 拍", 0.3636], ["同拍取到新指令", "56 拍", 0.6364]],"所有首次过期都在没有新指令时发生"),
    "主机、Router 与模拟 MCU。88 个 64 拍窗口逐帧核对主状态、配对反馈和卸力指令。旧依据共过期 88 拍，均出现在下行暂停 65 毫秒的 32 窗。每窗第一次过期时都没有新指令。模拟继续运行，另有 56 拍在旧依据过期的同时取到了新指令。旧依据最长 91.173 毫秒，新采纳的依据最长 71.358 毫秒。没有取用前覆盖。88 条终止指令都已取用，停止边界后的 6 个请求均被拒绝。新依据未过期，仍可能在它到达前已经超时。模拟终止指令取用只确认软件路径，不能证明控制任务卡死时仍能卸力。"],
  ["超时后多久发现",s=>m2Comparison(s,"32 窗 · 首次发现过期时的指令依据年龄",[["到期门槛", "75 ms", 0.75], ["按拍检查最早", "78.845 ms", 0.78845], ["按拍检查最晚", "81.476 ms", 0.81476]],"模拟 MCU 时钟 · 未测实体输出延迟"),
    "模拟 MCU · 原时间回放。复核第 3000–3063 拍的取指、来源和检查时刻。下行停顿 65 毫秒的 32 窗中，24 窗在第 3038 拍发现过期，另 8 窗在第 3040 拍发现。第一拍均无替换指令。正常和短停顿的 56 窗未触发。按拍检查比期限迟 3.845–6.476 毫秒。理想定时器能在到期时撤权，需要执行任务继续运行才能处理后续步骤。"],
  ["50 Hz 就是控制线程吗",s=>m2Comparison(s,"同批 150 帧 · 调用间隔中位数",[["策略控制", "19.633 ms", 0.981], ["语音口型", "20.025 ms", 1]],"两条线程各执行 72 次 · 不是板端耗时"),
    "Mac 离线调用跟踪。复核 18:18 的现场汇总，32 条非主线程没有原生线程号与角色对应关系。离线复跑轻量查询，按 Controller.run 直接调用 PostureController.step 核对线程对象与原生线程号。第二轮两条线程各 72 次，间隔中位数 19.795 和 20.211 毫秒。两次均只有租约轮询进入轻量查询，分别 26 和 27 次。未覆盖讲话负载。控制与口型同频。现场单独限制在 CPU 0 的一条记录也不能确认控制线程，调用跟踪会影响计时。"],
  ["查询快了，指令就更新鲜吗",s=>m2Comparison(s,"提交时样本已满 10 ms · 各 696 次",[["原版", "4 次", 0.1], ["轻量查询", "40 次", 1], ["原版加计时", "7 次", 0.175], ["轻量加计时", "1 次", 0.025]],"按回放计划时刻算 · 10 ms 为一帧，保护仍为 75 ms"),
    "Mac 离线回放。4 轮交叉回放，每轮 4 组各 400 帧。未加控制计时时，租约查询 P99 从 0.922 降到 0.249 毫秒，样本计划时刻到提交的 P99 却从 7.64 升到 12.81 毫秒。轻量版 40 次满一帧，其中 21 次提交时下一帧尚未取得接收锁，19 次在取样后才更新。未见取样时已有更新却沿用旧帧。各组均无跳拍或达到 75 毫秒的样本。加计时后，两版指令样本年龄 P99 的排序反转。轻量版 643/696 次进入控制的迟到量大于执行时间，未见预热跨期。计时、负载与收发相位可能影响结果。没有板端调度队列数据，无法据此判断 Linux 瓶颈或解释 MCU 缺帧。"],
  ["查询排在控制前能省多少",s=>m2Comparison(s,"接收完成到提交 · P99",[["查询在前 · 原版", "2.481 ms", 1], ["查询在前 · 轻量", "1.096 ms", 0.442], ["无查询 · 原版", "0.937 ms", 0.378], ["无查询 · 轻量", "0.816 ms", 0.329]],"控制前各 240 次 · 无查询各 720 次 · 内存卸力"),
    "Mac 固定顺序回放。同一反馈和回显下，原版与轻量版 1,300 对卸力包逐字节相同。每组前 25 步只查一致性。查询排在控制前，轻量版 203/240 次更快，配对中位数省 0.440 毫秒。查询在提交后，中位数省 0.040 毫秒，四轮方向不一。该拍无查询时，轻量版中位数慢 0.032 毫秒。另查每版 3,904 次并发提交。原版控制取锁与租约持锁重叠 2 次，轻量版 0 次。35 次满 10 毫秒的样本，均未见控制、来源帧或下一帧的取锁与租约持锁重叠。锁外等待仍可能存在。"],
  ["独立卸力发送会漏拍吗",s=>m2Comparison(s,"反馈回调开始至内存发送返回",[["原版 · P99", "0.772 ms", 0.154], ["轻量 · P99", "0.727 ms", 0.145], ["原版 · 最慢", "2.606 ms", 0.521], ["轻量 · 最慢", "5.006 ms", 1]],"每版 1,096 个完整时隙 · 未经过 Router 或 MCU"),
    "Mac 合并包并发回放。C3 独立发送、影子推理、租约和口型线程并发。两版完整时隙均未漏发，派发时都使用当时已发布的最新反馈。轻量版查询 P99 从 1.251 降到 0.208 毫秒，最慢一次发送却花了 5.006 毫秒，其中接收到准备释放锁占 4.494 毫秒。另开一批记录 Python 垃圾回收，仍无漏发。两版共 9 次超过 1 毫秒，3 次与回收重叠。轻量版 2 次重叠均在 9902 帧。原版最慢一次没有重叠。不能由此倒推前一批尖峰原因，也不能据内存卸力判断舵机已停止。"],
  ["下一帧发出就能及时取指吗",s=>m2Comparison(s,"解码晚于下一拍取指 · 最小差值",[["来源 6954", "1.768 ms", 0.884], ["来源 157154", "0.161 ms", 0.0805]],"2 Mbps 假设 · 时钟速率差 ≤1% · 当拍完整回复"),
    "卸力归档条件复算。rt02 第 6955 帧首次发送成功，引用 6954 的指令到 6957 才被采纳。第 157155 帧缺失，引用 157154 的指令在 157156 采纳。按图中假设并缩短 5% 线时，两个样本解码后都赶不上来源的下一拍。两轮各 89,999 条可配对指令中，至少 247、241 条属于此类。50 Hz 指令没有逐拍跟随 100 Hz 反馈的要求，不能计为故障。"],
  ["解码后计时会漏掉什么",s=>m2Comparison(s,"延迟超过 95 毫秒的反馈仍被周期发送引用",[["原版查询", "12 / 12", 1], ["轻量查询", "12 / 12", 1], ["从首次读取计时", "4 / 12", 0.333], ["再核采样间隔", "0 / 12", 0]],"分包、回调排队、读线程暂停各 4 次 · 仅模拟卸力"),
    "Mac 本机 Bridge 对照。C3 两种查询都用到了全部延迟反馈。首次读取计时仍漏掉读线程暂停的 4 次。增加间隔检查后全部识别。正常组均未漏发。轻量查询和增加间隔检查后，从对端开始写到本机发完的 P99 分别为 1.16、1.95 毫秒。短窗未分离调度影响。"],
  ["哪些指令真正接替了旧指令",s=>m2Comparison(s,"旧反馈过期 · 按指令去重",[["对应旧指令", "13 条", 1], ["替换提交时已超时", "2 条", 0.15384615384615385], ["替换提交时未知", "11 条", 0.8461538461538461]],"12 月 18 至 19 日两轮共 19 拍 · 另两轮未见过期"),
    "历史真机卸力归档复算。两轮共 19 拍旧反馈过期。按实际回显核对，12046 由 12048 接替，中间的 12047 被跳过。按相同钟速与计时假设，12048 开始提交时旧反馈至少 75.212 毫秒，新反馈至多 23.554 毫秒。另外 11 条能确认旧反馈在板端检查时过期，无法确认替换提交时是否已过期。未记录逐条取指时刻，首次可见回显不能给出精确取指时间。"],
  ["停止更新后还剩多久能读完",s=>m2Comparison(s,"冻结读回 · 最晚完成的一轮",[["开始时反馈年龄", "59.394 ms", 0.79192], ["结束时反馈年龄", "72.274 ms", 0.9636533333333334], ["过期门槛", "75 ms", 1]],"C3 本机套接字 · 停在第 183350 帧 · 12 次计时"),
    "Mac 模拟通信。两次未加计时的模拟在可选诊断之前就因反馈过期而停止，首次失败还引出测试目录冲突。隔离测试目录后，保留了第二次过期。另做 12 次计时，读回期间没有更新，完成时反馈年龄 50.048 至 72.274 毫秒。全套重跑通过。首次失败的调度时序没有记录，不能确认过期原因。目录冲突已修，时效问题仍需验证。"],
  ["能更早读回而保留过期检查吗",s=>m2Comparison(s,"停止更新 · 开始读回时反馈年龄中位数",[["定时轮询", "46.40 ms", 0.6186666666666667], ["发送后唤醒", "0.14 ms", 0.0018666666666666669], ["过期门槛", "75 ms", 1]],"本机单调时钟 · 每版 18 轮停止更新，另有 6 轮持续更新"),
    "Mac 卸力模拟。第 183350 帧后停止更新，首个响应额外等待 40 毫秒，轮询完成 2/6，发送后唤醒完成 6/6。不加等待，两版均完成 6/6。加到 95 毫秒，停止更新时两版均拒绝 6/6，持续更新时均完成 6/6。48 轮均只发一次终止包，之后无周期包。保留事件唤醒候选。仅缩短诊断等待，不能解释此前两次超时或第 157155 帧缺失，也未验证真机控制时延。"],
  ["查询变快会提前一拍吗",s=>m2Comparison(s,"租约轮询耗时 · P99",[["原版", "646 μs", 1], ["轻量查询", "207 μs", 0.3204334365325077]],"正常负载 · 两版各 632 条可比指令均在下一拍取到"),
    "Mac 模拟卸力。构建与运行分进程，修复历史版本预加载冲突。模拟接收端持续按 100 Hz 取指，主机按 50 Hz 周期卸力。8 对正常回放中，反馈生成至取指 P99 分别为 12.37 和 12.33 毫秒。固定轨迹给下行额外加 8 毫秒，两版各有 48 和 71 条赶不上下一拍。轻量版减少轮询耗时，未证实能提前取指。附加等待只作敏感性分析，不能据此判定轻量版导致延迟或推断板端通信速度。"],
  ["最紧的两拍都在等什么",s=>m2Comparison(s,"Linux 解码完成至开始提交",[["3577 拍 · 来源 3574", "1.585 ms", 0.04953125], ["3411 拍 · 来源 3406", "31.315 ms", 0.97859375]],"Linux 单调时钟 · 比较实际接替指令 · 两轮独立调度"),
    "真机卸力归档复核。第一轮从来源采样到解码完成至少约 11.7 毫秒。第二轮解码后到锁内记录用 29.212 毫秒，含一次 26.904 毫秒的第 0 代回收。按两端时钟速差不超过 5% 的假设，更早两版的 13 条过期旧指令中，5 条接替开始提交时已错过最后可用的一拍，另 8 条未定。回收重叠不能证明阻塞原因。只加速提交后的下行无法挽回这 5 次。收窄到 1% 时能确认 6 条，时钟假设尚未校准。"],
  ["回收变短，发送就更稳吗",s=>m2Comparison(s,"每轮最长回收停顿",[["原记录 · 第一轮", "7.539 ms", 0.942375], ["紧凑 · 第二轮", "0.631 ms", 0.078875], ["紧凑 · 第三轮", "1.041 ms", 0.130125], ["原记录 · 第四轮", "7.726 ms", 0.96575]],"Mac 单调时钟 · 各 3400 帧 · 自动回收保持开启"),
    "Mac 卸力模拟。轻量查询下，原记录两轮各回收 24 次，紧凑记录各 8 次。四轮各保留最近 6000 条。每轮 1689 条可评估指令均赶上下一拍。第三轮第 11350 帧出现全组最长的 31.092 毫秒提交间隔，与回收无重叠。接收和派发两次取锁合计不到 1 微秒，准备入队至回调却用 8.599 毫秒。回收缩短，发送稳定性仍未证实。另测导出 6000 条的线程 CPU 时间中位数从 0.015 增至 7.674 毫秒。不能用 Mac 结果解释真机停顿。"],
  ["回调开始前卡在哪一步",s=>m2Comparison(s,"原记录第 12454 帧 · 回调前耗时",[["准备至入队", "34 µs", 0.0030909090909090908], ["通知", "14 µs", 0.0012727272727272728], ["通知后至取出", "10909 µs", 0.9917272727272727], ["取出至回调", "9 µs", 0.0008181818181818182]],"Mac 单调时钟 · 另计两轮各 3400 帧 · 含计时开销"),
    "Mac 卸力模拟。原记录一轮中，第 12454 帧从准备入队至回调用 10.967 毫秒，和读取线程的回收重叠 10.899 毫秒。前条回调已经返回，队列深度为 1。指令晚到 0.352 毫秒，第 12456 拍才取到。紧凑记录一轮回调前最长 1.247 毫秒，主要在入队前。两轮各 1689 条可判定指令分别错过下一拍 1、0 次。均未观察到取指时过期。通知后等待包含队列解锁、解释器与线程调度，不能单凭重叠认定回收阻塞。"],
  ["队列解锁后还等多久",s=>m2Comparison(s,"解锁到回调线程重新尝试取锁 · 下界",[["原记录 · P99", "0.260 ms", 0.037142857142857144], ["原记录 · 最长", "6.936 ms", 0.9908571428571429], ["紧凑 · P99", "0.314 ms", 0.04485714285714286], ["紧凑 · 最长", "1.260 ms", 0.18]],"Mac 单调时钟 · 两轮各 3400 帧 · 单轮峰值不能外推"),
    "Mac 卸力模拟。原记录第 12928 帧回调前用 7.026 毫秒，解锁到重新尝试取锁至少 6.936 毫秒，随后取锁仅 2.333 微秒。读取线程同期一次回收用了 6.905 毫秒 CPU。紧凑记录最长等待未与回收重叠。两轮各 1689 条可判定指令都赶上下一拍。另加六次延迟，8 条错过下一拍，取指时未见过期。第一轮最慢帧的主要等待在队列解锁之后。调度与解释器各占多久仍未知。紧凑记录峰值较低，P99 却较高。保留上轮晚到 0.352 毫秒的反例。"],
  ["还原记录要一直持锁吗",s=>m2Comparison(s,"紧凑记录 · 读取时持锁 P50",[["完整 · 锁内还原", "7.947 ms", 0.883], ["完整 · 锁外还原", "0.023 ms", 0.0025555555555555557], ["静止窗 · 锁内", "8.135 ms", 0.9038888888888889], ["静止窗 · 锁外", "0.044 ms", 0.004888888888888889]],"Mac 单调时钟 · 各 12 次 · 6000 条记录 · 不含网络"),
    "Mac 归档回放。先在锁内复制快照引用，再解锁还原。三种读法、两类导出共 72 次内容逐字段相同。静止窗用时 P50 从 10.110 降至 4.465 毫秒。完整导出从 7.952 增至 8.237 毫秒，原字典队列仅 0.025 毫秒。解锁更快，完整导出仍有额外计算和回收成本。单线程测量没有证明并发控制不受影响。未知字段按原字典保留，依赖写入后不再修改。"],
  ["导出时还能赶上下一拍吗",s=>m2Comparison(s,"每轮 15 次读取 · 错过下一拍的指令",[["原队列整批", "25 / 3316", 0.4166666666666667], ["紧凑整批", "34 / 3315", 0.5666666666666667], ["紧凑分段", "57 / 3376", 0.95], ["独立进程", "0 / 3378", 0]],"每组两轮 · 另计漏发时隙 · 两种空白对照均为零"),
    "Mac 卸力模拟。共 12 轮，每轮 3400 帧。120 份各 6000 条的 JSON 事件数组长度、摘要均与快照重编码一致。原队列和紧凑队列整批导出分别漏 62、63 个发送时隙，最旧依据都超过 100 毫秒。每 64 条让出执行仅漏 2 个时隙，仍有 57 条指令错过下一拍。独立进程没有漏时隙或迟到，最旧依据 34.914 毫秒。独立进程值得保留。模拟端也受同进程阻塞影响。只测事件编码与本地管道，未测 HTTP 或板载资源，不能解释历史真机缺帧。"],
  ["导出卡住会拖慢控制吗",s=>m2Comparison(s,"第 5 次导出从发起到返回",[["停止读取", "253.0 ms", 0.9730769230769231], ["慢速回传", "253.0 ms", 0.9730769230769231], ["半包退出", "83.2 ms", 0.3192307692307692], ["主动取消", "31.1 ms", 0.11923076923076924]],"首批单次 · Mac 单调时钟 · 导出超时 250 ms"),
    "Mac 卸力模拟。首批六轮每轮 3400 拍，10134 条指令都赶上模拟端下一拍。停读和慢回期间仍收到 12 和 13 条指令。固定 10 毫秒节拍复算，10478 帧对应指令晚约 9 微秒，早于首次导出 15.5 秒。断管和关闭描述符问题修复后重测，仍在导出前漏过一个发送时隙。并发请求直接拒绝，异常通道停用。复测取消调用仅用 0.068 毫秒，但读取线程到 251.5 毫秒才返回。子进程报告的内存峰值最高约 78 MiB。Mac 数据不能当作板端预算。"]
]);

register("3.2","停止请求排队后，谁来执行？","主机与 MCU · 离线对照 · 2026-12-21",[
  ["停止请求到了吗",s=>{
    const {w,txt,line,dot,blue,red,muted,orange}=s;
    s.height(210);
    txt(0,14,"模拟 MCU 时钟 · 起点为首次使能后",muted,"start",12);
    line(72,48,72,161,s.rule,2);
    [["10 ms","写入前检查通过",blue],["11 ms","停止请求排队",orange],["200 ms","恢复后仍写持位目标",red],["随后","调用卸力，效果未知",orange]].forEach(([when,what,c],i)=>{
      const y=48+37*i;
      txt(57,y,when,muted,"end",12);
      dot(72,y,4,c);
      txt(88,y,what,c,"start",12,600);
    });
    txt(w/2,193,"事件按先后排列，间距不代表时长",muted,"middle",12);
  },"在电机锁入口注入停顿。原程序恢复后先写一次持位目标。另一次模拟中，两次卸力广播都返回完整字节，接收端却没有执行。未测真实舵机。"],
  ["最后一次检查之后",s=>{
    const {w,txt,box,muted,green,red}=s;
    s.height(190);
    txt(0,16,"模拟停止或停顿 · 是否调用写入",muted,"start",12);
    const columns=[.2,.6,.86];
    ["事件发生处","目标","首次使能"].forEach((v,j)=>txt(w*columns[j],46,v,muted,"middle",12));
    [["末次检查前","拦住","拦住",green],["末次检查后","仍写","仍写",red]].forEach(([label,a,b,c],i)=>{
      const y=82+42*i;
      box(0,y-17,w,34,c,4,.08);
      [label,a,b].forEach((v,j)=>txt(w*columns[j],y,v,j?c:s.ink,"middle",12,600));
    });
    txt(w/2,168,"停止请求已排队 ≠ 已卸力",red,"middle",13,600);
  },"在目标和使能包组好后分别插入停止请求或 200 ms 停顿。检查前 4 组拦住，检查后 4 组仍先调用写入。复查只能缩小空隙。控制任务完全停住时需要独立保护。"],
  ["停止能取消排队启动吗",s=>{
    const {w,txt,box,muted,red,green}=s;
    s.height(231);
    txt(0,14,"主机离线复现 · 按事件顺序",muted,"start",12);
    txt(0,45,"启动等锁",s.ink,"start",13,600);
    s.arrow(65,45,w-113,45,muted);
    txt(w,45,"停止已返回",s.ink,"end",13,600);
    [["原程序","旧请求继续，发出指令",red],["修复后","旧请求被拒，未发指令",green]].forEach(([label,n,c],i)=>{
      const y=90+i*44;
      box(0,y-17,w,34,c,4,.08);
      txt(9,y,label,c,"start",12,600);
      txt(w-9,y,n,s.ink,"end",12,550);
    });
    txt(w/2,181,"停止后本轮不能再次启动",green,"middle",12,600);
    txt(w/2,210,"已进入发送函数的指令仍可能发出",red,"middle",12,600);
  },"旧程序在两种固定交错下各 50 次均复现。修复后，已认证的停止会取消本轮启动，等待中切换会话也拒绝旧请求。验证覆盖主机回调，未测现场 HTTP 调度、串口写入或舵机卸力。"],
  ["清队能挡住迟到的指令吗",s=>{
    const {w,txt,box,muted,red,green,orange}=s;
    s.height(225);
    txt(0,15,"旧指令的位置 · 只看取指分支",muted,"start",12);
    [["还在待取槽","重连时清除",green],["已经取出","局部副本还在",orange],["卸力取走后才到","可进入启动分支",red]].forEach(([label,verdict,c],i)=>{
      const y=52+i*43;
      box(0,y-16,w,32,c,4,.08);
      txt(7,y,label,s.ink,"start",12);
      txt(w-7,y,verdict,c,"end",12,600);
    });
    txt(w/2,183,"进入分支不代表输出已执行",s.ink,"middle",12,600);
    txt(w/2,209,"时效、健康检查和实物状态仍待核对",muted,"middle",12);
  },"模拟强制完成重连。实际重连路径有 250 ms 等待，超过 75 ms 时限。没有验证旧包能在真实链路跨会话到达，不能由此推断舵机动作或 p301 原因。"],
  ["读回会拖住卸力吗",s=>{
    const {w,txt,box,muted,green,red,blue}=s;
    s.height(241);
    txt(0,15,"阻塞 80 ms 后的回调延迟（虚拟 ms）",muted,"start",12);
    txt(0,42,"原版",blue,"start",12,600);
    txt(52,42,"改动后",green,"start",12,600);
    txt(w,42,"接收受阻仍延迟",red,"end",12,600);
    const left=82,scale=(w-left-34)/85;
    [["发送无额度",82,0],["读锁忙",81,81],["传输锁忙",80,80]].forEach(([label,before,after],i)=>{
      const y=77+i*49;
      txt(0,y,label,s.ink,"start",12);
      [before,after].forEach((value,j)=>{
        const top=y+(j?9:-9),c=!j?blue:after?red:green;
        if(value)box(left,top-4,value*scale,8,c,2,.8);
        else s.line(left,top-5,left,top+5,c,2);
        txt(left+value*scale+7,top,String(value),c,"start",12,650);
      });
    });
    txt(w/2,221,"0 表示同一虚拟毫秒，未计实际执行时间",muted,"middle",12);
  },"分页请求先到，卸力通知紧随其后。改动后，待发回复从入槽起满 75 ms 即丢弃。读锁受阻时，回复更晚入槽，卸力回调仍会延迟。这里只测回调，未测实际停机。"],
  ["注册时还能处理卸力吗",s=>{
    const {w,txt,box,red,green,muted}=s;
    s.height(238);
    txt(0,14,"完整指令到达 → 回调记录 · 虚拟 ms",muted,"start",12);
    const a=w*.56,b=w*.87;
    txt(0,46,"注册回复",muted,"start",12,600);
    txt(a,46,"原逻辑",red,"middle",12,600);
    txt(b,46,"候选",green,"middle",12,600);
    [["等 1 ms","13"],["等 80 ms","92"],["等 240 ms","252"],["首个丢失","未回调"]].forEach(([name,t],i)=>{
      const y=76+i*34;
      txt(0,y,name,s.ink,"start",12);
      box(a-w*.14,y-12,w*.28,24,red,4);
      txt(a,y,t,red,"middle",12,600);
      box(b-w*.12,y-12,w*.24,24,green,4);
      txt(b,y,"0",green,"middle",12,600);
    });
    s.line(0,202,w,202,s.rule);
    txt(w/2,222,"0 表示同一虚拟毫秒内收到回调",muted,"middle",12);
  },"会话变更后，延迟第 5 路注册回复。原逻辑丢失该回复时，到切换后 800 ms 仍未回调。候选在等待期间继续接收。未计串口耗时、实际调度和舵机动作。"],
  ["旧启动请求能重新生效吗",s=>{
    const {w,txt,box,red,green,muted}=s;
    s.height(212);
    txt(0,14,"先挂起旧启动，再停止，最后交付",muted,"start",12);
    [["交给原回调","拒绝",green],["新回调 · 同凭据","接受旧请求",red],["新回调 · 换凭据","拒绝",green]].forEach(([name,state,c],i)=>{
      const y=55+i*40;
      txt(0,y,name,s.ink,"start",12,600);
      box(w*.58,y-14,w*.42,28,c,4);
      txt(w*.79,y,state,c,"middle",12,600);
    });
    s.line(0,166,w,166,s.rule);
    txt(w/2,190,"待确认真实请求能否跨注册重投",muted,"middle",12,600);
  },"每组固定顺序模拟 50 次。仅在注册时记录控制代次，仍挡不住旧请求被重新交给同凭据的新回调。现有同步回环未发现这种重投，真实应用尚待核对。"],
  ["重连后谁收尾",s=>{
    const {w,txt,box,muted,green,red}=s;
    s.height(210);
    txt(0,15,"桥重连或反馈序号回退后",muted,"start",12);
    const a=w*.52,b=w*.845;
    txt(a,47,"原逻辑",muted,"middle",12,600);
    txt(b,47,"候选",muted,"middle",12,600);
    [["运行模式","观察","观察"],["退出原因","未记","已记录"],["回收设置","未恢复","恢复"]].forEach(([k,u,v],i)=>{
      const y=78+34*i;
      txt(0,y,k,s.ink,"start",12);
      [u,v].forEach((label,j)=>{
        const x=j?b:a,c=i&&!j?red:green;
        box(x-w*.14,y-12,w*.28,24,c,4);
        txt(x,y,label,c,"middle",12,600);
      });
    });
    s.line(0,170,w,170,s.rule);
    txt(w/2,192,"需后续调度或本轮已认证回调",muted,"middle",12);
  },"候选在丢失任务归属后记录退出，恢复自己接管的垃圾回收设置。跨任务的诊断报告被丢弃。没有后续回调时清理仍可能搁置，旧请求若交给新注册还可能启动。只验证本机流程，尚未合入。"],
  ["入口就绪前能启动吗",s=>{
    const {w,txt,box,red,green,muted,blue}=s;
    s.height(224);
    txt(0,15,"假设路由可提前交付请求",muted,"start",12);
    stages(s,[["启动到达","认证等待",blue],["旧入口","停止返回",blue],["新入口就绪","认证结束",blue]],68);
    [["旧候选","30 次启动",red],["修订候选","30 次拒绝",green]].forEach(([name,result,color],i)=>{
      const y=107+39*i;
      box(0,y,w,33,color,4,.09);
      txt(10,y+17,name,s.ink,"start",13);
      txt(w-10,y+17,result,color,"end",13,600);
    });
    txt(w/2,207,"实际路由是否提前交付仍未知",muted,"middle",12);
  },"两个入口使用不同模拟凭据。修订后同时核对请求进入和认证结束时的入口状态。就绪后新请求仍可启动。若旧请求直到就绪后才被转交，且沿用相同凭据，仍无法识别。"],
  ["换入口能挡住旧请求吗",s=>{
    const {w,txt,blue,green,red,ink,muted}=s;
    s.height(220);
    txt(0,14,"假设旧启动被转交给新入口",muted,"start",12);
    stages(s,[["旧启动","仍排队",blue],["停止","先送达",green],["旧启动","后转交",red]],64);
    txt(0,112,"候选版本 · 旧请求被接受的次数",ink,"start",12,600);
    [["沿用原标识","30 / 30",red],["更换标识","0 / 30",green],["排队时绑定旧入口","0 / 30",green]].forEach(([name,count,c],i)=>{
      const y=142+i*29;
      txt(0,y,name,ink,"start",12);
      txt(w,y,count,c,"end",13,600);
    });
  },"先发停止，再转交旧启动。模拟中，原入口的取消检查有效，换入口又沿用同一标识时仍可能接受旧请求。尚未证实现场路由会转交。次数只计回调接受，未操作设备。"],
  ["请求何时选中入口",s=>{
    const {w,txt,green,blue,orange,muted,ink}=s;
    s.height(196);
    txt(0,14,"第一次请求由谁处理 · 各 30 次",muted,"start",12);
    stages(s,[["已匹配","等请求体",blue],["换入口","新注册",green],["仍交给","原入口",blue]],61);
    s.line(0,99,w,99,s.rule);
    stages(s,[["未调度","待匹配",orange],["换入口","新注册",green],["交给","新入口",green]],145);
    txt(0,187,"测试主动换入口 · 现场行为未知",ink,"start",12);
  },"FastAPI 在读请求体前已选中处理函数。Bridge 的远程调用也在入队前选好回调，但归档中的启动请求走 HTTP。仍需确认设备上实际使用的 WebUI 和服务重启流程。"],
  ["哪类帧能发往舵机",s=>{
    const {w,txt,green,red,muted,ink,box}=s;
    s.height(199);
    txt(0,14,"发送前检查整帧 · 两处串口出口",muted,"start",12);
    [["指定读取、广播卸力","放行",green],["开力、改目标、帧损坏","拒绝",red],["拒绝后再次广播卸力","放行",green]].forEach(([label,state,c],i)=>{
      const y=48+i*38;
      txt(0,y,label,ink,"start",12);
      box(w-52,y-13,52,26,c,4,.10);
      txt(w-26,y,state,c,"middle",12,600);
    });
    s.line(0,151,w,151,s.rule);
    txt(0,176,"串口若不返回，尚无独立停机证据",ink,"start",12,600);
  },"693 种合规输入保持原字节。112,200 次无效输入全部拦截。拒绝或短写会锁存失败，诊断记录不得用于验收。草图未上传，未测真实总线或关节状态。"],
  ["停止能等计算结束吗",s=>{
    const {w,txt,ink,muted,blue,green,orange}=s;
    s.height(394);
    txt(0,14,"推理持有策略锁 · 4 轮",muted,"start",12);
    stages(s,[["暂停推理","等待放行",blue],["停止返回","4 轮",green],["推理返回","提交 0 次",orange]],68);
    s.line(0,121,w,121,s.rule);
    txt(0,145,"另测读回中断和反馈过期",muted,"start",12);
    txt(0,173,"6 轮均放弃导出",ink,"start",14,600);
    s.line(0,196,w,196,s.rule);
    txt(0,219,"停止候选 · 本机对端读到终止包",ink,"start",12,600);
    txt(0,243,"请求暂停 80 毫秒 · 每组 4 次中位数",muted,"start",11);
    [["暂停位置","等锁前","等锁","到对端"],["准入前","0.008","90.078","90.245"],["首次写前","90.320","0.002","90.788"],["写出 8 B","87.867","0.003","88.339"]].forEach(([name,before,lock,total],i)=>{
      const y=269+i*26;
      txt(0,y,name,ink,"start",11);
      [before,lock,total].forEach((v,j)=>txt(w*[.49,.74,1][j],y,v,i&&+v>80?orange:ink,"end",11,550));
    });
    txt(0,375,"单位毫秒 · 到对端为总时长 · 未测卸力",muted,"start",11);
  },"下表采用主机单调时钟，等锁前包括等候在途发送，每列独立取中位数。准入前取消仍须等待释放控制器锁。上图在计算入口等待，停止返回后才让推理完成。另两轮停止后唤醒派发线程，均未补发。读回试验分别在第 60 页停止两轮、线路停顿 95 ms 四轮。未测物理停机。"],
  ["串口返回说明什么",s=>{
    const {w,txt,muted,ink,orange,box}=s;
    s.height(191);
    txt(0,15,"rt02 构建 · 刷新时查询发送完成",muted,"start",12);
    [["查询为零","继续等待"],["负值或缺少函数","也可能返回"],["舵机已卸力","仍需外部确认"]].forEach(([a,b],i)=>{
      const y=50+i*38;
      txt(0,y,a,ink,"start",12);
      box(w-99,y-14,99,27,orange,4,.10);
      txt(w-49,y,b,orange,"middle",12,600);
    });
    s.line(0,151,w,151,s.rule);
    txt(0,175,"不能以调用返回判定停机",ink,"start",12,600);
  },"静态复核发现完成查询在控制线程调用，归档接口要求在串口中断内查询。当前只有可重定位扩展和接口资料，实际驻留驱动和独立断能仍待核实。"],
  ["恢复后补记来得及吗",s=>{
    const {w,txt,ink,muted,blue,red,box,line}=s;
    s.height(866);
    const x=t=>w*t/115;
    txt(0,16,"串口停住 100 毫秒 · 虚拟时钟",muted,"start",12);
    [["监督仍在运行",75,"发现停顿",blue],["两任务一起停住",100,"恢复补记",red]].forEach(([name,t,desc,c],i)=>{
      const y=51+61*i;
      txt(0,y,name,ink,"start",12,550);
      txt(w,y,t+" ms "+desc,c,"end",12,600);
      box(0,y+14,w,10,s.rule,3,.55);
      box(0,y+14,x(t),10,c,3,.83);
      line(x(75),y+9,x(75),y+29,red,1.5);
    });
    txt(0,162,"0",muted,"start",12);
    txt(x(75),162,"75 ms",red,"middle",12,600);
    txt(0,193,"共用时钟也冻结时，两边都漏报",red,"start",12,600);
    line(0,212,w,212,s.rule);
    txt(0,236,"定时器先发现过期 · 每组 900 次",ink,"start",12,600);
    [[0,900],[4,818],[5,600],[6,0]].forEach(([gap,n],i)=>{
      const y=267+i*34;
      txt(0,y,gap?("暂停 "+gap+" ms"):"无暂停",ink,"start",11);
      box(80,y-6,w-126,10,s.rule,3,.6);
      if(n)box(80,y-6,(w-126)*n/900,10,blue,3,.85);
      txt(w,y,String(n),n?blue:red,"end",12,600);
    });
    txt(0,399,"控制器漏记原因 · 2,318 次降至 0 次",ink,"start",11,600);
    txt(0,422,"模拟停止时刻不变 · 未测物理断能",muted,"start",11);
    line(0,442,w,442,s.rule);
    txt(0,466,"没有在途指令 · 339 个模拟切断点",ink,"start",11,600);
    [["未再提交",9],["再提交 1–4 次",42],["再提交 5 次",153],["再提交 6 次",135]].forEach(([label,n],i)=>{
      const y=493+i*29;
      txt(0,y,label,ink,"start",11);
      box(95,y-7,(w-139)*n/153,10,blue,3,.85);
      txt(w,y,String(n),ink,"end",11,600);
    });
    txt(0,606,"旧指令最多又用 6 拍，均在来源过期前",ink,"start",11);
    txt(0,629,"两者都停 100 ms，恢复才锁止",red,"start",11,600);
    line(0,648,w,648,s.rule);
    txt(0,671,"另留一包在途 · 1,296 种时序",ink,"start",11,600);
    txt(0,697,"仅静默",muted,"start",11);
    txt(w,697,"714 种锁止推迟 8.9–21.4 ms",red,"end",11,600);
    txt(0,722,"本地先撤销",muted,"start",11);
    txt(w,722,"0 次后续提交",blue,"end",11,600);
    txt(0,746,"模拟逻辑锁止，未确认物理卸力",muted,"start",11);
    line(0,764,w,764,s.rule);
    txt(0,788,"54 窗时序回放 · 本地退出逻辑",ink,"start",11,600);
    txt(0,815,"基线锁止 0/18，暂停锁止 36/36",blue,"start",11,600);
    txt(0,840,"24 窗同拍收到新指令，均未续期",red,"start",11,600);
  },"合成站立，按取指拍检查旧依据，最晚 81.317 毫秒才发现过期。没有操作设备，逻辑锁止不证明独立断能。上表在 144 个切断点分别保留最后一包，改变其交付拍，每种时序遍历 100 个回调相位。与丢弃此包相比，45 种多提交 1 次，669 种多提交 2 次。上方 339 点图统计控制与定时器都运行时的追加提交，按切断点计数。每点 100 个回调相位计数一致。若两者都暂停，恢复才锁止，晚 88.436 至 96.048 毫秒。中图复用 9 个模拟超时窗，每窗遍历 100 种回调相位。暂停从截止时刻算起，同刻先处理回调。上图四处串口等待分别测试。控制恢复后能追记超时，监督在 105 ms 检出采样空档。补记只说明发生过停顿，无法证明停顿时已经断能。"],
  ["停止能撤回在途通知吗",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(204);
    txt(0,16,"停止调用耗时 · 中位数 ms",muted,"start",12);
    [["锁外",0.072],["锁内接收",89.667],["普通通知",88.882]].forEach(([n,x],i)=>{
      const y=46+i*32,c=i?orange:blue;
      txt(0,y,n,ink,"start",12);
      box(62,y-10,Math.max(1,(w-116)*x/95),11,c,2,.6);
      txt(w,y,x+"",c,"end",12,600);
    });
    s.line(0,132,w,132,s.rule);
    txt(0,155,"信号后新派发",muted,"start",12);txt(w,155,"3 次都挡住",blue,"end",12,600);
    txt(0,183,"已在途的通知",muted,"start",12);txt(w,183,"12 次都先发",orange,"end",12,600);
  },"本机第二轮，三个位置各加入 95 ms 线程计算，每项测三次。下方另按派发顺序核对。普通卸力通知已经进入提交时，停止信号无法撤回它。模拟串口另有取指等待，不能相加推断实机停机时间。"],
  ["停止返回后，谁又发了一包",s=>{
    const {w,txt,line,ink,blue,orange,muted}=s;
    s.height(221);
    txt(0,15,"主机通知顺序 · 序号",ink,"start",12,600);
    line(10,44,10,144,s.rule,2);
    [["1","普通卸力",blue],["2","零来源终止，停止返回",ink],["3","工作线程恢复，再发卸力",orange]].forEach(([n,label,c],i)=>{
      const y=46+i*44;
      s.dot(10,y,9,c);txt(10,y,n,"#fff","middle",11,600);
      txt(30,y,label,c,"start",12,600);
    });
    line(0,158,w,158,s.rule);
    txt(0,182,"若 2 和 3 同批待取，只取到 3",ink,"start",12,600);
    txt(0,204,"两包均为卸力，未测舵机",muted,"start",11);
  },"工作线程已通过循环检查，停止返回后才进入下一步。复放到原取指代码，后来的命令占用了最新位置。只有通知顺序证据，没有实机动作证据。"],
  ["拦住迟发就能确认卸力吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(232);
    txt(0,15,"停止发生在发送检查之后",ink,"start",12,600);
    [["首版","终止 2 · 多用一个序号",orange],["第二版","终止 1 · 正常取消",blue]].forEach(([label,value,c],i)=>{
      const y=50+i*34;
      txt(0,y,label,muted,"start",12);txt(w,y,value,c,"end",12,600);
    });
    line(0,109,w,109,s.rule);
    txt(0,134,"如果传输层静默丢弃",ink,"start",12,600);
    txt(0,163,"主机调用",muted,"start",12);txt(w,163,"正常返回",ink,"end",12,600);
    txt(0,190,"下游收到",muted,"start",12);txt(w,190,"0 包",orange,"end",12,600);
    txt(0,219,"送达、取用和卸力要分别核实",muted,"start",11);
  },"第二版在分配序号前拒绝新发送，已获准的先完成。静默丢包仍能让主机误判成功，发送一直不返回也能拖住停止。独立停机尚未验证。"],
  ["关闭服务出错，还能发出停止吗",s=>{
    const {w,txt,ink,muted,red,blue}=s;
    s.height(228);
    txt(0,16,"原程序",red,"start",12,600);
    txt(0,44,"先关七个服务，再请求停止",ink,"start",12);
    txt(0,68,"任一关闭抛错，停止被跳过",red,"start",12,600);
    s.line(0,90,w,90,s.rule);
    txt(0,113,"上游框架 · 10 组异常均无成功回执",blue,"start",12,600);
    txt(0,138,"先发停止信号，尝试终止通知",ink,"start",12);
    txt(0,162,"再检查线程，逐项关闭服务",ink,"start",12);
    txt(0,202,"若发送卡住，仍无法完成退出",muted,"start",11);
  },"逐个暂停七个服务的关闭操作时，候选均已完成一次主机终止通知。上游框架直接退出可跳过清理。恢复确认曾对四个采样时刻发出 11 个卸力包。修订后遇到恢复即停止本批，框架告警也会阻止发布。实际卸力待验。"],
  ["日志线程退出，记录保存了吗",s=>{
    const {w,txt,ink,muted,orange,blue}=s;
    s.height(203);
    const a=w*.61,b=w*.87;
    txt(a,20,"候选 3c",muted,"middle",12);txt(b,20,"候选 3d",blue,"middle",12);
    [["写线程","退出","退出"],["实际写入","0 行","0 行"],["关闭结果","未报错","报错"]].forEach(([label,n,m],i)=>{
        const y=53+i*35;txt(0,y,label,ink,"start",12);txt(a,y,n,orange,"middle",12,600);txt(b,y,m,blue,"middle",12,600);
    });
    s.line(0,146,w,146,s.rule);
    txt(0,174,"排空队列不能证明文件写入成功",muted,"start",11);
  },"另一组把队列塞满，超时仍被报告。放行写线程后，3d 自动写出 129 行并退出，保留跳过 1 条和迟到拒绝 2 条的计数。"],
  ["停止返回后，下游取到了吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(488);
    txt(0,16,"内存对照 · 停止返回后取用的指令",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"正常",muted,"middle",11);txt(b,50,"静默丢弃",muted,"middle",11);
    [["主机返回", "成功", "成功"], ["取到的序号", "2", "1"], ["指令内容", "终止", "普通卸力"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"反向回包全部丢失时，也可能已取到 2",muted,"start",11);
    line(0,207,w,207,s.rule);
    txt(0,229,"Bridge 0.5.0 · 本机 9 次停止均返回",ink,"start",11,600);
    txt(0,254,"恢复读取 · 3 次均收到终止包",blue,"start",11);
    txt(0,279,"未连接或中途断开 · 6 次均未收到",orange,"start",11);
    line(0,304,w,304,s.rule);
    txt(0,329,"本机终止包 · 识别到写入失败的次数",ink,"start",12,600);
    [["每组 4 次","旧版","候选"],["未连接","0","4"],["对端先关闭","0","4"],["只写 8 / 98 字节","0","4"]].forEach(([name,old,now],i)=>{
      const y=355+i*27;
      txt(0,y,name,ink,"start",11);
      txt(w*.73,y,old,i?orange:muted,"end",11,600);
      txt(w,y,now,i?blue:muted,"end",11,600);
    });
    txt(0,466,"写完但对端未读 · 仍无法确认送达",orange,"start",11,600);
  },"末表为另做的 40 次本机对照中的 24 次写入故障。其余 16 次完整写出，两版都无法从返回值判断对端是否读取。上方为 11 个内存对照中的两例。下方为原版客户端与本机套接字，使用大消息模拟写入阻塞。另做 6 次持续堵塞，停止请求一秒后仍未调用终止通知。收到包还要核实同一会话下 MCU 是否取用、舵机是否卸力。"],
  ["最后检查之后还能撤回吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(173);
    txt(0,16,"相同故障，改变注入时刻",ink,"start",12,600);
    [["检查前","10 例全部拦截",blue],["检查后","10 例先写入",orange]].forEach(([name,value,color],i)=>{
      const y=48+46*i;
      txt(0,y,name,ink,"start",11);txt(w,y,value,color,"end",11,600);
      for(let j=0;j<10;j++)line(j*w/10+3,y+14,(j+1)*w/10-3,y+14,color,6);
    });
    txt(0,146,"每格一例 · 仅统计模拟驱动调用",muted,"start",11);
  },"检查后才发生故障时，调用返回后才能请求卸力。实际断能仍需独立验证。"],
  ["主控不再发送时，舵机会自己卸力吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(367);
    txt(0,16,"15 路卸载条件相同 · 数值 13",ink,"start",12,600);
    [["电压","1"],["磁编码","2"],["过热","4"],["过流","8"]].forEach(([name,bit],i)=>{
      const y=46+29*i;
      txt(0,y,name+" · 位值 "+bit,ink,"start",11);
      txt(w,y,i===1?"未启用":"已启用",i===1?muted:blue,"end",11,600);
    });
    line(0,153,w,153,muted,1);
    txt(0,175,"该表未列出通信静默触发位",orange,"start",11,600);
    txt(0,196,"主控停顿时能否自动卸力仍未知",muted,"start",11);
    line(0,215,w,215,s.rule);
    txt(0,237,"两版供电记录 · 12 月 21 日模拟",ink,"start",11,600);
    [["三路供电下降","约 9 毫秒"],["十五路输出下降","约 10 毫秒"],["符合全部波形条件","2 / 12 份"]].forEach(([label,value],i)=>{
      txt(0,263+i*25,label,ink,"start",11);
      txt(w,263+i*25,value,blue,"end",11,600);
    });
    txt(0,342,"模拟时差不能作为实机断能时间",orange,"start",11,600);
  },"下方以故障触发为零点，两组下降时刻为合成输入。只降供电或输出、供电恢复、失去支撑、进度继续变化各两份，均未满足全部条件。上方地址 19 为启动时的卸载条件。地址 20 控制报警灯。两版扩展板图纸可见手动开关，未核实实物独立断能路径。"],
  ["零来源卸力包到了，哪一拍采用",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(230);
    txt(0,15,"同一编号 · 两条模拟路径",ink,"start",12,600);
    const x=w*.56,y=w*.86;
    txt(x,45,"后包覆盖",orange,"middle",11,600);
    txt(y,45,"采纳",blue,"middle",11,600);
    [["收到编号","0","0"],["选中拍号","未选中","5005"],["接收到采纳","未采纳","36 微秒"],["实物卸力","未知","未知"]].forEach(([label,a,b],i)=>{
      const h=74+i*29;
      txt(0,h,label,ink,"start",11);
      txt(x,h,a,muted,"middle",11);
      txt(y,h,b,ink,"middle",11);
    });
    txt(0,193,"启动标识不同，拒绝旧页",muted,"start",11);
    txt(0,214,"同号不能证明是同一次停止",muted,"start",11);
  },"合成时钟跨越 32 位回绕。接收后先选中，再记采纳。本机单次回放拒绝旧页、迟到、断连与会话变化。M2Z2 双进程模拟中，启动样本变化可识别，样本与其他字段全部重复时仍无法辨认。重复零来源包保留标记。未接实机。"],
  ["旧回包会推迟报警吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(490);
    txt(0,15,"从发出探测起算 · 毫秒",ink,"start",12,600);
    const x=t=>w*t/140;
    [["旧回包延迟处理 · 实测",75.166,85.037,blue],["从收包重新计时 · 推算期限",125.561,135.287,muted],["观察进程暂停 · 实测",101.660,110.295,orange]].forEach(([label,a,b,color],i)=>{
      const y=46+i*53;
      txt(0,y,label,ink,"start",11);
      txt(w,y,a.toFixed(1)+"–"+b.toFixed(1),color,"end",11,600);
      s.line(0,y+16,w,y+16,muted,1);
      s.line(x(a),y+16,x(b),y+16,color,6);
    });
    txt(0,196,"试验限时 75 毫秒 · 每组 24 次",muted,"start",11);
    txt(0,222,"能发现停顿，不能证明已卸力",ink,"start",11,600);
    s.line(0,241,w,241,s.rule);
    txt(0,263,"12 月 21 日模拟 · 2568 个提交点",ink,"start",11,600);
    txt(0,287,"只看进度",muted,"start",11);
    txt(w,287,"晚 8.513–71.548 毫秒",orange,"end",11,600);
    txt(0,312,"扣除依据年龄",muted,"start",11);
    txt(w,312,"早 0–12 微秒",blue,"end",11,600);
    txt(0,336,"相对指令过期时刻 · 仅比较期限",ink,"start",11);
    s.line(0,354,w,354,s.rule);
    txt(0,376,"模拟往返 4 毫秒 · 拒绝时还剩多久",ink,"start",11,600);
    [["全在回程","已过期 29–548 微秒"],["去回各半","剩 1452–1971 微秒"],["全在去程","剩 3452–3971 微秒"]].forEach(([label,value],i)=>{
      txt(0,402+i*24,label,ink,"start",11);
      txt(w,402+i*24,value,i?blue:orange,"end",11,600);
    });
    txt(0,475,"观察时钟慢千分之一 · 各拒绝 6/162 次",muted,"start",11);
  },"底部采用模拟相对速率下限。慢钟沿用等速算法时，无延迟也会晚算最多 66.554 微秒。中间为等速对照。模拟取指时发出探测、提交即收到回复，两端时钟等速。第 3039 拍只剩 3.452 毫秒。上方为本机内存串口。首两行来自同一组延迟处理的回包。第三行暂停观察进程 100 毫秒。区间为最小至最大值。"],
  ["最后一次检查后，还剩多久",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(215);
    txt(0,15,"从最后一次通过检查起算 · 毫秒",ink,"start",11,600);
    const x=t=>6+(w-14)*t/75;
    [["沿用原期限",3.808,5.987,blue],["重新计时的假设",0,75,orange]].forEach(([label,a,b,c],i)=>{
      const y=49+i*52;
      txt(0,y,label,ink,"start",11);txt(w,y,i?"75":"3.808–5.987",c,"end",11,600);
      line(x(0),y+16,x(75),y+16,muted,1);
      line(x(a),y+16,x(b),y+16,c,7);
    });
    txt(0,158,"重新计时会多给约 69–71 毫秒",ink,"start",11,600);
    txt(0,188,"模拟期限，未测实际断能时间",muted,"start",11);
  },"35 组同钟模拟。蓝色为最早至最晚失效时刻，橙色为重新计满 75 毫秒的对照。独立计时器准时运行是模型假设。"],
  ["同号停止包在哪一拍采纳",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(202);
    txt(0,16,"模拟 MCU 时钟 · 相对收包时间（微秒）",ink,"start",11,600);
    line(6,77,w-6,77,muted,1);
    [["收到",0,blue,"start"],["取用",21,blue,"middle"],["采纳",36,orange,"end"]].forEach(([label,t,c,anchor])=>{
      const x=6+(w-12)*t/36;
      txt(x,56,label,ink,anchor,11);
      line(x,70,x,84,c,4);
      txt(x,104,String(t),c,anchor,12,600);
    });
    txt(0,144,"同号包可能来自其他发送方",ink,"start",11,600);
    txt(0,176,"不能据此确认舵机已卸力",muted,"start",11);
  },"本机合成数据，计数回绕后按 MCU 时钟计算。主机停止通知和读回时间单独记录。"],
  ["检查通过后，提交还能等多久",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(978);
    txt(0,15,"模拟首拍 · 从本地采样起算（毫秒）",ink,"start",11,600);
    const x=t=>5+(w-10)*t/25.001;
    [["沿用采样时间",20.001,blue],["从确认重新计时",25.001,orange]].forEach(([label,end,c],i)=>{
      const y=46+i*49;
      txt(0,y,label,ink,"start",11);txt(w,y,end.toFixed(3),c,"end",11,600);
      line(x(i*5),y+16,x(end),y+16,c,7);
    });
    line(x(20.001),54,x(20.001),129,ink,1,"2 3");
    txt(0,156,"确认晚 5 毫秒，不能多给 5 毫秒",ink,"start",11,600);
    txt(0,185,"虚线为上次本地样本失效时刻",muted,"start",11);
    line(0,203,w,203,s.rule);
    txt(0,226,"续期时暂停 · 到期仍判有效",ink,"start",12,600);
    [["旧版",18,orange],["保留旧期限至复查完成",0,blue]].forEach(([label,n,c],i)=>{
      const y=252+39*i;
      txt(0,y,label,ink,"start",11);txt(w,y,n+" / 54",c,"end",11,600);
      line(3,y+12,w-3,y+12,s.rule,4);
      if(n)line(3,y+12,3+(w-6)*n/54,y+12,c,4);
    });
    line(0,323,w,323,s.rule);
    txt(0,346,"复核时收到异常包 · 仍先返回成功",ink,"start",12,600);
    [["旧版",40,orange],["补验来包与原期限",0,blue]].forEach(([label,n,c],i)=>{
      const y=373+39*i;
      txt(0,y,label,ink,"start",11);txt(w,y,n+" / 60",c,"end",11,600);
      line(3,y+12,w-3,y+12,s.rule,4);
      if(n)line(3,y+12,3+(w-6)*n/60,y+12,c,4);
    });
    line(0,447,w,447,s.rule);
    txt(0,471,"定时器模拟 · 已到期却未记录",ink,"start",12,600);
    [["只读主期限",24,orange],["共用旧期限限制",0,blue]].forEach(([name,n,c],i)=>{
      const y=495+34*i;
      txt(0,y,name,ink,"start",11);txt(w,y,n+" / 72",c,"end",11,600);
      line(3,y+10,w-3,y+10,s.rule,4);
      if(n)line(3,y+10,3+(w-6)*n/72,y+10,c,4);
    });
    line(0,559,w,559,s.rule);
    txt(0,580,"恢复后通过下一拍写前检查 · 模拟",ink,"start",12,600);
    [["续期条件","到期或迟到","提前 1 μs"],["仅再读钟","24 / 60","12 / 12"],["定时器确认","0 / 60","12 / 12"],["定时器未运行","0 / 60","0 / 12"]].forEach(([name,late,early],i)=>{
      const y=604+24*i;
      txt(0,y,name,ink,"start",11);txt(w*.62,y,late,i===1?orange:ink,"end",11);txt(w,y,early,i===3?orange:ink,"end",11);
    });
    line(0,694,w,694,s.rule);
    txt(0,714,"末次提醒后的空白 · 模拟（毫秒）",ink,"start",11,600);
    [["全程无提醒",10],["仅起点提醒",3.814]].forEach(([name,ms],i)=>{
      const y=738+i*37;
      txt(0,y,name,ink,"start",11);txt(w,y,ms+" ms",orange,"end",11);
      line(3,y+10,w-3,y+10,s.rule,4);
      line(3,y+10,3+(w-6)*ms/10,y+10,orange,4);
    });
    line(0,805,w,805,s.rule);
    txt(0,828,"合成时钟 · 两段间隔合计均为 200 µs",ink,"start",11,600);
    [["外部",100,100],["板端",20,180]].forEach(([label,a,b],i)=>{
      const y=859+i*35,left=43,mid=left+(w-left)*a/200;
      txt(0,y,label,ink,"start",11);
      line(left,y-4,mid,y-4,blue,6);
      line(mid,y-4,w,y-4,orange,6);
      txt(left,y+13,String(a),ink,"start",11);
      txt(w,y+13,String(b),ink,"end",11);
    });
    txt(0,934,"先少计 80 µs，后多计 80 µs",ink,"start",11,600);
    txt(0,956,"全窗最长间隔相同 · 只看汇总会漏掉",muted,"start",11);
  },"末图为 700 微秒合成窗内第一至第三次回调，蓝橙两段按时长排列。上方两组末次提醒试验的观察窗长度不同。无相邻回调时，空白仍计至观察结束，不能据此推断中断屏蔽时间。56 批模拟回放中，延迟 3818 微秒仍保持原停止拍号，再迟 1 微秒就有一次触及旧期限。该边界仅适用于本批数据。12 月 21 日另测定时器，提前提醒的 36 组均未误报。提醒未运行或串口卡住时，仍无法证明已断能。合成反例 · 旧版 40 次先返回成功，后续才拒绝，未执行异常包。12 次合法来包均在下一拍采用。上次本地样本超过 20 毫秒即失效。橙色为旧算法中按上次完成时间检查的分支，其他保护仍独立生效。监测线程实验中提前 1 微秒的 18 组两版均通过。未测实际执行器。"],
  ["写入计数增加，舵机收到目标了吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(222);
    txt(0,15,"假设写后立即读 · 理想传输时间",ink,"start",11,600);
    const x=t=>5+(w-10)*t/3799;
    [[0,1130,blue],[1130,1360,orange],[1360,3760,muted]].forEach(([a,b,c])=>line(x(a),42,x(b),42,c,10));
    line(x(3799),29,x(3799),55,ink,1);
    [["目标广播",113,blue],["状态请求",23,orange],["15 路状态回包",240,muted]].forEach(([label,n,c],i)=>{
      const y=79+i*25;
      txt(0,y,label,c,"start",11,600);
      txt(w,y,n+" B · "+(n/100).toFixed(2)+" 毫秒",ink,"end",11);
    });
    txt(0,167,"合计 3.760 毫秒，最短期限 3.799 毫秒",ink,"start",11,600);
    txt(0,197,"状态回包没有本次目标的确认",muted,"start",11);
  },"方案推算 · 假设 1 Mbps、每字节 10 位且无间隙。右侧竖线是上轮模拟的最短交接期限。原程序先读后写，未添加额外请求。"],
  ["卸力请求卡住时，故障记下了吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(232);
    txt(0,15,"卸力写入或刷新卡住 · 90 例模拟",ink,"start",11);
    ["卡住时","原顺序","先锁存"].forEach((v,j)=>txt([0,w*.66,w][j],46,v,muted,j?"end":"start",11));
    [["故障号已设置","90","90"],["控制器进入故障","0","90"],["现场掩码已保存","0","90"],["确认实际卸力","未知","未知"]].forEach(([v,a,b],j)=>{
      const y=75+27*j;
      txt(0,y,v,ink,"start",11);
      txt(w*.66,y,a,j===0?blue:orange,"end",12,600);
      txt(w,y,b,j===3?orange:blue,"end",12,600);
    });
    txt(0,192,"若先卡在目标发送，两版都走不到后检查。",muted,"start",11);
    txt(0,215,"未接设备，未更改实机程序。",muted,"start",11);
  },"15 路各模拟三种反馈缺失，分别中断在写入和刷新。数字为模拟内存中可见的次数，不代表故障已上报。"],
  ["控制任务不返回，谁能读到故障",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(248);
    txt(0,15,"独立进程读取 · 主机模拟",ink,"start",11,600);
    ["最后发布的位置","例数","首故障号"].forEach((v,j)=>txt([0,w*.6,w][j],43,v,muted,j?"end":"start",11));
    [["目标加锁",1,"0"],["目标写入",1,"0"],["目标刷新",1,"0"],["卸力写入",46,"51 或 57"],["卸力刷新",46,"51 或 57"]].forEach(([v,n,r],j)=>{
      const y=70+25*j;
      txt(0,y,v,ink,"start",11);
      txt(w*.6,y,String(n),ink,"end",12);
      txt(w,y,r,j<3?orange:blue,"end",11,600);
    });
    txt(0,202,"0 表示还没有故障号，调用可能仍未返回。",muted,"start",11);
    txt(0,227,"观察进程暂停时，报警也会推迟。",muted,"start",11);
  },"95 次暂停，另有一次正常返回。每种卸力调用各含 45 次反馈缺失和 1 次模拟目标短写。读到故障不能证明实际断能。"],
  ["旧帧会读到新故障吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(240);
    txt(0,15,"模拟 · 读者中途暂停，写者继续更新",ink,"start",11,600);
    [["读者","核对第 41 帧后暂停"],["写者","发布第 42 帧，另一位置生效"],["写者","复用原位置，写入第 43 帧"],["读者","醒来后读到第 43 帧的状态"]].forEach(([who,what],i)=>{
      const y=47+26*i;
      txt(0,y,who,i===0||i===3?blue:muted,"start",11);
      txt(48,y,what,ink,"start",11);
    });
    s.line(0,144,w,144,s.rule);
    txt(0,170,"只核对一次",muted,"start",11);
    txt(w,170,"72 种错配",orange,"end",12,600);
    txt(0,199,"读完再核对",muted,"start",11);
    txt(w,199,"0 种错配",blue,"end",12,600);
    txt(0,227,"枚举 495 种交错，无法确认时返回未知",muted,"start",11);
  },"两次复核通过的 15 种都读到了原帧。拒绝的 480 种包含数据可能正确但无法确认的情况。未测真机。"],
  ["漏看一拍，还能确认上一份输出吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(329);
    txt(0,15,"模拟 · 延至下一拍检查时刻",ink,"start",11,600);
    const edge=w*1085/2270;
    s.line(0,49,edge,49,orange,12);
    s.line(edge,49,w,49,blue,12);
    txt(0,78,"已过期 1,085",orange,"start",11,600);
    txt(w,78,"尚有时间 1,185",blue,"end",11,600);
    txt(0,107,"原记录被覆盖时，2,270 对全部拒绝。",ink,"start",11);
    s.line(0,124,w,124,s.rule);
    [["第 3001 拍检查","97.320"],["交接截止","106.010"],["第 3002 拍检查","107.028"]].forEach(([label,t],i)=>{
      txt(0,149+25*i,label,muted,"start",11);
      txt(w,149+25*i,t+" 毫秒",i===2?orange:ink,"end",11,600);
    });
    s.line(0,218,w,218,s.rule);
    txt(0,241,"读页后换帧 · 旧回执获准次数",ink,"start",11,600);
    txt(0,266,"原检查",muted,"start",11);
    s.line(57,262,w-55,262,orange,9);
    txt(w,266,"6,948",orange,"end",11,600);
    txt(0,290,"复查序号",muted,"start",11);
    txt(w,290,"0",blue,"end",11,600);
    txt(0,317,"3 种模拟干扰 · 各 2,316 次",muted,"start",11);
  },"同一模拟 MCU 时钟。截止时刻不接受确认。尚有时间的 1,185 对仍要求本帧正常返回并有独立模拟回执。另在复查时间与连接时注入换帧、复用和新帧故障。旧回执被拒绝不能证明实物断能。"],
  ["UNO Q 的定时器能独立断能吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(241);
    txt(0,15,"本机开发包 · 仅编译，未接设备",ink,"start",11,600);
    [["内核定时器","接口可解析"],["独立看门狗","缺少设备引用"],["窗口看门狗","节点禁用"],["舵机供电","未证实自动切断"]].forEach(([k,v],i)=>{
      txt(0,47+25*i,k,ink,"start",11);
      txt(w,47+25*i,v,i?orange:blue,"end",11,600);
    });
    s.line(0,142,w,142,s.rule);
    txt(0,166,"例 · 剩余 3,799 微秒，每格 100 微秒",ink,"start",11);
    txt(0,192,"向上取整 38 格",muted,"start",11);
    txt(w,192,"晚 1 微秒",orange,"end",11,600);
    txt(0,218,"提前提醒 37 格",muted,"start",11);
    txt(w,218,"早 99 微秒",blue,"end",11,600);
  },"只比较换算出的标称时长。实际中断可能更晚。控制器复位和舵机断能需要分别核验。"],
  ["到期提醒能拦住哪一步",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(769);
    txt(0,15,"模拟串口 · 过期发生时",ink,"start",11,600);
    txt(0,42,"位置",muted,"start",11);
    txt(w*.55,42,"目标包",muted,"middle",11);
    txt(w,42,"卸力请求",muted,"end",11);
    [["写入前","已拦下","已尝试"],["写入后返回","已交付","已尝试"],["写入卡住","已交付","未发出"],["刷新卡住","已交付","未发出"],["卸力写入卡住","已拦下","未返回"]].forEach(([stage,goal,off],i)=>{
      const y=68+28*i;
      txt(0,y,stage,ink,"start",11);
      txt(w*.55,y,goal,goal==="已拦下"?blue:orange,"middle",11,600);
      txt(w,y,off,i<2?blue:orange,"end",11,600);
    });
    s.line(0,196,w,196,s.rule);
    txt(0,218,"交付指交给模拟端口，未测舵机响应。",muted,"start",11);
    s.line(0,236,w,236,s.rule);
    txt(0,258,"联查收件箱 · 进入模拟 FIFO 的字节",ink,"start",11,600);
    [["复查前撤销或旧包","4 组均为 0",blue],["复查后撤销或到期","8 组均为 113",orange]].forEach(([label,value,color],i)=>{
      txt(0,288+30*i,label,ink,"start",11);
      txt(w,288+30*i,value,color,"end",11,600);
    });
    s.line(0,343,w,343,s.rule);
    txt(0,368,"同口追加卸力广播 · 各 114 组",ink,"start",11,600);
    [["恢复队列","114 组旧目标在前"],["移除尾部","112 组残留部分目标"],["保持隔离","114 组广播未交付"]].forEach(([name,result],i)=>{
      txt(0,397+30*i,name,ink,"start",11);
      txt(w,397+30*i,result,orange,"end",11,600);
    });
    s.line(0,480,w,480,s.rule);
    txt(0,504,"截止相同 · 进入模拟 FIFO 的次数",ink,"start",11,600);
    [["提交记录不符","21 / 21 → 0 / 21",blue],["正常提交","3 / 3 → 3 / 3",blue],["复查后撤销","6 / 6 → 6 / 6",orange]].forEach(([name,result,c],i)=>{
      const y=532+i*29;
      txt(0,y,name,ink,"start",11);
      txt(w,y,result,c,"end",11,600);
    });
    s.line(0,610,w,610,s.rule);
    txt(0,634,"再核对实际目标 · 模拟串口",ink,"start",11,600);
    txt(0,657,"写前异常 399 次均拦下",blue,"start",11,600);
    txt(0,679,"途中变化 336 次，均已写入部分字节",orange,"start",11);
    s.line(0,694,w,694,s.rule);
    txt(0,716,"UNO Q 编译 · 单函数栈帧",ink,"start",11,600);
    txt(w,716,"152 → 32 B",blue,"end",11,600);
    txt(0,738,"队列另留 113 B，代码增加 16 B",ink,"start",11);
    txt(0,759,"计时对象已编译 · 板端耗时仍未知",muted,"start",11);
  },"末栏按相同开发包编译比较。单独的内存计时程序在合成时钟下完成 4096 组，拒绝 55 组异常。计时函数栈帧 360 字节，未测中断总栈和板端耗时。另用内存模拟全部 1024 个环形队列起点，两种分段共 2048 次完整，128 次短读均拒绝。上方 399 次包括目标替换、编号或字段交换、逐字节改动和越界限幅。另有 336 次在下一字节改变时隔离，已写的 1 至 112 字节无法撤回。9 次正常对照均通过。上方同截止时间表从仅核对时限和停止状态改为同时核对当前提交记录。每次进入均为 113 字节。复查后撤销含已写一个字节的情况，未验证实物卸力。上方联查也误拦了 2 组正常来包。先前仅测期限时，复查时已来不及的 4 组均被拦下，复查后到期的 2 组均进入缓冲区。写入或刷新卡住时仍未发出卸力请求，缺独立断能证据。"],
  ["15 路读回通过能证明什么",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(480);
    txt(0,15,"模拟重试 · 距首次查询的微秒数",ink,"start",11,600);
    [1200,1300,1700].forEach((n,i)=>txt(w*[.12,.49,.86][i],45,String(n),muted,"middle",11));
    [["开","关","通过"],["关","开","未通过"]].forEach((row,i)=>{
      const y=76+i*38;
      s.line(w*.22,y-4,w*.36,y-4,s.rule);
      s.line(w*.61,y-4,w*.72,y-4,s.rule);
      row.forEach((v,j)=>txt(w*[.12,.49,.86][j],y,v,j===2?orange:blue,"middle",12,600));
    });
    s.line(0,136,w,136,s.rule);
    txt(0,159,"两组都收到冲突回包，后一个值决定结果。",ink,"start",11);
    txt(0,184,"构造的 120 个通过样例中，60 个有冲突。",ink,"start",11);
    txt(0,206,"整段复核也标出了 2300 微秒的迟到值。",ink,"start",11);
    txt(0,230,"真机仅有累计计数，不能推算冲突率。",muted,"start",11);
    s.line(0,246,w,246,s.rule);
    txt(0,269,"合成对照 · 心跳与发送线均静默",ink,"start",11,600);
    const x=58,cut=x+(w-x)*.4;
    txt(0,294,"许可 A",muted,"start",11);
    txt(0,321,"许可 B",muted,"start",11);
    s.line(x,290,w,290,orange,3);
    s.line(x,316,cut,316,blue,3);
    s.line(cut,316,cut,334,blue,3);
    s.line(cut,334,w,334,blue,3);
    [[x,"0"],[cut,"80"],[w,"200"]].forEach(([p,t],i)=>txt(p,354,t,muted,i===2?"end":"middle",11));
    txt(0,374,"外部触发后前 200 毫秒 · 15 路同值",muted,"start",11);
    s.line(0,390,w,390,s.rule);
    txt(0,412,"合成错配 240 次 · 仍无法排除",ink,"start",11,600);
    txt(0,438,"仅发送线",muted,"start",11);
    txt(w,438,"112 次",orange,"end",11,600);
    txt(0,462,"加独立回包线",muted,"start",11);
    txt(w,462,"0 次",blue,"end",11,600);
  },"模拟 A 的许可保持高电平，B 在 80 毫秒转低。另固定 15 路零值回包，逐路注入持续为高、短暂恢复或信号缺失，45 例均识别。16 种回包只有两种发送波形，加入独立回包线后排除了这组错配。时序相符不证明实物断能。"],
  ["中断后还能回蹲吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(289);
    txt(0,16,"模拟 · 从首条指令起算",muted,"start",12);
    [["74.999 毫秒补入","可续期"],["75 毫秒补入","旧任务到期"],["站稳且回程条件齐全","可请求回蹲"],["起身中到期或缺保护","中止"],["卸力少一路读回","核对失败"],["控制或提交停住","终态未知"]].forEach(([a,b],i)=>{
      txt(0,49+i*32,a,ink,"start",12);
      txt(w,49+i*32,b,i===0||i===2?blue:orange,"end",12,600);
    });
    s.line(0,225,w,225,s.rule);
    txt(0,251,"请求回蹲后，旧任务仍不能恢复。",ink,"start",12);
    txt(0,276,"未测实际动作或物理卸力",muted,"start",12);
  },"10 条合成输入各测普通计时和回绕。明确断链会提前撤销。只在本地状态有效、有独立停机保护等条件下模拟回蹲。"],
  ["首拍重复后，卸力确认了吗",s=>{
    const {w,txt,ink,muted,blue,orange,small}=s;
    s.height(297);
    txt(0,16,"总线模拟 · 每种条件 39 例",muted,"start",12);
    [["正常或丢第一次","约 140 毫秒"],["当拍两次都丢","约 150 毫秒"],["持续丢失","模拟输出仍开"],["缺读回或增益不符","未确认完成"],["一次短写 · 原版","未确认完成"],["控制任务停住","无故障报告"]].forEach(([a,b],i)=>{
      txt(0,49+i*32,a,ink,"start",small?11:12);
      txt(w,49+i*32,b,i<2?blue:orange,"end",small?11:12,600);
    });
    s.line(0,225,w,225,s.rule);
    txt(0,251,"从故障 16 到逐路核对完成",ink,"start",12);
    txt(0,276,"未测串口耗时或实际断能",muted,"start",12);
  },"旧记录的 138 个候选时刻中，加入准备流程后 39 个按时启动。模拟控制继续时未发新目标。软件驱动标志清零不能证明已卸力。"],
  ["一次短写后为什么总在重试",s=>{
    const {w,txt,ink,muted,blue,orange,small}=s;
    s.height(295);
    txt(0,16,"故障 16 · 单次短写 · 主机回放",muted,"start",12);
    const a=w*.63;
    txt(a,50,"原版",muted,"middle",11);txt(w,50,"候选",muted,"end",11);
    [["增益写入次数","29","13"],["确认恢复路数","0","14"],["完成复核","0 / 39","39 / 39"]].forEach(([label,x,y],i)=>{
      txt(0,82+i*31,label,ink,"start",12);
      txt(a,82+i*31,x,orange,"middle",12,600);txt(w,82+i*31,y,blue,"end",12,600);
    });
    s.line(0,163,w,163,s.rule);
    txt(0,190,"故障到 15 路核对完成 · 模拟",ink,"start",12,600);
    txt(0,218,"一次短写约 290 毫秒",blue,"start",12);
    txt(0,245,"末路再短写，整轮重查约 440 毫秒",ink,"start",small?11:12);
    txt(0,274,"持续短写或缺读回，均不确认完成",orange,"start",small?11:12);
  },"前 30 拍统计增益写入。末路再次短写的延长测试只用 38 段长度足够的记录。故障保留，未重新启用驱动。未计真实串口耗时，不能证明物理卸力。"],
  ["旧回包会被当作本次确认吗",s=>{
    const {w,txt,ink,muted,blue,orange,small}=s;
    s.height(300);
    txt(0,16,"串口模拟 · 被接受的异常输入",muted,"start",12);
    const a=w*.63;
    txt(a,47,"原版",muted,"middle",11);txt(w,47,"单次请求",muted,"end",11);
    [["重复或冲突","60 / 75","0 / 75"],["只有旧回包","30 / 30","30 / 30"]].forEach(([label,x,y],i)=>{
      txt(0,78+i*30,label,ink,"start",12);
      txt(a,78+i*30,x,orange,"middle",12);txt(w,78+i*30,y,i?orange:blue,"end",12,600);
    });
    s.line(0,129,w,129,s.rule);
    txt(0,155,"单路增益恢复 · 毫秒",muted,"start",12);
    txt(0,184,"正常",ink,"start",12);txt(a,184,"1.69",ink,"middle",12);txt(w,184,"6.09",ink,"end",12);
    txt(0,214,"首读丢失",ink,"start",12);txt(a,214,"18.03",orange,"middle",12);
    txt(w,214,"2.46 失败",orange,"end",12);
    txt(0,248,"只有旧包时，字节和时刻都可相同。",ink,"start",small?11:12);
    txt(0,275,"不能仅凭读回确认已断能。",orange,"start",12,600);
  },"每版 221 例。首读丢失时原版在同拍重试，候选本拍拒绝。时长只含模拟串口相关操作。未测完整控制周期和物理卸力。"],
  ["分拍后还会认错旧回包吗",s=>{
    const {w,txt,ink,muted,blue,orange,small}=s;
    s.height(320);
    txt(0,16,"故障 16 · 单路恢复所在拍 · 微秒",muted,"start",12);
    [["原安排","10262"],["先核对卸力，再恢复增益","9072"]].forEach(([a,b],i)=>{
      txt(0,48+i*29,a,ink,"start",small?11:12);
      txt(w,48+i*29,b,i?blue:orange,"end",12,600);
    });
    txt(0,106,"旧记录与模拟合计，未含任务尾部",muted,"start",11);
    s.line(0,125,w,125,s.rule);
    txt(0,151,"旧包首字节延迟 · 模拟微秒",ink,"start",12,600);
    [["10100","接受 30 / 30"],["11040","接受 30 / 30"],["11041","接受 0 / 30"]].forEach(([a,b],i)=>{
      txt(0,181+i*26,a,ink,"start",12);
      txt(w,181+i*26,b,i<2?orange:blue,"end",12,600);
    });
    txt(0,266,"两次相同请求相隔 10000 微秒。",muted,"start",12);
    txt(0,294,"单个回包仍无法证明已断能。",orange,"start",12,600);
  },"每拍按 10000 微秒估算，分拍后再耗时 928 微秒就触线。整轮核对约从 290 增至 430 毫秒。旧包延迟从前次请求写完算起，含计时回绕测试。"],
  ["任务末尾还剩多少时间",s=>{
    const {w,txt,ink,muted,blue,orange,small}=s;
    s.height(436);
    txt(0,16,"M2J1 · 合成计时 · MCU 微秒",muted,"start",12);
    txt(0,46,"从第 3000 拍到第 183000 拍",ink,"start",12,600);
    txt(0,73,"原计时窗口止于第 5003 拍",muted,"start",12);
    s.line(0,92,w,92,s.rule);
    [["休眠前剩余最少","157155","0"],["检查后尾段最长","8400","3390"],["实际起步最晚","9000","500"]].forEach(([label,seq,value],i)=>{
      txt(0,145+i*29,label,ink,"start",small?11:12);
      txt(w*.65,145+i*29,seq,ink,"middle",12);
      txt(w,145+i*29,value,i?blue:orange,"end",12,600);
    });
    txt(w*.65,118,"拍号",muted,"middle",11);txt(w,118,"微秒",muted,"end",11);
    s.line(0,224,w,224,s.rule);
    txt(0,251,"第 157155 拍人为设置为恰好到期。",ink,"start",small?11:12);
    txt(0,281,"真机整拍耗时仍待测量。",orange,"start",12,600);
    s.line(0,302,w,302,s.rule);
    txt(0,330,"M2J2 · 60 组模拟 · 首次拒发",ink,"start",12,600);
    const bar=(a,b,color)=>s.line(w*a/60,355,w*b/60,355,color,12);
    bar(0,52,blue);bar(52,54,muted);bar(54,60,orange);
    txt(0,388,"缓存找回 52",blue,"start",11,600);
    txt(w*.57,388,"极值找回 2",muted,"middle",11,600);
    txt(w,388,"缺测 6",orange,"end",11,600);
    txt(0,417,"边界案例分布，不能推算真机成功率。",muted,"start",11);
  },"12 月 21 日模拟第 157154 拍拒发，缓存写到 157161 仍可找回，写到 157162 后已覆盖。M2J2 模拟归档读取 124 页。第 5000 拍尾段最长，第 5001 拍拒发返回距截止还有 8342 微秒。第二次读取发生变化即拒收。旧版 M2J1 读取 122 页，极值在相邻拍时无法补出拒发拍余量。未复现真实缺帧。末拍在下一拍汇总，冻结前不可读取。按原截止统计剩余时间，等于零也计入到期。"],
  ["重新收到指令会恢复吗",s=>m2Comparison(s,"原时序 · 长中断后锁止旧任务",[["触发锁止", "32 / 32", 1], ["恢复旧任务", "0 / 32", 0], ["对照误停", "0 / 56", 0]],"仅软件会话 · 独立停机仍未解决"),
    "退出策略离线回放。对应反馈 「中断退出」。原 88 窗只借用卸力通信的时序。未给回坐许可，站立阶段由测试指定。32 窗超时后，后续 432 条模拟指令均未恢复旧任务。另在首次超时同拍插入新指令，32 窗均拒绝。在到期前 1 微秒开始检查、到期时提交，32 窗均清除待输出标记。明确卸力与提交同时到达时均优先记录卸力。这是软件锁止结果。控制循环停止执行、串口卡住、物理卸力和独立停机仍缺直接证据。正常和短中断窗口有限，不能推算长期误停率。"],
  ["恢复更新能否解除退出锁定",s=>m2Comparison(s,"接收端继续取指 · 故障窗口",[["旧反馈到期退出", "36 / 36", 1], ["到期同拍拒绝接替", "36 / 36", 1], ["恢复后自动续行", "0 / 36", 0]],"每窗独立重放 64 拍 · 无独立停机证明 · 没有驱动硬件"),
    "C++ 离线策略回放。从 28 组 Mac 时序截取 84 个可重叠窗口。48 个正常窗均未触发。36 个故障窗中，按拍检查时旧反馈年龄为 78.124 至 81.925 毫秒，即使模拟同拍送达新指令也拒绝接替。每窗之后还有 14 至 16 次新指令，原任务保持退出。仅重放时序，未向舵机写入。理想定时器可在 75 毫秒撤权，未证明控制器卡死时定时器仍能执行，也未证明硬件已经卸力。"],
  ["读取记录能触发退出吗",s=>m2Comparison(s,"固定 10 毫秒取指 · 发生退出的轮数",[["原队列整批", "2 / 2", 1], ["紧凑整批", "2 / 2", 1], ["紧凑分段", "1 / 2", 0.5], ["独立进程", "0 / 2", 0]],"固定节拍为复算 · 保留实际到达时刻 · 空白对照 0 / 4"),
    "C++ 离线策略回放。同一组模拟到达记录按两种节拍复核。按模拟端实际节拍，整批和分段共 6 轮均先因本地采样间隔超过 20 毫秒退出。改按固定节拍复算，4 轮整批因旧依据达到 75 毫秒退出，分段有 1 轮因 1644 直接跳至 1646 退出。11 个触发退出的回放中，随后 49 至 473 次新指令均未恢复输出。两种节拍共用原到达记录。固定节拍没有重算输入和下行。复核的是软件锁定，不能证明主控卡住时会独立卸力。"],
  ["导出故障时还能按时退出吗",s=>m2Comparison(s,"11 轮 × 两种取指时间 · 首次退出原因",[["原序列 · 未退出", "21 / 22", 0.9545454545454546], ["原序列 · 本地超时", "1 / 22", 0.045454545454545456], ["断流 · 指令过期", "21 / 22", 0.9545454545454546], ["断流前已退出", "1 / 22", 0.045454545454545456]],"断流为额外模拟 100 ms · 75 ms 时效保持不变"),
    "C++ 离线策略回放。每轮分别按模拟取指和计划节拍回放，再各自注入 100 毫秒无新指令。慢回重测与回归并行，首次导出前 8.14 秒已出现 34.893 毫秒取指间隔，超过本地 20 毫秒限制。该序列在两种输入下都先触发本地退出。其余 21 条序列注入后均因旧指令过期退出。44 次回放与独立判定一致，锁定后均拒绝后续指令。未测主控卡死时的独立断输出能力。"]
]);

register("3.1","p301 哪一段超时了？","归档代码与仿真反例 · 自主回坐尚未接入带力程序 · 2026-12-21",[
  ["链路与时限",s=>{
    const {w,txt,box,small,blue,orange,red,muted}=s;
    s.height(285);
    txt(0,17,"p301 · 启动路径与板内控制路径",muted,"start",12);
    stages(s,[["Mac","USB 启动",muted],["板载 Linux","发送指令",blue],["MCU","检查时效",orange]],80);
    box(0,127,w,108,orange,7,.09);
    txt(w/2,148,"MCU 时钟 · 任一年龄达到 75 ms",red,"middle",small?12:14,600);
    txt(w/2,178,"最近采纳的指令　或　它引用的状态",s.ink,"middle",small?11:13);
    txt(w/2,207,"或　最近一次本地采样",s.ink,"middle",small?11:13);
    txt(w/2,261,"缺失 20 帧 · 首个触发条件未知",red,"middle",small?12:14,600);
  },"Mac 通过 USB ADB 启动板上任务。Linux 收取 MCU 状态并经 Bridge 发指令。任务中没有有效指令或本地样本也能触发同一保护。不能据此认定 Mac Wi-Fi 断线或板内物理连接中断。"],
  ["退出顺序",s=>{
    s.height(229);
    s.txt(0,20,"拟验证路径 · 仅在具备支撑与供电条件时",s.muted,"start",s.small?11:13);
    stages(s,[["授权到期","旧任务失效",s.red],["下降","核对支撑",s.orange],["坐稳","确认低位",s.orange],["卸力","复核状态",s.orange]],89);
    s.box(0,141,s.w,61,s.red);
    s.txt(s.w/2,161,"受控退出 ≠ 原任务成功",s.red,"middle",14,600);
    s.txt(s.w/2,185,"中途条件不满足时的处理仍待验证",s.muted,"middle",12);
  },"正常回坐到卸力约需 9 至 10 秒。失联时不能直接假定这段时间内一直具备双脚支撑。"],
  ["撤销与支撑",s=>{
    const {w,txt,box,small,green,red,orange}=s;
    s.height(235);
    txt(0,15,"仿真 · 标准组故障退出",s.muted,"start",12);
    [["原动作 · 拒收任务",144,green],["原动作 · 低位合格",36,orange],["取消补偿 · 低位合格",144,s.blue]].forEach(([name,v,c],i)=>{
      const y=46+47*i;
      txt(0,y,name,s.ink,"start",small?12:14);
      txt(w,y,v+" / 144",c,"end",13,600);
      box(0,y+13,w,9,s.muted,3,.10);
      box(0,y+13,w*v/144,9,c,3,.81);
    });
    txt(w/2,191,"改变接触条件后仍有退步",red,"middle",13,600);
    txt(w/2,214,"9 个故障退出 · 3 个正常场景",red,"middle",12);
  },"标准组的 144 次故障都未计入成功。取消末段补偿在标准组有效，在其他接触条件下出现退步。对齐释放时刻后，12 个反例仍各有 111 帧违规。保留原动作。"],
  ["卸力后的支撑",s=>{
    const {w,txt,box,muted,orange,red,blue,small}=s;
    s.height(260);
    txt(0,14,"仿真 · 取消补偿 · 卸力决策后（ms）",muted,"start",12);
    txt(0,45,"右脚最强接触点 · 每 2 ms 取样",s.ink,"start",13,600);
    [102,104,106,108,110,112].forEach((ms,i)=>{
      const ok=ms===102 || ms===112,c=ok?blue:orange,x=w*(i+.5)/6;
      box(w*i/6+2,64,w/6-4,39,c,4,.13);
      txt(x,83,ok?"达标":"偏弱",c,"middle",12,600);
      txt(x,120,ms,muted,"middle",12);
    });
    txt(w/2,145,"偏弱时仍有载荷 · 门槛 0.05 N",orange,"middle",12);
    txt(0,176,"低位评分 · 每 10 ms 取样",s.ink,"start",13,600);
    box(0,192,w,34,red,4,.1);
    txt(w/2,209,"+110 至 +1210 · 连续 111 帧未过",red,"middle",small?12:14,600);
    txt(w/2,245,"+1220 ms 恢复达标",s.green,"middle",12);
  },"diag02 的 12 个退步样本。+102 ms 左髋俯仰速度已约 78.5°/s，随后右脚短时弱接触。右脚重新过线后，双脚合计承重仍未达到体重的 90%。这是仿真接触力，不能断言真机脚离地。"],
  ["摩擦变化的时段",s=>{
    const {w,txt,box,small,muted,green,red}=s;
    s.height(537);
    txt(0,15,"仿真 · 每格 12 例 · 低位合格数",muted,"start",12);
    ["准备 → 卸力后","原补偿","等时固定"].forEach((t,i)=>txt([.20,.56,.85][i]*w,49,t,s.ink,"middle",small?12:14,600));
    [["关 → 关",12,0],["关 → 开",12,12],["开 → 关",0,0],["开 → 开",0,12]].forEach(([name,a,b],i)=>{
      const y=80+i*36;
      txt(w*.2,y,name,s.ink,"middle",13);
      [a,b].forEach((v,j)=>{
        const c=v?green:red,x=w*(.56+.29*j);
        box(x-w*.13,y-14,w*.26,28,c,4,.1);
        txt(x,y,v+" / 12",c,"middle",13,600);
      });
    });
    txt(w/2,226,"开、关仅指附加低速摩擦峰",muted,"middle",12);
    txt(0,261,"固定低坐参考 · 另测 192 组",s.ink,"start",12,600);
    txt(w,286,"上轮 → 固定参考",muted,"end",11);
    txt(0,313,"正常单轮 · 84 组",s.ink,"start",12);
    txt(w,313,"60 → 56",red,"end",12,600);
    txt(0,340,"中断后坐稳 · 108 组",s.ink,"start",12);
    txt(w,340,"75 → 80",green,"end",12,600);
    txt(0,371,"32 组退步，保留上轮方案",red,"start",12,600);
    txt(0,407,"仿真 · 能否站到计划停包时刻",s.ink,"start",12,600);
    ["保留标定","只转右脚","只转左脚","双脚转回外观方向","双脚转回并补足高度"].forEach((label,i)=>{
      const y=431+i*23;
      txt(0,y,label,s.ink,"start",12);

      txt(w,y,i<2?"8/8":"0/8",i<2?green:red,"end",12,600);
    });
  },"上表只看 diag02 的 96 场仿真。原补偿的结果随准备阶段条件改变，等时固定坐姿随卸力后条件改变。各格包含 9 个故障退出和 3 个正常场景，低位合格不代表任务成功。两种方案均有反例。加入其他起点后，原补偿也会随卸力后条件改变。中表另比较四个起点。固定参考在 72 组交叉测试中由 16 增到 40 组合格，但扩大复核后有 32 组退步，均为足底缩进 0.5 或 0.75 毫米。最下方比较足底方向。即使补回踝轴到鞋底最远点的投影距离，仍有 8 组在起立时提前停止，无法评价卸力。"],
  ["哪些试次触发了补偿",s=>{
    const {w,txt,box,muted,blue,green,red,small}=s;
    s.height(385);
    txt(0,16,"回顾仿真 · 4 个起点 · 192 对",muted,"start",12);
    txt(0,48,"未触发 96 对",blue,"start",13,600);
    txt(w,48,"判定全部相同",blue,"end",12);
    box(0,61,w,12,blue,3,.65);
    txt(0,100,"触发 96 对",s.ink,"start",13,600);
    txt(w,100,"改为等时固定后",muted,"end",12);
    let start=0;
    [["改善",36,green],["不变",48,muted],["退步",12,red]].forEach(([name,n,c],i)=>{
      const width=w*n/96;
      box(start,117,width,16,c,2,.84);
      start+=width;
      txt(w*(i+.5)/3,155,name+" "+n,c,"middle",small?12:14,600);
    });
    txt(w/2,191,"触发条件包含 2° < 最大偏差 ≤ 5°",s.ink,"middle",12);
    txt(w/2,218,"退步全部来自 diag02 双峰关闭",red,"middle",12,600);
    txt(w/2,240,"同起点的重复条件不算独立验收",muted,"middle",12);
    txt(0,274,"按双膝方向选择补偿 · 另测 144 组",s.ink,"start",12,600);
    txt(0,300,"每类 72 组",muted,"start",11);
    txt(w,300,"原版 → 膝角 → 组合",muted,"end",11);
    txt(0,327,"正常单轮通过",s.ink,"start",12);
    txt(w,327,"18 → 39 → 48",blue,"end",12,600);
    txt(0,354,"中断后低位合格",s.ink,"start",12);
    txt(w,354,"21 → 48 → 48",blue,"end",12,600);
    txt(0,376,"中断后坐稳不计任务成功",muted,"start",11);
  },"192 条直接记录触发标志，另 192 条按卸力前相同状态配对核对。36 对改善和 12 对退步都在直接记录组。原补偿和固定坐姿的低位合格数分别为 72/192、96/192。另测双膝方向，按起立前编码器读数选择是否补偿。追加 24 对从 9 组合格增至 20 组，仍有 4 组移重承重不足。144 组中有 18 组仅差一个编码刻度就可能改变选择。组合版加入膝角一刻度保护与双髋移重补偿。21 组边界中，左膝增加一刻度后合格数从 0 恢复到 15。追加 24 组全部通过，但足底偏移 −1.5 毫米的 24 组仍未达标。保留设备原补偿与保护。"],
  ["退出时再出故障",s=>{
    const {w,txt,box,muted,ink,red,small}=s;
    s.height(437);
    txt(0,16,"仿真接口 · 撤销后 · 9 个故障分支",muted,"start",12);
    const x=i=>w*(.44+i*.22);
    ["下降","低坐","卸力观察"].forEach((t,i)=>txt(x(i),51,t,muted,"middle",small?11:13));
    ["IMU 过期","本地检查失败","提交时过期"].forEach((label,i)=>{
      const y=83+36*i;
      txt(0,y,label,ink,"start",12);
      for(let j=0;j<3;j++){
        box(x(j)-w*.095,y-13,w*.19,26,red,4,.08);
        txt(x(j),y,"锁存",red,"middle",12,600);
      }
    });
    txt(w/2,192,"输入恢复 10 拍，旧任务未重启",ink,"middle",small?12:14,600);
    txt(w/2,218,"未验证实机卸力与支撑",muted,"middle",12);
    txt(0,255,"最终确认 · 另测 14 组离线条件",ink,"start",12,600);
    txt(0,280,"到期或独立停机条件撤销",muted,"start",11);
    txt(0,303,"原策略仍确认 6 组，候选为 0",red,"start",11,600);
    txt(0,325,"两版均未把退出计作任务成功",ink,"start",11);
    txt(0,360,"闭环仿真 · 12 组站立中断",ink,"start",12,600);
    txt(0,387,"程序确认卸力",muted,"start",11);
    txt(w,387,"12 组",ink,"end",12,600);
    txt(0,413,"另查低坐支撑与静稳",muted,"start",11);
    txt(w,413,"仅 3 组",red,"end",12,600);
  },"同一条回坐轨迹在三个阶段分别分叉。提交时样本年龄从 20,000 增至 20,001 µs，下降和低坐都拦下了已有的候选目标。卸力观察原本就不输出，另查故障锁存。故障后冻结传感值，不能据此推断机身运动。另测退出策略提交前的条件变化。候选先复查截止时间和独立停机，再确认卸力。闭环仿真未附加计算延迟时，9 组双脚接触但承重偏低。独立检查拦下误确认，未改变轨迹。"],
  ["回调停下之后",s=>{
    const {w,txt,box,muted,blue,red,orange}=s;
    s.height(222);
    txt(0,16,"回调间隔（µs）",muted,"start",12);
    txt(w,16,"恢复时的结果",muted,"end",12);
    [["20,000","仍出参考",blue],["20,001","会话拦截",orange],["74,999","会话拦截",orange],["75,000","看门狗拦截",red]].forEach(([age,result,c],i)=>{
      const y=49+i*37;
      box(0,y-15,w,30,c,4,.075);
      txt(10,y,age,s.ink,"start",12,550);
      txt(w-10,y,result,c,"end",12,600);
    });
    txt(w/2,199,"停顿期间是否卸力仍未知",red,"middle",13,600);
  },"平脚合成输入，所有时刻取自模拟 MCU。另在回坐三个阶段暂停回调，12 组均在恢复时锁存故障。需要从循环外验证停机时刻。"],
  ["重启后旧意图还有效吗",s=>{
    const {w,txt,box,muted,red,green,orange}=s;
    s.height(219);
    txt(0,16,"同一条旧意图 · 年龄（µs）",muted,"start",12);
    const cols=[.16,.5,.84];
    ["年龄","故障后","新对象"].forEach((v,i)=>txt(w*cols[i],47,v,muted,"middle",12));
    ["20,001","74,999","75,000"].forEach((age,i)=>{
      const y=81+i*38;
      box(0,y-16,w,32,s.rule,4,.34);
      txt(w*cols[0],y,age,s.ink,"middle",12,550);
      txt(w*cols[1],y,"拒绝",green,"middle",12,550);
      txt(w*cols[2],y,i===2?"拒绝":"可入场",i===2?green:red,"middle",12,600);
    });
    txt(w/2,197,"入场与实际输出分开检查",orange,"middle",13,600);
  },"旧策略对象故障锁存，新建对象在模拟健康、卸力条件下可接受仍在时限内的旧意图。重新入场没有直接发出动作。真实重启、旧队列隔离与新授权还需验证。"],
  ["新授权挡住了什么",s=>{
    const {w,txt,box,green,red,blue,muted}=s;
    s.height(482);
    txt(0,16,"每组 78 条指令 · 模拟入场",muted,"start",12);
    [["新授权，正常采样","40 个参考",blue],["旧实例、旧请求或旧连接","各 0 个",green],["未获批准","0 个",green],["所有标识和时钟均复用","40 个参考",red]].forEach(([condition,result,c],i)=>{
      const y=49+i*38;
      box(0,y-16,w,32,c,4,.07);
      txt(7,y,condition,s.ink,"start",12);
      txt(w-7,y,result,c,"end",12,600);
    });
    txt(w/2,201,"必须独立取得新的授权标识",red,"middle",12,600);
    txt(0,235,"生成期间 · 模拟提交次数",muted,"start",12);
    [["条件","修复前","修复后"],["异常","75 / 150","0 / 150"],["正常","30 / 30","30 / 30"]].forEach((row,i)=>{
      row.forEach((v,j)=>txt(w*[.15,.5,.84][j],262+i*32,v,i===0||j===0?muted:i===1&&j===1?red:green,"middle",12,550));
    });
    txt(0,361,"三个入口 · 模拟获批次数",muted,"start",12);
    [["条件","读一次","读两次"],["可见异常","315 / 315","0 / 315"],["明确撤销","0 / 90","0 / 90"],["无痕中断","45 / 45","45 / 45"]].forEach((row,i)=>{
      row.forEach((v,j)=>txt(w*[.15,.5,.84][j],388+i*27,v,i===0||j===0?muted:i===3||i===1&&j===1?red:green,"middle",12,550));
    });
  },"上图每组 155 拍。故意重复所有输入仍能重放。中表用两批历史采样间隔模拟生成标识。末表仅检查批准。两次读取之间若断开后恢复，且没有重连计数变化或撤销通知，仍会漏检。仅中途撤销一项，修复前 15 次均可提交，修复后为零。另一组在计算期间重连，第 125 拍起不再发布目标。均为模拟参考输出，未连接舵机。"],
  ["重启后标识会重复吗",s=>{
    const {w,txt,box,muted,red,green}=s;
    s.height(216);
    txt(0,15,"故意提供相同值 · 本地模拟",muted,"start",12);
    [["首次构造","取得标识",s.blue],["保留历史后再取","拒绝重复值",green],["清空历史后再取","仍接受旧值",red]].forEach(([label,verdict,c],i)=>{
      const y=51+i*42;
      box(0,y-17,w,34,c,4,.08);
      txt(8,y,label,s.ink,"start",12);
      txt(w-8,y,verdict,c,"end",12,600);
    });
    txt(w/2,176,"UNO Q 已离线编译，尚未上板",muted,"middle",12);
    txt(w/2,199,"暖复位后能否保持唯一仍未知",red,"middle",12,600);
  },"在同一进程内，异常返回、常量和历史重复都被拒绝。重启进程模拟清空历史后，相同的首值通过两次。未观察真实设备复位，也没有发出动作授权。"],
  ["卸力会清除超时故障吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(373);
    txt(0,15,"超时后 · 每版 300 组模拟",ink,"start",12,600);
    const x=w*.57,y=w*.86;
    txt(x,46,"归档版",orange,"middle",11,600);
    txt(y,46,"保留故障",blue,"middle",11,600);
    [["清除故障",180],["重新准备",36],["重新输出目标",24]].forEach(([name,n],i)=>{
      const h=78+32*i;
      txt(0,h,name,ink,"start",11);
      txt(x,h,String(n),orange,"middle",12,600);
      txt(y,h,"0",blue,"middle",12,600);
    });
    txt(0,181,"单个姿态包没有产生新目标",ink,"start",11,600);
    txt(0,207,"重新输出只见于准备阶段超时后",muted,"start",11);
    txt(0,229,"恢复连续心跳的样本",muted,"start",11);
    txt(0,263,"同拍换包 · 另测每版 200 组",ink,"start",12,600);
    txt(0,288,"旧依据年龄",muted,"start",11);
    txt(x,288,"归档接受",orange,"middle",11);
    txt(y,288,"候选接受",blue,"middle",11);
    [["74.999 ms",20,20],["75.000 ms",20,0],["75.001 ms",20,0]].forEach(([label,a,b],i)=>{
      const h=312+24*i;
      txt(0,h,label,ink,"start",11);
      txt(x,h,String(a),orange,"middle",12,600);
      txt(y,h,String(b),blue,"middle",12,600);
    });
  },"增益恢复后再收到卸力包，归档版会清除故障。持续发送 50 或 100 Hz 的模拟姿态心跳后，部分样本重新产生目标。下表另测先查旧依据再接新包的候选，列出 60 组边界样本。接受不等于已输出目标。计数来自构造的条件组合，不表示实际发生率。"],
  ["起立时的俯仰",s=>{
    const {w,txt,box,muted,green,blue,orange,ink}=s;
    s.height(322);
    txt(0,15,"仿真 · 起立最初 5 帧均值（°）",muted,"start",12);
    const x=v=>w*(v+4)/8;
    [["走到停包时刻",-3.56,-.33,blue],["提前停止",2.15,3.04,orange]].forEach(([label,l,r,c],i)=>{
      const y=44+i*48;
      txt(0,y,label,ink,"start",12);
      txt(w,y,l+" 至 "+r,c,"end",12,600);
      box(0,y+11,w,8,muted,3,.1);
      box(x(l),y+11,x(r)-x(l),8,c,3,.85);
    });
    [-4,0,4].forEach((v,i)=>txt(x(v),129,v,muted,["start","middle","end"][i],11));
    txt(0,164,"正常单轮合格数",ink,"start",13,600);
    txt(w,164,"原方案 → 补偿后",muted,"end",11);
    [["改变足底方向",32,4,20],["中间角度",36,24,32],["改变延迟和左脚角度",26,16,26]].forEach(([label,n,a,b],i)=>{
      const y=194+i*39;
      txt(0,y,label,ink,"start",12);
      txt(w,y,a+" → "+b+" / "+n,green,"end",12,600);
      box(0,y+10,w,6,muted,2,.1);
      box(0,y+10,w*b/n,6,green,2,.7);
      box(0,y+10,w*a/n,6,blue,2,1);
    });
    txt(0,309,"蓝色为原合格数，绿色为新增",muted,"start",11);
  },"上图按进入起立后的前五帧统计。补偿只用首拍俯仰，未使用仿真接触力。下图另测正常单轮，不计断流后回坐。改变足底方向后仍有 8 组被拒绝、4 组卸力后支撑不足。均为已知起点的模型结果。"],
  ["站稳计时为什么清零",s=>{
    const {w,txt,box,muted,green,red,ink}=s;
    s.height(321);
    txt(0,15,"仿真 · 站立保持开始后（秒）",muted,"start",12);
    [["8 组",5.33,5.37],["4 组",6,6.03]].forEach(([label,t,u],i)=>{
      const y=43+i*55;
      txt(0,y,label,ink,"start",12,600);
      txt(w,y,t.toFixed(2)+" 秒 · "+Math.round(100*(u-t))+" 帧超限",red,"end",12);
      box(0,y+12,w,9,muted,3,.12);
      box(0,y+12,w*t/12.5,9,green,2,.7);
      box(w*t/12.5,y+9,3,15,red,1,1);
      box(w*u/12.5+3,y+12,w*(1-u/12.5)-3,9,green,2,.7);
    });
    txt(0,143,"0",muted,"start",11);
    txt(w,143,"12.5 秒截止",muted,"end",11);
    txt(0,171,"红线处重新计时，剩余不足 10 秒",red,"start",12,600);
    txt(0,208,"双髋微调 · 正常单轮",ink,"start",12,600);
    txt(w,208,"前 → 后",muted,"end",11);
    txt(0,237,"已测 68 组",ink,"start",12);
    txt(w,237,"52 → 64",green,"end",12,600);
    txt(0,265,"新角度 25 组",ink,"start",12);
    txt(w,265,"17 → 13",red,"end",12,600);
    txt(0,300,"新角度有 6 组退步，保留原方案",red,"start",12);
  },"每帧 10 毫秒，红线为角速度超过 2°/秒的位置，标记宽度放大。双脚保持接触也可能由躯干分担重量，另 4 组在卸力后未通过支撑检查。双髋微调只用于离线对照。"],
  ["一帧误差与持续偏差",s=>{
    const {w,txt,box,muted,green,orange,blue,ink}=s;
    s.height(297);
    txt(0,15,"仿真 · 首拍俯仰偏低 1°",muted,"start",12);
    txt(0,45,"正常单轮合格数",ink,"start",12,600);
    [["单帧",34],["五帧",42]].forEach(([label,n],i)=>{
      const y=75+34*i;
      txt(0,y,label,ink,"start",12);
      box(40,y-5,w-95,10,muted,3,.12);
      box(40,y-5,(w-95)*n/68,10,i?green:blue,3,.84);
      txt(w,y,n+"/68",ink,"end",12,600);
    });
    txt(0,148,"五帧仍未通过的 26 组",ink,"start",12,600);
    txt(0,175,"左脚估计倾角超过 6°",orange,"start",12);
    txt(w,175,"14 组",orange,"end",12,600);
    txt(0,201,"未能连续站稳 10 秒",orange,"start",12);
    txt(w,201,"12 组",orange,"end",12,600);
    txt(0,241,"另测全程偏低或偏高 1°",ink,"start",12,600);
    txt(0,270,"两种判别在每个方向均为 7/12",muted,"start",12);
  },"在起立首拍或全程旋转控制器收到的重力向量。五帧只使用已到达的不同采样，不能消除持续偏差。历史实机记录未覆盖补偿开启的正俯仰条件。"],
  ["左脚还有多少余量",s=>{
    const {w,txt,box,muted,green,orange,blue,ink}=s;
    s.height(315);
    txt(0,15,"历史回放 · 49 个低运动窗口",muted,"start",12);
    txt(0,44,"距 6° 上限的最小余量",ink,"start",12,600);
    [["左脚",.196],["右脚",.772]].forEach(([label,v],i)=>{
      const y=75+i*34;
      txt(0,y,label,ink,"start",12);
      box(40,y-5,w-107,10,muted,3,.12);
      box(40,y-5,(w-107)*v,10,i?blue:orange,3,.85);
      txt(w,y,v.toFixed(3)+"°",ink,"end",12,600);
    });
    txt(0,150,"仅改变俯仰估计",ink,"start",12,600);
    txt(w,150,"越限帧数",muted,"end",12);
    [["−0.50°",4900],["−0.25°",181],["原始记录",0],["+0.25° 或 +0.50°",0]].forEach(([label,n],i)=>{
      txt(0,180+27*i,label,ink,"start",12);
      txt(w,180+27*i,n+" / 4900",n?orange:green,"end",12,600);
    });
    txt(0,299,"关节读数固定 · 无新增真机动作",muted,"start",11);
  },"上图为六段历史站立中选出的低运动窗口。下表只改变几何计算中的重力方向。帧数描述同一批数据的敏感性，不能当作真机失败概率。"],
  ["哪只脚更接近上限",s=>{
    const {w,txt,box,muted,blue,orange,ink}=s;
    s.height(349);
    txt(0,15,"平均余量（°）· 低运动 4900 帧",muted,"start",12);
    [["反馈 · 左脚",.285],["反馈 · 右脚",.909],["仿真 · 左脚",1.578],["仿真 · 右脚",.464]].forEach(([label,v],i)=>{
      const y=46+29*i,c=i===0||i===3?orange:blue;
      txt(0,y,label,ink,"start",12);
      box(84,y-5,w-136,10,muted,3,.1);
      box(84,y-5,(w-136)*v/1.6,10,c,3,.85);
      txt(w,y,v.toFixed(3),c,"end",12,600);
    });
    txt(0,165,"橙色为余量更小的一侧",orange,"start",12);
    txt(0,200,"另测 8 段 · 9611 帧",ink,"start",12,600);
    txt(w-66,200,"漏报",muted,"end",11);
    txt(w,200,"误报",muted,"end",11);
    [["原模型",453,83],["固定偏移",0,1034],["历史轨迹",48,51]].forEach(([label,m,f],i)=>{
      const y=227+i*29;
      txt(0,y,label,ink,"start",12);
      txt(w-66,y,m,ink,"end",12);
      txt(w,y,f,ink,"end",12);
    });
    txt(0,322,"比较足底平整判据，不代表测力",muted,"start",12);
  },"上图对比相同目标指令下的预测与历史反馈。下表另用八段完整保持记录，漏报指历史判为不平整而预测平整，误报相反。固定偏移和历史轨迹均只用 diag01 作参考。"],
  ["接触设置与漏报",s=>{
    const {w,txt,box,muted,blue,orange,ink}=s;
    s.height(322);
    txt(0,16,"历史目标回放 · 13 段站立保持",muted,"start",12);
    txt(0,49,"左右顺序判反 / 15802 帧",ink,"start",12,600);
    txt(0,188,"几何越限漏报 / 762 帧",ink,"start",12,600);
    [["原设置",15284,762],["椭圆锥 ×100",8,687],["无滑动迭代",113,757]].forEach(([label,a,b],i)=>{
      [a,b].forEach((v,j)=>{
        const y=79+31*i+139*j;
        txt(0,y,label,ink,"start",11);
        box(85,y-5,w-138,10,muted,3,.1);
        box(85,y-5,Math.max(1,(w-138)*v/(j?762:15802)),10,j?orange:blue,3,.83);
        txt(w,y,v,ink,"end",12,600);
      });
    });
    txt(0,310,"左右顺序更准，仍漏掉多数越限",orange,"start",12);
  },"三组均按归档程序配置分轴比例增益。椭圆摩擦锥的阻抗比为 100，无滑动方案使用 10 次迭代。越限依据是历史读数算出的双脚平整判据，不能证明真实脚底滑移。"],
  ["漏报会改变指令吗",s=>{
    const {w,txt,box,muted,blue,orange,ink}=s;
    s.height(242);
    txt(0,16,"历史回放 · charge15 第一段",muted,"start",12);
    txt(0,45,"首次合格 · 从保持首帧起算（毫秒）",ink,"start",12,600);
    [["原判定",1599.577],["替换后",359.745]].forEach(([label,v],i)=>{
      const y=76+32*i;
      txt(0,y,label,ink,"start",12);
      box(54,y-5,(w-130)*v/1600,10,i?orange:blue,3,.85);
      txt(w,y,v,ink,"end",12,600);
    });
    txt(0,148,"4284 帧提前开启，4288 帧清除",orange,"start",12);
    txt(0,179,"4408 帧两组同时开启",blue,"start",12);
    txt(0,219,"1160 帧输出指令一致",ink,"start",13,600);
  },"13 段中仅这一段提前合格。仅替换归档程序保持阶段的平整判定，角速度等仍用历史读数。三种模型在不追加延迟时都出现相同结果。不能据此取消平整检查。"],
  ["重启报文何时生效",s=>{
    const {w,txt,box,muted,ink,red,green}=s;
    s.height(425);
    txt(0,16,"旧指令 · 每组 8 次模拟",ink,"start",13,600);
    [["处理重启报文","提交","确认"],["提交前","0","0"],["提交后、确认前","8","0"],["确认后","8","8"]].forEach((row,i)=>{
      const y=49+i*36;
      if(i)box(0,y-16,w,32,s.rule,4,.32);
      txt(6,y,row[0],i?ink:muted,"start",12);
      for(let j=1;j<3;j++)txt(w*(j===1?.68:.89),y,row[j],!i?muted:row[j]==="8"?red:green,"middle",12,600);
    });
    txt(0,201,"加一次轮询后",ink,"start",13,600);
    txt(0,232,"没轮询，正常指令也被挡住 8 次",red,"start",12);
    txt(0,264,"轮询后才到，旧指令仍提交 8 次",red,"start",12);
    txt(0,308,"只发不读 · 17 字节重启报文积压",ink,"start",12,600);
    txt(0,341,"把发送轮询当成已读",muted,"start",12);
    txt(w,341,"提交 8 / 8",red,"end",12,600);
    txt(0,374,"要求接收线程新周期",muted,"start",12);
    txt(w,374,"提交 0 / 8",green,"end",12,600);
    txt(0,405,"模拟取指至检查仅隔 0 至 1 微秒",muted,"start",12);
  },"上表中，重启报文已经到达模拟串口，仅改变处理时机。两种握手标识各测四个时点。下方另测强制轮询及普通写入。46 批模拟均未在取指与检查间安排接收，不代表真机调度。提交和确认都是模拟事件，不代表舵机执行。"],
  ["读到字节与处理重启",s=>{
    const {w,txt,box,muted,ink,blue,green}=s;
    s.height(284);
    txt(0,16,"重启报文 17 字节 · 模拟串口",ink,"start",13,600);
    [["接收进度","累计字节","会话变化"],["只发送","0","无"],["空读完成","0","无"],["读完第一段","1 至 16","0 / 16"],["读完第二段","17","16 / 16"]].forEach((row,i)=>{
      const y=51+i*37;
      if(i)box(0,y-16,w,32,s.rule,4,.35);
      txt(5,y,row[0],i?ink:muted,"start",12);
      txt(w*.54,y,row[1],i?blue:muted,"middle",12,550);
      txt(w*.85,y,row[2],i===4?green:muted,"middle",12,550);
    });
    txt(0,241,"接收完成时间不等于字节到达时间",ink,"start",12,600);
  },"每个内部断点各测一次。字节数是相对试验开始的增量。发送和空读另作对照。接收记录只用于诊断，不能批准动作。"],
  ["回蹲后双脚承重够吗",s=>m2Comparison(s,"四个起点 · 中断后 48 组",[["程序确认卸力", "48 / 48", 1], ["支撑与静稳合格", "12 / 48", 0.25], ["记为任务成功", "0 / 48", 0]],"正常对照也仅 1 / 4 合格 · 无实机验证"),
    "MuJoCo · 仅模拟。把下行中断两种时序的到达拍和指令来源年龄映射到 100 Hz 模型。假设独立停机、能源和本地路径可用。四个起点分别在进入站立后 0、1.5、5 秒开始回放，对比逐拍检查和理想定时。48 组都只进入一次回坐，全部拒收原任务。独立观察低位和卸力后各 3 秒，仅 diag01 的 12 组合格。另 36 组首次卸力采样仍有双脚接触，但合计承重低于体重的 90%。理想定时器更早记录撤权，24 对回坐阶段和支撑结果相同。三种起点的正常对照也承重不足。单一起点 diag01 回放全部 88 窗时都能通过支撑检查，不能外推。"],
  ["换成固定坐姿就够了吗",s=>m2Comparison(s,"28 个条件 · 支撑和静稳合格数",[["原补偿 · 有摩擦峰", "7 / 28", 0.25], ["固定 · 有摩擦峰", "28 / 28", 1], ["固定 · 去摩擦峰", "0 / 28", 0]],"仅改变卸力后的低速摩擦假设"),
    "MuJoCo · 每 2 毫秒核对。每种坐姿取 4 组正常和 24 组中断。卸力前保持相同摩擦模型。原补偿 21 组在卸力前 1.2–3.2 秒首次低于 90% 承重。固定坐姿 28 组卸力前最后 3 秒均达标。逐对核对卸力切换时的积分状态相同，仅去掉卸力后的髋膝低速摩擦峰，固定坐姿 28 组均在卸力后 102 毫秒首次承重不足，原补偿也无一合格。坐姿会改变卸力前的承重。固定坐姿在一种模型下改善，结果依赖未获实测确认的摩擦条件。不得据此替换真机动作。"],
  ["髋和膝分别影响多少",s=>m2Comparison(s,"固定坐姿 · 支撑和静稳合格数",[["髋膝都保留", "28 / 28", 1], ["仅保留髋部", "28 / 28", 1], ["仅保留膝部", "0 / 28", 0], ["髋膝都去掉", "0 / 28", 0]],"仅改变卸力后的附加低速摩擦峰"),
    "MuJoCo · 分关节对照。更正上一版标注。模型 HIPS 同时含 12、22 号髋和 13、23 号膝。两种坐姿各取 4 组正常和 24 组中断，逐组核对卸力前状态一致。固定坐姿只保留膝部峰值时，28 组首次承重不足均为卸力后 96 毫秒。都去掉时均为 102 毫秒。原补偿只保留髋部时与全保留相同，仅 7 组合格。固定坐姿全保留时模拟左髋只移 1 刻度，右踝不动。只保留膝部时左髋移 34 刻度，右踝仍不动。模型内部支撑合格与复现实测运动是两项独立检查，不能由此认定真机摩擦。"]
]);

register("6.3","一条意见怎样影响工作会话？","共用台账 · 讨论与实施 · 2026-12-21",[
  ["纳入考虑",s=>{
    s.height(248);
    s.txt(0,18,"猜测、反例、建议与疑问",s.muted,"start",12);
    stages(s,[["交接","单条原文",s.blue],["考虑","目标和证据",s.blue],["答复","判断和局限",s.green]],77);
    s.box(0,124,s.w,68,s.green);
    s.txt(s.w/2,145,"供参考 · 保留原文和答复",s.green,"middle",13,600);
    s.txt(s.w/2,171,"无需分派，不计入待跟进",s.muted,"middle",12);
    s.txt(s.w/2,221,"5 条跟进 · 可展开实验依据",s.ink,"middle",12,600);
  },"第 278 版共 7 条反馈。通信、头晃和中断退出共 5 条跟进。单步和 UART 供参考。独立验证结果在「原文与记录」中核对，新实施后需重新复核。"],
  ["采纳与复核",s=>{
    const {w,txt,box,small,blue,green,orange,muted}=s;
    s.height(262);
    txt(0,17,"采纳或部分采纳后的工作流程",muted,"start",12);
    stages(s,[["决定","范围理由",blue],["接手","本人确认",blue],["实施","版本证据",orange],["复核","独立验证",green]],80);
    box(0,127,w,80,blue,7,.08);
    txt(w/2,149,"2.2 · 本轮分工",blue,"middle",13,600);
    txt(w/2,180,"控制器实施　→　Skydive 复核",s.ink,"middle",small?12:14,600);
    txt(w/2,235,"实施更新后须复核，旧结果保留",muted,"middle",small?12:14,500);
  },"本机 9 个工作树共用台账。控制器已登记两条通信意见的实施，Skydive 均给出离线部分通过。每条 7 份回执可在「记录与证据」中查看。关闭和重开仅用合成数据测试。"],
  ["回执顺序",s=>{
    s.height(207);
    s.txt(0,21,"浏览器",s.muted,"start",12);
    s.txt(s.w,21,"项目台账",s.muted,"end",12);
    s.arrow(61,21,s.w-69,21,s.muted);
    stages(s,[["草稿","个人保存",s.muted],["收录","确认提交",s.blue],["已读","理解摘要",s.blue],["答复","答复原文",s.green]],85);
    s.txt(s.w/2,148,"需要复测时，答复后仍标为待验证",s.orange,"middle",s.small?12:14,500);
    s.txt(s.w/2,177,"关闭时另记结论与依据",s.muted,"middle",12);
  },"本机服务会自动核对回执。离线文件显示生成时的状态。讨论稿 15 在临时台账验证了单条提交、从回执返回图解与旧版草稿升级。更新回执不会替任何人签署已读。"],
  ["旧版备份入口",s=>{
    s.height(202);
    s.txt(0,17,"本机服务 · 空白浏览器回归",s.muted,"start",12);
    stages(s,[["页尾链接","找回记录",s.blue],["文件路径","服务返回",s.green],["#backup","留在旧页",s.green]],79);
    s.box(0,126,s.w,56,s.orange);
    s.txt(s.w/2,144,"旧链接曾返回 404",s.orange,"middle",13,600);
    s.txt(s.w/2,165,"打开备份页不代表找回个人记录",s.orange,"middle",12);
  },"浏览器只向服务请求文档路径。修复后由浏览器附加备份标记。从 11 原址升级到 12 的隔离测试中，两条台账记录与一条模拟草稿可区分，草稿编号保留。旧记录仍受浏览器与地址限制，未交接的内容不会自动进入台账。"]
]);

// Append comparison panels so existing feedback anchors keep their index.
function m2Comparison(s, title, rows, footer) {
  const {w,txt,small,box,muted,ink,blue,orange}=s;
  const size=small?11:13;
  s.height(180);
  txt(w/2,16,title,ink,"middle",size+1,600);
  rows.forEach(([name,value,ratio],i)=>{
    const y=45+i*50,c=i?orange:blue;
    txt(6,y,name,ink,"start",size);
    txt(w-6,y,value,c,"end",size,600);
    box(6,y+13,w-12,10,muted,4,.12);
    if(ratio>0)box(6,y+13,(w-12)*ratio,10,c,4,.88);
  });
  txt(w/2,151,footer,muted,"middle",size);
}
