// Build the two offline readers from their Markdown sources. See README.md.
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const docs = path.resolve(__dirname, '..');
const root = path.dirname(docs);
const pages = ['target-architecture', 'project-progress'];
const css = fs.readFileSync(path.join(__dirname, 'reader.css'), 'utf8');
const localPlaywright = path.join(root, '.tools/browser/node_modules/playwright-core');
const { chromium } = require(process.env.DUCK_PLAYWRIGHT || (fs.existsSync(localPlaywright) ? localPlaywright : 'playwright-core'));
const mermaid = process.env.DUCK_MERMAID || path.join(root, '.tools/doc-preview/mermaid.min.js');
const python = `from markdown_it import MarkdownIt
import sys
print(MarkdownIt('commonmark', {'html': False}).enable('table').render(sys.stdin.read()))`;

async function layout({ name, pages, content, css }) {
  const dom = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  };
  const link = (url, label) => {
    const a = dom('a', '', label);
    a.href = url;
    return a;
  };
  const main = dom('main');
  main.innerHTML = content;
  document.body.replaceChildren(main);
  document.documentElement.lang = 'zh-CN';
  const title = main.querySelector('h1').textContent;
  document.title = title;
  const viewport = document.createElement('meta');
  viewport.name = 'viewport';
  viewport.content = 'width=device-width, initial-scale=1';
  const charset = document.createElement('meta');
  charset.setAttribute('charset','utf-8');
  document.head.replaceChildren(charset, viewport, dom('title','',title),dom('style','',css));
  main.querySelector('h1 + p').classList.add('meta');
  const nav = dom('nav');
  const top = dom('div','nav-inner');
  top.append(dom('span','brand','鸭造 DuckFoundry'));
  pages.forEach((slug, i) => {
    const a = link(slug + '.html', ['目标架构','开发进度'][i]);
    if(slug === name) a.setAttribute('aria-current','page');
    top.append(a);
  });
  top.append(link("design-guide.html", "设计指导"));
  nav.append(top);
  main.before(nav);
  for(const a of main.querySelectorAll('a')){
    const url = a.getAttribute('href');
    if([...pages, 'design-guide'].some(slug => url.split('#')[0] === slug + '.md')) a.href = url.replace('.md','.html');
  }

  function replaceSummary(table) {
    const grid = dom('div','summary-grid');
    Array.from(table.rows[1].cells).forEach((cell,i) => {
      const box = dom('article');
      const p = dom('p');
      p.innerHTML = cell.innerHTML;
      box.append(dom('h3','',table.rows[0].cells[i].textContent),p);
      grid.append(box);
    });
    table.replaceWith(grid);
  }
  const toc=dom('div','contents');
  for(const h of main.querySelectorAll('h2')){
    h.id=h.textContent.trim();
    toc.append(link('#'+h.id,h.textContent));
  }
  main.querySelector('.meta').after(toc);
  if(name==='project-progress'){
    replaceSummary(main.querySelector('table'));
    // Group explicitly marked evidence only. Keep decisions, unresolved
    // risks and conditions for physical tests in the document's main flow.
    for(const h of main.querySelectorAll('main > h3')){
      const prefix='复核记录 · ';
      if(!h.textContent.startsWith(prefix))continue;
      const panel=dom('details','item');
      panel.style.minWidth='0';
      panel.style.overflowWrap='anywhere';
      const title=dom('summary');
      title.append(dom('strong','',h.textContent.slice(prefix.length)));
      panel.append(title);
      let next=h.nextElementSibling;
      while(next && !next.matches('h2,h3')){
        const body=next;
        next=body.nextElementSibling;
        panel.append(body);
      }
      const before=h.previousElementSibling;
      const group=before?.classList.contains('items')?before:dom('div','items');
      if(group!==before)h.before(group);
      group.append(panel);
      h.remove();
    }
  }
  for(const table of main.querySelectorAll('table')){
    const scroll=dom('div','scroll');table.replaceWith(scroll);scroll.append(table);
  }

  mermaid.initialize({startOnLoad:false,theme:'base',deterministicIds:true,htmlLabels:false,
    themeVariables:{fontFamily:'Inter, PingFang SC, sans-serif',fontSize:'16px',primaryColor:'#e7f3ed',
      primaryBorderColor:'#73a299',primaryTextColor:'#153d39',lineColor:'#597774',edgeLabelBackground:'#fafbf7'},
    flowchart:{htmlLabels:false,curve:'linear',nodeSpacing:30,rankSpacing:34,padding:10}});
  let n=0;
  for(const code of main.querySelectorAll('pre code.language-mermaid')){
    const result=await mermaid.render('flow'+(++n),code.textContent);
    const figure=dom('figure','diagram');
    figure.innerHTML=result.svg;
    const svg=figure.querySelector('svg');
    const w=svg.viewBox.baseVal.width || Number(svg.getAttribute('viewBox').split(' ')[2]);
    svg.style.maxWidth='';figure.style.setProperty('--natural',Math.ceil(w)+'px');
    svg.setAttribute('aria-label',code.parentNode.previousElementSibling?.textContent || '流程图');
    const wrap=dom('div','flow');
    const choice=dom('input','zoom');
    choice.type='checkbox';choice.id='zoom'+n;
    const label=dom('label','','按原始尺寸查看');
    label.htmlFor=choice.id;
    wrap.append(choice,label,figure);
    code.parentElement.replaceWith(wrap);
  }
  const footer=dom('footer');footer.append(link(name+'.md','查看 Markdown 维护源'));main.append(footer);
  return '<!doctype html>\n'+document.documentElement.outerHTML+'\n';
}

(async()=>{
  const localChrome='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH || (fs.existsSync(localChrome)?localChrome:undefined),headless:true});
  try{
    const results=[];
    for(const name of pages){
      const content=execFileSync(process.env.PYTHON || 'python3',['-c',python],{
        input:fs.readFileSync(path.join(docs,name+'.md')),encoding:'utf8'
      });
      const page=await browser.newPage({viewport:{width:1250,height:900}});
      await page.addScriptTag({path:mermaid});
      results.push(await page.evaluate(layout,{name,pages,content,css}));
      await page.close();
    }
    pages.forEach((name,i)=>fs.writeFileSync(path.join(docs,name+'.html'),results[i]));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
