// 4.1  diag01 frames 5119–5185. Per-channel normalised power, rounded
// to 0.01 percentage points. Mean removed, Hann window, 67 samples.
register("4.1","头部慢摆和机身振动在同一个频段吗？","历史实测批次与合成对照 · 2026-12-21",[
  ["同窗频谱",s=>{
    const {w,small,txt,box,line,dot,ink,muted,blue,orange}=s;
    const chans=[
      ["32 号编码器",blue,1.492530529,[1.29,.03,1.04,36.61,47.34,4.66,.46,.17,.10,.42,.51,.83,.15,.11,.07,.04,.06,1.39,1.19,.03,.04,.14,.65,.79,.38,.02,.13,.12,.13,.07,.55,.35,.12,.03]],
      ["陀螺仪 Z",orange,1.492562189,[.01,0,.05,.14,.14,.04,.20,0,.02,.05,1.36,3.42,1.05,.39,.21,.57,1.12,7.14,30.06,15.83,2.47,6.01,3.64,6.23,4.29,3.71,3.08,.32,1.25,2.52,2.68,1.45,.25,.33]]
    ];
    s.height(277);
    const x=f=>39+(w-60)*f/50;
    txt(0,15,"各频点占本通道总功率的比例",muted,"start",12);
    [0,10,20,30,40,50].forEach(hz=>{
      line(x(hz),50,x(hz),228,s.rule,1,"3 4");
      txt(x(hz),244,hz,muted,"middle",11);
    });
    chans.forEach(([name,c,df,data],i)=>{
      const base=126+102*i,peak=data.indexOf(Math.max(...data)),p=x(peak*df);
      txt(0,base-84,name,c,"start",small?12:14,600);
      txt(w,base-84,"主峰 "+(df*peak).toFixed(2)+" Hz",c,"end",small?12:14,600);
      for(const t of [0,50]){
        line(x(0),base-1.36*t,x(50),base-1.36*t);
        txt(32,base-1.36*t,t+"%",muted,"end",11);
      }
      const bw=(x(df)-x(0))*.74;
      data.forEach((v,k)=>box(x(df*k)-bw/2,base-1.36*v,bw,1.36*v,c,.8,k===peak?1:.56));
      dot(p,base-1.36*data[peak],3.1,c);
    });
    txt(w/2,265,"频率（Hz）",ink,"middle",12);
  },"diag01 第 5119–5185 帧。两条谱各自归一化，只比较频率分布。不能把机身高频信号归因于 32 号关节。关节转角见「头到底晃了多少」。"],
  ["20 Hz 以上",s=>{
    const {w,txt,box,blue,orange,muted}=s;
    s.height(210);
    [["32 号编码器",6.3,blue],["陀螺仪 Z",93.1,orange],["加速度计 Y",94.4,orange]].forEach(([name,v,c],i)=>{
      const y=24+57*i;
      txt(1,y,name,s.ink,"start");
      txt(w-1,y,v.toFixed(1)+"%",c,"end",14,600);
      box(0,y+12,w,11,muted,3,.13);box(0,y+12,w*v/100,11,c,3,.92);
    });
    txt(0,187,"0%",muted,"start",12);txt(w,187,"100%",muted,"end",12);
  },"20 Hz 是分段统计的界线。100 Hz 采样仍可能发生混叠，需用独立运动与接触观测核对。"],
  ["采样混叠",s=>{
    const {w,txt,box,blue,muted,orange}=s;
    s.height(258);
    txt(0,15,"合成对照 · 频率（Hz）",muted,"start",12);
    ["输入","100 Hz 采样","500 Hz 采样"].forEach((label,i)=>txt(w*(i+.5)/3,47,label,muted,"middle",12));
    [27,73,127].forEach((v,i)=>{
      const y=80+i*40;
      [v,27,v].forEach((f,j)=>{
        const c=j===1?orange:blue;
        box(w*j/3+2,y-15,w/3-4,30,c,4,.10);
        txt(w*(j+.5)/3,y,f,c,"middle",14,600);
      });
    });
    txt(w/2,200,"参考带宽已知 · 整试次留出",s.ink,"middle",13,600);
    txt(w/2,228,"36 / 36 分对候选频带",s.green,"middle",14,600);
    txt(w/2,248,"带宽未知时仍可能混叠",orange,"middle",12);
  },"表中为理想等间隔采样的三例。另用双时钟、加噪声的完整试次验证。对齐的 500 Hz 参考也能把 473、427、373 Hz 看成这三个候选。只有确认带宽、抗混叠与转换时刻后才能解释现场频谱。"],
  ["打点晚了 0.90 ms",s=>{
    const {w,txt,box,blue,orange,muted}=s;
    s.height(225);
    txt(0,15,"合成对照 · 波形相对误差",muted,"start",12);
    [[27,13.33],[73,35.34],[127,56.33]].forEach(([freq,value],i)=>{
      const y=46+i*49,c=value>20?orange:blue;
      txt(0,y,freq+" Hz",s.ink,"start",13);
      txt(w,y,value.toFixed(2)+"%",c,"end",13,600);
      box(0,y+10,w,10,muted,3,.1);
      box(0,y+10,w*value/60,10,c,3,.84);
      s.line(w/3,y+6,w/3,y+25,s.ink,1.5);
    });
    txt(w/3,188,"20% 实验界线",muted,"middle",12);
    txt(w/2,211,"共同标记残差均小于 0.03 ms",orange,"middle",12,600);
  },"100 Hz 通道的时间标签晚于转换 0.90 ms。公共标记都对得上，后两组波形却明显偏离，第一组甚至通过了本实验的误差检查。真实延迟未知，不能用这个数补偿设备。"],
  ["时间戳从哪里算",s=>{
    const {w,txt,box,line,blue,muted,orange,small}=s;
    s.height(253);
    txt(0,15,"真机 diag01 · MCU 时钟 · 毫秒",muted,"start",12);
    const x=ms=>8+(w-16)*ms/12;
    [0,3,6,9,12].forEach(t=>{
      line(x(t),43,x(t),183,s.rule,1,"3 4");
      txt(x(t),199,t,muted,"middle",11);
    });
    [["相邻 IMU 读取完成",9.091,10,10.887],["读取完成到状态打点",4.416,5.328,5.995]].forEach(([label,l,m,h],i)=>{
      const y=61+74*i,c=i?orange:blue;
      txt(0,y,label,s.ink,"start",small?12:14,600);
      txt(w,y,m.toFixed(3)+" ms",c,"end",13,600);
      box(x(l),y+19,x(h)-x(l),12,c,2,.32);
      line(x(m),y+14,x(m),y+36,c,3);
    });
    txt(w/2,225,"色带为最小至最大 · 竖线为中位数",muted,"middle",12);
    txt(w/2,246,"真正的传感器转换时刻未知",orange,"middle",13,600);
  },"对照归档固件与 4,183 帧记录。软件在总线读完后才写 IMU 时间戳。相邻打点间隔 9.091–10.887 ms，状态时的软件快照年龄 4.416–5.995 ms。未记录数据就绪沿，不能据此反推传感器转换周期或滤波延迟。"],
  ["头到底晃了多少",s=>{
    const {w,txt,line,dot,blue,orange,muted}=s;
    s.height(240);
    const x=v=>4+(w-8)*v/.6;
    txt(0,15,"32 号偏航关节 · 峰峰值（度）",muted,"start",12);
    [["首次越限窗",0,0,blue],["5.97 Hz 主峰窗",.4396,.4396,blue],
     ["第二轮 13 个窗",.3516,.5275,orange]].forEach(([name,lo,hi,c],i)=>{
      const y=48+i*58;
      txt(0,y,name,s.ink,"start",12,500);
      txt(w,y,(lo===hi?String(lo):lo+"–"+hi)+"°",c,"end",12,600);
      line(x(0),y+20,x(.6),y+20);
      if(lo!==hi)line(x(lo),y+20,x(hi),y+20,c,4);
      dot(x(lo),y+20,4,c);dot(x(hi),y+20,4,c);
    });
    [0,.2,.4,.6].forEach(v=>txt(x(v),205,v,muted,!v?"start":v===.6?"end":"middle",11));
    txt(0,230,"头相对地面的摆幅仍未知",s.ink,"start",13,600);
  },"每窗 67 帧，目标均为 0°。前两行是 diag01 的 4997–5063 和 5119–5185 帧。末行是 diag02 各窗峰峰值的范围。角度包含所有频率。机身整体晃动时，相对转角仍可能很小。"],
  ["其他关节也在动吗",s=>{
    const {w,txt,line,dot,muted,blue,orange}=s;
    s.height(230);
    txt(0,16,"事件窗内最大峰峰值（度）",muted,"start",12);
    const x=d=>69+(w-136)*d/.55;
    [[30,0],[31,0],[32,.5275],[33,0],[34,0]].forEach(([id,d],i)=>{
      const y=47+i*29,c=d?blue:muted;
      txt(0,y,id+" 号",c,"start",12,600);
      line(x(0),y,x(.55),y);
      if(d)line(x(0),y,x(d),y,c,3);
      dot(x(d),y,4,c);
      txt(w,y,d?d+"°":"0°",c,"end",12,600);
    });
    txt(w/2,196,"整段高位时，31 号还有小幅变化",orange,"middle",12);
    txt(w/2,217,"头相对地面的运动仍未知",s.ink,"middle",12,600);
  },"窗口各 67 帧，有重叠。两轮整段高位中 31 号还分别变化 0.0879°、0.1758°。关节读数不变仍可能有整体运动、结构挠曲或采样之间的晃动。"],
  ["机身和头一起晃吗",s=>{
    const {w,txt,box,muted,blue,red}=s;
    s.height(236);
    txt(0,15,"机身 3–6 Hz 等效角度（峰峰值，°）",muted,"start",12);
    const values=[.02448,.01073,.01225,.01256,.01641,.01070,.01611,.01468,.00866,.01110,.01595,.01528,.01623,.01658,.01769,.01780,.00724];
    const step=(w-4)/17;
    txt(1,43,"0.0245°",red,"start",13,650);
    txt(w,43,"最大值处偏航读数不变",red,"end",12,600);
    values.forEach((v,i)=>{
      const h=v*4000;
      box(2+step*i,157-h,step*.73,h,i?blue:red,2,.8);
    });
    s.line(0,157,w,157,s.rule);
    s.line(step*4,54,step*4,165,muted,1,"3 3");
    txt(step*2,176,"第 1 轮",muted,"middle",12);
    txt(w*.62,176,"第 2 轮",muted,"middle",12);
    txt(w/2,213,"每柱一个片段，部分重叠",muted,"middle",12);
  },"按 MCU 微秒时间拟合三轴角速度，在各片段取频带内最大等效角度范数。最大的一段恰好没有偏航读数变化。另有 3 段删去部分样本后相位差变化超过 90°。仍需地面参照判断头部整体摆幅。"],
  ["高频关系能跨批次吗",s=>{
    const {w,txt,box,blue,muted}=s;
    s.height(239);
    txt(0,16,"相对恒零估计的误差能量降幅",muted,"start",12);
    const span=w-122;
    [["diag02",88.5],["yaw02",76.1],["charge12",23.4]].forEach(([name,value],i)=>{
      const y=49+38*i;
      txt(0,y,name,s.ink,"start",12);
      box(64,y-7,span,14,s.rule,3,.7);
      box(64,y-7,span*value/100,14,blue,3,.88);
      txt(w,y,value.toFixed(1)+"%",blue,"end",13,600);
    });
    s.line(0,151,w,151,s.rule);
    txt(w/2,174,"错开窗口后，三批都没有改善",s.orange,"middle",12,600);
    txt(w/2,201,"只支持高频信号同步",s.ink,"middle",13,600);
    txt(w/2,222,"无法解释头部慢摆或选择增益",muted,"middle",12);
  },"每对在相同增益的前一批拟合，后一批用同窗 Y 加速度重建 Z 角速度。每窗 50 帧，标称 100 Hz。低频和 32 号编码器未见稳定改进。三对均为历史数据，没有新增盲测批次。"],
  ["换个时刻会选错频率吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(200);
    txt(0,14,"第 153700–153799 帧 · 合成对照",muted,"start",12);
    const a=w*.54,b=w*.85;
    txt(a,48,"27 Hz",blue,"middle",12,600);
    txt(b,48,"73 Hz",orange,"middle",12,600);
    [["读完时刻","0.00%","12.19%"],["主状态时刻","33.10%","32.71%"]].forEach(([k,m,n],i)=>{
      const y=79+i*34;
      txt(0,y,k,ink,"start",12);
      txt(a,y,m,blue,"middle",12,600);
      txt(b,y,n,orange,"middle",12,600);
    });
    s.line(0,136,w,136,s.rule);
    txt(0,158,"相对残差越小，拟合越好",muted,"start",12);
    txt(0,183,"用主状态时刻，73 Hz 反而略优",ink,"start",12,600);
  },"已知输入为 27 Hz。rt02 有重复戳的 1,713 个窗中，改按主状态时刻拟合，168 个窗反选 73 Hz，21 个窗对任意初相都反选。差距很小，真实振动仍待同步参照验证。"],
  ["相机也会看错头晃吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(220);
    txt(0,16,"头相对机身 · 偏航峰峰值",ink,"start",12,600);
    const a=w*.63,b=w*.88;
    txt(a,50,"设定",blue,"middle",12);txt(b,50,"估计",orange,"middle",12);
    [["小幅转头","0.44°","0°"],["刚性共转","0°","0.433°"],["曝光差 10 ms","0°","0.138°"]].forEach(([label,n,m],i)=>{
      const y=83+i*32;
      txt(0,y,label,ink,"start",12);txt(a,y,n,blue,"middle",12,600);txt(b,y,m,orange,"middle",12,600);
    });
    s.line(0,169,w,169,s.rule);txt(0,194,"前两例用 40 像素标记及粗量化",muted,"start",11);
  },"120 Hz 采样、5 Hz 正弦运动。前两例把角点取到最近 0.25 像素，第三例仅错开时间。三组分别构造，不能由此判断现场幅度。"],
  ["哪些头晃能可靠分辨",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(551);
    txt(0,15,"0.44° 相对摆动 · 72 组",ink,"start",12,600);
    const x=w/2;
    s.box(0,38,x-2,36,blue,3,.12);s.box(x+2,38,x-2,36,orange,3,.12);
    txt(x*.5,56,"判出 36",blue,"middle",12,600);txt(x*1.5,56,"未知 36",orange,"middle",12,600);
    txt(0,95,"未知组有曝光错位或角点量化",muted,"start",11);
    txt(0,131,"头和机身一起转 · 72 组",ink,"start",12,600);
    s.box(0,151,w,36,orange,3,.12);
    txt(x,169,"72 组未知 · 没有误报相对摆动",orange,"middle",12,600);
    txt(0,209,"未知也可能在晃，现场仍需测量",muted,"start",11);
    s.line(0,227,w,227,s.rule);
    txt(0,250,"从合成画面读取 · 3 和 6 Hz",ink,"start",11,600);
    [["边长与画质","最大误差","相对摆动"],["240 px 无压缩","0.115 px","两次判出"],["120 px 无压缩","0.121 px","对照不足"],["240 px JPEG 60","0.148 px","超出假设"],["240 px JPEG 35","0.186 px","超出假设"]].forEach(([name,value,label],i)=>{
      const y=278+26*i;
      txt(0,y,name,ink,"start",10);txt(w*.59,y,value,muted,"middle",10);
      txt(w,y,label,i===0?muted:i===1?blue:orange,"end",10,600);
    });
    txt(0,406,"角点误差界假设为 0.14 像素",muted,"start",11);
    s.line(0,420,w,420,s.rule);
    txt(0,442,"合成试次 · 采样摆幅区间（度）",ink,"start",11,600);
    [["相对转动",.242,.632,blue],["刚性共转",0,.221,orange]].forEach(([name,lo,hi,c],i)=>{
      const y=467+i*42;
      txt(0,y,name,ink,"start",11);txt(w,y,lo+" 至 "+hi,c,"end",11,600);
      s.line(3,y+12,w-3,y+12,s.rule,3);
      s.line(3+(w-6)*lo/.7,y+12,3+(w-6)*hi/.7,y+12,c,5);
    });
    txt(0,544,"共转的区间包含零，无法确认独立摆动",muted,"start",11);
  },"区间图来自两组合成归档，横轴为 0 至 0.7 度。画质表另测 1920 帧。最大误差取每种画质所有角点，JPEG 数字为质量设置。现场需要独立标定。头相对机身、机身对地、头对地分别估计。只有独立对照和误差区间都支持时才判定相对摆动。没有头部与地面同步实测，暂不据此调整控制增益。"],
  ["视频里头和机身一起动吗",s=>{
    const {w,txt,ink,blue,orange,muted}=s;
    s.height(258);
    txt(0,14,"相对躯干的横向峰峰值 · 像素",ink,"start",12,600);
    txt(0,36,"头部中央",blue,"start",11);
    txt(62,36,"未入选",muted,"start",11);
    txt(115,36,"脚与背景最大值",orange,"start",11);
    const rows=[[[0.937,0.897,0],[0.05,0.095,0],[0.075,0.069,0],[0.031,0.038,0],[0.013,0.066,0],[0.028,0.061,0],[0.063,0.06,0],[0.039,0.113,0],[0.706,0.065,1],[0.451,0.055,1],[0.057,0.037,0],[0.107,0.05,0]],[[1.177,0.29,0],[0.656,0.066,1],[0.703,0.093,1],[0.659,0.067,1],[0.316,0.099,1],[0.037,0.035,0],[0.05,0.12,0],[0.058,0.103,0],[0.126,0.041,0],[0.051,0.059,0],[0.046,0.026,0],[0.019,0.045,0]]];
    rows.forEach((row,i)=>{
      const y=124+94*i,d=(w-28)/12;
      txt(0,y-67,i?"第二轮  88.73 – 100.70 秒":"第一轮  97.42 – 109.55 秒",ink,"start",11,600);
      txt(0,y-51,"1.2",muted,"start",10);txt(0,y,"0",muted,"start",10);
      s.box(24,y,w-24,1,muted,0,.45);
      row.forEach(([head,ref,ok],j)=>{
        const x=28+j*d;
        s.box(x,y-head*44,d*.39,head*44,ok?blue:muted,1,.95);
        s.box(x+d*.42,y-ref*44,d*.39,ref*44,orange,1,.92);
        txt(x+d*.4,y+11,String(j+1),muted,"middle",10);
      });
    });
    txt(0,248,"每格 30 帧，约 1 秒 · 两轮首格对照也在动",muted,"start",11);
  },"按三处头部同向、脚和背景相对稳定事后筛选。第二轮第 2 至 4 格的画面主峰约 5、5、4 Hz。帧率有限，无法确定真实振动频率。"],
  ["横移能排除机身带动吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(261);
    txt(0,16,"四次起坐 · 每格 30 帧，约 1 秒",ink,"start",12,600);
    txt(0,40,"入选 9",blue,"start",11,600);
    txt(w*.34,40,"未入选 37",muted,"start",11);
    txt(w,40,"追踪失败 2",orange,"end",11);
    const d=(w-62)/12;
    ["?10000000000","?00000000100","011000000000","011111000000"].forEach((row,i)=>{
      const y=58+i*30;
      txt(0,y+12,["yaw01","yaw02 ①","yaw02 ②","yaw02 ③"][i],ink,"start",10);
      [...row].forEach((v,j)=>{
        s.box(62+j*d,y,d-2,16,v==="1"?blue:v==="?"?orange:muted,2,v==="0"?.25:1);
      });
    });
    txt(0,196,"末轮连续四窗，三处主峰均为 5、5、4、4 Hz",ink,"start",11,600);
    txt(0,220,"合成共转 · 头部没有独立运动",ink,"start",11);
    txt(0,242,"12 窗全部入选，点间距不变",orange,"start",11,600);
  },"每窗用局部参考帧。筛选只看横移，未入选不能当作静止。末轮主峰按视频播放时间计算。实拍中头部内部点间距也在变，需标定定位误差才能判断。"],
  ["头部慢摆能解释越限吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(306);
    txt(0,15,"实测回放 · 首次失去达标机会",muted,"start",12);
    ["批次","偏航跨度","竖轴角速度"].forEach((label,i)=>{
      txt([0,w*.5,w][i],51,label,muted,["start","middle","end"][i],11);
    });
    [["diag02","4 刻度","−2.785"],["yaw02 ③","4 刻度","−2.395"],["charge12 ③","0 刻度","+2.310"]].forEach(([label,q,z],i)=>{
      const y=82+31*i;
      txt(0,y,label,ink,"start",11);
      txt(w*.5,y,q,i===2?orange:blue,"middle",12,600);
      txt(w,y,z,ink,"end",12,600);
    });
    txt(0,175,"前 100 毫秒跨度 · 角速度单位 °/秒",muted,"start",11);
    txt(0,211,"仿真加入慢摆后，同频预测改善",ink,"start",12,600);
    txt(0,242,"diag02  0 / 9     yaw02  6 / 9",blue,"start",13,600);
    txt(0,279,"偏航读数不变时也会越限",orange,"start",12,600);
  },"偏航跨度取头部 32 号反馈，角速度取机身在估计竖轴上的分量。七轮成功记录按相同保持时刻配对，21 个短窗均为零刻度。下方为两段各三种接触设置与三档延迟的配对仿真，只比较同频响应，不能判定单帧峰值的成因。"],
  ["偏航减弱后还会越限吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(414);
    txt(0,15,"历史回放 · 保持起点后（秒）",muted,"start",11);
    ["轮次","末次标记","末次越限"].forEach((label,i)=>txt([0,w*.53,w][i],50,label,muted,["start","middle","end"][i],11));
    [["yaw02 ②","2.20","2.03"],["yaw02 ③","5.67","5.16"],["charge12 ③","0.32","6.33"],["diag01","9.78","9.67"]].forEach(([a,b,c],i)=>{
      const y=80+i*29;
      txt(0,y,a,ink,"start",11);
      txt(w*.53,y,b,blue,"middle",12);
      txt(w,y,c,i?orange:blue,"end",12);
    });
    txt(0,201,"偏航标记 · 200 毫秒内跨度 ≥ 4 刻度",muted,"start",11);
    txt(0,233,"charge12 第三轮相隔约 6 秒",ink,"start",12,600);
    s.line(0,259,w,259,s.rule);
    txt(0,283,"按偏航转向分组 · 误差下降的批次",ink,"start",11,600);
    [["全部 168 窗",4,2],["目标不变 143 窗",4,0]].forEach(([label,n,m],i)=>{
      const y=335+32*i;
      txt(0,y,label,muted,"start",11);
      [n,m].forEach((a,j)=>{
        const x=w*(j?.86:.57);
        if(!i)txt(x,308,j?"波形":"强度",ink,"middle",11);
        txt(x,y,a+" / 7",a?blue:orange,"middle",12,600);
      });
    });
    txt(0,399,"每次留出整批 · 历史数据复算",muted,"start",11);
  },"上表列出 14 轮中的四轮。越限指三轴角速度超过 2°/秒。下表比较按转向分组与统一平均。强度取机身竖直轴角速度的均方根，波形保留六个采样点的正负号。不能据此确定振源。"],
  ["时间戳不重复就能认定频率吗",s=>{
    const {w,txt,blue,orange,muted,ink,box}=s;
    s.height(283);
    txt(0,15,"14 轮机身角速度 · 每列同一轮",ink,"start",12,600);
    txt(0,42,"蓝色 27 Hz",blue,"start",11,600);
    txt(w/2,42,"灰色打平",muted,"middle",11);
    txt(w,42,"橙色 73 Hz",orange,"end",11,600);
    const pick=[1,1,1,-1,1,1,-1,1,-1,1,-1,1,-1,-1];
    const step=(w-70)/14;
    ["读完时刻","等间隔","偏移反向"].forEach((name,i)=>{
      const y=77+37*i;
      txt(0,y,name,ink,"start",11);
      pick.forEach((v,j)=>{
        const d=v*(1-i);
        box(68+j*step,y-11,step-2,20,d>0?blue:d<0?orange:muted,2,.88);
      });
    });
    s.line(0,177,w,177,s.rule);
    txt(0,202,"改变时刻假设，14 轮选择全部翻转",ink,"start",12,600);
    txt(0,232,"两种单频拟合都只解释约 3% 的波动",muted,"start",11);
    txt(0,261,"仍需独立测量振动和采样时刻",ink,"start",11,600);
  },"2026-12-21 复核。14 轮 IMU 读完时间均无重复。每轮分别拟合十个百帧窗，颜色表示总残差较小的候选。偏移反向仅为假设。按读完时刻，两频解释的能量占比中位数为 2.94% 和 2.93%。不能据此判断头部摆动频率。"],
  ["没有短修正也会出现峰值吗",s=>m2Comparison(s,"机身角速度峰值 · 决策后 100 毫秒",[["双髋短修正", "1.237°/秒", 0.42669886167644017], ["目标不变时最高", "2.899°/秒", 1], ["静稳门槛", "2°/秒", 0.689893066574681]],"yaw02 第二轮 · 106 个对照窗中 8 个达到或超过 1.237°/秒"),
    "真机历史记录。yaw02 第 8791 帧决定让 11、21 号髋关节目标各增加 2 个计数。4.687 毫秒后读完的 IMU 样本为 1.237°/秒。两路编码器随后十拍不变。同轮目标不变的对照窗中，第 8453 帧达到 2.899°/秒。另一段 charge09 第 4548 帧反向修正之前，角速度已达 2.967°/秒。目标回显和读完时刻不足以确定机械动作先后。不能把峰值归因于单拍修正。"]
]);

// 6.1  Only the five groups with at least one accepted cycle in docs/m2/cycles.csv.
register("6.1","累计 7 轮通过，为什么连续最好只有 2 轮？","真机记录与仿真对照 · 2026-12-21",[
  ["逐轮结果",s=>{
    const {w,small,txt,line,box,green,red,muted}=s;
    s.height(268);
    const left=small?72:110,pitch=(w-left)/5;
    txt(0,19,"试验组",muted,"start",12);
    for(let j=0;j<5;j++)txt(left+pitch*(j+.5),19,small?(j+1)+"轮":"第 "+(j+1)+" 轮",muted,"middle",12);
    [["05",1],["10",2],["11",1],["12",2],["15",1]].forEach(([id,n],i)=>{
      const y=51+i*37;
      txt(0,y,"charge"+id,s.ink,"start",small?12:13,500);
      for(let j=0;j<5;j++){
        const x=left+pitch*(j+.5),c=j<n?green:j===n?red:muted;
        box(x-pitch*.45,y-14,pitch*.9,28,c,5,j>n?.07:.11);
        if(j<n)s.path("M"+(x-6)+" "+y+"l4 4 8 -9",green,"none",2);
        else if(j===n){line(x-5,y-5,x+5,y+5,c,2);line(x-5,y+5,x+5,y-5,c,2)}
        else line(x-4,y,x+4,y,muted,1.4);
      }
    });
    ["✓ 通过","× 拒收","— 未做"].forEach((label,i)=>txt((i+.5)*w/3,241,label,[green,red,muted][i],"middle",13,500));
  },"每行从第 1 轮重新计数，不能跨组累计。charge10 和 charge12 各连续通过 2 轮。另一次高位卸力的整组记录已隔离。"],
  ["后续两组",s=>{
    const {w,txt,small,green,red,orange,muted}=s;
    s.height(915);
    txt(0,19,"逐组核验 · 真机轮次顺序",muted,"start",12);
    [["yaw02","✓","✓","×","—","—"],["p301","?","?","?","?","×"]].forEach(([name,...results],i)=>{
      const y=60+72*i,p=(w-57)/5;
      txt(0,y,name,s.ink,"start",13,600);
      results.forEach((v,k)=>{
        const c=v==="?"?orange:v==="✓"?green:v==="×"?red:muted;
        s.box(57+p*k,y-16,p-4,32,c,4,.12);
        txt(55+p*(k+.5),y,v,c,"middle",15,600);
      });
      txt(0,y+34,i?"缺逐帧记录 · 整组隔离":"第三轮最长 7.63 秒 · 受控回坐",i?red:muted,"start",small?12:13);
    });
    txt(w/2,201,"板端计数 4 不能认定为连续 4 轮",orange,"middle",small?12:14,600);
    txt(0,241,"连续五轮模拟 · 68 组",muted,"start",13,600);
    txt(0,268,"计满 56 组，独立复核通过 52 组",green,"start",small?12:14,600);
    txt(0,295,"首轮站稳超时 12 组，卸力后承重不足 4 组",red,"start",small?11:13);
    txt(0,333,"接触设置 · 24 组单轮模拟",muted,"start",13,600);
    txt(0,360,"原模型通过 12 组",s.ink,"start",13);
    txt(0,386,"保持 2.5 秒后切换 · 两种均通过 8 组",orange,"start",small?11:13);
    txt(0,412,"从头启用 · 防滑 20 组，椭圆锥组合 6 组",s.ink,"start",small?11:13);
    txt(0,435,"同一批起点 · 未经实机标定",muted,"start",12);
    txt(0,468,"五轮通过 · 模拟",muted,"start",13,600);
    txt(w,468,"原版 / 8 刻度 / 10 刻度",muted,"end",small?10:12,500);
    [["脚底几何 · 25 组","23 / 25 / 25"],["方向 A · 12 组","11 / 12 / 12"],["新增方向 · 10 组","4 / 9 / 10"],["默认模型 · 68 组","52 / 52 / 52"]].forEach(([name,value],i)=>{
      txt(0,494+i*25,name,s.ink,"start",small?12:13);
      txt(w,494+i*25,value,i===3?orange:green,"end",13,600);
    });
    txt(0,610,"第 8 组 · 10 刻度时峰值 3.93°",s.ink,"start",12,600);
    txt(0,634,"8 刻度时 9.49°，超过 9.34° 门槛",red,"start",12);
    txt(0,665,"卸力后 · 模拟双脚最低承重",s.ink,"start",12,600);
    txt(0,690,"摩擦峰 6 · 4 组",muted,"start",12);
    txt(w,690,"56.64% 至 57.56%",red,"end",12,600);
    txt(0,714,"摩擦峰 12 · 4 组",muted,"start",12);
    txt(w,714,"均超过 99%",green,"end",12,600);
    txt(0,738,"峰值 6 时躯干在 86 或 92 毫秒触地",red,"start",small?11:12);
    txt(0,773,"第四轮启动中止 · 模拟",s.ink,"start",12,600);
    [["0 毫秒","角速度越限，用旧帧启动"],["+8 毫秒","首次输出保持目标"],["+10 毫秒","读到越限帧，中止"]].forEach(([name,value],i)=>{
      txt(0,798+i*24,name,s.ink,"start",12);
      txt(w,798+i*24,value,s.ink,"end",small?11:12,600);
    });
    txt(0,875,"代入旧记录的采样时间差 · 越限次数",red,"start",small?11:12,600);
    txt(0,897,"两例分别为 48 / 1794 和 1791 / 1794",muted,"start",small?11:12);
  },"两例以角速度超过 2°/秒为零点。按模型角速度插值，未实测。跳过首次输出仍中止。理想同步复核后推迟 780 / 770 毫秒启动。模拟本地复核通过 155/155 常规和 88/88 专项，重合 22 组。第 24 号两种偏差和延迟下的最低承重分别从 89.81%、89.94%、89.96% 提升至 92.34%、91.13%、92.09%。此前对照用三次确认，调整近坐姿重复起身的伸髋和腿部参考。旧版中止时只统计到中止前，调整后核对完整五轮。此前分级修正按五个新样本的中位数确定幅度。以下为旧投票对照。模拟合并两批低余量组，原条件全过。另加波动的六组与表中固定偏移分开。第 6 号在静止记录偏移低端的模拟中也超限。一度与半度在第 5、6、8 号首轮均触发倾角保护，四分之一度通过。第 24 号左脚接触点仍需核查，原模拟每隔 2 毫秒为 4、2、4 点，副本下移 5 微米后三例承重均超过 97%。接触对照沿用一度设置。半度候选原条件 155 组均通过，最低 90.205%。按新低余量 19 组复测，正偏差和延迟各通过 18 组，负偏差 15 组，另有三例首轮倾角超限。旧低余量 17 组中负偏差通过数从 14 增至 16，正偏差和延迟仍各 16。半度投票只调整修正触发时机。原 155 组三拍均通过，最低承重 90.0326%。两拍 9cbc131 与三拍 4ef38b5 保持相同门槛。第 24 号曾降至 89.9991%。上一批新增几何第 5 号 3 刻度的 10 毫秒评分通过，2 毫秒复核发现 89.55%，予以否决。2 刻度也未通过。此前默认与新增组对照 a334857 和 655f36e。原超时组包含在默认模型内。34 组历史记录来自 54fcc66，第 7 号另用 a334857 复跑通过。原触地 4 组按足姿修正后最低间隙约 0.87 毫米，真机余量未知。回坐修正对照 54fcc66。固定修正造成另外两批退步，足姿条件仍需新样本验证。以首帧 RESTORE 起算 600 毫秒，每 2 毫秒复核。髋部低速摩擦峰仅为模拟参数，6 取首轮，12 取五轮。原版指增加卸力后连续确认的 c1fcd21。两档修正只在首次起身途中复查前倾。方向 A 指此前 11/12 的一批。另两批 16 组和 12 组均通过。不同批次不累加。曾出现 10 毫秒采样漏掉短时承重不足，保留 2 毫秒复核。真机 p301 第五轮高位卸力后翻倒，末段少 20 帧，整组隔离。"],
  ["单轮条件",s=>{
    s.height(323);
    s.txt(0,22,"单轮需逐项核对",s.ink,"start",14,600);
    stages(s,[["起立","入口合格",s.blue],["站稳","连续 10 秒",s.blue],["回坐","受控下降",s.blue],["卸力","坐稳复核",s.blue]],87);
    s.box(0,144,s.w,35,s.orange);
    s.txt(s.w/2,161,"全程核对足底支撑与外部辅助",s.orange,"middle",s.small?12:14,500);
    s.txt(0,205,"合成对照 · 足载提前 5 毫秒",s.ink,"start",12,600);
    const x=66,span=s.w-x-20;
    [["站稳",16,s.blue],["足载",0,s.muted],["共同",16,s.orange]].forEach(([label,dx,c],i)=>{
      const y=230+26*i;
      s.txt(0,y,label,c,"start",11,600);
      s.line(x+dx,y-4,x+span+(i===0?16:0),y-4,c,6);
    });
    s.txt(0,310,"各有 10 秒，共同覆盖 9.995 秒",s.orange,"start",12,600);
  },"时间错位示意，偏移已放大。板端与主机分别求交集，按较短时长计。合成五轮共 30 组，旧版全部通过，新版全部拦下。同版连续通过 5 轮才满足目标，板端计数不能替代验收。"],
  ["两份归档有几批独立数据",s=>{
    const {w,txt,box,blue,green,muted}=s;
    s.height(208);
    txt(0,14,"两份归档共用三批输入 · 8 轮",muted,"start",12);
    const a=w*.58,b=w*.87;
    txt(a,49,"开发",s.ink,"middle",12,600);
    txt(b,49,"留出",s.ink,"middle",12,600);
    [["实测增益 24","6 轮","0"],["实测增益 21","0","2 轮"]].forEach(([k,m,n],i)=>{
      const y=84+i*40;
      txt(0,y,k,s.ink,"start",12);
      [m,n].forEach((v,j)=>{
        const x=j?b:a,c=v==="0"?muted:(j?green:blue);
        box(x-w*.12,y-14,w*.24,28,c,4);
        txt(x,y,v,c,"middle",12,600);
      });
    });
    s.line(0,155,w,155,s.rule);
    txt(w/2,179,"下一轮按增益分别留出独立批次",muted,"middle",12,600);
  },"逐轮比较，角速度误差都偏好增益 24，髋踝位置误差都偏好 21。预测角速度恒为零在这段静稳窗口内反而更准。不能据此选增益或给真机验收加分。"],
  ["进入保持后还准吗",s=>{
    const {w,txt,blue,orange,ink,muted,box}=s;
    s.height(206);
    txt(0,15,"三轴角速度向量均方根误差 · °/s",ink,"start",12,600);
    txt(0,39,"第二轮 · 越小越准",muted,"start",12);
    [["保持前",3.735,3.205],["保持后",1.537,2.091]].forEach(([name,zero,model],i)=>{
      const y=69+72*i;
      txt(0,y+14,name,ink,"start",12,600);
      [["恒零",zero,blue],["模型",model,orange]].forEach(([key,value,c],j)=>{
        const r=y+j*28;
        txt(51,r,key,c,"start",12);
        box(83,r-5,(w-132)*value/4,10,c,2,.8);
        txt(w,r,value.toFixed(3),ink,"end",12,600);
      });
    });
  },"charge15 两轮结果一致。进入保持前，模型比始终预测静止更准。进入后，模型角速度误差更大，即使同期四轴位置误差只有约 0.16° 和 0.18°。按采样顺序与 10 ms 模拟步配对，仍需独立批次检验。"],
  ["模型看到了保持时的峰值吗",s=>{
    const {w,txt,ink,muted,blue,orange,box}=s;
    s.height(214);
    txt(0,16,"事件前后各 12 帧 · 角速度峰值 °/s",muted,"start",12);
    [["diag01",.457],["diag02",.640]].forEach(([name,k],i)=>{
      const y=44+i*82;
      txt(0,y,name,ink,"start",13,600);
      [["实测",2.209,blue],["模型",k,orange]].forEach(([m,n,c],j)=>{
        const r=y+25+j*23;
        txt(0,r,m,muted,"start",12);
        box(40,r-5,(w-94)*n/2.209,10,c,2,.85);
        txt(w,r,n.toFixed(3),c,"end",12,600);
      });
    });
  },"保持前末 200 帧的模型误差小于零预测，进入保持后首 200 帧却更大。这两轮与开发样本不重合，但已用于频谱分析。没有新增通过轮，不能据此调参或外推通过率。"],
  ["对齐时钟能消除预测偏差吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(209);
    txt(0,16,"保持后 900 帧 · 均方根误差 °/s",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"预测静止",muted,"middle",11);txt(b,50,"对时模型",muted,"middle",11);
    [["第一轮", "0.371", "0.564"], ["第二轮", "0.489", "0.542"], ["第三轮", "0.605", "0.777"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"三轮模型误差都更大，前两轮实机通过",muted,"start",11);
  },"允许事后选择 ±10 ms 内最优固定时移，结论不变。该组历史数据曾用于频谱分析，不能当作新盲测。"],
  ["卸力后还要回到固定起点吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(653);
    txt(0,15,"单关节最大变化 · 编码器刻度",ink,"start",12,600);
    const x=w*.43,y=w*.65,z=w*.89;
    [["全段",x],["末段",y],["下一步",z]].forEach(([v,t])=>txt(t,44,v,muted,"middle",11));
    ["diag01","diag02","yaw01","yaw02 ①","yaw02 ②","yaw02 ③"].forEach((label,i)=>{
      const h=70+i*28,next=i===3||i===4;
      txt(0,h,label,ink,"start",11);
      txt(x,h,String([38,5,6,5,6,6][i]),i?ink:orange,"middle",12,600);
      txt(y,h,i?"0":"1",blue,"middle",12,600);
      txt(z,h,next?"再接管":"停止",next?blue:muted,"middle",11,600);
    });
    txt(0,247,"全段看首尾差，末段看最后 0.7 秒跨度",muted,"start",11);
    txt(0,271,"两次再接管 · 首帧 15 路目标与位置一致",blue,"start",11,600);
    txt(0,294,"连续验收仍为 2 / 5",ink,"start",11,600);
    s.line(0,313,w,313,s.rule);
    txt(0,335,"24 号 · 首次达到最大位移的时间",ink,"start",11,600);
    [["实测 5 轮",50,400,blue],["模拟 20 轮",2510,3000,orange]].forEach(([label,a,b,color],i)=>{
      const y=362+i*41;
      txt(0,y,label,ink,"start",11);
      txt(w,y,a+"–"+b+" 毫秒",color,"end",11,600);
      s.line(0,y+13,w,y+13,s.rule,1);
      s.line(w*a/3000,y+13,w*b/3000,y+13,color,6);
    });
    txt(0,443,"另有 diag01 实测 · 80 毫秒达 42 刻度",ink,"start",11);
    txt(0,465,"从卸力反馈计时 · 两批起点未配对",muted,"start",11);
    s.line(0,485,w,485,s.rule);
    txt(0,507,"按实测起点重建 · 24 号移动幅度",ink,"start",11,600);
    [["实测 5 轮","4–6 刻度"],["按重力方向重建","14–41 刻度"],["仅调横滚使脚底等高","0 刻度"]].forEach(([label,value],i)=>{
      txt(0,533+i*24,label,ink,"start",11);
      txt(w,533+i*24,value,i===1?orange:blue,"end",11,600);
    });
    txt(0,610,"卸力后约 100 毫秒 · 两种模拟各 40 组",muted,"start",11);
    txt(0,632,"等高后 23 号误差未改善，保留原模型",ink,"start",11,600);
  },"底部为五轮各四种几何和两种初速，不含 diag01。等高使另测的 diag01 八组 24 号误差全部变大。未测分脚承重。中间两组 24 号首尾变化均为 5 至 6 刻度。0.7 至 2.9 秒内，实测该轴读数不变，模拟仍变化 4 至 5 刻度。图中为范围，非逐轮配对。上表全段从最后带力帧到卸力观察末帧。离较近的旧固定坐姿仍有 56 至 59 刻度偏差。实测版本按当前坐姿接管，稳定不等于获准重新开始。首帧比较目标与当帧实测位置。"],
  ["为什么回坐后才报停止",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(300);
    txt(0,16,"站立后 12.5 秒内要连续稳定满 10 秒",ink,"start",12,600);
    const x=w*.47,y=w*.81;
    txt(x,43,"站立计时",muted,"middle",11);
    txt(y,43,"该时刻",muted,"middle",11);
    ["diag01","diag02","yaw01","yaw02 ①","yaw02 ②","yaw02 ③"].forEach((label,i)=>{
      const h=69+i*27,ok=i===3||i===4;
      txt(0,h,label,ink,"start",11);
      txt(x,h,[8.10,2.55,4.17,10.88,12.04,2.75][i].toFixed(2)+" 秒",ink,"middle",11);
      txt(y,h,ok?"已达标":"时间不足",ok?blue:orange,"middle",11,600);
    });
    txt(0,245,"四轮角速度超过 2°/秒，稳定计时清零",orange,"start",11);
    txt(0,268,"随后回坐、卸力，观察满 3 秒才报停止",ink,"start",11);
    txt(0,291,"12 月 18 日实测反馈 · 离线回放",muted,"start",11);
  },"橙色行标出首次确认剩余时间不足的时刻，蓝色行标出达标后开始退出修正的时刻。以采样时钟计时，达标同时检查惯性时钟。故障码 25 对应站立超时，振动来源仍待验证。"],
  ["关节读数变化能预警吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(233);
    txt(0,16,"左踝或头部偏航变化 · 六轮实测",ink,"start",12,600);
    const x=w*.57,y=w*.86;
    txt(0,50,"回看范围",muted,"start",11);
    txt(x,50,"新超限",muted,"middle",11);
    txt(y,50,"未超限",muted,"middle",11);
    ["0–100 ms","20–100 ms","50–100 ms"].forEach((label,i)=>{
      const h=79+i*30;
      txt(0,h,label,ink,"start",12);
      txt(x,h,[20,20,18][i]+" / 20",blue,"middle",12,600);
      txt(y,h,String([760,726,635][i]),orange,"middle",12,600);
    });
    txt(0,173,"按惯性读完时刻回看，排除同帧读数",muted,"start",11);
    txt(0,199,"窗口重叠，不能当作独立事件",muted,"start",11);
    txt(0,222,"读数变化适合找片段，不能单独预警",ink,"start",11,600);
  },"每行只统计左踝或头部偏航编码器发生变化的窗口。蓝色为覆盖的新超限数，橙色为有变化但没有超限的窗口数。站立第 2.5 秒至退出修正前，前一帧未超限才参与统计。范围来自同批观察。另八轮对照见下一图。"],
  ["换一批记录还能预警吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(230);
    txt(0,15,"左踝或头部偏航 · 回看 20 至 100 毫秒",muted,"start",11);
    ["记录","覆盖新越限","误报窗口"].forEach((label,i)=>{
      txt([0,w*.52,w][i],52,label,muted,["start","middle","end"][i],12);
    });
    [["原六轮","20 / 20",726],["另八轮","0 / 7",46]].forEach(([label,hit,extra],i)=>{
      const y=87+36*i;
      txt(0,y,label,ink,"start",13);
      txt(w*.52,y,hit,i?orange:blue,"middle",14,600);
      txt(w,y,extra,ink,"end",13);
    });
    txt(0,166,"另八轮中，7 次有 6 次在此前",ink,"start",12);
    txt(0,188,"100 毫秒内出现关节目标变化。",ink,"start",12);
    txt(0,218,"不采用这条预警规则",orange,"start",12,600);
  },"固定原筛选条件，原六轮有 5769 个候选窗口，另八轮有 7358 个。误报窗口表示读数有变化但当前帧未发生新越限。保持 2.5 秒起统计，窗口相互重叠。两批均为历史实测回放。"],
  ["双髋修正前后都越限吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(274);
    txt(0,15,"历史回放 · 20 段保持，8 次单帧修正",muted,"start",11);
    txt(0,46,"前窗已越限 4 次，另 4 次如下",ink,"start",12,600);
    ["批次与帧号","前窗","后窗"].forEach((label,i)=>{
      txt([0,w*.63,w][i],78,label,muted,["start","middle","end"][i],12);
    });
    [["charge10 · 13392","1.240","2.568"],["charge12 · 12800","0.724","2.429"],["charge12 · 12805","1.805","2.429"],["yaw02 · 8601","1.229","0.857"]].forEach(([label,a,b],i)=>{
      const y=106+28*i;
      txt(0,y,label,ink,"start",11);
      txt(w*.63,y,a,blue,"middle",12);
      txt(w,y,b,i===3?blue:orange,"end",12,600);
    });
    txt(0,224,"各 100 毫秒内的角速度峰值（°/秒）",muted,"start",11);
    txt(0,254,"charge12 两行指向同一个峰值",orange,"start",12,600);
  },"12 和 22 号轴目标反向改变两刻度并在下一拍恢复。以目标回显前一帧的采样时刻为零，按 IMU 读完时刻划窗，超过 2°/秒为越限。成功的 yaw02 第二轮也有同样的修正。按融合重力投影，charge10、charge12 表中后窗峰值的竖直分量绝对值分别为 0.067 和 2.310°/秒。"],
  ["哪种晃动打断站稳",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(360);
    txt(0,15,"历史回放 · 10 秒窗最小峰值（°/秒）",muted,"start",11);
    const x=[0,w*.47,w*.72,w];
    ["超时轮次","原始","去竖轴","去俯仰"].forEach((label,i)=>{
      txt(x[i],53,label,muted,i?"end":"start",11);
    });
    [["diag01",2.3995,1.2261,2.3938],["diag02",3.0899,.8422,3.009],["yaw02 ③",2.8896,.6619,2.8892],["charge12 ③",2.4291,1.1083,2.3139],["charge10 ③",2.5682,2.0146,1.8419],["yaw01",2.1073,1.8343,1.4521],["charge15 ②",4.4308,4.0848,2.3516]].forEach(([label,...values],i)=>{
      const y=84+i*30;
      txt(0,y,label,ink,"start",11);
      values.forEach((v,j)=>txt(x[j+1],y,v.toFixed(3),v>2?orange:blue,"end",11,600));
    });
    txt(0,304,"橙色超过 2°/秒 · 圈号为轮次",muted,"start",11);
    txt(0,333,"仅离线拆分，实际仍检查完整三轴",ink,"start",11,600);
  },"在 12.5 秒截止前，两个时钟都要连续满 10 秒。每列独立选择符合其他条件的窗口，可能不是同一时段。竖轴取估计向上方向，俯仰轴为机身 Y 轴在水平面上的投影。结果不代表消除物理振动后的闭环表现。"],
  ["迟到的站稳能算通过吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(656);
    txt(0,15,"合成五轮 · 每种条件轮流放入第 1 至 5 轮",muted,"start",11);
    ["条件","通用","M2 复核"].forEach((label,i)=>txt([0,w*.65,w][i],48,label,muted,["start","middle","end"][i],11));
    ["2°/秒","2.001°/秒","提前 1 微秒达标","恰好截止达标","迟到 20 毫秒","达标后又中断"].forEach((a,i)=>{
      const y=78+i*26,pass=i===0||i===2;
      txt(0,y,a,ink,"start",11);
      txt(w*.65,y,"5/5",muted,"middle",12);
      txt(w,y,pass?"5/5":"0/5",pass?blue:orange,"end",12,600);
    });
    s.line(0,230,w,230,s.rule);
    txt(0,251,"中途重复一拍 IMU · 通过组数",ink,"start",11,600);
    ["窗口","原评分","修正后"].forEach((a,i)=>txt([0,w*.65,w][i],274,a,muted,["start","middle","end"][i],11));
    ["站稳 10 秒","坐稳 3 秒","卸力后 3 秒"].forEach((a,i)=>{
      const y=298+i*25;
      txt(0,y,a,ink,"start",11);
      txt(w*.65,y,"5/5",muted,"middle",12);
      txt(w,y,"0/5",orange,"end",12,600);
    });
    s.line(0,368,w,368,s.rule);
    txt(0,391,"卸力后共同覆盖 · 合成记录（秒）",ink,"start",11,600);
    [["反馈条件","前四轮各","第五轮"],["只记录 3 秒","2.98","2.98"],["多记录一拍","3.00","3.00"],["第五轮迟 1 微秒","3.00","2.98"]].forEach(([label,a,b],i)=>{
      const y=417+i*25;
      txt(0,y,label,ink,"start",11);
      txt(w*.65,y,a,!i?muted:i===1?orange:blue,"middle",11);
      txt(w,y,b,!i?muted:i===2?blue:orange,"end",11,600);
    });
    txt(0,515,"每拍 20 毫秒，跨过采样边界少算一拍",muted,"start",11);
    s.line(0,530,w,530,s.rule);
    txt(0,552,"跨轮核对 · 28 组合成反例",ink,"start",11,600);
    [["输出状态相互矛盾",8],["误差内无法排序",16],["低电平跨入上力请求",4]].forEach(([label,n],i)=>{
      const y=579+29*i;
      txt(0,y,label,ink,"start",11);
      txt(w,y,n+" 组",i?muted:orange,"end",11,600);
      s.line(2,y+8,2+(w-4)*n/28,y+8,i?muted:orange,3);
    });
  },"跨轮模拟按每次 5 微秒的映射误差核对。上力请求不能当作输出已开启的证据。共同覆盖表按末路输出下降和末个零值回包两者中较晚的时间核对，另计 5 微秒误差。每组含五轮，任一轮不满足则整组不通过。站稳必须在 12.5 秒前连续满 10 秒，并维持到回坐。通用评分检查独立支撑和运动阶段。重复 IMU 对照每组时长恰好达标，中间重复一拍后没有足够连续记录。仅离线复核。"] ,
  ["模型会把超时误判为站稳吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(244);
    const x=v=>80+(w-126)*v/3;
    txt(0,16,"关键帧",muted,"start",11);
    txt(80,16,"实测",orange,"start",11);
    txt(w,16,"模型 · °/秒",blue,"end",11);
    s.line(x(2),26,x(2),212,ink,1,"3 3");
    [["diag01",5023,2.209,0.075],["diag02",4583,2.786,0.426],["yaw01",4660,2.107,0.301],["yaw02 ③",12546,2.414,0.386]].forEach(([label,id,m,p],i)=>{
      const y=40+46*i;
      txt(0,y+4,label,ink,"start",11);
      txt(0,y+20,"#"+id,muted,"start",11);
      [m,p].forEach((v,j)=>{
        const c=j?blue:orange,t=y+j*16;
        s.line(80,t,x(v),t,c,7);
        txt(w,t+4,v.toFixed(3),c,"end",11,600);
      });
    });
    txt(x(2),232,"限值 2°/秒",ink,"middle",11);
  },"四轮首次来不及再站满 10 秒的那一拍。模型用名义鞋底，按最近 IMU 时刻对齐。只替换角速度，四轮均由超时变为预测达标。"],
  ["哪一轴的误差最容易打断计时",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(274);
    txt(0,16,"交叉回放 · 每行 18 对",muted,"start",11);
    ["模型误差","来不及","达标","不足"].forEach((t,j)=>txt([0,w*.53,w*.76,w][j],44,t,muted,j?"end":"start",11));
    [["未加入",0,12,6],["全部加入",12,2,4],["去掉 X",12,2,4],["去掉 Y",9,5,4],["去掉 Z",3,9,6],["保留 75%",6,7,5],["保留 50%",0,12,6]].forEach(([label,m,h,u],j)=>{
      const y=72+j*26;
      txt(0,y,label,ink,"start",11);
      txt(w*.53,y,String(m),orange,"end",12,600);
      txt(w*.76,y,String(h),blue,"end",12,600);
      txt(w,y,String(u),muted,"end",12);
    });
    txt(0,263,"不足 = 记录结束时仍无法判断",muted,"start",11);
  },"保持段起点对齐。只去掉另一轮提供的某一轴误差，三轴角速度限值始终为 2°/秒。来不及表示即使此后一直稳定，也无法在截止前满 10 秒。"],
  ["偏航读数回落能提前预警吗",s=>{
    const {w,txt,ink,blue,muted,orange}=s;
    s.height(219);
    txt(0,15,"20 次竖直分量越限 · 14 轮历史实测",ink,"start",11);
    const x=t=>w*(t+30)/60;
    txt(w/2,44,"32 号反馈转降",muted,"middle",11);
    s.line(w/2,50,w/2,149,ink,1,"3 3");
    s.line(0,133,w,133,s.rule);
    [[-25,2],[-15,6],[-5,1],[5,7]].forEach(([t,n])=>{
      const y=133-n*9;
      s.line(x(t),133,x(t),y,t<0?orange:blue,w*.095);
      txt(x(t),y-6,String(n),ink,"middle",11,600);
    });
    [-30,-20,-10,0,10,20,30].forEach(t=>txt(x(t),161,String(t),muted,t===-30?"start":t===30?"end":"middle",10));
    txt(0,185,"先读到越限 9 次",orange,"start",11);
    txt(w,185,"后读到越限 7 次",blue,"end",11);
    txt(0,208,"另 4 次在前后 30 毫秒内未配到转降",muted,"start",11);
  },"横轴为 MCU 上 IMU 读完时间减关节采样时间，单位毫秒，每 10 毫秒一组。配到的 16 次中，14 次发生时已来不及站满 10 秒。读数先后不能确定机械因果。"],
  ["偏航反馈变化能区分越限和正常片段吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(224);
    txt(0,15,"32 号偏航反馈有变化 · 各 20 个窗口",ink,"start",11,600);
    [["前 50 毫秒",17,18],["前 100 毫秒",18,16],["前 150 毫秒",18,17]].forEach(([label,a,b],i)=>{
      const y=60+42*i;
      txt(0,y+4,label,muted,"start",11);
      [a,b].forEach((n,j)=>{
        const x=76+(w-108)*n/20;
        s.line(76,y-8+j*16,x,y-8+j*16,j?blue:orange,8);
        txt(x+7,y-4+j*16,String(n),ink,"start",11);
      });
    });
    txt(0,37,"橙色 · 新越限",orange,"start",11,600);
    txt(w,37,"蓝色 · 同轮未越限",blue,"end",11,600);
    txt(0,188,"前 100 毫秒两组均未见关节目标变化。",ink,"start",11);
    txt(0,211,"单凭偏航反馈变化不能提前预警。",muted,"start",11);
  },"六轮历史记录。横向长度为有变化的窗口数。按 MCU 关节采样与 IMU 读完时间对齐。各时长重新选择对照，窗口可能重叠。只用模型替换 Z 轴角速度，会把四轮超时都判成达标。"],
  ["预测首拍运动能避免中止吗",s=>{
    const {w,txt,ink,muted,blue,orange}=s;
    s.height(438);
    txt(0,15,"闭环模拟 · 完成五轮的次数",ink,"start",12,600);
    [["只改第四轮一次判断",6,12,12],["每次空闲启动都检查",6,6,6]].forEach(([label,a,b,n],j)=>{
      const y=47+105*j;
      txt(0,y,label,ink,"start",11,600);
      [a,b].forEach((v,i)=>{
        const t=y+26+i*29;
        txt(0,t,i?"加趋势检查":"直接检查",muted,"start",11);
        s.line(77,t-4,w-47,t-4,s.rule,6);
        s.line(77,t-4,77+(w-124)*v/n,t-4,i?blue:orange,6);
        txt(w,t,v+" / "+n,ink,"end",11,600);
      });
    });
    txt(0,253,"全程检查 · 30 对起身时刻相同",ink,"start",11,600);
    txt(0,280,"加趋势检查多暂缓 34 次请求",muted,"start",11);
    s.line(0,300,w,300,s.rule);
    txt(0,326,"连续时钟 · 两种检查均完成 16 / 16",ink,"start",11,600);
    txt(0,352,"加预测后，80 对起身时刻中",muted,"start",11);
    s.line(0,374,w,374,orange,7);
    s.line(0,374,w*74/80,374,blue,7);
    txt(0,399,"74 对相同，2 次提前，4 次推迟",ink,"start",11,600);
    txt(0,422,"最多推迟 150 毫秒 · 暂缓扩大预测试验",muted,"start",11);
  },"连续时钟取自 rt02 历史卸力记录，角速度为模型插值。模拟首拍在决定启动后 8 毫秒。只把历史读数时间差用于额外检查。各批起点和干预范围不同，不能合并，尚无实机结论。"],
  ["静止后会移动多少",s=>m2Comparison(s,"卸力后约 200 ms · 逐轴平均误差",[["左髋 · 假设不动", "10.68 刻度", 0.781], ["左髋 · 按起点估计", "1.42 刻度", 0.104], ["右踝 · 假设不动", "13.67 刻度", 1], ["右踝 · 按起点估计", "1.53 刻度", 0.112]],"22 段 · 每段 21 拍先算均方根误差再平均"),
    "12 月 18 日实测离线复核。两批共 26 次使能转卸力。3 次未进入计划坐姿，charge04 在首次报告卸力后 60.011 毫秒出现故障标志，均单列。余下 22 段在此前约 200 毫秒内双髋、膝、踝的俯仰编码器均未变。以最后带力读数为基准，约 200 毫秒后左髋移动 0–34 刻度，右踝 3–45 刻度。两批互换拟合与核验，逐拍按同一轴的初值线性估计位移。左髋 21 段、右踝 22 段误差下降，左膝仅 11 段改善。训练范围之外的起点保留标记。反馈时钟无法确定真实断能时刻，不能由此判断承重。"],
  ["记录更像就能回蹲吗",s=>m2Comparison(s,"固定坐姿 · 8 组连续模型支撑合格数",[["原摩擦模型", "8 / 8", 1], ["候选 · 踝峰一半", "0 / 8", 0], ["候选 · 踝峰四分之三", "0 / 8", 0]],"两种候选均只保留膝部附加峰 · 非实测"),
    "历史回放与连续模拟。用 22 个卸力前姿态重建早期位移。每种接触求解设置分别对照 35 组参数，按六轴平均误差在一批选出、另一批检验。原求解设置下，踝部附加摩擦保留一半时验证误差从 5.07 降至 3.99 刻度，但只改善 2/6 段。保留四分之三时另一批从 6.12 降至 5.00，改善 9/16 段。换接触求解设置后选出的髋部参数也改变。把两组候选放回同一起点的连续起坐，原补偿和固定坐姿各取 4 次正常与 4 次中断。原模型合计 10/16 通过支撑，两组候选均为 0/16。另测 192 个踝部对照，74 个在取齐 200 毫秒记录前触发低位保护，均未计通过。"],
  ["只滤平衡修正会改变几拍",s=>m2Comparison(s,"相同上一拍状态 · 目标发生变化的帧数",[["原输入", "0 帧", 0], ["只滤角速度修正", "1 帧", 0.14285714285714285], ["只延迟一拍", "7 帧", 1], ["低通并延迟一拍", "5 帧", 0.7142857142857143]],"每帧从原控制器状态单独复算 · 共 7,472 帧"),
    "历史站立逐拍对照。只对平衡修正中角速度乘以 0.08 的两项加软件低通。六段静稳计时一致。yaw02 第二轮从第 8251 帧开始连续回放，首处目标差异在 8791。原两路各增加 2 个计数，下一拍又恢复，候选当拍保持原值。改变目标后不再外推运动。加一拍延迟时，独立逐拍对照出现 5 帧差异。未证实滤波减振或足底承重改善。"],
  ["取消一拍修正会影响承重吗",s=>m2Comparison(s,"机身角速度 · 对齐 IMU 读完时刻",[["历史实测峰值", "1.237°/秒", 1], ["保留修正最高", "0.343°/秒", 0.27760711398544863], ["取消修正最高", "0.344°/秒", 0.27776879547291833]],"24 对模拟 · 决策后 100 毫秒 · 后续目标固定"),
    "MuJoCo 配对回放。从 yaw02 第二轮带力首帧开始，比较第 8791 帧保留和取消双髋短修正。三种接触设置、八个生效时刻。300 毫秒内双脚合计承重均超过体重的 99.9%，单脚力差最大约为体重的 0.55%。头相对机身的转角差最大约 0.00015°。模型未复现实测峰值。按读完时刻对齐，角速度模拟误差的均方根均超过取消修正带来的变化 27 倍。不能确认真机支撑等效或滤波有效。"]
]);

register("7.1","两套机身都有 15 路，控制指令走哪条路？","部署方案与短写离线对照 · 2026-12-21",[
  ["部署路径",s=>{
    const {w,txt,line,blue,orange,muted}=s;
    s.height(255);
    txt(0,20,"沿用 XGO 机身",s.ink,"start",14,600);
    stages(s,[["RK3566","限时请求",blue],["UNO Q","本地控制",blue],["XGO","15 路",orange]],83);
    line(0,129,w,129);
    txt(0,151,"完整 Pollen 参考机身",s.ink,"start",14,600);
    stages(s,[["RK3566","运动服务",blue],["UART","1 Mbps",blue],["XL330","15 路",orange]],212);
  },"1 Mbps 只指图中 Pollen 舵机总线。它与 UNO Q 板内 Bridge 分开计时，详见「串口一拍要多久」。"],
  ["关节映射",s=>{
    const {w,small,txt,box,blue,green,orange,muted}=s;
    s.height(198);
    txt(0,22,"Pollen 参考机 · 15 路分工",s.ink,"start",14,600);
    let start=0;
    for(const [name,count,c] of [["左腿",5,blue],["头颈",4,green],["右腿",5,blue],["喙",1,orange]]){
      const p=(w-18)/15,mid=2+(start+count/2)*p;
      txt(mid,63,name,c,"middle",small?12:14);
      for(let j=0;j<count;j++)box(3+(start+j)*p,82,p-3,29,c,3,.8);
      txt(mid,130,count,c,"middle",14,600);start+=count;
    }
    txt(w/2,170,"策略输出 14 路 · 喙单独控制",muted,"middle",small?12:14);
  },"这是功能分组，不代表物理总线编号。XGO 和 Pollen 的关节映射必须分别验证。"],
  ["串口一拍要多久",s=>{
    const {w,txt,box,line,blue,orange,green,muted}=s;
    s.height(222);
    txt(0,14,"Pollen · 15 路 · 1 Mbps · 8N1",muted,"start",12);
    const x=v=>v*(w-2)/5;
    [4,10].forEach((size,i)=>{
      const y=46+62*i,reply=15*(11+size)/100;
      txt(0,y,"各写 4 B，读 "+size+" B",s.ink,"start",12,500);
      txt(w,y,(1.18+reply).toFixed(2)+" ms",s.ink,"end",13,600);
      line(0,y+22,w,y+22);
      for(const [start,len,c] of [[0,.89,blue],[.89,.29,green],[1.18,reply,orange]])
        box(x(start),y+14,x(len)-1,16,c,2,.86);
    });
    for(let i=0;i<=5;i++)txt(x(i),153,i===5?"5 ms":i,muted,!i?"start":i===5?"end":"middle",11);
    [["同步写",blue],["读请求",green],["回包",orange]].forEach(([label,c],i)=>{
      const at=i*w/3;
      box(at,174,9,9,c,2,.86);txt(at+14,179,label,muted,"start",12);
    });
    txt(0,210,"仅计传输，等待时长未知",s.ink,"start",13,600);
  },"按 DYNAMIXEL 2.0 普通同步读写估算。写包 89 B，读请求 29 B，回包合计 225 或 315 B。字节填充、换向、应答等待、调度和重试都会占用时间。需实测最慢一拍才能判断是否够快。"],
  ["位置短写",s=>m2Comparison(s,"15 路目标 · 写包大小",[["现有长写", "113 B", 1], ["仅写位置", "53 B", 0.4690265486725664]],"保留 10 B 回读 · 每组可省 0.60 ms"),
    "内存编码对照。使用 rt02 原编码器与轨迹，3,214 拍的 48,210 个轴目标一致。1 Mbps 下整轮理论线时从 3.76 降至 3.16 ms。地址 44–47 的 15,300 个非零残值反例均不等效，另拒绝 60 个缺值例。位置一致不能证明限流与速度等效。卸力不写目标时无此收益。"],
  ["目标电流残值",s=>m2Comparison(s,"15 路目标电流设定 · 原始计数",[["全为 308", "4 / 5 份", 0.8], ["全为 0", "1 / 5 份", 0.2]],"模式 4 · 分时读取 · 非实际电流"),
    "历史启动缓存。复核 diag01 三份、rt02 两份启动设置，每份约 1.83 秒。15 路地址 33 均为 4，保护电流原始值均为 308，运行速度设定均为 0。目标电流地址 44–45 只有 diag01 的 post 全为 0，另四份全为 308。原写入同时将 44–47 清零，只写位置会保留旧值。陆吾官网称模式 4 为纯位置 PD，内存表只列 0–3。无法断言残值影响运动或被忽略。"],
  ["旧回包也能匹配",s=>m2Comparison(s,"预写后读 42–47 · 15 路",[["窗口内异常检出", "195 / 195", 1], ["仅旧包时误判", "15 / 15", 1]],"模拟应答 · 无请求序号 · 不可放行"),
    "内存总线与归档解析器。读回六字节并守满 1.5 ms 窗口，13 类异常全部拒绝。但当前应答丢失且只有旧的匹配回包时，15 路均误判。迟到的六字节应答可在下次增益读排空后被原解析器当作运动反馈。按 1 Mbps 和设定回包时序，集中扫完需 23.85 ms，沿原增益流程逐拍分摊时首末相隔 270 ms。连续读可识别部分残值，不能证明使能时读数新鲜。未证明现场发生过迟到误判。"],
  ["旧回复从哪里来",s=>m2Comparison(s,"同一舵机连续两份状态 · 健康检查通过数",[["两份均正常", "15 / 15", 1], ["先异常后正常", "0 / 15", 0]],"15 路逐一注入 · 未运行带力控制"),
    "原解析器离线注入。diag01 常规流程写 6 B，没有连续读取目标寄存器 42 至 47。逐轴注入两份完整 10 B 回复，均正常时保留最后位置。第一份状态字节异常时，末次正常使累计报警数未增加，但异常标记在 15 路均阻断健康检查。单独一份干净旧包仍可能通过。使能前 116 帧未见位置与增益数值混淆。上一轮迟到的 6 B 目标读回缺少常规请求来源。完整旧状态和同值短回包仍无法只靠格式判断新鲜度。未证实现场误判。"],
  ["少写两字节能补缺帧吗",s=>m2Comparison(s,"有目标写入时 · 一写一读理论线时",[["原版 · 6 B", "3.76 ms", 1], ["保留电流 · 4 B", "3.46 ms", 0.92], ["仅位置 · 2 B", "3.16 ms", 0.84]],"1 Mbps · 15 路完整反馈 · 不含等待和保护检查"),
    "归档复核与离线模拟。rt02 缺第 157155 帧时没有写关节目标，短写省时为零。24 份启动记录去重后有 16 份不同缓存。240 条轴记录中，135 条目标电流为 308，其余为零，速度设定全为零。模拟 48,210 个目标，初始两字段为零时三版一致。4 B 能清除旧目标电流，仍会保留旧速度。启动缓存无法证明动作期间速度始终为零。"]
]);

register("7.2","充好电后，最低一路离门槛还有多远？","真机卸力、扩展板供电与本机恢复演练 · 2026-12-21",[
  ["电压范围",s=>{
    const {w,small,txt,line,box,dot,red,blue,muted}=s;
    const start=small?72:140,axis=v=>start+(w-start-12)*(v-7.1)/1.2;
    s.height(279);
    txt(0,16,"检查顺序",muted,"start",12);txt(w,16,"执行端电压（V）",muted,"end",12);
    box(start,54,axis(7.5)-start,200,red,0,.055);
    for(const t of [7.2,7.5,7.8,8.0,8.2]){
      const x=axis(t);
      txt(x,38,t.toFixed(1),t===7.5?red:muted,"middle",small?11:12,500);
      line(x,54,x,254,t===7.5?red:s.rule,t===7.5?1.5:1,t===7.5?"4 4":"");
    }
    [["首次上电 ①",7.2,7.3],["首次上电 ②",7.2,7.3],["再充电 ①",8.0,8.2],["再充电 ②",8.0,8.1],["恢复后",7.9,8.0]].forEach(([label,lo,hi],i)=>{
      const y=75+39*i,c=lo<7.5?red:blue;
      txt(0,y,label,s.ink,"start",small?11:13);
      line(axis(lo),y,axis(hi),y,c,4);
      dot(axis(lo),y,4.5,c);dot(axis(hi),y,4.5,c);
      txt(lo<7.5?axis(7.5)+8:axis(lo)-9,y,lo.toFixed(1)+"–"+hi.toFixed(1),c,lo<7.5?"start":"end",small?11:13,500);
    });
    line(0,132,w,132,s.rule,1,"3 4");
    txt(axis(7.5),269,"7.5 V 门槛",red,"middle",12,500);
  },"横线连接同一次检查的最低与最高读数。再充电后两次最低均为 8.0 V，比项目门槛高 0.5 V。卸力读数不能预测带载压降。"],
  ["有回包就有电压读数吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(245);
    txt(0,16,"指示灯正常，首次却没有外设读数",ink,"start",12,600);
    const a=w*.55,b=w*.86;
    txt(a,50,"首次",muted,"middle",11);txt(b,50,"重新上电",muted,"middle",11);
    [["编码器", "0 / 15", "15 / 15"], ["IMU", "无有效值", "有效"], ["电压 · V", "未知", "8.0–8.2"]].forEach(([label,x,y],i)=>{
      const h=80+31*i;txt(0,h,label,ink,"start",11);
      txt(a,h,x,blue,"middle",12,600);txt(b,h,y,ink,"middle",12,600);
    });
    line(0,161,w,161,s.rule);
    txt(0,188,"用户重新上电后，15 路启动均为卸力",muted,"start",11);
    txt(0,220,"23 号 · 仅第二份舵机缓存读到 8.0 V",blue,"start",11,600);
  },"两次启动分开看。第一次电压表为空，低电量标志未触发。恢复不说明首次故障的原因。12 月 21 日复核，两份整机状态最低均为 8.1 V。首份舵机缓存早于首次状态 29 帧，四份记录无法证明全程最低值。"],
  ["电压包刚收到，读数也一定新吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(226);
    txt(0,16,"10 号持续静默 · 其余 14 路正常",ink,"start",12,600);
    const mid=w*.55;
    txt(0,46,"距上次应答",muted,"start",11);
    txt(mid,46,"周期包",muted,"middle",11);
    txt(w,46,"本拍",muted,"end",11);
    [[1,true],[3,false],[4295,true],[4296,true],[4297,false]].forEach(([sec,stale],i)=>{
      const y=72+i*26;
      txt(0,y,sec+" s",ink,"start",11);
      txt(mid,y,stale?"8.1 V":"缺测",stale?orange:muted,"middle",11,600);
      txt(w,y,"缺测",blue,"end",11);
    });
    line(0,109,w,109,s.rule,1,"3 4");
    txt(0,208,"虚线处省略中间时段",muted,"start",11);
  },"旧值在微秒计数绕回后再次出现。只核对当前窗口可避免复用缓存，不能排除迟到的应答。这是模拟结果。"],
  ["收齐反馈，能知道每一路最低电压吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(202);
    txt(0,15,"卸力基线 · 2,004 帧主反馈",ink,"start",12,600);
    txt(w/2,47,"9774 – 11777",blue,"middle",12,600);
    line(4,66,w-4,66,muted,1);
    line(w*.3,66,w*.7,66,blue,7);
    [9654,9754,11854,11954].forEach((n,i)=>{
      const x=w*[.08,.22,.78,.92][i],y=i===1||i===2?91:114;
      line(x,60,x,y-13,orange,2);txt(x,y,String(n),ink,"middle",10);
    });
    txt(w/2,143,"四份配对快照均在窗口外",orange,"middle",12,600);
    txt(w/2,174,"累计计数未记录各路最低电压",muted,"middle",11);
  },"橙线是归档的配对电压快照。蓝线是连续主反馈。两者按帧号排序，主反馈中没有逐路电压值。"],
  ["电压记录能和本轮通信记录一起核对吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(222);
    txt(0,15,"同一批次 · 207 页",ink,"start",13,600);
    const xs=[.12,.5,.88];
    line(w*.12,62,w*.88,62,muted,1);
    ["核对批次","电压双读","复查批次"].forEach((label,i)=>{
      const x=w*xs[i],c=i===1?orange:blue;
      line(x,54,x,70,c,4);
      txt(x,43,label,c,"middle",11,600);
      txt(x,90,["1 页","3 + 3 页","2 页"][i],ink,"middle",11);
    });
    txt(w/2,126,"另有通信、采纳与事件记录 198 页",muted,"middle",11);
    txt(w/2,158,"导出复核 · 六块原始记录与主机文件",ink,"middle",11,600);
    txt(w/2,191,"另例 · 电压 2,004 拍，主机发布 3 帧",orange,"middle",11,600);
  },"本机满样本多读六页，仍限 15 秒。另用稀疏主机记录验证导出。两个模拟样例均未测量板上耗时。"],
  ["诊断最慢和错过截止时间发生在同一拍吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(259);
    txt(0,15,"合成示例 · 起拍后时间（ms）",ink,"start",12,600);
    const x=t=>6+(w-14)*t/10;
    for(const [y,n,d,end] of [[64,4001,250,4.2],[126,4002,2,10]]){
      txt(0,y-15,n+" 拍 · 诊断 "+d+" µs",ink,"start",11,600);
      line(x(0),y,x(10),y,muted,1);
      line(x(0),y,x(4),y,blue,6);
      line(x(4),y,x(end),y,orange,6);
      if(end<10)txt(x(end),y+17,end+" ms",orange,"middle",11,600);
    }
    txt(x(0),150,"0",muted,"start",10);
    txt(x(4),150,"4",blue,"middle",10);
    txt(x(10),150,"10 · 截止",orange,"end",10);
    txt(w/2,183,"蓝色到采纳检查，橙色到调度检查",muted,"middle",11);
    txt(w/2,214,"另例 · 调度检查通过，休眠仍可能取消",ink,"middle",11,600);
    txt(w/2,236,"余 5,800 µs，休眠前又耗时 5,801 µs",orange,"middle",11);
  },"诊断包含在蓝段中。另一轮虚拟时钟对照中，旧计时版在 2,310 组边界输入里有 874 组少算超时。修复后与原调度逻辑一致，仍需实测。"],
  ["临时卸力诊断结束后，原程序能完整恢复吗",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(230);
    txt(0,15,"临时目录 · 41 项文件变更",ink,"start",12,600);
    const x=i=>4+(w-8)*i/41;
    for(let i=0;i<41;i++)line(x(i)+1,44,x(i+1)-1,44,i<20?blue:i<39?orange:muted,14);
    txt(0,78,"草图 20",blue,"start",11,600);
    txt(w/2,78,"主机 19",orange,"middle",11,600);
    txt(w,78,"固件缓存 2",muted,"end",11,600);
    txt(0,112,"替换前退出 41 组，替换后退出 41 组",ink,"start",11);
    txt(0,141,"82 组均恢复原文件集合与内容",ink,"start",12,600);
    txt(0,176,"现场待核对 100 份原件、24 条空缺",blue,"start",11,600);
    txt(0,201,"本机已补齐 3 份，100 份全部匹配",ink,"start",11);
  },"原先只匹配 97 份。补齐后逐项改错 124 次均被拒绝。旧备份有 9 份同名文件不匹配，未整包采用。运行镜像、掉电重启与实际卸力待验。旧清单只覆盖本轮 20 个草图文件中的 4 个。旧版回包、源码或批次不符均被拒绝。指纹不能证明运行镜像逐字节相同，停止通知也不能证明实际卸力。"],
  ["新版诊断需要多核对哪些路径",s=>{
    const {w,txt,line,ink,muted,blue,orange}=s;
    s.height(411);
    txt(0,15,"八版均需核对 100 份原件",ink,"start",11,600);
    const x=n=>4+(w-10)*n/48;
    [["旧版",24,82],["M2G2",31,96],["M2D1",33,100],["M2R1",35,104],["M2Q1",41,116],["M2X1",44,122],["M2J1",46,126],["M2J2",48,130]].forEach(([label,n,count],i)=>{
      const y=39+31*i;
      txt(0,y,label+" · "+n+" 条空缺",ink,"start",11,600);
      txt(w,y,"恢复 "+count+" 组",muted,"end",11);
      line(x(0),y+14,x(24),y+14,blue,7);
      if(n>24)line(x(24),y+14,x(n),y+14,orange,7);
    });
    txt(0,295,"M2J2 本机预检 · 148 处改错均检出",ink,"start",11,600);
    txt(0,319,"安装记录 · 7 份完整，3 份仅有文件名",muted,"start",11);
    line(0,336,w,336,s.rule);
    txt(0,358,"同批打包文件 · 本机模拟读回",ink,"start",11,600);
    txt(0,381,"正常 121 页，缺帧 124 页",blue,"start",11);
    txt(0,402,"换启动或二次读取不一致，均无回执",orange,"start",11);
  },"三项本机检查各跑一轮，串行 37.84 秒，并行 20.13 秒。同批 M2J2 两份模拟回执由独立进程重读。移除首次拒发模块后，演练拦下从开发目录加载的尝试。未连接设备。蓝色为旧版预期不存在的路径，橙色为新增路径。恢复次数来自本机临时目录中断演练。M2R1 逐项检出 135 处变化。M2X1 检出 144 处变化，M2J1 检出 146 处，M2J2 再增加首次拒发计时头文件与读取模块。M2X1 比 M2Q1 多核对两个读取模块和一个头文件。本机两种检查方式都能识别重复归属、大小和摘要冲突。7 份来自桥接原包，3 份为模拟应用记录。旧备份允许继承系统包，10 个模块的现场版本仍未知。"],
  ["外设再次无读数",s=>m2Comparison(s,"状态缓存 · 电压有效路数",[["上次恢复后", "15 / 15", 1], ["本次预检", "0 / 15", 0]],"IMU 无效 · 已停止预检"),
    "真机只读。原应用序号 8,268,101 的反馈年龄为 8.32 ms，位置掩码 0，电压空表，IMU 无效。应用报告 shadow、未使能、位置写入 0。已按约定停止并移除临时转发。状态包可读并不能证明外设正常。空表不能按零伏处理。本次尚未核对文件和 Router。"],
  ["启动后发生了什么",s=>m2Comparison(s,"舵机读取 · 两次缓存之间",[["完整", "0 轮", 0], ["未收齐", "200 轮", 1]],"另一个状态窗口内 IMU 序号未变"),
    "真机故障缓存。启动自检 15 路回包，8.0–8.2 V，扭矩使能均为 0。首个异常窗 3302167。两份回包缓存间新增 200 轮未收齐，完整总数均为 3302472。两次主状态间序号增加 256，指令回显增加 128，缺号和重连计数未增，IMU 序号不变，初始化尝试与错误各增 1。外设曾在启动时响应。首个异常后还有完整轮次。两个窗口边界不同，不能确定中断时刻和原因。供电经过不确定。"],
  ["首次异常之后",s=>m2Comparison(s,"连续未收齐的窗口下界",[["末次往前", "≥336 窗", 0.020659124446630595], ["全程最长", "≥16,264 窗", 1]],"位置未知 · 不能换算为实测中断秒数"),
    "实测缓存离线推算。按归档固件语义、同次启动且计数未回绕，首次异常窗 3302167 后仍有 306 个完整窗。累计 4,992,918 个不完整窗最多分成 307 段，至少一段连续 16,264 窗未收齐。末段至少 336 窗未收齐。IMU 初始化 24,712 次，按重试逻辑至少 24,708 次失败。首次异常之后仍有完整回包。未收齐不代表每路均无响应。IMU 时间戳会回绕，无法判定两类故障先后，也不能确认供电原因。"],
  ["扩展板未上电",s=>{
    const {w,txt,box,line,ink,muted,blue,orange,small}=s;
    const size=small?11:13;
    s.height(215);
    const label=(x,y,t,c)=>txt(x,y,t,c,"middle",size,600);
    const tile=(x,y,width,t,c)=>{
      box(x,y,width,29,c,5,.10);
      label(x+width/2,y+19,t,c);
    };
    label(w/2,15,"两版扩展板的共同供电路径",ink);
    const mid=w/2,q=w/4;
    tile(3,28,mid-6,"机身供电 · D4",ink);
    tile(mid+3,28,mid-6,"5 V · D3",ink);
    line(mid-3,42,mid+3,42,muted,1);
    line(3*q,57,3*q,76,muted,1.5);
    tile(mid+3,76,mid-6,"稳压至 3.3 V",orange);
    label(q,87,"灯亮不能确认",muted);
    label(q,102,"3.3 V 是否正常",muted);
    line(3*q,105,3*q,143,orange,1.5);
    line(q,124,3*q,124,orange,1.5);
    line(q,124,q,143,orange,1.5);
    tile(3,143,mid-6,"IMU 及上拉",blue);
    tile(mid+3,143,mid-6,"舵机信号收发器",blue);
    txt(mid,196,"原理图简化 · 未测电压 · 舵机动力另供",muted,"middle",size);
  },
    "真机预检与图纸复核。两次主状态编号相差 179,427。用户确认期间一直接电、没有操作，随后明确扩展板未上电。17:00 预检为卸力观察，位置写入 0，电压表空、位置掩码 0、IMU 无效，已停止并清除转发。OBSBOT 局部画面中 D3、D4 均未见亮起，板上缘另有绿光。两版图纸中 IMU 和舵机收发器共用 3.3 V。D3、D4 分别指示 5 V 和机身供电支路，均不能直接证明 3.3 V 正常。外设未供电能解释当前现象，不能倒推出最早断电时刻。"],
  ["恢复供电后",s=>m2Comparison(s,"恢复供电前后 · D3、D4",[["未上电", "0 / 2 亮", 0], ["恢复供电", "2 / 2 亮", 1]],"OBSBOT 局部观察 · 非电测"),
    "用户操作与相机观察。用户自行恢复扩展板供电并确认支撑、卸力。摄像头确认两盏灯均亮。第一次复查时 ADB 未取得设备身份，已停止，未建立转发。控制器相机回归另用合成序列，检出 100 ms 间隙。主板 USB 数据连接与扩展板供电需分开确认。两灯亮不能代替 15 路读数。"],
  ["接回 USB 后",s=>m2Comparison(s,"恢复供电后 · 15 路电压分布",[["8.1 V", "12 路", 0.8], ["8.2 V", "3 路", 0.2]],"17:11 · 卸力 · IMU 有效 · 无报警"),
    "原程序单次只读实测。用户确认曾移动数据线，重新接回原主板和 Mac 后单独授权复核。主状态年龄 1.932 ms，电压缓存年龄 60.297 ms，15 路位置均有效，IMU 正常，报警空，位置写入为 0。主状态编号由前次 8,447,528 变为 15,909。结束移除转发。恢复供电且接回 USB 后单次预检正常。不能假设跨次启动连续，也不能把恢复单独归因于某个开关。未验证持续稳定或带载余量。"],
  ["检查失败如何定位",s=>m2Comparison(s,"没有安装归属时仍核对文件",[["应用工具", "3 份", 0.42857142857142855], ["Router 桥接库", "7 份", 1]],"只核对固定路径 · 无归属仍阻断"),
    "离线预检回归。现场只记录到通用异常。更新后的读端分别记下前后两次 Router 检查失败的阶段，区分服务、包、参数与进程变化。对两项安装归属均无命中的情形，额外区分文件匹配、不同、缺失和路径不可核实。相关 80 项回归通过。不输出未识别的原始错误文本。不因文件匹配而认可加载版本。现场旧记录无法追溯更细原因。"],
  ["退出码能证明安全吗",s=>m2Comparison(s,"显式停止后误发成功回执的故障数",[["原测试基线", "0 / 10", 0], ["0.13.1 对照", "0 / 10", 0]],"正常场景均收齐 104 页 · 未测实物退出"),
    "双框架离线对照。旧备份的容器模板标注 0.13.1，虚拟环境继承系统包。对照 Arduino 95c43a8 与 bricks/0.13.1。触发 StopIteration 时，进程分别退出 143 和 0。发送 SIGTERM 时均退出 143。两种情况均只调用一次停止，只有后一版执行外层清理。单独测试显式停止，两版各 11 例，正常均有回执，10 个故障均未生成成功回执。分层检查在合成目录中识别出两份不同源码。退出码或收齐页面都不能证明安全停机。模板、文件和安装归属也不能证明实机加载版本。"],
  ["旧预检还缺哪些文件",s=>m2Comparison(s,"上次真机记录覆盖范围",[["原文件", "104 / 104", 1], ["应为空的路径", "48 / 54", 0.8888888888888888]],"新增 4 份主机脚本和 2 份固件头文件待查"),
    "存档复核与本机恢复演练。合并诊断和轻量查询后，本机逐一改动 104 份原件、占用 54 处应为空的路径，158 处差异均被发现。72 个文件分步更新，2701 组内存恢复和 144 组临时目录中断恢复均还原原件。回查 17:11 记录，100 份原件和另查的 4 份后台脚本有对应摘要，旧清单只检查了 48 处空缺。已有记录无法证明新增 6 处路径为空，也不能判断当前实际加载版本。旧预检中 Router 错误原因仍未知。本机恢复没有模拟设备断电、启动与物理卸力。"],
  ["六处空缺核对了吗",s=>m2Comparison(s,"合并清单 · 前后两次均符合",[["原件摘要", "104 / 104", 1], ["应为空的路径", "54 / 54", 1]],"15 路 7.8–7.9 V · 卸力快照"),
    "真机单次只读。18:18 原程序卸力空闲。第 416636 帧位置齐全，IMU 正常，无舵机报警。电压缓存约 323 毫秒前更新，23、33 号为 7.8 V，其余 13 路为 7.9 V。原件和空缺前后两次均符合合并清单，补齐上次漏查的六处。全程约 2.23 秒，临时转发已清理。17:11 和本次是两份快照，不能说明持续供电或带载余量。清单一致仅说明这次核对时原件符合预期。"],
  ["现在最低一路是多少",s=>m2Comparison(s,"逐路缓存 · 共 15 路",[["7.6 V", "11 路", 0.7333333333333333], ["7.7 V", "4 路", 0.26666666666666666]],"卸力时最低 7.6 V · 未验证带载余量"),
    "19:45 真机卸力快照。健康缓存序号 939916，主反馈年龄 1.81 毫秒，电压缓存年龄 100.61 毫秒。15 路掩码齐全，无报警，IMU 有效，未使能、零指令，舵机写计数为零。随后只读核对 Router，0.76 秒内确认已移除临时转发。最低一路从 18:18 快照的 7.8 V 到本次的 7.6 V。两次快照不能推算持续放电速度或剩余运行时间。未复核历史故障、部署文件或带载电压。"]
]);
