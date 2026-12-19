const {chromium}=require('playwright-core')
const {pathToFileURL}=require('node:url')
const assert=require('node:assert/strict')
const path=require('node:path')
const dir=path.resolve(process.argv[2] || 'runs/hardware/duck-01')
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true})
 try{
 for(const width of [1320,390]){
  const page=await browser.newPage({viewport:{width,height:940},offline:true})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.goto(pathToFileURL(path.join(dir,'index.html')).href)
  assert.deepEqual(errors,[])
  assert.equal(await page.locator('#motors tr').count(),15)
  assert.equal(await page.locator('#events button').count(),5)
  assert.equal(await page.locator('#runs option').count(),31)
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth))
  await page.screenshot({path:path.join(dir,'panel-'+width+'.png')})
  await page.click('#sus')
  assert.equal(await page.locator('#motors tr').count(),12)
  await page.locator('#events button').filter({hasText:'ID 31'}).click()
  assert.match(await page.innerText('#detail'),/ID 31/)
  assert.match(await page.innerText('#quality'),/4476/)
  await page.click('#all')
  await page.locator('#motors button').filter({hasText:'14'}).click()
  assert.match(await page.innerText('#detail'),/ID 14/)
  assert.deepEqual(errors,[])
  await page.close()
  console.log(width,'OK')
 }
 } finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
