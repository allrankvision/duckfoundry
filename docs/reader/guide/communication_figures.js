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

register("1.2","主状态变了，IMU 快照也换了吗？","rt02 真机卸力 · 第 3409–3411 帧 · 2026-12-19",[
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
  },"相邻两帧都引用 MCU 时间戳 36,443,094 µs。第 3410 帧的 IMU 样本已过去 11.050 ms，单看状态序号无法发现复用。"],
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
  },"只统计帧号连续的相邻对。首轮 0 / 180,000，第二轮 8,230 / 179,998。末段有一次缺帧，剔除了跨缺口的比较。"]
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
register("2.1","指令仍有效，依据为什么可能先过期？","rt02 · 实测时序重建与假设回放 · 2026-12-19",[
  ["实测",s=>agePanel(s,false),"实际检查时，旧反馈比指令沿用时间早了约 20 ms。随后登记新指令 1401，实测没有过期。"],
  ["假设晚一拍",s=>agePanel(s,true),"只在回放中把 1401、1402 同时推迟一拍。即使顺序完整，先检查的旧反馈也会超过 75 ms。"]
]);

register("2.2","主状态在哪一步没发出去？","rt02 真机卸力 · 以 MCU 帧序对齐 Linux 收包 · 2026-12-19",[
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
    s.height(248);
    txt(0,16,"离线复现 · 4 段窗口，每段 256 B",muted,"start",12);
    [[blue,"本地 4 段等确认","对端允许 4 段"],[orange,"本地待确认 0 段","对端允许 0 段"]].forEach(([c,a,b],i)=>{
      const y=49+i*88;
      txt(0,y,a,c,"start",small?12:14,600);txt(w,y,b,s.ink,"end",small?12:14);
      const unit=(w-60)/4;
      for(let j=0;j<4;j++){
        box(j*unit,y+14,unit-5,32,c,4,i?.1:.16);
        txt((j+.5)*unit-2,y+30,i?"未开放":"待确认",c,"middle",small?11:13);
      }
      txt(w-2,y+30,"0 B",red,"end",15,600);
    });
    txt(w/2,220,"主状态 262 B · 至少需要两段",s.ink,"middle",small?12:14,500);
  },"两条路径都能复现零空间。现场没有同时记录待确认数和对端窗口，尚不能判定是哪一条。"]
]);

register("2.4","发出、收到和采纳为什么要分开计数？","单槽接收示意 · 对照 rt02 卸力实测 · 2026-12-19",[
  ["假设同拍抵达",s=>{
    const {w,small,txt,blue,orange,red,muted}=s;
    s.height(215);
    txt(0,18,"事件先后 · 机制示意",muted,"start",12);
    stages(s,[["发 A","收到 A",blue],["发 B","B 替换 A",orange],["控制拍","只采纳 B",blue]],91);
    s.line(0,141,w,141);
    txt(w/2,175,"派发 2　收到 2　采纳 1",red,"middle",small?13:16,600);
  },"两个回调若在同一拍取指前到达，旧值可能被覆盖。单看采纳跳号无法判断链路丢包。该图只演示机制。"],
  ["第二轮实测",s=>{
    s.height(203);
    s.txt(0,18,"诊断窗口 · 30 分钟",s.muted,"start",12);
    stages(s,[["有效回调","90,000",s.blue],["覆盖","0",s.green],["采纳","90,000",s.green]],84);
    s.box(0,137,s.w,48,s.orange);
    s.txt(s.w/2,161,"时隙漏发 1 次 · 推理漏调度 9 次",s.orange,"middle",s.small?12:14,500);
  },"采纳序号连续，主机仍漏掉一次调度。未派发的时隙与派发后未采纳的指令要分别统计。"]
]);

register("3.1","失联后，回坐与任务成功如何区分？","退出策略示意 · 尚未接入带力程序 · 2026-12-18",[
  ["退出顺序",s=>{
    s.height(229);
    s.txt(0,20,"拟验证路径 · 仅在具备支撑与供电条件时",s.muted,"start",s.small?11:13);
    stages(s,[["失联","旧任务失效",s.red],["下降","核对支撑",s.orange],["坐稳","确认低位",s.orange],["卸力","复核状态",s.orange]],89);
    s.box(0,141,s.w,61,s.red);
    s.txt(s.w/2,161,"受控退出 ≠ 原任务成功",s.red,"middle",14,600);
    s.txt(s.w/2,185,"中途条件不满足时的处理仍待验证",s.muted,"middle",12);
  },"正常回坐到卸力约需 9 至 10 秒。失联时不能直接假定这段时间内一直具备双脚支撑。"]
]);

register("6.3","从写下意见到收到答复，中间有哪些回执？","项目台账 · 处理顺序示意 · 2026-12-19",[
  ["回执顺序",s=>{
    s.height(207);
    s.txt(0,21,"浏览器",s.muted,"start",12);
    s.txt(s.w,21,"项目台账",s.muted,"end",12);
    s.arrow(61,21,s.w-69,21,s.muted);
    stages(s,[["草稿","个人保存",s.muted],["收录","确认提交",s.blue],["已读","理解摘要",s.blue],["答复","答复原文",s.green]],85);
    s.txt(s.w/2,148,"需要复测时，答复后仍标为待验证",s.orange,"middle",s.small?12:14,500);
    s.txt(s.w/2,177,"关闭时另记结论与依据",s.muted,"middle",12);
  },"本机服务会自动核对回执。离线文件显示生成时的状态。更新回执不会替任何人签署已读。"]
]);
