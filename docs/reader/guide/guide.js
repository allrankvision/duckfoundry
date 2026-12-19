"use strict";
const $=id=>document.getElementById(id);
// M2 exports and local drafts retain their stable item and comment identities.
const legacyKey="microduck-m2.guide.draft-01", storageKey="duckfoundry.design-guide.v1";
const types=["猜测","反例","建议","疑问"];
const states=["未解决","验证中","已解决"], colors=["bad","open","ok"];
const cards=Array.from(document.querySelectorAll("article"));
const categories=new Set(cards.map(c=>c.dataset.no));
const question=no=>$("q"+no).querySelector("h2").textContent;
const category=c=>c.querySelector(".section").textContent.trim();
const filters=Array.from(document.querySelectorAll("[data-filter]"));
const resultLabel=status=>({"未解决":"下一步","验证中":"验证进展","已解决":"结果与证据"})[status];
let notes=[],items=[],experiments=[],selected,editing=null,active="",timer,writable=true;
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
let issued=new Map(),commentTarget=null,moving=null;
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
function decode(raw,local=false){
  const data=JSON.parse(raw);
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
    if(!valid(n) || !types.includes(n.kind) || !str(n.idea,1200) || !n.idea.trim() || !str(n.check,500) ||
       (n.itemId!=null && ids.get(n.itemId)!==n.no) ||
       (n.commentId!==undefined && !validId(n.commentId)) ||
       (n.movedAt!==undefined && !validTime(n.movedAt)))throw Error();
    return {no:n.no,author:n.author,kind:n.kind,idea:n.idea,check:n.check,at:n.at,
      itemId:n.itemId??null,movedAt:n.movedAt,commentId:n.commentId};
  });
  const registry=new Map(),reserved=new Set(builtins.values());
  if(local && data.issued){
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
const noteKey=n=>JSON.stringify([n.no,n.at,n.author,n.kind,n.idea,n.check,n.commentId]);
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
  save([...comments.values()],planned.items,"已合并，新增 "+added+" 条，更新 "+updates+" 条。"+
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
function renderNote(c,n){
  const item=node("div","","note"),by=byline(n),buttons=node("div","","action");
  const move=node("button","调整归属","move-note"),remove=node("button","移除","remove-note");
  move.onclick=()=>{
    moving=n;
    selected=c;
    $("move-category").textContent=category(c);
    $("excerpt").textContent=n.idea;
    $("move-to").replaceChildren(new Option("整个大类",""));
    for(const row of c.querySelectorAll(".item")){
      $("move-to").add(new Option(reference(row),row.dataset.id));
    }
    $("move-to").value=n.itemId||"";
    $("move").showModal();
  };
  remove.onclick=()=>{
    if(confirm("从本机移除这条意见？已导出的副本将保留。"))save(notes.filter(x=>x!==n),items,"已移除意见");
  };
  buttons.append(move,remove);by.append(buttons);
  item.append(by,node("p",n.idea));
  if(n.check)item.append(node("p","验证思路　"+n.check,"test"));
  return item;
}
function showFeedback(c,row=null){
  selected=c;
  commentTarget=row?row.dataset.id:null;
  $("section").textContent=category(c)+(row?" · 条目意见":" · 大类意见");
  $("heading").textContent=row?reference(row):question(c.dataset.no);
  $("idea").value=$("check").value="";
  $("kind").selectedIndex=0;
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
$("move-form").onsubmit=e=>{
  e.preventDefault();
  const target=$("move-to").value||null;
  if(moving.itemId===target){$("move").close();return}
  const changed={...moving,itemId:target,movedAt:new Date().toISOString()};
  if(save(notes.map(n=>n===moving?changed:n),items,"意见已移至"+(target?findItem(target).dataset.number:"大类")+"。",target)){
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
$("exp-form").onsubmit=e=>{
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
  if(save(notes,items,editExp?"已更新本轮观察。":"已为 "+expTarget.dataset.number+" 添加一条观察。",id,logs)){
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
    const area=c.querySelector(".notes");
    area.replaceChildren();
    const list=c.querySelector(".items");
    const closed=new Set();
    for(const el of list.querySelectorAll(".personal")){
      if(!el.open)closed.add(el.dataset.id);
      el.remove();
    }
    const local=items.filter(n=>n.no===c.dataset.no);
    for(const n of local)list.append(renderItem(c,n,n.id===focusId || !closed.has(n.id)));
    orderItems(list);
    const threads=new Map();
    for(const n of notes.filter(n=>n.no===c.dataset.no)){
      if(!n.itemId)area.append(renderNote(c,n));
      else{
        if(!threads.has(n.itemId))threads.set(n.itemId,[]);
        threads.get(n.itemId).push(n);
      }
    }
    for(const row of list.querySelectorAll(".item")){
      const button=row.querySelector(".item-feedback");
      renderLog(row,logs.get(row.dataset.id)||[]);
      const related=threads.get(row.dataset.id)||[];
      button.textContent="写意见";
      if(related.length)button.append(node("span",String(related.length),"note-count"));
      button.setAttribute("aria-label","给条目 "+row.dataset.number+" 写意见，已有 "+related.length+" 条意见");
      button.onclick=e=>{e.preventDefault();e.stopPropagation();showFeedback(c,row)};
      row.querySelector(".thread").replaceChildren(...related.map(n=>renderNote(c,n)));
    }
  }
  const total=notes.length+items.length+experiments.length;
  $("export").disabled=$("copy").disabled=!total;
  $("copy").textContent=total?"复制记录 ("+total+")":"复制记录";
  $("storage").classList.toggle("warn",!writable);
  $("storage").textContent=(writable?"个人条目、实验观察和意见仅保存在本机浏览器，可复制或导出。":"浏览器不能保存。请在关闭前导出备份。")+"导入时同一条目或同一次实验保留较新修改，独立实验分别保留。重号条目会自动改号，实验和意见随条目保留。";
  applyFilter();
}
function copyText(){
  const blocks=["鸭造 DuckFoundry · 项目设计指导"];
  const comment=n=>n.author+"（"+n.kind+"）　"+n.idea+(n.check?"\n验证思路　"+n.check:"");
  for(const c of cards){
    const no=c.dataset.no;
    const localNotes=notes.filter(n=>n.no===no);
    const lines=[];
    const general=localNotes.filter(n=>!n.itemId);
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

function save(comments,entries,message,focusId=null,logs=experiments){
  const plan=allocate(entries,issued);
  const raw=pack(comments,plan.items,plan.issued,logs);
  if(comments.length+entries.length+logs.length>1000 || new Blob([raw]).size>4000000){
    const error="内容过多，请先导出备份，再分批处理。";
    if($("exp-editor").open)$("exp-error").textContent=error;
    else if($("item-editor").open)$("item-error").textContent=error;
    else if($("editor").open)alert(error);
    else flash(error);
    return false;
  }
  notes=comments;experiments=logs;items=plan.items;issued=plan.issued;
  try{if(writable)localStorage.setItem(storageKey,raw)}catch{writable=false}
  draw(focusId);
  flash(writable?message:"仅本页保存，请立即导出备份。");return true;
}
try{
  const current=localStorage.getItem(storageKey);
  const raw=current??localStorage.getItem(legacyKey);
  if(raw){
    ({notes,items,issued,experiments}=decode(raw,true));
    if(current===null){
      // Copy once. Leaving the original untouched also protects deleted and renumbered items.
      localStorage.setItem(storageKey,pack(notes,items,issued));
      flash("已复制旧版条目、观察和意见，旧版备份保留。");
    }
  }
}catch{writable=false}
draw();
function showDestination(hash){
  const destination=document.getElementById(hash.slice(1));
  if(!destination)return;
  const card=destination.closest("article");
  if(!card)return;
  const isItem=destination.matches("details.item");
  if(card.hidden || (isItem && destination.hidden)){active="";applyFilter()}
  if(isItem)destination.open=true;
  destination.scrollIntoView({block:"start"});
}
window.addEventListener("hashchange",()=>showDestination(location.hash));
$("topics").addEventListener("click",event=>{
  const link=event.target.closest("a");
  if(link)showDestination(link.hash);
});
if(location.hash)showDestination(location.hash);
cards.forEach(c=>{
  c.querySelector(".add-item").onclick=()=>showItem(c);
  c.querySelector(".new").onclick=()=>showFeedback(c);
});
$("item-form").onsubmit=e=>{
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
  if(save(notes,next,reset?"状态已更新，已显示全部条目。":"条目已保存在本机。",id)){
    $("item-editor").close();
    selected.querySelector('[data-id="'+id+'"]').scrollIntoView({block:"nearest"});
  }
};
$("cancel").onclick=()=>$("editor").close();
$("form").onsubmit=e=>{
  e.preventDefault();
  const idea=$("idea").value.trim();
  if(!idea){$("idea").value="";$("idea").reportValidity();return}
  const record={no:selected.dataset.no,itemId:commentTarget,commentId:newId(),author:$("author").value.trim()||"匿名",kind:$("kind").value,idea,
    check:$("check").value.trim(),at:new Date().toISOString()};
  const ref=commentTarget?"条目 "+findItem(commentTarget).dataset.number:"大类";
  if(save([...notes,record],items,"意见已保存到"+ref+"。",commentTarget)){
    $("editor").close();
    reveal(commentTarget);
  }
};
$("copy").onclick=async()=>{
  const text=copyText();
  try{await navigator.clipboard.writeText(text);flash("已复制，可以粘贴到聊天。")}
  catch{$("output").value=text;$("manual").showModal();$("output").select()}
};
$("close").onclick=()=>$("manual").close();
$("export").onclick=()=>{
  const blob=new Blob([pack()],{type:"application/json"});
  const a=document.createElement("a");a.href=URL.createObjectURL(blob);
  a.download="duckfoundry-design-"+new Date().toISOString().replace(/[:.]/g,"-")+".json";
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
};
$("import").onclick=()=>$("file").click();
$("file").onchange=async()=>{
  const file=$("file").files[0];if(!file)return;
  try{
    if(file.size>4000000)throw Error();
    const incoming=decode(await file.text());
    mergeData(incoming);
  }catch{flash("文件格式或版本不匹配，原记录保留。")}
  finally{$("file").value=""}
};
