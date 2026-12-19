// 4.1  diag01 frames 5119–5185. Per-channel normalised power, rounded
// to 0.01 percentage points. Mean removed, Hann window, 67 samples.
register("4.1","头部慢摆和机身振动在同一个频段吗？","真机片段 · diag01 第 5119–5185 帧 · 2026-12-18",[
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
  },"两组频谱各自归一化，只比较频率分布。两处主峰不同，不能凭这一段把高频信号归因于 32 号关节。"],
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
  },"20 Hz 是分段统计的界线。100 Hz 采样仍可能发生混叠，需用独立运动与接触观测核对。"]
]);

// 6.1  Only the five groups with at least one accepted cycle in docs/m2/cycles.csv.
register("6.1","累计 7 轮通过，为什么连续最好只有 2 轮？","真机验收 · 充电后 13 组中有通过轮的 5 组 · 2026-12-18",[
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
  ["单轮条件",s=>{
    s.height(197);
    s.txt(0,22,"单轮需逐项核对",s.ink,"start",14,600);
    stages(s,[["起立","入口合格",s.blue],["站稳","连续 10 秒",s.blue],["回坐","受控下降",s.blue],["卸力","坐稳复核",s.blue]],87);
    s.box(0,144,s.w,35,s.orange);
    s.txt(s.w/2,161,"全程核对足底支撑与外部辅助",s.orange,"middle",s.small?12:14,500);
  },"同一版本连续通过 5 轮才满足目标。板端完成数不能替代逐轮验收。"]
]);

register("7.1","两套机身都有 15 路，控制指令走哪条路？","部署方案 · 两条路径均待实机核对 · 2026-12-09",[
  ["部署路径",s=>{
    const {w,txt,line,blue,orange,muted}=s;
    s.height(255);
    txt(0,20,"沿用 XGO 机身",s.ink,"start",14,600);
    stages(s,[["RK3566","限时请求",blue],["UNO Q","本地控制",blue],["XGO","15 路",orange]],83);
    line(0,129,w,129);
    txt(0,151,"完整 Pollen 参考机身",s.ink,"start",14,600);
    stages(s,[["RK3566","运动服务",blue],["UART","1 Mbps",blue],["XL330","15 路",orange]],212);
  },"上层任务可共用。机身、驱动和总线不同，接入前需核对编号、方向、零位和独立停机。"],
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
  },"这是功能分组，不代表物理总线编号。XGO 和 Pollen 的关节映射必须分别验证。"]
]);

register("7.2","充好电后，最低一路离门槛还有多远？","真机卸力 · 每次检查 15 路 · 2026-12-19",[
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
  },"横线连接同一次检查的最低与最高读数。再充电后两次最低均为 8.0 V，比项目门槛高 0.5 V。卸力读数不能预测带载压降。"]
]);
