// Loaded inside the offline guide. One registration per stable project item.
const figures=new Map();
function register(number,title,source,panels){
  figures.set(number,{title,source,panels});
}

function diagram(svg){
  const ink="#17342e",muted="#536962",rule="#d8e4e0",blue="#1965bc",
        orange="#ad570c",red="#ba3831",green="#087359";
  const w=Math.floor(svg.clientWidth),small=w<510;
  const put=(tag,attrs)=>{
    const element=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [key,value] of Object.entries(attrs))element.setAttribute(key,value);
    svg.appendChild(element);
    return element;
  };
  const height=h=>{
    svg.setAttribute("height",h);
    svg.setAttribute("viewBox","0 0 "+w+" "+h);
  };
  const txt=(x,y,str,color=ink,anchor="middle",size=small?12:14,weight=400)=>{
    const t=put("text",{x,y:y+size*.34,"font-size":size,"font-weight":weight,"text-anchor":anchor,fill:color});
    t.textContent=str;
    return t;
  };
  const line=(x1,y1,x2,y2,c=rule,width=1,dash="")=>put("line",{x1,y1,x2,y2,stroke:c,
    "stroke-width":width,"stroke-dasharray":dash||"none","stroke-linecap":"round"});
  const box=(x,y,width,h,c=blue,rx=6,opacity=.09)=>put("rect",{x,y,width,height:h,rx,fill:c,"fill-opacity":opacity});
  const dot=(x,y,r,c=blue)=>put("circle",{cx:x,cy:y,r,fill:c});
  const path=(d,stroke=ink,fill="none",width=1.6,dash="")=>put("path",{d,stroke,fill,
    "stroke-width":width,"stroke-linejoin":"round","stroke-linecap":"round","stroke-dasharray":dash||"none"});
  function arrow(x1,y1,x2,y2,c=muted,dash=""){
    const a=Math.atan2(y2-y1,x2-x1),dx=Math.cos(a),dy=Math.sin(a);
    line(x1,y1,x2,y2,c,1.7,dash);
    return path("M"+(x2-6*dx+3.5*dy)+" "+(y2-6*dy-3.5*dx)+"L"+x2+" "+y2+"L"+
                (x2-6*dx-3.5*dy)+" "+(y2-6*dy+3.5*dx),c);
  }
  return {w,small,ink,muted,rule,blue,orange,red,green,txt,line,box,dot,path,arrow,height};
}

// An ordered flow has no metric spacing. Labels stay horizontal on small screens.
function stages(s,steps,y){
  const {w,small,txt,dot,arrow,rule}=s;
  const span=w/steps.length;
  steps.forEach(([name,detail,c],i)=>{
    const x=(i+.5)*span;
    if(i)arrow(x-span+11,y,x-11,y,c);
    dot(x,y,7,c);
    txt(x,y-24,name,c,"middle",small?12:14,600);
    txt(x,y+23,detail,s.muted,"middle",small?11:13);
  });
}

function initFigures(){
  const all=$("show-figures"),entries=[];
  const visible=()=>entries.filter(o=>!o.row.hidden);
  function update(){
    const list=visible();
    all.hidden=list.length===0;
    all.textContent=list.every(e=>e.row.open && !e.panel.hidden)?"收起图解":"展开图解";
  }
  for(const row of document.querySelectorAll(".base[data-number]")){
    const number=row.dataset.number,config=figures.get(number);
    if(!config)continue;
    const {title,source,panels}=config;
    const fig=node("figure","","guide-figure"),toggle=node("button","","fig-toggle");
    const panel=node("div","","fig-panel"),origin=node("p",source,"fig-origin");
    fig.id="fig-"+number;
    toggle.type="button";
    toggle.append(node("span","图解","fig-key"),node("span",title,"fig-title"));
    panel.id=fig.id+"-body";
    panel.hidden=true;
    toggle.setAttribute("aria-controls",panel.id);
    toggle.setAttribute("aria-expanded","false");
    const choices=node("div","","choices"),caption=node("figcaption","","fig-caption");
    choices.setAttribute("role","group");choices.setAttribute("aria-label",title);
    caption.setAttribute("aria-live","polite");
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("class","diagram");
    svg.setAttribute("role","img");
    let current=0,lastWidth=0;
    function render(){
      const width=svg.clientWidth;
      if(panel.hidden || !row.open || !width || lastWidth===width)return;
      const [label,drawPanel,description]=panels[current];
      svg.replaceChildren();
      drawPanel(diagram(svg));
      const summary=Array.from(svg.querySelectorAll("text"),n=>n.textContent).join(" · ");
      svg.setAttribute("aria-label",title+" · "+label+"。"+summary);
      caption.textContent=description;
      lastWidth=width;
    }
    if(panels.length>1)panels.forEach(([label],i)=>{
      const b=node("button",label);
      b.type="button";b.setAttribute("aria-pressed",String(i===0));
      b.onclick=()=>{
        current=i;
        for(const sibling of choices.children)sibling.setAttribute("aria-pressed",String(sibling===b));
        discuss.href="#discuss-"+number+"-"+(current+1);
        lastWidth=0;render();
      };
      choices.append(b);
    });
    const discuss=node("a","围绕这张图讨论 →");
    discuss.hidden=row.dataset.state==="已解决";
    discuss.href="#discuss-"+number+"-1";
    panel.append(origin,choices,svg,caption,discuss);
    fig.append(toggle,panel);
    row.querySelector("dl").after(fig);
    function open(show){
      if(show)row.open=true;
      toggle.setAttribute("aria-expanded",String(show));
      panel.hidden=!show;
      if(show)render();
    }
    toggle.onclick=()=>{open(panel.hidden);update()};
    row.addEventListener("toggle",()=>{render();update()});
    if(typeof ResizeObserver==="function")new ResizeObserver(render).observe(panel);
    else window.addEventListener("resize",render);
    entries.push({row,fig,panel,open});
  }
  all.onclick=()=>{
    const list=visible(),show=list.some(e=>!e.row.open || e.panel.hidden);
    for(const e of list)e.open(show);
    update();
  };
  for(const button of filters)button.addEventListener("click",update);
  function locate(){
    if(["#figures-open","#figures-checking"].includes(location.hash)){
      const state=location.hash==="#figures-open"?"未解决":"验证中";
      filters.find(b=>b.dataset.filter===state).click();
      for(const e of visible())e.open(true);
      document.querySelector(".filters").scrollIntoView();
    }else{
      const entry=entries.find(e=>"#"+e.fig.id===location.hash);
      if(entry){
        entry.open(true);
        entry.fig.scrollIntoView({block:"start"});
      }
    }
    update();
  }
  window.addEventListener("hashchange",locate);
  locate();
}
