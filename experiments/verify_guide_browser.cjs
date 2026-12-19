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
    cli("read", packet.id,"--by","Codex/模拟","-m","模拟阅读回执");
    await r.reload();
    assert((await r.innerText("#follow-list")).includes("待答复"));
    cli("reply",packet.id,"--by","Codex/模拟","-m","模拟答复内容");
    await r.reload();
    await r.locator('#follow-list a[href="#'+packet.id+'"]').click();
    assert((await r.innerText("#"+packet.id)).includes("模拟答复内容"));
    assert.deepEqual(errors,[]);
    console.log("PASS: draft reload, single transfer, retry, fresh browser, receipts, 390/1280 px");
  } finally {
    if(browser)await browser.close();
    if(service && service.exitCode===null){service.kill(); await once(service,"exit")}
    fs.rmSync(tmp,{recursive:true,force:true});
  }
}
check().catch(e=>{console.error(e);process.exitCode=1});
