"use strict";
const $=id=>document.getElementById(id);
// The loopback server lists document paths without fragments. Select the
// legacy export view in the browser so it stays open instead of redirecting.
$("m2-backup").hash="backup";
// M2 exports and local drafts retain their stable item and comment identities.
const legacyKey="microduck-m2.guide.draft-01", storageKey="duckfoundry.design-guide.v1";
const types=["猜测","反例","建议","疑问","随想","现场观察"];
const states=["未解决","验证中","已解决"], colors=["bad","open","ok"];
const cards=Array.from(document.querySelectorAll("article"));
const categories=new Set(cards.map(c=>c.dataset.no));
const question=no=>$("q"+no).querySelector("h2").textContent;
const category=c=>c.querySelector(".section").textContent.trim();
const filters=Array.from(document.querySelectorAll("[data-filter]"));
const resultLabel=status=>({"未解决":"下一步","验证中":"验证进展","已解决":"结果与证据"})[status];
let notes=[],items=[],experiments=[],selected,editing=null,active="",timer;
function flash(text){
  $("notice").textContent=text;
  clearTimeout(timer);
  timer=setTimeout(()=>$("notice").textContent="",3800);
}
// A display number is an address in this copy. Comments always use the stable item ID.
const baseRows=Array.from(document.querySelectorAll(".base"));
const builtins=new Map(baseRows.map(r=>[r.dataset.id,r.dataset.number]));
const newId=()=>Array.from(crypto.getRandomValues(new Uint32Array(4)),n=>n.toString(16).padStart(8,"0")).join("");
const validId=v=>typeof v==="string" && /^[a-zA-Z0-9_-]{1,80}$/.test(v);
const validTime=v=>typeof v==="string" && v.length<=28 && new Date(v).toISOString()===v;
const validNumber=v=>typeof v==="string" && /^[1-9][0-9]*[.][1-9][0-9]{0,8}$/.test(v) && categories.has(parentNo(v));
const suffix=v=>Number(v.split(".")[1]);
const parentNo=v=>v.split(".")[0].padStart(2,"0");
let issued=new Map(),commentTarget=null,followParent=null,moving=null;
function allocate(entries,registry){
  const assigned=new Map(registry);
  const used=new Set([...builtins.values(),...assigned.values()]);
  const high={};
  for(const num of used)high[parentNo(num)]=Math.max(high[parentNo(num)]||0,suffix(num));
  // First reserve all free incoming numbers, then handle collisions and legacy entries.
  for(const n of entries){
    const existing=assigned.get(n.id);
    if(existing && parentNo(existing)!==n.no)throw Error("wrong category");
    if(!existing && n.number && !used.has(n.number)){
      assigned.set(n.id,n.number);
      used.add(n.number);
      high[n.no]=Math.max(high[n.no]||0,suffix(n.number));
    }
  }
  for(const n of entries){
    if(!assigned.has(n.id)){
      const next=Number(n.no)+"."+(++high[n.no]);
      if(!validNumber(next))throw Error("number limit");
      assigned.set(n.id,next);
    }
  }
  return {issued:assigned,items:entries.map(n=>({...n,number:assigned.get(n.id)}))};
}
function figureRef(n){
  if(typeof n.figure!=="string" || n.figure.length>120)return null;
  const match=/^(未解决|验证中) (\d+\.\d+) · ([^·\x00-\x1f\x7f]{1,48}) · (\d{4}-\d\d-\d\d) · 讨论稿 (\d{1,8})$/.exec(n.figure);
  return match && builtins.get(n.itemId)===match[2] && validDay(match[4])?match:null;
}
function decode(raw,local=false){
  let data=JSON.parse(raw);
  // A single handoff is usable as a portable draft, never as proof of receipt.
  if(!local && data?.format==="duckfoundry.feedback.v1"){
    const {format,id,...n}=data;
    if(!/^F-[0-9a-f]{16}$/.test(id) || typeof id!=="string" ||
        Object.keys(n).some(k=>!["no","itemId","kind","author","at","idea","check","parentId","figure"].includes(k)))
      throw Error("invalid handoff");
    data={guide:storageKey,notes:[{...n,feedbackId:id}]};
  }
  if(!data || ![storageKey,legacyKey].includes(data.guide) || !Array.isArray(data.notes))throw Error();
  if(data.items===undefined)data.items=[];
  if(data.experiments===undefined)data.experiments=[];
  if(!Array.isArray(data.items) || !Array.isArray(data.experiments) ||
     data.notes.length+data.items.length+data.experiments.length>1000)throw Error();
  const str=(v,n)=>typeof v==="string" && v.length<=n;
  const valid=n=>n && categories.has(n.no) && str(n.author,36) && validTime(n.at);
  const ids=new Map(Array.from(builtins,([id,num])=>[id,parentNo(num)]));
  const entries=data.items.map(n=>{
    if(!valid(n) || !validId(n.id) || ids.has(n.id) || n.id.startsWith("core-") ||
       (n.scope!==undefined && !str(n.scope,32)) || !states.includes(n.status) || !str(n.title,96) || !n.title.trim() ||
       ![n.problem,n.solution,n.result].every(x=>str(x,1200)) ||
       (n.number!==undefined && (!validNumber(n.number) || parentNo(n.number)!==n.no)))throw Error();
    ids.set(n.id,n.no);
    return {id:n.id,no:n.no,status:n.status,title:n.title,scope:n.scope??"",problem:n.problem,solution:n.solution,
      result:n.result,author:n.author,at:n.at,number:n.number};
  });
  const comments=data.notes.map(n=>{
    if(!valid(n) || (n.figure!==undefined && !figureRef(n)) || !types.includes(n.kind) || !str(n.idea,1200) || !n.idea.trim() || !str(n.check,500) ||
       (n.parentId!==undefined && (typeof n.parentId!=="string" || !/^F-[0-9a-f]{16}$/.test(n.parentId))) ||
       (n.itemId!=null && ids.get(n.itemId)!==n.no &&
         !((n.parentId || n.feedbackId) && validId(n.itemId) && !n.itemId.startsWith("core-") && !ids.has(n.itemId))) ||
       (n.feedbackId!==undefined && (typeof n.feedbackId!=="string" || !/^F-[0-9a-f]{16}$/.test(n.feedbackId))) ||
       (n.commentId!==undefined && !validId(n.commentId)) ||
       (n.movedAt!==undefined && !validTime(n.movedAt)))throw Error();
    return {no:n.no,author:n.author,kind:n.kind,idea:n.idea,check:n.check,at:n.at,
      figure:n.figure,itemId:n.itemId??null,movedAt:n.movedAt,commentId:n.commentId,feedbackId:n.feedbackId,parentId:n.parentId};
  });
  const registry=new Map(),reserved=new Set(builtins.values());
  if(local && data.issued!==undefined){
    if(!Array.isArray(data.issued))throw Error();
    for(const [id,num] of data.issued){
      if(!validId(id) || !validNumber(num) || id.startsWith("core-") || registry.has(id))throw Error();
      if(!reserved.has(num)){registry.set(id,num);reserved.add(num)}
    }
  }
  const logs=decodeExperiments(data.experiments,ids,valid);
  return {notes:comments,experiments:logs,...(local?allocate(entries,registry):{items:entries})};
}
function pack(comments=notes,entries=items,registry=null,logs=experiments){
  const numbers=new Map([...builtins,...entries.map(n=>[n.id,n.number])]);
  const output=comments.map(n=>n.itemId?{...n,number:numbers.get(n.itemId)}:n);
  return JSON.stringify({guide:storageKey,notes:output,items:entries,
    experiments:logs.map(n=>({...n,number:numbers.get(n.itemId)})),
    issued:registry?Array.from(registry):undefined},null,2);
}
const noteKey=n=>JSON.stringify([n.no,n.at,n.author,n.kind,n.idea,n.check,n.commentId,n.parentId,n.figure]);
function mergeData(incoming){
  const entries=new Map(items.map(n=>[n.id,n]));
  let updates=0;
  for(const n of incoming.items){
    const local=entries.get(n.id);
    if(!local)entries.set(n.id,n);
    else if(local.no!==n.no)throw Error("wrong item category");
    else if(n.at>local.at){entries.set(n.id,{...n,number:local.number});updates++}
  }
  const comments=new Map(notes.map(n=>[noteKey(n),n]));
  for(const n of incoming.notes){
    if(n.feedbackId && notes.some(x=>matches(x,{note:packet(n)})))continue;
    const key=noteKey(n),local=comments.get(key);
    if(!local)comments.set(key,n);
    else if((n.movedAt||n.at)>(local.movedAt||local.at)){comments.set(key,n);updates++}
  }
  const logs=new Map(experiments.map(n=>[n.id,n]));
  for(const n of incoming.experiments){
    const local=logs.get(n.id);
    if(!local)logs.set(n.id,n);
    else if(local.itemId!==n.itemId || local.at!==n.at)throw Error("incompatible experiment");
    else if((n.modifiedAt||n.at)>(local.modifiedAt||local.at)){logs.set(n.id,n);updates++}
  }
  const added=comments.size+entries.size+logs.size-notes.length-items.length-experiments.length;
  const planned=allocate([...entries.values()],issued);
  const changes=incoming.items.filter(n=>n.number && !issued.has(n.id) && planned.issued.get(n.id)!==n.number)
    .map(n=>n.number+" → "+planned.issued.get(n.id));
  active="";
  return save([...comments.values()],planned.items,"已合并，新增 "+added+" 条，更新 "+updates+" 条。"+
    (changes.length?"导入条目改号 "+changes.slice(0,4).join("、")+(changes.length>4?"…":""):""),null,[...logs.values()]);
}

function node(tag,text,cls){
  const el=document.createElement(tag);
  el.textContent=text;
  if(cls)el.className=cls;
  return el;
}
function byline(n){
  const by=node("div","","by");
  const time=new Date(n.at).toLocaleString("zh-CN",{dateStyle:"short",timeStyle:"short",timeZone:zone});
  by.append(node("span",n.kind?[n.author,n.kind,time].filter(Boolean).join(" · "):n.author+" · "+time));
  return by;
}
// A reference date has day precision. User entries already carry an ISO update time.
const zone="Asia/Shanghai";
const dateFormat=new Intl.DateTimeFormat("en-GB",{
  timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"
});
function dayInShanghai(at){
  const fields=Object.fromEntries(dateFormat.formatToParts(new Date(at)).map(t=>[t.type,t.value]));
  return [fields.year,fields.month,fields.day].join("-");
}
function itemDate(at){
  const day=dayInShanghai(at);
  const stamp=node("time","更新于 "+day,"item-date");
  stamp.dateTime=at;
  stamp.title="最近更新（北京时间） "+new Date(at).toLocaleString("zh-CN",{timeZone:zone});
  return stamp;
}
function orderItems(list){
  const mode=$("order").value;
  const rows=Array.from(list.children);
  rows.sort((left,right)=>{
    const a=left.dataset,b=right.dataset;
    const byStatus=states.indexOf(a.state)-states.indexOf(b.state);
    const byTime=Date.parse(b.at)-Date.parse(a.at);
    return (mode==="priority" && byStatus) || (mode!=="number" && byTime) || suffix(a.number)-suffix(b.number);
  });
  for(const [i,row] of rows.entries()){
    if(list.children[i]!==row)list.insertBefore(row,list.children[i]);
  }
}
$("order").onchange=()=>{
  for(const c of cards)orderItems(c.querySelector(".items"));
};

function refreshToggle(){
  const visible=document.querySelectorAll(".item:not([hidden])");
  $("toggle-all").textContent=Array.from(visible).every(row=>row.open)?"全部收起":"全部展开";
}
function applyFilter(){
  const counts=new Map();
  for(const c of cards){
    let shown=0;
    for(const row of c.querySelectorAll(".item")){
      const state=row.dataset.state;
      counts.set(state,(counts.get(state)||0)+1);
      row.hidden=!!active && active!==state;
      if(!row.hidden)shown++;
    }
    c.hidden=!shown;
  }
  for(const f of filters){
    const state=f.dataset.filter;
    f.setAttribute("aria-pressed",String(active===state));
    f.querySelector("span").textContent=state?(counts.get(state)||0):document.querySelectorAll(".item").length;
  }
  refreshToggle();
}
filters.forEach(f=>f.onclick=()=>{
  active=f.dataset.filter;
  applyFilter();
});
$("toggle-all").onclick=()=>{
  const rows=Array.from(document.querySelectorAll(".item:not([hidden])"));
  const expand=rows.some(row=>!row.open);
  for(const row of rows)row.open=expand;
  refreshToggle();
};
document.querySelector(".grid").addEventListener("toggle",refreshToggle,true);
function showItem(c,entry=null){
  selected=c;editing=entry;
  $("item-form").reset();
  $("item-error").textContent="";
  $("item-section").textContent=category(c);
  $("item-heading").textContent=entry?"编辑条目 "+entry.number:"新增条目";
  if(entry){
    for(const key of ["status","title","scope","problem","solution","result","author"]){
      $("item-"+key).value=entry[key];
    }
  }else{
    $("item-status").value=active||states[0];
    $("item-author").value=$("author").value;
  }
  updateLabel();
  $("item-editor").showModal();$("item-title").focus();
}
function updateLabel(){
  const state=$("item-status").value;
  $("result-label").textContent=resultLabel(state);
  $("item-result").placeholder=["还缺什么信息，下一步怎么做？","已经验证了什么，还需要复查什么？","改动带来了什么结果？可附证据路径。"][states.indexOf(state)];
}
$("item-status").onchange=updateLabel;
$("item-cancel").onclick=()=>$("item-editor").close();
function renderItem(c,n,isOpen){
  const row=node("details","","item personal");
  row.open=isOpen;row.dataset.state=n.status;row.dataset.id=n.id;row.dataset.number=n.number;row.id="item-"+n.number;
  const title=node("summary","");
  row.dataset.at=n.at;row.dataset.scope=n.scope;
  title.append(node("span",n.number,"item-number"),node("span",n.status,"tag "+colors[states.indexOf(n.status)]));
  if(n.scope)title.append(node("span",n.scope,"scope"));
  title.append(node("strong",n.title),itemDate(n.at),node("button","写意见","item-feedback"));
  row.append(title);
  const info=node("dl","");
  for(const [label,text] of [["问题",n.problem],["办法",n.solution],[resultLabel(n.status),n.result]]){
    if(!text)continue;
    const line=node("div","");
    line.append(node("dt",label),node("dd",text));
    info.append(line);
  }
  if(info.childElementCount)row.append(info);
  const by=byline(n),buttons=node("div","","action");
  const edit=node("button","编辑","edit-item"),remove=node("button","移除","remove-item");
  edit.onclick=()=>showItem(c,n);
  remove.onclick=()=>{
    const count=notes.filter(x=>x.itemId===n.id).length;
    const logCount=experiments.filter(x=>x.itemId===n.id).length;
    const warning=count?"同时移除这条记录下的 "+count+" 条意见。可先用“调整归属”转移意见。":"";
    if(confirm("要从本机移除 "+n.number+"「"+n.title+"」吗？"+warning+(logCount?"同时移除 "+logCount+" 条实验观察。":"")+"已导出的副本将保留。")){
      save(notes.filter(x=>x.itemId!==n.id),items.filter(x=>x.id!==n.id),"已移除条目",null,experiments.filter(x=>x.itemId!==n.id));
    }
  };
  buttons.append(edit,remove);by.append(buttons);row.append(by,node("div","","thread"));
  return row;
}
const findItem=id=>Array.from(document.querySelectorAll(".item")).find(row=>row.dataset.id===id);
const rowTitle=row=>row.querySelector("summary strong").textContent;
const reference=row=>row.dataset.number+"　"+rowTitle(row);
// The build embeds only validated project receipts. Local backups carry no receipt authority.
const ledger=JSON.parse($("feedback-history").textContent);
const shared=new Map(ledger.rows.map(r=>[r.note.id,r]));
const ticketId=n=>n.feedbackId||(/^[0-9a-f]{32}$/.test(n.commentId)?"F-"+n.commentId.slice(0,16):null);
const freshTicket=()=>"F-"+newId().slice(0,16);
const receiptStage=r=>r.events.length?r.events[r.events.length-1].action:"";
const referenceOnly=r=>receiptStage(r)==="reply" && r.events.every(e=>e.action==="read" || e.action==="reply");
function statusLabel(r,n){
  if(!r)return storageLabel(n);
  const stage=receiptStage(r);
  return stage==="verify"?ledger.labels.reply+" · "+ledger.labels.verify:ledger.labels[stage];
}
const inboxEnabled=document.documentElement.dataset.inbox==="local" && location.hostname==="127.0.0.1";
if(inboxEnabled){
  $("inbox-mode").textContent="已连接本机台账，回执自动更新。";
  $("draft-help").textContent="「仅存草稿」留在当前浏览器。「预览并交接」可将这一条提交到项目台账。";
  $("handoff-help").textContent="提交后，这一条及署名会写入项目台账，可随项目版本分享。只有 Codex 读完并登记才会显示已读。";
  $("handoff-copy").classList.remove("primary");
}
const eventLabels={read:"阅读回执",reply:"答复",verify:"验证计划",decide:"采纳决定",claim:"接手",
  implement:"实施进展",result:"验证结果",close:"关闭说明",reopen:"重新跟进"};
// Derive the current round from project events only. A new implementation
// needs its own result. Earlier evidence remains in the complete timeline.
function currentWork(record){
  let decision,claim,implementation,result,previous=record.receivedAt;
  for(const e of record.events){
    if(e.at<previous || !validEvent(e,record.revision))throw Error("invalid event");
    previous=e.at;
    if(e.action==="reopen" || e.action==="decide"){
      decision=e.action==="decide"?e:null;
      claim=implementation=result=null;
    }else if(["claim","implement","result"].includes(e.action)){
      if(!["采纳","部分采纳"].includes(decision?.decision) ||
         e.by!==(e.action==="result"?decision.reviewer:decision.owner) ||
         (e.action==="claim"?claim:!claim) || (e.action==="result" && !implementation))
        throw Error("invalid work history");
      if(e.action==="claim")claim=e;
      else if(e.action==="implement"){implementation=e;result=null}
      else result=e;
    }
  }
  const choice=decision?.decision||(referenceOnly(record)?"供参考":"未决策");
  const accepted=choice==="采纳" || choice==="部分采纳";
  const progress=implementation?.progress || (claim?"已接手":accepted?"待接手":"暂无实施记录");
  const verdict=result?result.scope+" · "+result.outcome:implementation?"待验证":"暂无结果";
  return {choice,decision,claim,progress,implementation,result,verdict};
}
const receiptAnchor=(record,e)=>record.note.id+"-event-"+(record.events.indexOf(e)+1);
// A receipt refresh replaces changed objects. This keeps edited summaries
// specific to the exact history checked by the builder, including on reopen.
// A title can name just the question or also distinguish similar events.
const briefs=new WeakMap(ledger.rows.map(r=>{
  const brief=ledger.briefs?.[r.note.id],title=brief?.title;
  return [r,title && typeof title==="object"?
    {...brief,title:title.question,subjects:title.events}:brief];
}));
function progressLabel(record,work){
  const stage=receiptStage(record);
  if(!work.decision)return work.choice==="供参考"?work.choice:statusLabel(record);
  const parts=[work.choice];
  if(work.choice==="采纳" || work.choice==="部分采纳"){
    parts.push(work.progress);
    if(work.implementation)parts.push(work.verdict);
  }
  if(stage==="close")parts.push("已关闭");
  return parts.join(" · ");
}
function receiptLink(label,record,event){
  const a=node("a",label);
  a.href="#"+receiptAnchor(record,event);
  return a;
}
function workSummary(work,record){
  const summary=node("div","","work-summary");
  const brief=briefs.get(record);
  const latest=record.events.at(-1);
  function line(label,text,event){
    const p=node("p","");
    const body=node("span","");
    const chars=Array.from(text);
    if(event && chars.length>92){
      const stop=chars.slice(0,92).join("").replace(/([。！？])[^。！？]*$/,"$1");
      body.append(stop+"… ",receiptLink("全文",record,event));
    }else body.textContent=text;
    p.append(node("strong",label),body);
    summary.append(p);
  }
  if(brief?.answer){
    line("当前判断",brief.answer);
    if(brief.next)line("下一步",brief.next);
    if(brief.study){
      const [item,index]=brief.study,entry=examples[item][index];
      const panel=node("details","","brief-study");
      panel.append(node("summary","实验依据 · "+item.slice(5).replace("-",".")+" · "+entry.date));
      for(const [key,label] of [["conditions","问题"],["version","条件"],["observation","观察"],["analysis","判断"],["evidence","来源"]]){
        if(!entry[key])continue;
        const p=node("p","");
        p.append(node("strong",label),node("span",entry[key]));
        panel.append(p);
      }
      summary.append(panel);
    }
  }else if(latest){
    // Use the latest actual message when no reviewed digest is available.
    // A later implementation must never inherit a previous verdict or plan.
    if(latest.action==="verify"){
      const lastReply=record.events.slice(0,-1).reverse().find(e=>!["read","verify"].includes(e.action));
      if(lastReply?.action==="reply")line("答复",lastReply.text,lastReply);
      line("验证计划",latest.text,latest);
    }else{
      line(eventLabels[latest.action],latest.text,latest);
      if(latest.action==="implement")line("下一步","等待 "+work.decision.reviewer+" 复核本次实施。");
      if(latest.action==="decide" && ["采纳","部分采纳"].includes(work.choice))
        line("下一步","等待 "+work.decision.owner+" 接手。");
    }
  }
  return summary;
}
function historyPanel(record,work,localActions){
  const id=record.note.id;
  const when=at=>new Date(at).toLocaleString("zh-CN",{timeZone:zone,hour12:false});
  const panel=node("details","","work-history");
  panel.id=id+"-history";
  panel.append(node("summary","记录与证据 · "+record.events.length));
  const info=node("div","","history-info");
  const anchor=node("a",id,"ticket");anchor.href="#"+id;anchor.title="定位这条反馈";
  info.append(anchor,node("span","收录于 "+when(record.receivedAt)+"（北京时间）"));
  const source=node("a","原文与回执 ↗");
  source.setAttribute("href","feedback/"+id+".json");source.target="_blank";source.rel="noopener";
  info.append(source);
  panel.append(info);
  if(record.note.figure)panel.append(node("p","引用图解　"+record.note.figure,"test"));
  if(record.note.check)panel.append(node("p","验证思路　"+record.note.check,"test"));
  if(work.decision){
    const roles=node("div","","work-roles");
    roles.append(node("span","负责　"+work.decision.owner+(work.claim?" · 已接手":"")),
      node("span","复核　"+work.decision.reviewer));
    for(const [label,event] of [["采纳依据",work.decision],["实施证据",work.implementation],["验证证据",work.result]]){
      if(event)roles.append(receiptLink(label,record,event));
    }
    panel.append(roles);
  }
  if(localActions.childElementCount)panel.append(localActions);
  // Preserve ordinal links and chronological order across review rounds.
  const earlier=record.events.length>5?node("details","","earlier-receipts"):null;
  const cutoff=earlier?record.events.length-3:0;
  if(earlier){
    earlier.id=id+"-earlier";
    earlier.append(node("summary","更早的记录 · "+cutoff));
    panel.append(earlier);
  }
  for(const [index,e] of record.events.entries()){
    const response=node("details","","receipt");
    response.id=id+"-event-"+(index+1);
    response.dataset.action=e.action;
    // Group only this ticket's event bodies. The history and older group
    // stay independently navigable, including after a receipt refresh.
    response.setAttribute("name",id+"-receipts");
    response.addEventListener("toggle",()=>{
      if(!response.open || !response.isConnected)return;
      const title=response.querySelector("summary");
      if(title===document.activeElement && title.getBoundingClientRect().top<0)
        title.scrollIntoView({block:"nearest"});
    });
    const value=e.action==="decide"?e.decision:e.action==="implement"?e.progress:
      e.action==="result"?e.scope+" · "+e.outcome:"";
    const heading=node("summary","");
    const subject=briefs.get(record)?.subjects?.[index+1];
    const label=eventLabels[e.action]+(value?"　"+value:"");
    const title=node("strong",subject||label);
    const meta=node("span",e.by+" · "+when(e.at));
    if(subject){
      heading.className="titled";
      // Keep the action visible while scanning. Preserve authors and exact
      // times with the expanded original, separate from the editorial title.
      heading.append(title,node("span",label));
      response.append(heading,meta);
    }else{
      heading.append(title,meta);
      response.append(heading);
    }
    if(e.action==="decide")response.append(node("p","责任会话　"+e.owner+"　复核会话　"+e.reviewer,"test"));
    response.append(node("p",e.text));
    if(e.evidence)response.append(node("p","证据　"+e.evidence,"receipt-evidence"));
    (index<cutoff?earlier:panel).append(response);
  }
  return panel;
}
function validEvent(e,revision){
  const text=v=>typeof v==="string" && v.trim();
  if(!Object.hasOwn(eventLabels,e.action) || e.revision!==revision ||
     !text(e.by) || !text(e.text) || !Number.isFinite(Date.parse(e.at)))return false;
  if(e.action==="decide")return ["采纳","部分采纳","暂缓","不采纳"].includes(e.decision) &&
    text(e.owner) && text(e.reviewer) && e.owner.startsWith("Codex/") &&
    e.reviewer.startsWith("Codex/") && e.owner!==e.reviewer;
  if(e.action==="implement")return ["实施中","已实施"].includes(e.progress) && text(e.evidence);
  if(e.action==="result")return ["通过","未通过","部分通过","证据不足"].includes(e.outcome) &&
    ["离线","回放","仿真","实测","文档"].includes(e.scope) && text(e.evidence);
  return true;
}
let feedbackLinks=[];
// The revision identifies the submitted text. Only an extension of the same
// event history can supersede it, even if a delayed response arrives last.
function mergeReceipts(rows,complete){
  const next=new Map(shared);
  const seen=new Set();
  const same=(a,b)=>a && b && Object.keys(a).length===Object.keys(b).length &&
    Object.entries(a).every(([k,v])=>Object.hasOwn(b,k) && b[k]===v);
  if(!Array.isArray(rows))throw Error("invalid inbox");
  for(const row of rows){
    const id=row.note.id,old=shared.get(id);
    if((row.note.figure!==undefined && !figureRef(row.note)) || !/^F-[0-9a-f]{16}$/.test(id) || !categories.has(row.note.no) || seen.has(id) ||
       !row.revision || !row.receivedAt || !Array.isArray(row.events))
      throw Error("invalid receipt");
    seen.add(id);
    if(old){
      if(old.revision!==row.revision || old.receivedAt!==row.receivedAt || !same(old.note,row.note) ||
         !old.events.every((event,i)=>same(event,row.events[i])))throw Error("receipt history changed");
      if(old.events.length===row.events.length)continue;
    }
    currentWork(row); // Reject malformed updates before replacing anything on screen.
    next.set(id,row);
  }
  if(complete && next.size!==seen.size)throw Error("missing receipts");
  if(Array.from(next).every(([id,r])=>shared.get(id)===r))return false;
  ledger.rows=Array.from(next.values());
  for(const [id,r] of next)shared.set(id,r);
  return true;
}
function startReceiptUpdates(){
  if(!inboxEnabled)return;
  $("receipt-sync").hidden=false;
  const refresh=$("receipt-refresh"),alert=$("receipt-alert");
  const stamp=()=>{
    $("receipt-time").textContent="上次核对 "+new Date().toLocaleTimeString("zh-CN",{hour12:false});
  };
  stamp();
  async function poll(){
    if(document.hidden || refresh.disabled)return;
    refresh.disabled=true;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),6000);
    const before=ledger.rows;
    try{
      const response=await fetch("/feedback/receipts",{mode:"same-origin",redirect:"error",
        cache:"no-store",signal:controller.signal});
      if(!response.ok)throw Error("unavailable");
      const data=await response.json();
      if(before!==ledger.rows)return; // A handoff completed while this read was in flight.
      const changed=mergeReceipts(data.rows,true);
      if(changed)drawFeedback();
      stamp();
      alert.classList.remove("warn");
      alert.textContent=changed?"回执已更新":"";
    }catch{
      alert.classList.add("warn");
      alert.textContent="暂时无法核对，当前显示上次记录。";
    }finally{
      clearTimeout(timeout);
      refresh.disabled=false;
    }
  }
  refresh.onclick=poll;
  window.addEventListener("focus",poll);
  window.addEventListener("pageshow",e=>{if(e.persisted)poll()});
  document.addEventListener("visibilitychange",poll);
  setInterval(poll,10000);
}
function packet(n){
  return {format:"duckfoundry.feedback.v1",id:ticketId(n),no:n.no,itemId:n.itemId,
    author:n.author,kind:n.kind,at:n.at,idea:n.idea,check:n.check,...(n.figure?{figure:n.figure}:{}),...(n.parentId?{parentId:n.parentId}:{})};
}
function matches(n,r){
  return n.figure===r.note.figure && n.parentId===r.note.parentId && Object.entries(packet(n)).every(([k,v])=>r.note[k]===v);
}
async function handoff(n,id){
  if(!id){
    // An old comment without an ID or a conflict with another version needs a fresh ID.
    const replacement={...n,feedbackId:freshTicket()};
    if(!await save(notes.map(x=>x===n?replacement:x),items,"已分配反馈编号。",n.itemId))return;
    n=replacement;
  }
  $("handoff-id").textContent=ticketId(n)+" · "+(n.itemId && builtins.has(n.itemId)
    ?"条目 "+builtins.get(n.itemId):"大类 "+n.no);
  $("handoff-preview").value=JSON.stringify(packet(n),null,2);
  $("handoff-submit").hidden=!inboxEnabled || shared.has(ticketId(n));
  // Leave the body out of URLs, navigation history and access logs.
  $("handoff-github").setAttribute("href","https://github.com/allrankvision/duckfoundry/issues/new?title="+
    encodeURIComponent("[设计指导] "+ticketId(n)));
  $("handoff-note").textContent=n.itemId && !builtins.has(n.itemId)
    ?"个人条目只带标识，不包含标题和其他内容。未导入该条目的协作者会在大类下看到反馈。"
    :"交接不包含其他意见、个人条目或实验。";
  $("handoff").showModal();
}
$("handoff-close").onclick=()=>$("handoff").close();
$("handoff-submit").onclick=async()=>{
  if(!inboxEnabled || $("handoff-submit").disabled)return;
  const body=$("handoff-preview").value;
  const note=JSON.parse(body);
  $("handoff-submit").disabled=true;
  $("handoff-note").textContent="正在核对项目回执…";
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);
  try{
    const response=await fetch("/feedback",{method:"POST",body,signal:controller.signal,
      mode:"same-origin",referrerPolicy:"same-origin",redirect:"error",
      headers:{"Content-Type":"application/json","X-Guide-Feedback":"1"}});
    const {record,error}=await response.json();
    if(!response.ok){
      if($("handoff-preview").value===body)$("handoff-note").textContent=(error||"未确认收录")+"。请保留这一条并核对编号。";
      return;
    }
    if(!record?.receivedAt || !Array.isArray(record.events) ||
       !Object.entries(note).every(([k,v])=>record.note[k]===v) || note.parentId!==record.note.parentId || note.figure!==record.note.figure ||
       !Object.hasOwn(ledger.labels,receiptStage(record)))throw Error("unconfirmed receipt");
    mergeReceipts([record],false);
    $("follow-search").value="";
    $("follow-decision").value="";
    $("feedback-index").open=true;
    drawFeedback();
    if($("handoff-preview").value===body){
      $("handoff").close();
      showDestination("#"+note.id);
    }
    flash(note.id+" · "+statusLabel(record));
  }catch{
    if($("handoff-preview").value===body)$("handoff-note").textContent=
      "未确认项目收录。请下载这一条，服务恢复后按原编号重试。";
  }finally{
    clearTimeout(timeout);
    $("handoff-submit").disabled=false;
  }
};
$("handoff-copy").onclick=async()=>{
  const box=$("handoff-preview");
  try{
    await navigator.clipboard.writeText(box.value);
    $("handoff-note").textContent="已复制。请粘贴到项目会话，向 Codex 索取同编号回执。";
  }catch{
    box.focus();box.select();
    $("handoff-note").textContent="请手动复制选中的文字，粘贴到项目会话。";
  }
};
$("handoff-download").onclick=()=>{
  const text=$("handoff-preview").value;
  download(text,JSON.parse(text).id+".json");
  $("handoff-note").textContent="请把这份单条文件交给项目协作者或上传到项目会话。";
};
function drawIndex(){
  const term=$("follow-search").value.trim().toLowerCase();
  const choice=$("follow-decision").value;
  const groups=["待阅","待答","跟进中","供参考","已关闭","个人草稿"];
  const buckets=new Map(groups.map(label=>[label,[]]));
  for(const entry of feedbackLinks){
    const {record,work}=entry;
    const stage=record && receiptStage(record);
    const label=!record?"个人草稿":stage===""?"待阅":stage==="read"?"待答":
      stage==="close"?"已关闭":work.choice==="供参考"?"供参考":"跟进中";
    buckets.get(label).push(entry);
  }
  const counts=groups.map(label=>[label,buckets.get(label).length]);
  $("follow-count").textContent=counts.filter(([,n])=>n).map(([label,n])=>label+" "+n).join(" · ")||"暂无记录";
  const list=$("follow-list");
  const opened=list.querySelector(".quick[open]")?.id;
  const focus=document.activeElement.closest(".quick");
  const focusPart=document.activeElement.matches(".quick-ask")?".quick-ask":
    document.activeElement.matches(".quick-source")?".quick-source":"summary";
  list.replaceChildren();
  const latest=x=>x.record?.events.at(-1)?.at||x.record?.receivedAt||x.n.at;
  const ordered=groups.flatMap(label=>buckets.get(label).sort((a,b)=>latest(b).localeCompare(latest(a))));
  const selected=buckets.get(choice);
  for(const {n,id,ref,record,anchor,work} of selected||ordered){
    if(choice && !selected && work?.choice!==choice)continue;
    const state=work?progressLabel(record,work):statusLabel(record,n);
    let target=anchor,hit="";
    const brief=briefs.get(record);
    if(term && ![id,ref,state,statusLabel(record,n),work?.choice,n.author,n.idea,n.check,n.figure,brief?.title,brief?.answer,brief?.next]
        .join(" ").toLowerCase().includes(term)){
      const match=record?.events.findLast((e,i)=>[brief?.subjects?.[i+1],eventLabels[e.action],e.by,e.text,e.decision,e.owner,e.reviewer,e.progress,e.scope,e.outcome,e.evidence]
        .join(" ").toLowerCase().includes(term));
      if(!match)continue;
      target=receiptAnchor(record,match);
      const index=record.events.indexOf(match)+1;
      const subject=brief?.subjects?.[index];
      hit="第 "+index+" 条 · "+eventLabels[match.action]+(subject?"　"+subject:"");
    }
    // A direct evidence match must still go straight to its original event.
    // Drafts and unanswered submissions have no answer to preview.
    const preview=target===anchor && record && record.events.some(e=>e.action==="reply");
    const li=node("li",""),link=node(preview?"summary":"a","","follow-row");
    if(!preview)link.href="#"+target;
    // Keep the full decision searchable and visible on the feedback card.
    const closed=record && receiptStage(record)==="close";
    const label=closed?"已关闭":work?.implementation?work.progress+" · "+work.verdict:
      record && receiptStage(record)==="verify"?ledger.labels.verify:state;
    link.title=[id,ref,n.idea,state].filter(Boolean).join(" · ");
    if(closed || work?.choice==="供参考")li.className="settled";
    const idea=node("span",brief?.title||n.idea,"follow-idea");
    const name=hit?node("span","","follow-match"):idea;
    if(hit)name.append(idea,node("span",hit,"follow-hit"));
    link.append(node("span",ref.replace("条目 ",""),"follow-ref"),name,node("span",label,"work-index"));
    if(preview){
      const panel=node("details","","quick");
      panel.id="quick-"+id;
      panel.setAttribute("name","follow-answers");
      panel.open=panel.id===opened;
      const answer=workSummary(work,record);
      const actions=node("div","","quick-actions");
      const source=node("a","原文与记录","quick-source");
      source.href="#"+anchor;
      const ask=node("button","继续追问","quick-ask");
      ask.type="button";
      ask.onclick=()=>$(anchor).querySelector(".follow-up").click();
      // Use the exact same current round as the card, including after sync.
      if(work.implementation && !closed){
        const decision=node("span",work.choice==="采纳"?"已采纳":work.choice,"quick-choice");
        link.querySelector(".work-index").prepend(decision);
      }
      actions.append(source,ask);
      panel.append(link,answer,actions);
      li.append(panel);
    }else li.append(link);
    list.append(li);
  }
  if(focus)$(focus.id)?.querySelector(focusPart)?.focus({preventScroll:true});
  $("follow-empty").hidden=!!list.childElementCount;
  $("follow-empty").textContent=term||choice?"没有匹配的反馈。":"在图解或条目下写下想法，交接后可在这里看答复。";
}
$("follow-search").oninput=drawIndex;
$("follow-decision").onchange=drawIndex;
$("follow-list").onclick=revisitFeedback;
function projectNotes(c){
  const no=c.dataset.no;
  const planned=[],used=new Set(feedbackLinks.map(x=>x.id));
  for(const n of notes.filter(x=>x.no===no)){
    const key=ticketId(n),candidate=shared.get(key);
    const id=used.has(key) || (candidate && !matches(n,candidate))?null:key;
    if(id)used.add(id);
    planned.push({n,id,record:id?candidate:null,local:true});
  }
  for(const r of ledger.rows){
    if(r.note.no===no && !used.has(r.note.id)){
      planned.push({n:r.note,id:r.note.id,record:r,local:false});
    }
  }
  return planned;
}
function renderNote(c,{n,id,record,local},row){
  const item=node("div","","note"),by=byline(n),buttons=node("div","","action");
  item.id=id||"draft-"+feedbackLinks.length;
  const ref=row?"条目 "+row.dataset.number:"大类 "+n.no;
  const work=record?currentWork(record):null;
  feedbackLinks.push({n,id,ref,record,work,anchor:item.id});
  const stage=record?receiptStage(record):"";
  if(local){
    const send=node("button",record?"查看交接":"交给 Codex","handoff");
    send.onclick=()=>handoff(n,id);
    buttons.append(send);
    const move=node("button","调整归属","move-note"),remove=node("button",record?"移除本机副本":"移除","remove-note");
    move.onclick=()=>{
      moving=n;
      selected=c;
      $("move-category").textContent=category(c);
      $("excerpt").textContent=n.idea;
      $("move-to").replaceChildren(new Option("整个大类",""));
      for(const target of c.querySelectorAll(".item")){
        $("move-to").add(new Option(reference(target),target.dataset.id));
      }
      $("move-to").value=n.itemId||"";
      $("move").showModal();
    };
    remove.onclick=()=>{
      if(confirm("从本机移除这条意见？已导出的副本和已收录的项目记录将保留。"))
        save(notes.filter(x=>x!==n),items,"已移除本机意见");
    };
    if(!n.parentId && !n.figure)buttons.append(move);
    buttons.append(remove);
  }
  if(record){
    item.classList.add("shared-note");
    const state=progressLabel(record,work);
    const tone=work.result?.outcome==="未通过"?" bad":
      stage==="close" || work.choice==="供参考" || work.result?.outcome==="通过"?" ok":" wait";
    const back=node("a","↑ 跟进列表","follow-back");
    back.href="#feedback-index";
    back.onclick=event=>{
      if(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)return;
      event.preventDefault();
      $("feedback-index").open=true;
      if(location.hash!==back.hash)location.hash=back.hash;
      const target=$("quick-"+id)?.querySelector("summary") ||
        Array.from($("follow-list").querySelectorAll("a.follow-row")).find(link=>
          $(link.hash.slice(1))?.closest(".note")===item);
      $("feedback-index").scrollIntoView({block:"start"});
      (target||$("follow-search")).focus({preventScroll:true});
      target?.scrollIntoView({block:"nearest"});
    };
    by.append(back,node("span",state,"note-status"+tone));
  }else{
    by.append(node("span",statusLabel(null,n),"note-status"));
    if(id){
      const anchor=node("a",id,"ticket");anchor.href="#"+id;anchor.title="定位这条反馈";
      by.append(anchor);
    }
    by.append(buttons);
  }
  item.append(by);
  if(n.figure)item.append(node("p",n.figure,"figure-ref"));
  const question=node("p",n.idea,"note-idea");
  item.append(question);
  if(Array.from(n.idea).length>130){
    const expand=node("button","","idea-toggle");
    const toggle=open=>{
      question.classList.toggle("clamped",!open);
      expand.setAttribute("aria-expanded",String(open));
      expand.textContent=open?"收起原文":"展开原文";
    };
    expand.onclick=()=>toggle(question.classList.contains("clamped"));
    toggle(false);
    item.append(expand);
  }
  if(n.check && !record)item.append(node("p","验证思路　"+n.check,"test"));
  if(n.itemId && !row)item.append(node("p","原意见关联个人条目，本机未导入该条目。","test"));
  if(record){
    const actions=node("div","","note-actions");
    const ask=node("button","继续追问","follow-up");
    ask.onclick=()=>showFeedback(c,row,record.note);
    actions.append(historyPanel(record,work,buttons),ask);
    item.append(workSummary(work,record),actions);
  }
  return item;
}
function connectFollowups(){
  for(const {n,id,anchor} of feedbackLinks){
    if(!n.parentId)continue;
    const original=shared.get(n.parentId)?.note;
    if(!original || n.no!==original.no || n.itemId!==original.itemId || n.parentId===id){
      $(anchor).append(node("p","本页无法核对原反馈，请检查版本与归属。","test"));
      continue;
    }
    const back=node("a","返回原反馈 "+n.parentId,"parent-link");
    back.href="#"+n.parentId;
    $(anchor).append(back);
    const child=node("a","查看追问 "+(id||"（本机）"),"child-link");
    child.href="#"+anchor;
    $(n.parentId).append(child);
  }
}
function showFeedback(c,row=null,original=null){
  selected=c;
  followParent=original;
  commentTarget=original?original.itemId:(row?row.dataset.id:null);
  $("section").textContent=category(c)+(row?" · 条目意见":" · 大类意见");
  $("heading").textContent=row?reference(row):question(c.dataset.no);
  $("idea").value=$("check").value="";
  $("kind").selectedIndex=0;
  if(original){
    $("section").textContent=category(c)+" · 追问 "+original.id;
    $("heading").textContent="继续追问或补充证据";
    $("author").value="";
    $("kind").value="疑问";
  }
  $("editor").showModal();$("idea").focus();
}
function reveal(target){
  const row=target?findItem(target):null;
  if(row){
    if(row.hidden){active="";applyFilter()}
    row.open=true;
  }
  const list=row?row.querySelector(".thread"):selected.querySelector(".notes");
  (list.lastElementChild||list).scrollIntoView({block:"nearest"});
}
$("move-cancel").onclick=()=>$("move").close();
$("move-form").onsubmit=async e=>{
  e.preventDefault();
  const target=$("move-to").value||null;
  if(moving.itemId===target){$("move").close();return}
  const changed={...moving,itemId:target,feedbackId:freshTicket(),movedAt:new Date().toISOString()};
  if(await save(notes.map(n=>n===moving?changed:n),items,"意见已移至"+(target?findItem(target).dataset.number:"大类")+"。",target)){
    $("move").close();
    reveal(target);
  }
};
// Published examples live in the Markdown. Only additional observations travel with local records.
const examples=JSON.parse($("exp-history").textContent);
const expandedLogs=new Set();
const expFields=["date","version","conditions","observation","analysis","next","evidence","author"];
const expLabels=[["观察","observation"],["判断","analysis"],["下一步","next"],["依据","evidence"]];
let expTarget=null,editExp=null;
function validDay(s){
  if(typeof s!=="string" || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(s) || s<"0001-01-01")return false;
  const d=new Date(s+"T00:00:00Z");
  return Number.isFinite(+d) && d.toISOString().slice(0,10)===s;
}
function decodeExperiments(records,ids,valid){
  const seen=new Set();
  return records.map(n=>{
    if(!valid(n) || !validId(n.id) || seen.has(n.id) || ids.get(n.itemId)!==n.no ||
       !validDay(n.date) || (n.modifiedAt!==undefined && !validTime(n.modifiedAt)))throw Error("experiment");
    seen.add(n.id);
    const x={itemId:n.itemId,id:n.id,no:n.no,at:n.at,modifiedAt:n.modifiedAt};
    for(const k of expFields){
      if(k==="date"){x.date=n.date;continue}
      const field=$("exp-"+k), v=n[k]??"";
      if(typeof v!=="string" || v.length>field.maxLength || (field.required && !v.trim()))throw Error("field");
      x[k]=v;
    }
    return x;
  });
}
function newestFirst(a,b){
  return b.date.localeCompare(a.date) || (b.at||"").localeCompare(a.at||"") || (b.id||"").localeCompare(a.id||"");
}
function showExperiment(row,record=null){
  expTarget=row;editExp=record;
  $("exp-context").textContent=reference(row);
  $("exp-heading").textContent=record?"补充或编辑实验观察":"添加实验观察";
  $("exp-error").textContent="";
  $("exp-form").reset();
  if(record){
    for(const k of expFields)$("exp-"+k).value=record[k]||"";
  }else{
    $("exp-date").value=dayInShanghai(new Date());
    $("exp-author").value=$("author").value;
  }
  $("exp-editor").showModal();
  $("exp-version").focus({preventScroll:true});
  $("exp-form").querySelector(".exp-fields").scrollTop=0;
}
$("exp-cancel").onclick=()=>$("exp-editor").close();
$("exp-form").onsubmit=async e=>{
  e.preventDefault();
  const id=expTarget.dataset.id;
  const now=new Date().toISOString();
  const entry=editExp?{...editExp,modifiedAt:now}:{id:newId(),itemId:id,no:expTarget.closest("article").dataset.no,at:now};
  for(const k of expFields){
    const field=$("exp-"+k);
    entry[k]=field.value.trim();
    if(field.required && !entry[k]){field.value="";field.reportValidity();return}
  }
  if(!validDay(entry.date)){$("exp-error").textContent="请填写有效的实验日期。";return}
  entry.author=entry.author||"匿名";
  if(editExp && expFields.every(k=>entry[k]===editExp[k])){$("exp-editor").close();return}
  const logs=editExp?experiments.map(x=>x===editExp?entry:x):[...experiments,entry];
  expandedLogs.add(id);
  if(await save(notes,items,editExp?"已更新本轮观察。":"已为 "+expTarget.dataset.number+" 添加一条观察。",id,logs)){
    $("exp-editor").close();
    const row=findItem(id);
    row.open=true;
    row.querySelector('[data-exp-id="'+entry.id+'"]').scrollIntoView({block:"nearest"});
  }
};
function experimentRow(row,n){
  const el=node("li","","experiment"),meta=node("div","","exp-meta");
  const stamp=node("time",n.date,"exp-date");
  stamp.dateTime=n.date;meta.append(stamp);
  if(n.conditions)meta.append(node("span",n.conditions));
  const version=node("code",n.version,"exp-version");
  version.title=n.id?"代码版本":"文件的 SHA-256 前 12 位";
  meta.append(version);
  if(n.author)meta.append(node("span",n.author,"exp-author"));
  if(n.id){
    el.dataset.expId=n.id;
    const buttons=node("div","","exp-buttons");
    const edit=node("button","补充 / 编辑","edit-exp"),remove=node("button","移除","remove-exp");
    edit.onclick=()=>showExperiment(row,n);
    remove.onclick=()=>{
      if(confirm("从本机移除 "+row.dataset.number+" 下 "+n.date+" 的这条观察吗？\n"+n.observation.slice(0,90))){
        save(notes,items,"已移除本轮观察。",n.itemId,experiments.filter(x=>x!==n));
      }
    };
    buttons.append(edit,remove);meta.append(buttons);
  }
  el.append(meta);
  for(const [label,key] of expLabels){
    if(!n[key])continue;
    const p=node("p","",key==="evidence"?"exp-source":"exp-"+key);
    p.append(node("span",label),n[key]);el.append(p);
  }
  return el;
}
function renderLog(row,personal){
  const id=row.dataset.id,number=row.dataset.number;
  const published=examples[id]||[];
  const logs=[...personal,...published].sort(newestFirst);
  const block=node("section","","exp-log"),bar=node("div","","exp-bar");
  const toggle=node("button","实验观察 · "+logs.length+" 条","exp-toggle");
  const list=node("ol","","exp-list");
  list.id="observations-"+id;
  toggle.setAttribute("aria-controls",list.id);
  toggle.setAttribute("aria-label","条目 "+number+" 实验观察，共 "+logs.length+" 条");
  function expand(open){
    list.hidden=!open;
    toggle.setAttribute("aria-expanded",String(open));
    if(open)expandedLogs.add(id);else expandedLogs.delete(id);
  }
  expand(logs.length>0 && expandedLogs.has(id));
  toggle.disabled=!logs.length;
  toggle.onclick=()=>expand(list.hidden);
  bar.append(toggle);
  if(logs.length)bar.append(node("span","最近 "+logs[0].date,"exp-last"));
  const add=node("button","＋ 添加观察","add-experiment");
  add.setAttribute("aria-label","给条目 "+number+" 添加观察");
  add.onclick=()=>showExperiment(row);
  bar.append(add);block.append(bar);
  const suggestion=logs.find(x=>x.next);
  if(suggestion){
    const plan=node("p","","exp-plan");
    plan.append(node("span","实验建议 · "+suggestion.date),suggestion.next);
    block.append(plan);
  }
  for(const n of logs)list.append(experimentRow(row,n));
  block.append(list);
  if(published.length)block.append(node("p","预置版本为当次部署文件或离线脚本的 SHA-256 前 12 位。","exp-hint"));
  const previous=row.querySelector(".exp-log");
  if(previous)previous.replaceWith(block);else row.querySelector(".thread").before(block);
}
function copyExperiment(x){
  const lines=[["实验 "+x.date,x.version,x.conditions,x.author].filter(Boolean).join(" · ")];
  for(const [label,k] of expLabels)if(x[k])lines.push(label+"　"+x[k]);
  return lines.join("\n");
}

function draw(focusId=null){
  const logs=new Map();
  for(const n of experiments){
    if(!logs.has(n.itemId))logs.set(n.itemId,[]);
    logs.get(n.itemId).push(n);
  }
  for(const c of cards){
    const list=c.querySelector(".items");
    const closed=new Set();
    for(const el of list.querySelectorAll(".personal")){
      if(!el.open)closed.add(el.dataset.id);
      el.remove();
    }
    const local=items.filter(n=>n.no===c.dataset.no);
    for(const n of local)list.append(renderItem(c,n,n.id===focusId || !closed.has(n.id)));
    orderItems(list);
    for(const row of list.querySelectorAll(".item"))renderLog(row,logs.get(row.dataset.id)||[]);
  }
  drawFeedback();
  const total=notes.length+items.length+experiments.length;
  $("export").disabled=!total && !dirty;
  $("copy").disabled=!total;
  $("copy").textContent=total?"复制记录 ("+total+")":"复制记录";
  drawStorage();
  applyFilter();
}
function drawFeedback(){
  const opened=Array.from(document.querySelectorAll(".note details[open]"),el=>el.id);
  const tucked=new Set(Array.from(document.querySelectorAll(".earlier-receipts:not([open]) .receipt[open]"),el=>el.id));
  const expanded=Array.from(document.querySelectorAll('.idea-toggle[aria-expanded="true"]'),el=>el.closest(".note").id);
  const focused=document.activeElement.matches(".note summary")?document.activeElement.parentElement.id:null;
  feedbackLinks=[];
  for(const c of cards){
    const area=c.querySelector(".notes");
    area.replaceChildren();
    const list=c.querySelector(".items");
    const threads=new Map();
    for(const entry of projectNotes(c)){
      const id=entry.n.itemId;
      const row=id && findItem(id);
      if(!row || !c.contains(row))area.append(renderNote(c,entry,null));
      else{
        if(!threads.has(id))threads.set(id,[]);
        threads.get(id).push(entry);
      }
    }
    for(const row of list.querySelectorAll(".item")){
      const button=row.querySelector(".item-feedback");
      const related=threads.get(row.dataset.id)||[];
      button.textContent="写意见";
      if(related.length)button.append(node("span",String(related.length),"note-count"));
      button.setAttribute("aria-label","给条目 "+row.dataset.number+" 写意见，已有 "+related.length+" 条意见");
      button.onclick=e=>{e.preventDefault();e.stopPropagation();showFeedback(c,row)};
      row.querySelector(".thread").replaceChildren(...related.map(n=>renderNote(c,n,row)));
    }
  }
  for(const id of opened){
    const section=$(id);
    if(!section)continue;
    section.open=true;
    // A refreshed receipt may have moved under the earlier records.
    const earlier=section.closest(".earlier-receipts");
    if(earlier && !tucked.has(id))earlier.open=true;
  }
  for(const id of expanded)$(id)?.querySelector(".idea-toggle")?.click();
  if(focused)$(focused)?.querySelector("summary")?.focus({preventScroll:true});
  connectFollowups();
  drawIndex();
  document.dispatchEvent(new Event("guide-receipts"));
}
function copyText(){
  const blocks=["鸭造 DuckFoundry · 项目设计指导"];
  const comment=n=>(n.parentId?"追问 "+n.parentId+"　":"")+(n.figure?n.figure+"　":"")+n.author+"（"+n.kind+"）　"+n.idea+(n.check?"\n验证思路　"+n.check:"");
  for(const c of cards){
    const no=c.dataset.no;
    const localNotes=notes.filter(n=>n.no===no);
    const lines=[];
    const general=localNotes.filter(n=>!n.itemId || !findItem(n.itemId));
    if(general.length)lines.push("大类意见\n"+general.map(comment).join("\n"));
    for(const row of c.querySelectorAll(".item")){
      const entry=items.find(n=>n.id===row.dataset.id);
      const opinions=localNotes.filter(n=>n.itemId===row.dataset.id);
      const logs=experiments.filter(n=>n.itemId===row.dataset.id).sort(newestFirst);
      if(!entry && !opinions.length && !logs.length)continue;
      const group=[reference(row)+(row.dataset.scope?" · "+row.dataset.scope:"")+" 【"+row.dataset.state+"】 · "+row.querySelector(".item-date").textContent+(entry?" · "+entry.author:"")];
      if(entry){
        if(entry.problem)group.push("问题　"+entry.problem);
        if(entry.solution)group.push("办法　"+entry.solution);
        if(entry.result)group.push(resultLabel(entry.status)+"　"+entry.result);
      }
      lines.push(group.concat(logs.map(copyExperiment),opinions.map(comment)).join("\n"));
    }
    if(lines.length)blocks.push("第 "+no+" 类　"+question(no),...lines);
  }
  return blocks.join("\n\n");
}

// undefined means we never obtained a valid snapshot. Even an empty string
// may contain the user's only copy of damaged data. Never overwrite it.
let snapshot,damaged=null,warning="",dirty=false,saving=false;
let confirmed=new Set();
const noteRevision=n=>JSON.stringify([noteKey(n),n.itemId,n.feedbackId,n.movedAt]);
function storageLabel(n){
  return (n?confirmed.has(noteRevision(n)):snapshot!==undefined && !dirty)?"仅本机":"仅本页 · 未保存";
}
function drawStorage(){
  const source=location.protocol==="file:"?"本地文件换路径后可能看不到记录。":"切换站点或端口后可能看不到记录。";
  $("storage").textContent=warning+(dirty?"本页改动未保存，刷新或关闭前请先导出备份。":"") ||
    "个人记录只在此浏览器中。"+source+"隐私窗口关闭后可能清空，换环境前请导出。";
  $("storage-panel").classList.toggle("warn",!!warning || dirty);
  $("storage-export").hidden=(!dirty && !warning) || $("export").disabled;
  $("storage-original").hidden=damaged===null;
}
$("storage-export").onclick=()=>$("export").click();
$("storage-original").onclick=()=>download(damaged,"duckfoundry-original.json");
window.addEventListener("beforeunload",event=>{
  const composing=$("editor").open && ($("idea").value.trim() || $("check").value.trim());
  if(!dirty && !saving && !composing)return;
  event.preventDefault();
  event.returnValue=true;
});
const readStorage=()=>localStorage.getItem(storageKey)??localStorage.getItem(legacyKey);
const withStorageLock=fn=>navigator.locks?navigator.locks.request(storageKey,fn):fn();
function writeSnapshot(raw){
  localStorage.setItem(storageKey,raw);
  if(localStorage.getItem(storageKey)!==raw)throw Error("unverified write");
  snapshot=raw;
}
function serialize(data){
  const raw=pack(data.notes,data.items,data.issued,data.experiments);
  if(new Blob([raw]).size>4000000)throw Error("size");
  decode(raw,true); // Only accept records that will also pass the reload checks.
  return raw;
}
function remember(data){
  ({notes,items,issued,experiments}=data);
  if(!dirty)confirmed=new Set(notes.map(noteRevision));
}
async function save(comments,entries,message,focusId=null,logs=experiments){
  if(saving){flash("正在保存，请稍候。");return false}
  const next={notes:comments,...allocate(entries,issued),experiments:logs};
  let raw;
  try{raw=serialize(next)}
  catch{
    const error="记录格式或容量超限，请检查内容或先导出备份。";
    if($("exp-editor").open)$("exp-error").textContent=error;
    else if($("item-editor").open)$("item-error").textContent=error;
    else if($("editor").open)alert(error);
    else flash(error);
    return false;
  }
  // Only a single new opinion can be replayed safely on a newer snapshot.
  // Edits, imports and removals must never replace another tab's changes.
  const appendOnly=!dirty && entries===items && logs===experiments &&
    comments.length===notes.length+1 && notes.every((n,i)=>comments[i]===n);
  saving=true;
  dirty=true;
  try{
    if(snapshot!==undefined)await withStorageLock(()=>{
      const current=readStorage();
      if(current!==snapshot){
        warning="本机记录已在别处更改，未覆盖。";
        if(!appendOnly || current===null)return;
        const latest=decode(current,true);
        latest.notes.push(comments[comments.length-1]);
        raw=serialize(latest);
        Object.assign(next,latest);
      }
      writeSnapshot(raw);
      dirty=false;
      warning="";
    });
  }catch{
    warning="浏览器无法写入或确认记录。";
  }finally{saving=false}
  remember(next);
  draw(focusId);
  flash(dirty?"未保存。请导出备份后再刷新。":message);
  return true; // Accepted into this page, including drafts that can still be exported.
}
async function restore(){
  let raw;
  try{
    const current=localStorage.getItem(storageKey);
    raw=current??localStorage.getItem(legacyKey);
    if(raw!==null)remember(decode(raw,true));
    snapshot=raw;
    if(current===null && raw!==null){
      // Copy once, keeping the old export intact and checking for racing writes.
      await withStorageLock(()=>{
        if(readStorage()!==raw || localStorage.getItem(storageKey)!==null)return;
        writeSnapshot(serialize({notes,items,issued,experiments}));
        flash("已复制旧版条目、观察和意见，旧版备份保留。");
      });
    }
  }catch{
    if(snapshot!==undefined)warning="旧版记录已读取，暂时无法复制到新版。";
    else if(raw!==undefined){
      damaged=raw;
      warning="无法解析原记录，已保留原文。请备份后检查。";
    }else warning="浏览器禁止读取本机记录。";
    drawStorage();
  }
}
window.addEventListener("storage",event=>{
  if(dirty || snapshot===undefined || ![null,storageKey,legacyKey].includes(event.key))return;
  try{
    const current=readStorage();
    if(current===snapshot)return;
    // Another writer may not use Web Locks. Keep this page exportable if
    // a previously confirmed opinion is no longer in the stored snapshot.
    confirmed=new Set(current===null?[]:decode(current,true).notes.map(noteRevision));
    dirty=notes.some(n=>!confirmed.has(noteRevision(n)));
    warning="其他页面已更改本机记录。"+(dirty?"":"刷新可查看最新内容。");
  }catch{warning="无法核对本机记录，请先备份。"}
  if(dirty)draw();else drawStorage();
});
restore();
draw();
startReceiptUpdates();
function showDestination(hash){
  const destination=document.getElementById(hash.slice(1));
  if(!destination)return;
  if(destination.matches(".quick")){
    $("feedback-index").open=destination.open=true;
    destination.scrollIntoView({block:"center"});
    return;
  }
  const card=destination.closest("article");
  if(!card)return;
  const row=destination.closest("details.item");
  if(card.hidden || row?.hidden){active="";applyFilter()}
  if(row)row.open=true;
  const history=destination.closest(".work-history");
  if(history)history.open=true;
  const earlier=destination.closest(".earlier-receipts");
  if(earlier)earlier.open=true;
  if(destination.matches(".receipt"))destination.open=true;
  destination.scrollIntoView({block:"start"});
}
// Use one navigation per link. Opening on click AND hashchange can reopen
// an old event after a reader has already moved to another receipt by keyboard.
window.addEventListener("hashchange",event=>{
  if(event.newURL===location.href)showDestination(location.hash);
});
function revisitFeedback(event){
  const link=event.target.closest('a[href^="#"]');
  if(link && link.hash===location.hash && !event.ctrlKey && !event.metaKey &&
    !event.shiftKey && !event.altKey)showDestination(link.hash);
}
document.querySelector(".grid").addEventListener("click",revisitFeedback);
$("topics").addEventListener("click",event=>{
  const link=event.target.closest("a");
  if(link)showDestination(link.hash);
});
if(location.hash)showDestination(location.hash);
cards.forEach(c=>{
  c.querySelector(".add-item").onclick=()=>showItem(c);
  c.querySelector(".new").onclick=()=>showFeedback(c);
});
$("item-form").onsubmit=async e=>{
  e.preventDefault();
  const value=key=>$("item-"+key).value.trim();
  const title=value("title");
  if(!title){$("item-title").value="";$("item-title").reportValidity();return}
  const id=editing?editing.id:newId();
  const entry={id,no:selected.dataset.no,status:value("status"),title,scope:value("scope"),
    problem:value("problem"),solution:value("solution"),result:value("result"),
    author:value("author")||"匿名",at:new Date().toISOString()};
  if(editing && ["title","status","scope","problem","solution","result","author"].every(key=>editing[key]===entry[key])){
    $("item-editor").close();
    return;
  }
  const next=editing?items.map(x=>x.id===id?entry:x):[...items,entry];
  const reset=active && active!==entry.status;
  if(reset)active="";
  if(await save(notes,next,reset?"状态已更新，已显示全部条目。":"条目已保存在本机。",id)){
    $("item-editor").close();
    selected.querySelector('[data-id="'+id+'"]').scrollIntoView({block:"nearest"});
  }
};
$("cancel").onclick=()=>$("editor").close();
$("form").onsubmit=async e=>{
  e.preventDefault();
  const idea=$("idea").value.trim();
  if(!idea){$("idea").value="";$("idea").reportValidity();return}
  const record={no:selected.dataset.no,itemId:commentTarget,commentId:newId(),author:$("author").value.trim()||"匿名",kind:$("kind").value,idea,
    check:$("check").value.trim(),at:new Date().toISOString()};
  if(followParent)record.parentId=followParent.id;
  const row=commentTarget && findItem(commentTarget);
  const ref=row?"条目 "+row.dataset.number:"大类";
  if(await save([...notes,record],items,"意见已保存到"+ref+"。",commentTarget)){
    $("editor").close();
    reveal(row?commentTarget:null);
    $(ticketId(record))?.scrollIntoView({block:"nearest"});
    if(e.submitter?.id==="share-new")handoff(record,ticketId(record));
  }
};
$("copy").onclick=async()=>{
  const text=copyText();
  try{await navigator.clipboard.writeText(text);flash("已复制，可以粘贴到聊天。")}
  catch{$("output").value=text;$("manual").showModal();$("output").select()}
};
$("close").onclick=()=>$("manual").close();
function download(text,name){
  const blob=new Blob([text],{type:"application/json"});
  const a=document.createElement("a");a.href=URL.createObjectURL(blob);
  a.download=name;
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
$("export").onclick=()=>download(pack(),"duckfoundry-design-"+new Date().toISOString().replace(/[:.]/g,"-")+".json");
$("import").onclick=()=>$("file").click();
$("file").onchange=async()=>{
  const file=$("file").files[0];if(!file)return;
  try{
    if(file.size>4000000)throw Error();
    const incoming=decode(await file.text());
    await mergeData(incoming);
  }catch{flash("文件格式或版本不匹配，原记录保留。")}
  finally{$("file").value=""}
};
