// Run against a computer simulation. Inject a transcript at the browser recognition boundary.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require('playwright-core');

async function main() {
  const session = fs.readFileSync(process.argv[2], 'utf8').split('\n');
  const url = session.find(line => line.startsWith('http://127.0.0.1:'));
  if (!url) throw Error('缺少本机仿真会话 URL');
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH, headless:true});
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      window.SpeechRecognition = class {
        start() { window.testRecognition = this; }
      };
    });
    await page.goto(url);
    await page.waitForFunction(() => document.querySelector('output').textContent.includes('已暂停'));
    await page.getByRole('textbox',{name:'消息'}).fill('短程探索');
    await page.getByRole('button',{name:'发送',exact:true}).click();
    await page.waitForFunction(() => document.querySelector('output').textContent.includes('短程探索'));
    await page.getByRole('button',{name:'语音指令',exact:true}).click();
    await page.getByRole('button',{name:'立即停止',exact:true}).click();
    await page.waitForFunction(() => document.querySelector('output').textContent.includes('已暂停'));
    const response = page.waitForResponse(reply =>
      reply.url().endsWith('/command') && reply.request().postDataJSON().command === 'resume');
    await page.evaluate(() => {
      window.testRecognition.onresult({results:[[{transcript:'继续。'}]]});
      window.testRecognition.onend();
    });
    assert.equal((await response).status(),409);
    await page.reload();
    await page.waitForFunction(() => document.querySelector('output').textContent.includes('已暂停'));
    console.log('迟到的中文语音结果被拒绝，刷新后仍暂停');
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error.message); process.exitCode=1;});
