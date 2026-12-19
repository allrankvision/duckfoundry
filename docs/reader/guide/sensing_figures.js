{
  // 8.1 · docs/project-progress.md, M3 synthetic endpoint pairs.
  // Side view only. The reported lateral component comes from the ground plane.
  function projection(s, shifted){
    const {w,small,ink,muted,rule,blue,green,txt,line,box,dot,path,arrow,height}=s;
    height(221);
    const lens=w*.12+18, start=shifted?w*.41:w*.59, end=shifted?w*.72:start;
    const floor=w*.18+7, ground=142, top=shifted?43:31, base=91;
    const f=small?11:13;
    // Rays connect the same camera to markers with different heights.
    for(const [x,y] of [[start,base],[end,top],[floor,ground]]){
      line(lens,53,x,y,rule,1.4);
    }
    box(lens-34,43,23,20,ink,4,1);
    path("M"+(lens-11)+" 49l10 -5v18l-10 -5Z",ink,ink);
    dot(lens-28,49,2,"white");
    txt(lens-17,26,"固定相机",muted,"middle",f);
    line(6,ground,w-6,ground,muted,1.4);
    box(floor-12,ground-3,24,6,ink,1,1);
    box(floor-5,ground-2,10,4,"white",0,1);
    txt(floor,162,small?"地面 1 号":"地面标记 1",muted,"middle",f);
    const marker=(x,y,c)=>{
      box(x-9,y-9,18,18,c,2,1);
      box(x-5,y-5,10,10,"white",0,1);
      box(x-3,y-3,6,6,c,0,1);
      box(x,y,3,3,"white",0,1);
    };
    line(end,(shifted?top:base)+10,end,ground,blue,1.4,"4 4");
    if(shifted)line(start,base+10,start,ground,muted,1.4,"4 4");
    marker(start,base,ink);
    marker(end,top,blue);
    txt(start,base-23,"起点",ink,"middle",f);
    txt(end,top-21,"终点",blue,"middle",f);
    const dim=end+16;
    arrow(dim,base,dim,top,blue);
    txt(dim+6,(top+base)/2,shifted?"+4 cm":"+5 cm",blue,"start",f,600);
    if(shifted){
      line(start+12,base,dim,base,muted,1,"3 4");
      dot(start,ground,4,ink);
      arrow(start+6,ground,end-7,ground,green);
      txt((start+end)/2,ground-15,"前移 20 cm",green,"middle",f,600);
    }
    dot(end,ground,4.5,green);
    txt((start+end)/2,162,shifted?"另向右 6 cm":"地面投影重合",green,"middle",f,500);
    box(0,181,w,36,green);
    txt(w/2,199,shifted?"测得前移 20.05 cm，右移 6.05 cm":"测得前移 0.00 cm，左移 0.00 cm",
      ink,"middle",small?12:14,600);
  }
  register("8.1","躯干标记在地面上移动了多少？","M3 合成图像 · 侧视示意 · 2026-12-09",[
    ["原地升高",s=>projection(s,false),"躯干 0 号标记在画面中上移。用地面 1 号标记作基准，两次投影落在同一点。"],
    ["平移并升高",s=>projection(s,true),"侧视图只画前移和升高，右移量在地面上另计。终点标记被遮挡时，程序返回「证据不足」。"]
  ]);

  // 9.1 · docs/development.md, two input frames from the same simulation test.
  // Draw a schematic of the view, without embedding the private image files.
  function views(s){
    const {w,small,ink,muted,blue,orange,txt,line,box,dot,path,height}=s;
    height(242);
    const h=160,d=h*9/16,y=36;
    for(const hidden of [false,true]){
      const cx=w*(hidden ? .72 : .28),x=cx-d/2;
      txt(cx,15,hidden?"球被遮挡":"球可见",ink,"middle",small?12:14,500);
      box(x,y,d,h,"#54799b",5,1);
      box(x,y+17,d,125,"#66717a",0,1);
      box(x,y+142,d,18,"#425b73",4,1);
      line(x,y+142,x+d,y+142,"#425b73",1.2);
      if(!hidden){
        dot(cx,y+104,12,"#8723aa");
        dot(cx,y+102,10.2,"#b134cf");
        dot(cx-2,y+98,3.2,"#de8cea");
      }
      for(const dx of [-1,1])for(const dy of [-1,1]){
        const a=cx+dx*(d/2-6),b=y+h/2+dy*(h/2-6);
        path("M"+(a-dx*8)+" "+b+"H"+a+"v"+(-dy*8),"white","none",1.3);
      }
      txt(cx,218,hidden?"「看不清」":"紫色球在中央偏下",hidden?orange:blue,"middle",small?12:14,600);
    }
    if(!small)txt(w/2,116,"球在哪边？",muted);
  }
  function durations(s){
    const {w,small,muted,ink,rule,blue,txt,line,box,dot,height}=s;
    height(209);
    const start=small?54:92,scale=(w-start-16)/6.4,x=t=>start+t*scale;
    txt(0,15,"进程总耗时（秒）",muted,"start",12);
    for(const t of [0,2,4,6]){
      line(x(t),48,x(t),190,rule,1,"3 4");
      txt(x(t),34,String(t),muted,"middle",12);
    }
    for(const [y,label,t] of [[91,"球可见",2.23],[167,"球被挡",6.03]]){
      txt(0,y,label,ink,"start");
      box(start,y-5,x(t)-start,10,blue,4,.22);
      dot(x(t),y,5,blue);
      txt(x(t),y-22,"约 "+t+" 秒",ink,t>5?"end":"middle",small?12:14,500);
    }
  }
  register("9.1","提问时的画面能支持什么回答？","电脑仿真 · 两帧示意 · 2026-12-04",[
    ["画面与回答",views,"同问「球在哪边？」。每次固定提问时的一帧，遮挡时保留不确定性。"],
    ["两次耗时",durations,"推理在运动控制锁外执行。两次进程计时包含推理以外的开销，不能据此判断遮挡会让回答变慢。"]
  ]);
}
