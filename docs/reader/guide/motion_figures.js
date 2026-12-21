// Schematic silhouettes only. Contact states are hypotheses, never load estimates.
{
  function glyph(s,transform){
    const place=el=>el.setAttribute("transform",transform);
    return {
      outline:(d,c,fill="none",width=1.5,dash="")=>place(s.path(d,c,fill,width,dash)),
      pin:(x,y,r,c)=>place(s.dot(x,y,r,c))
    };
  }

  // The duck faces the top of the page. The right foot is the example swing foot.
  function feet(s,x,y,scale,phase){
    for(const side of [-1,1]){
      const raised=side===1 && phase===1;
      const offset=side===1 ? 10-phase*15 : 10;
      const c=raised?s.orange:s.blue;
      const {outline,pin}=glyph(s,"translate("+x+" "+y+") scale("+scale+") translate("+(side*20)+" "+offset+")");
      outline("M-12-15 Q-12-24 -4-24 H4 Q12-24 12-15 V16 Q12 23 5 23 H-5 Q-12 23 -12 16Z",
        c,raised?"none":"#e7f1ff",1.7,raised?"4 3":"");
      if(raised){
        outline("M0 12V-13 M-5-7L0-13 5-7",c,"none",2);
      }else{
        outline("M-7-16H7 M-8-11H8 M-7 16H7",c,"none",1);
        pin(0,4,5,c);pin(0,4,2.4,"white");
      }
    }
  }

  register("5.1","迈出一步时，哪只脚在支撑？","动作示意 · 2026-12-20",[
    ["支撑变化",s=>{
      const {w,small,ink,muted,blue,orange,txt,arrow,line,height}=s;
      height(229);
      txt(1,13,"动作顺序",muted,"start",12);
      arrow(60,13,w-61,13,muted);
      txt(w-1,13,"足底俯视",muted,"end",12);
      const step=w/3,scale=Math.min(1.33,(step-20)/68);
      for(let i=0;i<3;i++){
        const x=(i+.5)*step;
        txt(x,45,["双脚站立","抬起右脚","右脚落地"][i],ink,"middle",small?12:14,600);
        feet(s,x,116,scale,i);
        txt(x,181,["移重前","左脚支撑","重新站稳"][i],i===1?orange:muted);
      }
      for(const x of [step,step*2])line(x,40,x,188);
      line(w/2-97,214,w/2-77,214,blue,2);
      txt(w/2-70,214,"着地",ink,"start",12);
      line(w/2+25,214,w/2+45,214,orange,2,"4 3");
      txt(w/2+52,214,"离地",ink,"start",12);
    },"以右脚迈步为例。按地面条件检查移重、打滑和落脚。图中接触状态仅作示意，真机尚未独立测量足底载荷。"],
    ["中途停步",s=>{
      const {w,small,ink,muted,orange,txt,arrow,line,height}=s;
      height(226);
      for(let i=0;i<2;i++){
        const x=w*(i ? .75 : .25);
        txt(x,17,i?"单脚支撑时叫停":"双脚着地时叫停",ink,"middle",small?12:14,600);
        feet(s,x,77,Math.min(1.35,w/196),i);
        txt(x,146,i?"还要确认落脚":"核对双脚支撑",i?orange:muted);
        line(x,163,x,174,muted);
        line(x,174,w/2,174,muted);
      }
      arrow(w/2,174,w/2,193,muted);
      txt(w/2,213,"确认双脚站稳后，再接受新动作",ink,"middle",small?12:14,600);
    },"停步能力待验证。需要分别检查停止距离、滑移和旧指令是否会让鸭子重新起步。"]
  ]);

  // Local origin is on the floor under the seated hip. Rotate the same joint
  // sketch onto its back to show why the standing entry cannot be reused.
  function duck(s,x,floor,k,supine){
    const {ink,muted}=s, shell="#eef3f7",bill="#ffc44a";
    const shift=supine ? "translate("+(x+63*k)+" "+(floor-35*k)+") scale("+k+") rotate(-90)"
                       : "translate("+(x-10*k)+" "+floor+") scale("+k+")";
    const {outline,pin}=glyph(s,shift);
    const pivot=(u,v)=>{pin(u,v,5.5,ink);pin(u,v,3.6,"white");pin(u,v,1.6,muted)};
    // Neck linkage, trunk and folded leg.
    outline("M-7-52L3-84 16-80 6-48Z",ink,muted);
    outline("M-35-47Q-35-57-25-57H7Q17-57 17-47V-23Q17-13 6-13H-25Q-35-13-35-23Z",ink,shell);
    outline("M-27-47H-15 M-27-42H-15 M-27-37H-15",muted);
    outline("M-6-26L30-39Q40-40 41-33Q42-27 36-23L20-7H7L20-24L-3-14Z",ink,"#dae4ec");
    outline("M-1-20L34-32 14-8",muted);
    outline("M0-8Q0-13 6-13H23L30-7H46Q53-7 53-2V0H0Z",ink,bill);
    pivot(-1,-20);pivot(34,-32);pivot(14,-8);pivot(0,-53);
    // Domed head with camera and the two halves of the bill.
    outline("M-15-94Q-15-125 9-125Q33-125 34-99L34-92Q34-79 17-79H1Q-15-79-15-94Z",ink,shell);
    outline("M10-98H48Q55-98 55-93Q55-85 45-85H19Q10-85 10-91Z",ink,bill);
    outline("M11-92H54",ink);
    pin(18,-109,4.7,ink);pin(19,-110,1.5,"white");
    pin(-6,-91,2.3,muted);
  }

  register("5.2","为什么仰卧不能直接起立？","姿态示意与模型仿真 · 2026-12-21",[
    ["起点对照",s=>{
      const {w,small,ink,muted,blue,red,txt,line,height}=s;
      const k=Math.min(1.24,(w/2-14)/128),floor=45+125*k;
      height(Math.ceil(floor+72));
      line(w/2,8,w/2,floor+57);
      for(let i=0;i<2;i++){
        const x=w*(i ? .75 : .25),c=i?red:blue,half=Math.min(w/4-6,110);
        txt(x,17,i?"仰卧":"自然低坐",ink,"middle",small?13:15,600);
        duck(s,x,floor,k,i===1);
        line(x-half,floor+1,x+half,floor+1,muted);
        line(x+(i?16:-9)*k,floor+1,x+(i?40:42)*k,floor+1,c,3);
        txt(x,floor+25,i?"起立入口不适用":"可检查起立条件",c,"middle",small?12:14,600);
        txt(x,floor+48,i?"支撑转换待验证":"移重与平脚检查",muted,"middle",small?12:13);
      }
    },"侧视示意。已有起坐记录从合格低坐姿开始。仰卧时接触位置改变，支撑转换和中止条件都待验证。"],
  ["翻身权重",s=>m2Comparison(s,"固定 M2 准备流程 · 整轮通过",[["归档权重", "8 / 8", 1], ["新版权重", "6 / 8", 0.75]],"新组两次超时均为屈腿侧卧"),
    "MuJoCo 仿真。同起点、指令延迟 6 ms、即时反馈，只替换 getup。含准备和对齐的归档组通过 8/8，新组 6/8，左右屈腿侧卧超时。默认准备对照均为 0/8。另以 22 对合成观测比较 sitstand，坐和站首拍目标最大差 56.45°、54.71°。只测权重，沿用原滤波。首拍目标未经下游限幅，不能视作实际运动。"]
  ]);
}
