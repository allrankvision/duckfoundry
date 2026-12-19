// Run with playwright-core on NODE_PATH and CHROME pointing to a Chromium executable.
// Uses a fresh profile, a temporary inbox, and no requests outside the test server.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {execFileSync, spawn} = require("node:child_process");
const {once} = require("node:events");
const {chromium} = require("playwright-core");

async function write(page, id, text, submit) {
  const row = page.locator('[data-id="'+id+'"]');
  await row.locator("summary .item-feedback").click();
  await page.fill("#idea", text);
  await page.click(submit ? "#share-new" : '#form button[type="submit"]');
  await page.locator("#editor").waitFor({state:"hidden"});
}

async function check() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "guide-check-"));
  const src = path.resolve(__dirname, "../docs");
  const docs = path.join(tmp, "docs");
  const tools = path.join(docs, "reader/guide");
  const python = process.env.PYTHON || "python3";
  const errors = [];
  let service, browser;
  try {
    fs.mkdirSync(path.join(docs, "feedback"), {recursive:true});
    fs.cpSync(path.join(src, "reader/guide"), tools, {recursive:true});
    fs.copyFileSync(path.join(src, "design-guide.md"), path.join(docs, "design-guide.md"));
    execFileSync(python, ["-B", "build.py"], {cwd:tools});
    service = spawn(python, ["-B", "-c", "import serve; s=serve.server(0); print(s.server_port,flush=True); s.serve_forever()"],
      {cwd:tools, stdio:["ignore", "pipe", "inherit"]});
    const port = await Promise.race([once(service.stdout,"data").then(([v])=>String(v).trim()),
      once(service, "exit").then(()=>{throw Error("Guide server stopped")})]);
    const url = "http://127.0.0.1:"+port+"/";
    browser = await chromium.launch({executablePath:process.env.CHROME});
    async function open(width, address) {
      const context = await browser.newContext({viewport:{width,height:900}});
      context.setDefaultTimeout(5500);
      context.on("page", p=>p.on("pageerror", error=>errors.push(error.message)));
      await context.route("**/*", r=>{
        const target=r.request().url();
        if(target.startsWith(url) || target.startsWith("file:"))return r.continue();
        errors.push("unexpected network request");
        return r.abort();
      });
      const p = await context.newPage();
      await p.goto(address);
      return p;
    }
    const file = pathToFileURL(path.join(docs, "design-guide.html")).href;
    const illustrated = await open(390,file+"#figures-open");
    // Compare item numbers, so new diagrams and status changes need no count edits.
    const registered = fs.readdirSync(tools).filter(name=>name.endsWith("_figures.js")).flatMap(name=>
      Array.from(fs.readFileSync(path.join(tools,name),"utf8").matchAll(/^\s*register\("(\d+\.\d+)"/gm),m=>m[1])
    ).sort();
    const unresolved = await illustrated.locator('.base[data-state="未解决"]').evaluateAll(
      rows=>rows.map(row=>row.dataset.number));
    const shown = ()=>illustrated.locator(".guide-figure svg:visible").evaluateAll(
      list=>list.map(svg=>svg.closest(".base").dataset.number).sort());
    const unresolvedFigures = registered.filter(number=>unresolved.includes(number));
    assert.deepEqual(await shown(),unresolvedFigures);
    if(unresolvedFigures.length)await illustrated.click("#show-figures");
    assert.deepEqual(await shown(),[]);
    await illustrated.click('[data-filter=""]');
    await illustrated.click("#show-figures");
    assert.deepEqual(await shown(),registered);
    for(const width of [320,390,736,1280]){
      await illustrated.setViewportSize({width,height:900});
      await illustrated.waitForFunction(()=>Array.from(document.querySelectorAll(".guide-figure svg")).every(
        svg=>svg.clientWidth>0 && svg.clientWidth===svg.viewBox.baseVal.width));
      const failures = await illustrated.evaluate(()=>{
        const issues=[];
        for(const f of document.querySelectorAll(".guide-figure")){
          const buttons=Array.from(f.querySelectorAll(".choices button"));
          for(const b of buttons.length?buttons:[null]){
            if(b)b.click();
            const svg=f.querySelector("svg"),rect=svg.getBoundingClientRect();
            if(!svg.childElementCount || !f.querySelector("figcaption").textContent)issues.push(f.id);
            for(const t of svg.querySelectorAll("text")){
              const r=t.getBoundingClientRect();
              if(r.left<rect.left-1 || r.right>rect.right+1 || r.top<rect.top-1 || r.bottom>rect.bottom+1)
                issues.push(f.id+" "+t.textContent);
            }
          }
        }
        if(document.documentElement.scrollWidth>innerWidth+2)issues.push("overflow");
        return issues;
      });
      assert.deepEqual(failures,[]);
    }
    await illustrated.goto(file+"#fig-2.2");
    await illustrated.reload();
    await illustrated.locator('[id="fig-2.2"] svg').waitFor({state:"visible"});
    assert((await illustrated.innerText('[id="fig-2.2"]')).includes("157155"));
    await illustrated.close();
    console.log("PASS: filtered diagrams, individual anchors, all views and responsive labels");
    if(process.env.GUIDE_PREVIOUS) {
      // Swap only the HTML at the same temporary file URL, like an in-place upgrade.
      const target = path.join(docs,"design-guide.html");
      const current = fs.readFileSync(target);
      fs.copyFileSync(process.env.GUIDE_PREVIOUS,target);
      const old = await open(1280,file);
      await write(old,"core-2-2","旧版原地升级样例",false);
      const prior = await old.locator(".note").getAttribute("id");
      fs.writeFileSync(target,current);
      await old.reload();
      assert((await old.innerText("#follow-list")).includes("旧版原地升级样例"));
      await old.locator('#follow-list a[href="#'+prior+'"]').click();
      assert(await old.isVisible("#"+prior+" .handoff"));
      console.log("PASS: previous file upgraded in place, draft and ticket retained");
    }
    const p = await open(390, file);
    assert(await p.isHidden("#receipt-sync"));
    await write(p, "core-6-3", "个人对照", false);
    await write(p, "core-2-2", "模拟意见 A", true);
    const draft = await p.inputValue("#handoff-preview");
    const packet = JSON.parse(draft);
    assert.equal(packet.idea,"模拟意见 A");
    assert(!draft.includes("个人对照"));
    assert(await p.isHidden("#handoff-submit"));
    const link = new URL(await p.getAttribute("#handoff-github", "href"));
    assert.equal(link.pathname, "/allrankvision/duckfoundry/issues/new");
    assert.deepEqual([...link.searchParams], [["title","[设计指导] "+packet.id]]);
    await p.click("#handoff-close");
    await p.reload();
    assert(await p.isVisible("#follow-list"));
    assert.equal(await p.locator("#follow-list li").count(), 2);
    await p.locator('#follow-list a[href="#'+packet.id+'"]').click();
    assert(await p.isVisible("#"+packet.id+" .note-status"));
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2), false);
    const second = await p.context().newPage();
    await second.goto(file);
    await write(p,"core-2-1","先写入",false);
    await write(second,"core-2-1","旧标签页追加",false);
    await p.reload();
    assert.equal(await p.locator("#follow-list li").count(),4);
    const blocked = await open(390,file);
    await blocked.evaluate(()=>{Storage.prototype.setItem=()=>{}});
    await write(blocked,"core-2-1","模拟浏览器静默拒写",false);
    assert((await blocked.innerText("#follow-list")).includes("未保存"));
    assert(await blocked.isVisible("#storage-export"));
    const bad = await open(390,file);
    await bad.evaluate(()=>localStorage.setItem("duckfoundry.design-guide.v1","{bad"));
    await bad.reload();
    await write(bad,"core-2-1","不应改写原记录",false);
    assert.equal(await bad.evaluate(()=>localStorage.getItem("duckfoundry.design-guide.v1")), "{bad");
    assert(await bad.isVisible("#storage-original"));
    const q = await open(1280,url);
    assert.equal(await q.locator("#follow-list li").count(),0);
    for (let i=0;i<2;i++) {
      await q.setInputFiles("#file",{name:"synthetic.json",mimeType:"application/json",buffer:Buffer.from(draft)});
      await q.waitForFunction(()=>!document.getElementById("file").value);
    }
    assert.equal(await q.locator("#follow-list li").count(),1);
    await q.locator("#follow-list a").click();
    await q.locator("#"+packet.id+" .handoff").click();
    assert.deepEqual(JSON.parse(await q.inputValue("#handoff-preview")), packet);
    assert.deepEqual(fs.readdirSync(path.join(docs,"feedback")),[]);
    await q.route("**/feedback",r=>r.abort(),{times:1});
    await q.click("#handoff-submit");
    await q.waitForFunction(()=>document.getElementById("handoff-note").textContent.includes("未确认"));
    assert.equal(await q.locator("#"+packet.id+" .note-status").textContent(),"仅本机");
    await q.click("#handoff-submit");
    await q.locator("#handoff").waitFor({state:"hidden"});
    assert((await q.innerText("#follow-list")).includes("待 Codex 阅读"));
    await q.evaluate(()=>localStorage.clear()); // only the isolated, ephemeral test page
    await q.reload();
    assert((await q.innerText("#follow-list")).includes("待 Codex 阅读"));
    await write(q,"core-6-3","模拟意见 B",true);
    await q.click("#handoff-submit");
    await q.locator("#handoff").waitFor({state:"hidden"});
    const r = await open(390,url);
    assert.equal(await r.locator("#follow-list li").count(),2);
    assert(!(await r.content()).includes("个人对照"));
    assert.equal(await r.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2), false);
    const cli = (...args)=>execFileSync(python,["-B","feedback.py",...args],{cwd:tools,encoding:"utf8"});
    assert(cli("pending").includes("未读 2"));
    const id = "#"+packet.id;
    await r.fill("#follow-search",packet.id);
    const itemState = await r.getAttribute('[data-id="core-2-2"]',"data-state");
    const itemFilter = r.locator('[data-filter="'+itemState+'"]');
    await itemFilter.click();
    await r.locator("#follow-list a").click();
    await r.click('[data-id="core-2-2"] .exp-toggle');
    await r.click(id+" .follow-up");
    await r.fill("#idea","未交接的追问");
    await r.locator("#idea").evaluate(el=>el.setSelectionRange(1,4));
    const version = await r.evaluate(()=>performance.timeOrigin);
    const original = await r.evaluate(async()=>await (await fetch("/feedback/receipts")).json());
    cli("read", packet.id,"--by","Codex/模拟","-m","模拟阅读回执");
    await r.evaluate(()=>window.dispatchEvent(new Event("focus")));
    await r.waitForFunction(()=>document.querySelector("#follow-list").textContent.includes("待答复"));
    assert((await r.textContent(id+" .note-status")).includes("已读"));
    cli("reply",packet.id,"--by","Codex/模拟","-m","模拟答复内容");
    cli("verify",packet.id,"--by","Codex/模拟","-m","模拟验证计划");
    // Leave the tab alone for a real polling cycle, even with a modal editor open.
    await r.waitForFunction(()=>document.querySelector("#follow-list").textContent.includes("已答复 · 待验证"),null,{timeout:15500});
    assert.deepEqual(await r.locator("#idea").evaluate(el=>[el.value,el.selectionStart,el.selectionEnd,el===document.activeElement]),
      ["未交接的追问",1,4,true]);
    await r.click("#cancel");
    assert((await r.innerText(id)).includes("模拟答复内容"));
    assert((await r.innerText(id+" .note-status")).includes("已答复 · 待验证"));
    assert.equal(await r.inputValue("#follow-search"),packet.id);
    assert.equal(await itemFilter.getAttribute("aria-pressed"),"true");
    assert(await r.isVisible("#observations-core-2-2"));
    assert.equal(await r.locator(id+" .receipt").count(),3);
    for(const bad of [route=>route.abort(),route=>route.fulfill({json:original})]){
      await r.route("**/feedback/receipts",bad,{times:1});
      await r.click("#receipt-refresh");
      await r.waitForFunction(()=>document.getElementById("receipt-alert").classList.contains("warn"));
      assert.equal(await r.locator(id+" .receipt").count(),3);
      await r.click("#receipt-refresh");
      await r.waitForFunction(()=>!document.getElementById("receipt-alert").classList.contains("warn"));
    }
    cli("close",packet.id,"--by","Codex/模拟","-m","模拟结案");
    cli("reopen",packet.id,"--by","Codex/模拟","-m","模拟重开");
    await r.click("#receipt-refresh");
    await r.waitForFunction(()=>document.querySelector("#follow-list").textContent.includes("重新跟进"));
    assert.equal(await r.evaluate(()=>performance.timeOrigin),version);
    assert.equal(await r.locator(id+" .receipt").count(),5);
    assert.equal(await r.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);
    console.log("PASS: live read/reply/verify, preserve draft, reject stale data, recover and reopen without reload");
    assert.deepEqual(errors,[]);
    console.log("PASS: draft reload, single transfer, retry, fresh browser, receipts, 390/1280 px");
  } finally {
    if(browser)await browser.close();
    if(service && service.exitCode===null){service.kill(); await once(service,"exit")}
    fs.rmSync(tmp,{recursive:true,force:true});
  }
}
check().catch(e=>{console.error(e);process.exitCode=1});
