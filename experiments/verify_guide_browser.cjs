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
    fs.mkdirSync(path.join(docs, "m2"));
    fs.copyFileSync(path.join(src,"m2/design-guide.html"),path.join(docs,"m2/design-guide.html"));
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
    const board=await open(1280,file);
    for(const width of [320,390,810,1280]){
      await board.setViewportSize({width,height:900});
      const failures=await board.evaluate(()=>{
        const bad=[],get=id=>document.getElementById("d-"+id);
        for(const [id,state] of [["open","未解决"],["checking","验证中"]]){
          get(id).click();
          const rows=Array.from(document.querySelectorAll('.base[data-state="'+state+'"]'),r=>r.dataset.number).sort();
          if(rows.join()!==Array.from(get("choose").options,o=>o.value).sort().join())bad.push(state);
          for(const no of rows){
            get("choose").value=no;
            get("choose").dispatchEvent(new Event("change"));
            const compact=!get("switch").hidden;
            const controls=compact?get("panel").options:get("views").children;
            if(!controls.length || compact!==get("views").hidden)bad.push(no+" missing navigation");
            for(const b of controls){
              if(compact){
                get("panel").value=b.value;
                get("panel").dispatchEvent(new Event("change"));
              }else b.click();
              const title=b.textContent;
              if(compact && !get("source").textContent.startsWith((b.index+1)+" / "+controls.length+" · "))
                bad.push(no+" panel number");
              const svg=get("plot"),rect=svg.getBoundingClientRect();
              if(!svg.childElementCount || !get("caption").textContent || get("prompt").dataset.panel!==title ||
                 !get("ref").textContent.includes(state+" "+no+" · "+title+" · ") ||
                 document.documentElement.scrollWidth>innerWidth+2)bad.push(no+" "+title);
              for(const t of svg.querySelectorAll("text")){
                const r=t.getBoundingClientRect();
                if(r.left<rect.left-1 || r.right>rect.right+1 || r.top<rect.top-1 || r.bottom>rect.bottom+1)
                  bad.push(no+" "+title+" "+t.textContent);
              }
            }
          }
        }
        return bad;
      });
      assert.deepEqual(failures,[]);
    }
    // Published links are positional. Keep existing addresses when adding panels.
    for(const [key,label] of [["2.2-6","相同读数的反例"],["2.4-5","等待会影响几次发送"],
      ["2.4-6","跳过一次派发"],["3.1-4","卸力后的支撑"],["3.1-5","摩擦变化的时段"],
      ["4.1-3","采样混叠"],["4.1-4","打点晚了 0.90 ms"],
      ["2.2-7","重传前后"],["2.2-8","诊断会漏记吗"],["3.1-6","哪些试次触发了补偿"],
      ["4.1-5","时间戳从哪里算"],["2.4-7","新帧能赶上吗"],["3.1-7","退出时再出故障"],
      ["4.1-6","头到底晃了多少"],["7.1-3","串口一拍要多久"],["2.2-9","封存前谁还在写"],
      ["2.1-4","同拍到的新包"],["2.2-10","提速能救回吗"],["2.2-11","记录来自同一轮吗"],
      ["2.4-8","没超时也会跳号"],["3.1-8","回调停下之后"],["3.1-9","重启后旧意图还有效吗"],
      ["2.1-5","新指令到时还来得及吗"],["2.2-14","加入下行指令之后"],
      ["2.2-32","少算一个字节会怎样"],["2.1-16","同样的停顿，究竟等在哪一步"],["3.2-19","关闭服务出错，还能发出停止吗"],["3.2-20","日志线程退出，记录保存了吗"],["4.1-11","相机也会看错头晃吗"],["4.1-12","哪些头晃能可靠分辨"],["4.1-13","视频里头和机身一起动吗"],["4.1-14","横移能排除机身带动吗"],["4.1-15","头部慢摆能解释越限吗"],["4.1-16","偏航减弱后还会越限吗"],["2.1-17","没过期，为什么还没通过"],["2.4-18","查长间隔会漏掉哪一帧"],["2.2-33","异常记录满了，哪些还能查"],["2.2-34","拒发时，确认包到了哪里"],
      ["7.2-2","有回包就有电压读数吗"],["1.2-4","回显不变时，IMU 还在更新吗"],["1.2-5","重复一拍会改变哪些动作"],["1.2-6","旧样本会让站稳提前达标吗"],["1.2-7","整毫秒会漏掉哪些间隔"],["1.2-8","刷新时间能定位计算瓶颈吗"],["2.1-18","收齐 2004 帧，为什么还要查"],["2.4-19","回调间隔里，哪一段最长"],["2.4-20","分小块就能避免等待吗"],["2.4-21","中途导出会打断观测吗"],["2.4-22","最后一次读回后，回调间隔还会变长吗"],["2.4-23","导出时新来的反馈还能留下吗"],["2.4-24","收尾变快，为什么还会漏调度"],["2.4-25","哪种读回方式更少打断调度"],["2.4-26","分段编码能消除锁等待吗"],["2.4-27","发送还没返回，接收线程能拿到锁吗"],["2.4-28","停止时能撤回还没写出的包吗"],["2.4-29","重连后能接收，就能发出停止吗"],["2.4-30","编号相同，就是刚才那次发送吗"],["2.4-31","五处过期，哪里还能提前发送"],["2.2-35","有预算，为什么还没重试"],["2.2-36","重试在哪一步用完预算"],["2.2-37","重试前处理过确认吗"],["2.2-38","同样漏五帧，停在哪里"],["2.2-39","缺帧前主机已解码上一帧吗"],["2.2-40","编号绕回后还能对上同一段吗"],["2.2-41","注册占了一段，腾出来够用吗"],["2.2-42","收到确认时，上层读完了吗"],["2.2-43","现有记录能看出 Router 版本吗"],["2.2-44","累计统计会漏掉停读吗"],["3.2-21","停止返回后，下游取到了吗"],["6.1-7","对齐时钟能消除预测偏差吗"],["6.1-8","卸力后还要回到固定起点吗"],["6.1-9","为什么回坐后才报停止"],["6.1-10","关节读数变化能预警吗"],["6.1-11","换一批记录还能预警吗"],["6.1-12","双髋修正前后都越限吗"],["6.1-13","哪种晃动打断站稳"],["6.1-14","迟到的站稳能算通过吗"],["6.1-15","模型会把超时误判为站稳吗"],["6.1-16","哪一轴的误差最容易打断计时"],["6.1-17","偏航读数回落能提前预警吗"],["6.1-18","偏航反馈变化能区分越限和正常片段吗"],["6.1-19","预测首拍运动能避免中止吗"],
      ["2.1-19","刚收到的反馈有多旧"],
      ["2.1-20","卸力指令 4968 能引用哪一帧"],
      ["2.1-21","哪一步能发现反馈过期"],
      ["2.1-22","换入新指令前旧反馈是否仍有效"],
      ["2.1-23","换入新指令后还要查旧反馈吗"],["2.1-24","来包恢复后会自动继续吗"],["2.1-25","连缺三帧还能继续吗"],["2.1-26","截止前收到，为什么仍然过期"],["2.1-27","最后取用前，本机写完了吗"],["2.1-28","错过取用时，指令走到了哪一步"],["2.1-29","数据已到，取用前处理一次有用吗"],["2.1-30","双线程交接会多等一拍吗"],["2.1-31","控制停住后，何时发现过期"],["3.2-22","最后检查之后还能撤回吗"],
      ["3.2-23","主控不再发送时，舵机会自己卸力吗"],["3.2-24","零来源卸力包到了，哪一拍采用"],["3.2-25","旧回包会推迟报警吗"],["3.2-26","最后一次检查后，还剩多久"],["3.2-27","同号停止包在哪一拍采纳"],["3.2-28","检查通过后，提交还能等多久"],["3.2-29","写入计数增加，舵机收到目标了吗"],["3.2-30","卸力请求卡住时，故障记下了吗"],["3.2-31","控制任务不返回，谁能读到故障"],["3.2-32","旧帧会读到新故障吗"],["3.2-33","漏看一拍，还能确认上一份输出吗"],["3.2-34","UNO Q 的定时器能独立断能吗"],["3.2-35","到期提醒能拦住哪一步"],["3.2-36","15 路读回通过能证明什么"],["3.2-37","中断后还能回蹲吗"],
      ["7.2-3","电压包刚收到，读数也一定新吗"],
      ["7.2-4","收齐反馈，能知道每一路最低电压吗"],
      ["7.2-5","电压记录能和本轮通信记录一起核对吗"],
      ["7.2-6","诊断最慢和错过截止时间发生在同一拍吗"],
      ["7.2-7","临时卸力诊断结束后，原程序能完整恢复吗"],["7.2-8","新版诊断需要多核对哪些路径"],
      ["2.1-15","两轮最长等待出在同一段吗"],["2.2-31","提前写出，拒发少了吗"],["2.4-17","读完的反馈还来得及用吗"],["3.2-17","停止返回后，谁又发了一包"],["3.2-18","拦住迟发就能确认卸力吗"],
      ["2.1-14","回收少了，过期也少了吗"],["2.2-30","缺帧处等得最久吗"],["2.4-16","派发没有跳号，为什么还会晚"],
      ["2.1-12","回收内存时一定会停吗"],["2.1-13","少花时间回收，写入更快吗"],["2.2-28","96 行能留下哪些异常"],["2.2-29","能查到就等于送到了吗"],["3.2-16","停止能撤回在途通知吗"],
      ["2.2-26","记录满了先保留什么"],["2.1-11","晚了 36 微秒会怎样"],["2.2-27","读不回来是缺帧吗"],["2.4-15","最后一帧去了哪里"],
      ["2.1-10","这条指令有多新"],["2.2-25","哪段计算耽误了派发"],["2.4-14","什么时候查过期"],["3.2-15","恢复后补记来得及吗"],["6.1-6","模型看到了保持时的峰值吗"],
      ["2.1-9","慢在哪一步更要紧"],["2.2-24","补齐缺帧会怎样"],["2.4-13","推理暂停时谁还在发"],["3.2-13","停止能等计算结束吗"],["3.2-14","串口返回说明什么"],["1.2-3","哪些窗读到旧样本"],["4.1-10","换个时刻会选错频率吗"],
      ["2.1-8","后一帧等在哪儿"],["2.2-23","过期和缺帧谁在前"],["2.4-12","第 157155 帧能留下吗"],["3.2-11","请求何时选中入口"],["3.2-12","哪类帧能发往舵机"],
      ["2.2-21","哪一程在等"],["2.2-22","日志配错会怎样"],["2.1-7","状态全收就来得及吗"],["2.4-11","短包能让指令赶上吗"],["3.2-10","换入口能挡住旧请求吗"],["6.1-5","进入保持后还准吗"],
      ["2.2-20","失败后记录还会变吗"],["2.4-10","停止后还会派发吗"],["3.2-9","入口就绪前能启动吗"],["4.1-9","高频关系能跨批次吗"],
      ["2.2-19","读完一页会漏掉什么"],["2.1-6","读完了就能继续用吗"],["2.4-9","送到后有几条被覆盖"],["3.2-8","重连后谁收尾"],["6.1-4","两份归档有几批独立数据"],
      ["2.2-18","分开连接后还会排队吗"],["3.2-6","注册时还能处理卸力吗"],["3.2-7","旧启动请求能重新生效吗"],
      ["2.2-17","读回卡住还能发停止吗"],["3.2-5","读回会拖住卸力吗"],
      ["4.1-8","机身和头一起晃吗"],["2.2-16","分批读回会漏检吗"],["3.2-3","停止能取消排队启动吗"],
      ["3.2-4","清队能挡住迟到的指令吗"],
      ["2.2-15","读回能赶上吗"],["3.1-11","重启后标识会重复吗"],["3.1-12","卸力会清除超时故障吗"],["3.1-13","起立时的俯仰"],["3.1-14","站稳计时为什么清零"],["3.1-15","一帧误差与持续偏差"],["3.1-16","左脚还有多少余量"],["3.1-17","哪只脚更接近上限"],["3.1-18","接触设置与漏报"],["3.1-19","漏报会改变指令吗"],
      ["2.2-12","换成 C++ 会更快吗"],["2.2-13","等窗口全空值得吗"],
      ["3.1-10","新授权挡住了什么"],["3.2-1","停止请求到了吗"],
      ["3.2-2","最后一次检查之后"],["4.1-7","其他关节也在动吗"]]){
      await board.goto(file+"#discuss-"+key);
      await board.waitForFunction(text=>document.getElementById("d-prompt").dataset.panel===text,label);
    }
    await board.goto(file+"#figures-checking");
    await board.waitForFunction(()=>document.querySelector('[data-filter="验证中"]').ariaPressed==="true");
    assert.deepEqual(await board.locator(".guide-figure svg:visible").evaluateAll(
      list=>list.map(svg=>svg.closest(".base").dataset.number).sort()),
      await board.locator('.base[data-state="验证中"]').evaluateAll(rows=>rows.map(row=>row.dataset.number).sort()));
    await board.close();
    console.log("PASS: both discussion states, all panel prompts, citations, captions and responsive graphics");
    if(process.env.GUIDE_PREVIOUS) {
      // Swap only the HTML at the same temporary file URL, like an in-place upgrade.
      const target = path.join(docs,"design-guide.html");
      const current = fs.readFileSync(target);
      fs.copyFileSync(process.env.GUIDE_PREVIOUS,target);
      const old = await open(1280,file);
      await write(old,"core-2-2","旧版原地升级样例",false);
      const prior = await old.locator(".note").filter({hasText:"旧版原地升级样例"}).getAttribute("id");
      fs.writeFileSync(target,current);
      await old.reload();
      assert((await old.innerText("#follow-list")).includes("旧版原地升级样例"));
      await old.locator('#follow-list a[href="#'+prior+'"]').click();
      assert(await old.isVisible("#"+prior+" .handoff"));
      console.log("PASS: previous file upgraded in place, draft and ticket retained");
    }
    const p = await open(390, file);
    assert(await p.isHidden("#receipt-sync"));
    // A unique marker cannot coincide with text documenting the privacy test.
    const privateNote="个人对照-"+require("node:crypto").randomUUID();
    await write(p, "core-6-3", privateNote, false);
    await write(p, "core-2-2", "模拟意见 A", true);
    const draft = await p.inputValue("#handoff-preview");
    const packet = JSON.parse(draft);
    assert.equal(packet.idea,"模拟意见 A");
    assert(!draft.includes(privateNote));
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
    const legacy = await open(390,url);
    await legacy.click("#m2-backup");
    await legacy.locator("#message").waitFor();
    assert.equal(legacy.url(),url+"docs/m2/design-guide.html#backup");
    assert.equal(await legacy.locator("#guide").getAttribute("href"),"../design-guide.html");
    await legacy.close();
    console.log("PASS: linked legacy export view served with the backup fragment");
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
    const submitted=q.locator("#"+packet.id);
    assert(await submitted.locator(".handoff").isHidden());
    await submitted.locator(".work-history>summary").click();
    assert(await submitted.locator(".handoff").isVisible());
    assert(await submitted.locator(".remove-note").isVisible());
    assert(await submitted.locator(".follow-up").isVisible());
    await q.evaluate(()=>localStorage.clear()); // only the isolated, ephemeral test page
    await q.reload();
    assert((await q.innerText("#follow-list")).includes("待 Codex 阅读"));
    await write(q,"core-6-3","模拟意见 B",true);
    await q.click("#handoff-submit");
    await q.locator("#handoff").waitFor({state:"hidden"});
    const r = await open(390,url);
    assert.equal(await r.locator("#follow-list li").count(),2);
    assert(!(await r.content()).includes(privateNote));
    assert.equal(await r.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2), false);
    const cli = (...args)=>execFileSync(python,["-B","feedback.py",...args],
      {cwd:tools,encoding:"utf8",stdio:["ignore","pipe","pipe"]});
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
    await r.evaluate(()=>window.dispatchEvent(new Event("focus")));
    await r.waitForFunction(()=>document.querySelector("#follow-list .work-index")?.textContent==="供参考");
    assert.match(await r.innerText("#follow-count"),/供参考 1/);
    assert.doesNotMatch(await r.innerText("#follow-count"),/跟进中/);
    assert.doesNotMatch(await r.innerText(id+" .work-summary"),/待接手|责任会话|实施进度/);
    // The editor remains modal while the index receives new events.
    const setIndexField=(selector,value,event)=>r.locator(selector).evaluate((el,[value,event])=>{
      el.value=value;
      el.dispatchEvent(new Event(event));
    },[value,event]);
    await setIndexField("#follow-search","","input");
    assert.deepEqual(await r.locator("#follow-list .work-index").allTextContents(),["已收录 · 待 Codex 阅读","供参考"]);
    await setIndexField("#follow-decision","跟进中","change");
    assert.equal(await r.locator("#follow-list li").count(),0);
    await setIndexField("#follow-search",packet.id,"input");
    assert.match(cli("pending"),/待跟进 0\s+供参考 1/);
    console.log("PASS: answered discussion stays visible without generating an assignment");
    cli("verify",packet.id,"--by","Codex/模拟","-m","模拟验证计划");
    // Leave the tab alone for a real polling cycle, even with a modal editor open.
    await r.waitForFunction(()=>document.querySelector("#follow-list .work-index")?.textContent==="待验证",null,{timeout:15500});
    assert.deepEqual(await r.locator("#idea").evaluate(el=>[el.value,el.selectionStart,el.selectionEnd,el===document.activeElement]),
      ["未交接的追问",1,4,true]);
    await r.click("#cancel");
    assert((await r.innerText(id)).includes("模拟答复内容"));
    assert((await r.innerText(id+" .note-status")).includes("已答复 · 待验证"));
    assert.equal(await r.inputValue("#follow-search"),packet.id);
    assert.equal(await r.inputValue("#follow-decision"),"跟进中");
    await r.selectOption("#follow-decision","");
    assert.equal(await itemFilter.getAttribute("aria-pressed"),"true");
    assert(await r.isVisible("#observations-core-2-2"));
    assert.equal(await r.locator(id+" .receipt").count(),3);
    const refresh = async(warn=false)=>{
      await r.click("#receipt-refresh");
      await r.waitForFunction(()=>!document.getElementById("receipt-refresh").disabled);
      assert.equal(await r.locator("#receipt-alert").evaluate(el=>el.classList.contains("warn")),warn);
    };
    const rejectUpdate = async(handler,count)=>{
      await r.route("**/feedback/receipts",handler);
      await refresh(true);
      assert.equal(await r.locator(id+" .receipt").count(),count);
      await r.unroute("**/feedback/receipts",handler);
      await refresh();
    };
    await rejectUpdate(route=>route.abort(),3);
    await rejectUpdate(route=>route.fulfill({json:original}),3);
    const summary = ()=>r.innerText(id+" .work-summary");
    const owner = "Codex/模拟实施", reviewer = "Codex/模拟复核";
    const log = (count,action,by,message,...fields)=>cli(action,packet.id,"--by",by,
      "--expect",String(count),"-m",message,...fields);
    assert.match(await summary(),/模拟答复内容/);
    assert.match(await summary(),/模拟验证计划/);
    assert.equal(await r.locator(id+" details[open]").count(),0);
    assert.doesNotMatch(await r.innerText(id),/暂无结果|暂无实施记录|模拟阅读回执/);
    assert.equal(await r.locator(id+' .receipt[data-action="verify"]').count(),1);
    await r.selectOption("#follow-decision","供参考");
    assert.equal(await r.locator("#follow-list li").count(),0);
    await r.selectOption("#follow-decision","未决策");
    log(3,"decide","Codex/模拟","先采纳离线对照","--decision","部分采纳","--owner",owner,"--reviewer",reviewer);
    assert(cli("pending","--by",owner).includes(packet.id));
    assert(cli("pending","--by",reviewer).includes(packet.id));
    assert(!cli("pending","--by","Codex/其他").includes(packet.id));
    await refresh();
    assert.equal(await r.inputValue("#follow-decision"),"未决策");
    assert.equal(await r.locator("#follow-list li").count(),0);
    await r.fill("#follow-search",reviewer);
    await r.selectOption("#follow-decision","采纳");
    assert.equal(await r.locator("#follow-list li").count(),0);
    await r.selectOption("#follow-decision","部分采纳");
    assert.equal(await r.locator("#follow-list li").count(),1);
    assert.match(await r.innerText("#follow-list .work-index"),/部分采纳 · 待接手/);
    await r.click("#follow-list a");
    assert.match(await summary(),/等待 Codex\/模拟实施 接手/);
    const roles = ()=>r.innerText(id+" .work-roles");
    assert((await roles()).includes(owner) && (await roles()).includes(reviewer));
    assert(await r.isVisible(id+" .work-history[open] .receipt:target"));
    assert.match(await summary(),/先采纳离线对照/);
    log(4,"claim",owner,"接手离线对照");
    await refresh();
    assert.match(await roles(),/已接手/);
    assert.match(await r.innerText(id+" .note-status"),/已接手/);
    const evidence = "样例记录/<b>原始文本</b>/"+"a".repeat(260);
    log(5,"implement",owner,"第一轮只完成对照组","--progress","实施中","--evidence",evidence);
    log(6,"result",reviewer,"实验组仍待复核","--scope","离线","--outcome","部分通过","--evidence","复核批次一");
    assert.throws(()=>log(7,"close",owner,"不应结案"),/结案/);
    await refresh();
    assert.equal(await r.innerText("#follow-list .work-index"),"实施中 · 离线 · 部分通过");
    assert.match(await r.innerText(id+" .note-status"),/部分采纳 · 实施中 · 离线 · 部分通过/);
    assert.doesNotMatch(await summary(),/第一轮只完成对照组/);
    assert.match(await summary(),/实验组仍待复核/);
    // Read and ask in the list without navigating or changing the active filter.
    await r.fill("#follow-search",packet.id);
    const quick="#quick-"+packet.id;
    const beforeQuick=r.url();
    await r.locator(quick+" summary").press("Enter");
    assert.equal(await r.innerText(quick+" .work-summary"),await summary());
    assert.equal(await r.innerText(quick+" .quick-choice"),"部分采纳");
    await r.click(quick+" .quick-ask");
    assert.equal(await r.innerText("#heading"),"继续追问或补充证据");
    assert((await r.innerText("#section")).includes(packet.id));
    await r.click("#cancel");
    assert.equal(r.url(),beforeQuick);
    assert.equal(await r.inputValue("#follow-search"),packet.id);
    await r.click(quick+" .quick-source");
    await r.locator(id+":target").waitFor();
    await r.click(id+" .follow-back");
    assert(await r.isVisible(quick+"[open] summary:focus"));
    await r.locator(quick+" summary").press("Space");
    assert(await r.isHidden(quick+" .work-summary"));
    console.log("PASS: inline answer, original, scoped follow-up and keyboard return");
    // A newly signed event must invalidate any editorial brief immediately.
    await r.evaluate(key=>briefs.set(shared.get(key),{title:"阶段题",answer:"阶段摘要",next:"原计划",study:["core-2-4",0],subjects:{"6":"首轮验算 <b>"}}),packet.id);
    await r.fill("#follow-search","首轮验算");
    assert.equal(await r.getAttribute("#follow-list a","href"),id+"-event-6");
    assert.match(await r.innerText("#follow-list .follow-hit"),/第 6 条 · 实施进展.*首轮验算 <b>/);
    assert.equal(await r.locator("#follow-list .follow-hit b").count(),0);
    await r.fill("#follow-search","样例记录");
    assert.equal(await r.locator("#follow-list li").count(),1);
    await r.click("#follow-list a");
    await r.locator(id+' .receipt:target[data-action="implement"] .receipt-evidence').waitFor();
    assert.match(await r.innerText(id+" .receipt:target"),/第一轮只完成对照组/);
    await r.click(id+" .receipt:target summary");
    await r.click(id+" .work-roles a:has-text('实施证据')");
    await r.locator(id+' .receipt:target[data-action="implement"] .receipt-evidence').waitFor();
    assert.equal(await r.locator(id+' .receipt:target[data-action="implement"] .receipt-evidence b').count(),0);
    assert((await r.innerText(id+' .receipt:target[data-action="implement"] .receipt-evidence')).includes(evidence));
    await r.click(id+" .work-roles a:has-text('验证证据')");
    await r.locator(id+' .receipt:target[data-action="result"] .receipt-evidence').waitFor();
    assert.match(await r.innerText(id+' .receipt:target[data-action="result"] .receipt-evidence'),/复核批次一/);
    assert.equal(await r.locator(id+" .receipt[open]").count(),1);
    assert.equal(await r.locator(id+" .receipt[open][data-action=result]").count(),1);
    for(const width of [320,390,1280]){
      await r.setViewportSize({width,height:900});
      assert.equal(await r.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);
      assert.deepEqual(await r.locator("#feedback-index,#follow-list,"+id+" .work-summary,"+id+" .receipt-evidence")
        .evaluateAll(nodes=>nodes.filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>el.id||el.className)),[]);
    }
    await r.setViewportSize({width:390,height:900});
    await r.fill("#follow-search",packet.id);
    await r.click(quick+" summary");
    assert.match(await r.innerText(quick),/阶段摘要/);
    const study=r.locator(quick+" .brief-study");
    assert.equal(await study.locator("p").first().isVisible(),false);
    await study.locator("summary").press("Enter");
    assert.match(await study.innerText(),/实验依据 · 2.4/);
    assert((await study.innerText()).includes(await r.evaluate(()=>examples["core-2-4"][0].observation)));
    assert(await study.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    log(7,"implement",owner,"第二轮补齐实验组","--progress","已实施","--evidence","样例记录/第二轮");
    await refresh();
    assert.match(await r.innerText(quick+"[open]"),/第二轮补齐实验组/);
    assert.doesNotMatch(await r.innerText(quick),/阶段摘要|原计划|部分通过/);
    assert.equal(await study.count(),0);
    assert.match(await summary(),/第二轮补齐实验组/);
    assert.match(await r.innerText(id+" .note-status"),/待验证/);
    assert.doesNotMatch(await summary(),/阶段摘要|原计划|通过|第一轮只完成对照组|实验组仍待复核/);
    assert.match(await r.innerText(id+' .receipt[data-action="result"]'),/部分通过/);
    assert.equal(await r.locator(id+" .work-roles a:has-text('验证证据')").count(),0);
    assert(await r.isVisible(id+" .receipt[open][data-action=result] .receipt-evidence"));
    // A syntactically valid extension still cannot turn an owner's own review into a pass.
    const forged = await r.evaluate(async()=>await (await fetch("/feedback/receipts")).json());
    const events = forged.rows.find(row=>row.note.id===packet.id).events;
    events.push({...events.find(e=>e.action==="result"),at:events.at(-1).at,by:owner,outcome:"通过"});
    await rejectUpdate(route=>route.fulfill({json:forged}),8);
    assert.match(await r.innerText(id+" .note-status"),/待验证/);
    log(8,"result",reviewer,"两组已复核","--scope","离线","--outcome","通过","--evidence","复核批次二");
    log(9,"close","Codex/模拟","模拟结案");
    await refresh();
    assert.match(await r.innerText(id+" .note-status"),/已关闭/);
    assert.match(await r.innerText(id+" .note-status"),/离线 · 通过/);
    assert(!cli("pending").includes(packet.id));
    // A new static export and the live view must report the same reviewed round.
    execFileSync(python,["-B","build.py"],{cwd:tools});
    const snapshot = await open(1280,file+id);
    assert.equal(await snapshot.textContent(id+" .work-summary"),await r.textContent(id+" .work-summary"));
    assert(await snapshot.isHidden("#receipt-sync"));
    assert.equal(await snapshot.locator(id+" details[open]").count(),0);
    await snapshot.click(id+" .work-history>summary");
    assert.equal(await snapshot.locator(id+" .receipt:visible").count(),3);
    assert.equal(await snapshot.locator(id+" .earlier-receipts .receipt").count(),7);
    await snapshot.evaluate(()=>{
      window.guideJump=new Promise(resolve=>window.addEventListener("hashchange",()=>resolve(true),{once:true}));
    });
    await snapshot.click(id+" .work-roles a:has-text('采纳依据')");
    await snapshot.locator(id+" .earlier-receipts[open] .receipt:target p").first().waitFor();
    // Old and recent events share a group, while the history stays open.
    const newest=snapshot.locator(id+" .receipt").last().locator("summary");
    await newest.focus();
    await newest.press("Enter");
    await snapshot.waitForFunction(()=>window.guideJump);
    await snapshot.locator(id+" .receipt[open][data-action=close] p").waitFor();
    assert.equal(await snapshot.locator(id+" .receipt[open]").count(),1);
    assert(await snapshot.isVisible(id+" .earlier-receipts[open] summary"));
    await snapshot.fill("#follow-search","第一轮只完成对照组");
    assert.equal(await snapshot.innerText("#follow-list .follow-hit"),"第 6 条 · 实施进展");
    await snapshot.selectOption("#follow-decision","已关闭");
    await snapshot.click("#follow-list a");
    await snapshot.locator(id+"-event-6:target .receipt-evidence").waitFor();
    assert.equal(await snapshot.locator(id+" .receipt[open]").count(),1);
    await snapshot.evaluate(()=>document.getElementById("feedback-index").open=false);
    await snapshot.click(id+" .follow-back");
    assert.equal(await snapshot.inputValue("#follow-search"),"第一轮只完成对照组");
    assert.equal(await snapshot.inputValue("#follow-decision"),"已关闭");
    assert(await snapshot.isVisible("#feedback-index[open] #follow-list a:focus"));
    await snapshot.goto(file+id+"-event-7");
    await snapshot.locator(id+" .receipt:target .receipt-evidence").waitFor();
    await snapshot.reload();
    await snapshot.locator(id+" .receipt:target .receipt-evidence").waitFor();
    assert.equal(await snapshot.locator(id+" .receipt[open]").count(),1);
    await snapshot.close();
    log(10,"reopen","Codex/模拟","模拟重开");
    await refresh();
    assert.equal(await r.locator("#follow-list li").count(),0);
    await r.selectOption("#follow-decision","未决策");
    assert.match(await r.innerText("#follow-list"),/重新跟进/);
    assert.match(await summary(),/模拟重开/);
    assert.equal(await r.locator(id+" .work-roles").count(),0);
    assert.doesNotMatch(await r.innerText(id+" .note-status"),/已实施|通过/);
    assert.doesNotMatch(await summary(),/已接手|已实施|通过|模拟复核/);
    assert.equal(await r.locator(id+' .receipt[data-action="result"]').count(),2);
    assert.equal(await r.locator(id+" .receipt-evidence").count(),4);
    assert.equal(await r.evaluate(()=>performance.timeOrigin),version);
    assert.equal(await r.locator(id+" .receipt").count(),11);
    assert.equal(await r.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);
    console.log("PASS: receipt sync, assignment, partial review, new implementation, evidence anchors, export and reopen");
    const d=await open(390,url+"docs/design-guide.html#discuss-2.2-3");
    await d.fill("#d-idea",privateNote);
    assert.equal(await d.inputValue("#d-panel"),"2");
    await d.click("#d-next");
    assert.equal(await d.inputValue("#d-idea"),"");
    assert.match(d.url(),/#discuss-2\.2-4$/);
    await d.click("#d-prev");
    assert.equal(await d.inputValue("#d-idea"),privateNote);
    await d.selectOption("#d-panel","0");
    assert(await d.isDisabled("#d-prev"));
    await d.selectOption("#d-panel",{index:(await d.locator("#d-panel option").count())-1});
    assert(await d.isDisabled("#d-next"));
    await d.selectOption("#d-panel","2");
    assert.equal(await d.inputValue("#d-idea"),privateNote);
    await d.click("#d-checking");
    assert.equal(await d.inputValue("#d-idea"),"");
    await d.selectOption("#d-choose","2.1");
    await d.fill("#d-idea","  请注意这一处。  ");
    await d.selectOption("#d-type","现场观察");
    await d.locator("#d-more summary").click();
    await d.fill("#d-author","测试");
    await d.fill("#d-check","对齐时钟。");
    const selectDiscussion = async index => {
      if (await d.isVisible("#d-switch")) await d.selectOption("#d-panel", String(index));
      else await d.locator("#d-views button").nth(index).click();
    };
    await selectDiscussion(0);
    assert.equal(await d.inputValue("#d-idea"),"");
    await selectDiscussion(1);
    assert.equal(await d.inputValue("#d-check"),"对齐时钟。");
    await d.click("#d-open");
    assert.equal(await d.inputValue("#d-idea"),privateNote);
    await d.click("#d-save");
    await d.locator("#d-saved a").waitFor();
    await d.click("#d-checking");
    await d.click("#d-share");
    await d.locator("#handoff:visible").waitFor();
    const quoted=JSON.parse(await d.inputValue("#handoff-preview"));
    const entry="#"+quoted.id;
    assert.match(quoted.figure,/^验证中 2\.1 · 假设晚一拍 · \d{4}-\d\d-\d\d · 讨论稿 \d+$/);
    assert.equal(quoted.idea,"请注意这一处。");
    assert.equal(quoted.check,"对齐时钟。");
    assert.equal(quoted.kind,"现场观察");
    assert.equal(quoted.author,"测试");
    assert(!JSON.stringify(quoted).includes(privateNote));
    assert(!fs.existsSync(path.join(docs,"feedback",quoted.id+".json")));
    await d.click("#handoff-submit");
    await d.locator(entry+" .note-status").filter({hasText:"已收录"}).waitFor();
    assert(cli("pending").includes(quoted.figure));
    await d.reload();
    assert.equal(await d.locator(".figure-ref").count(),2);
    const other=await open(1280,url+"docs/design-guide.html"+entry);
    assert.equal(await other.locator(".figure-ref").count(),1);
    assert.match(await other.innerText(entry+" .figure-ref"),/看图解 · 2\.1 假设晚一拍/);
    assert(!(await other.innerText(entry)).includes(quoted.figure));
    assert((await other.textContent(entry+" .work-history")).includes(quoted.figure));
    await other.locator(entry+" .figure-ref a").click();
    await other.waitForFunction(()=>document.getElementById("d-choose").value==="2.1");
    assert.match(await other.innerText("#d-ref"),/假设晚一拍/);
    await other.click("#d-original");
    await other.locator(entry+" .figure-ref a").click();
    await other.waitForFunction(()=>document.getElementById("discuss").getBoundingClientRect().top>=-1);
    await other.fill("#d-idea","切换后仍保留的文字");
    await other.click("#receipt-refresh");
    assert.equal(await other.inputValue("#d-idea"),"切换后仍保留的文字");
    assert(!(await other.innerText("#follow-list")).includes(privateNote));
    console.log("PASS: panel-specific input, saved draft, explicit one-note handoff, original text and return from receipt");
    assert.deepEqual(errors,[]);
    console.log("PASS: draft reload, single transfer, retry, fresh browser, receipts, 390/1280 px");
  } finally {
    if(browser)await browser.close();
    if(service && service.exitCode===null){service.kill(); await once(service,"exit")}
    fs.rmSync(tmp,{recursive:true,force:true});
  }
}
check().catch(e=>{console.error(e);process.exitCode=1});
