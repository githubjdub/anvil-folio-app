/* Browser checks for the market calendar and, when available, the actual app.
 * NODE_PATH=/tmp/folio-mobile-benchmark/node_modules node tests/measure_startup_recovery.cjs /tmp/recovery.json
 * The isolated calendar timings are NOT full Anvil application startup timings.
 * Temporary app URLs remain in memory and are never written to the report.
 */
const fs = require('node:fs');
const http = require('node:http');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const {chromium} = require('playwright');
const output = process.argv[2] || '/tmp/folio-recovery-browser.json';
const source = fs.readFileSync('theme/assets/market_status.js');
const report = {scope:'Isolated calendar module browser measurements; actual app results reported separately.',
  settings:{viewport:{width:393,height:851},device_scale_factor:3,latency_ms:150,
    download_bits_per_second:1600000,upload_bits_per_second:750000,cpu_slowdown:4},
  calendar_source_sha256:createHash('sha256').update(source).digest('hex'),runs:[],errors:[]};
const html = `<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Market clock test</title><p id="market">Checking US markets…</p>
<script type="module">
const start = performance.now();
const clock = await import('/market_status.js');
const loaded = performance.now();
const status = clock.statusAt();
const calculated = performance.now();
document.getElementById('market').textContent = status.label;
requestAnimationFrame(() => requestAnimationFrame(() => {
  window.calendarResult = {module_start_ms:start,module_loaded_ms:loaded,
    calculation_ms:calculated-loaded,rendered_ms:performance.now(),state:status.state,label:status.label};
}));
</script></html>`;
const server = http.createServer((request,response) => {
  if (request.url === '/market_status.js') {
    response.writeHead(200, {'Content-Type':'text/javascript','Cache-Control':'public,max-age=3600'});
    response.end(source);
  } else {
    response.writeHead(200, {'Content-Type':'text/html','Cache-Control':'no-store'});
    response.end(html);
  }
});
const sanitize = value => String(value).replace(/https?:\/\/[^\s"'<>]+/g,'[URL]')
  .replace(/[\w.+-]+@[\w.-]+/g,'[email]');
async function throttle(context,page,cold) {
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions',{offline:false,latency:150,
    downloadThroughput:1600000/8,uploadThroughput:750000/8,connectionType:'cellular4g'});
  await cdp.send('Emulation.setCPUThrottlingRate',{rate:4});
  if(cold) await cdp.send('Network.clearBrowserCache');
  return cdp;
}
function appUrl() {
  const result=spawnSync('anvil',['--json','env','url'],{encoding:'utf8',timeout:60000,maxBuffer:4*1024*1024});
  const lines=(result.stdout+'\n'+result.stderr).split('\n').filter(Boolean);
  const data=lines.flatMap(line=>{try{return [JSON.parse(line)];}catch{return [];}});
  const url=data.find(line=>line.data?.url)?.data.url;
  if(result.status===0 && url) return url;
  report.actual_app={status:'unavailable',reason:sanitize(data.find(line=>line.error)?.error || result.error?.message || 'Temporary environment URL request failed')};
  return null;
}
async function main() {
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  try {
    report.browser=browser.version();
    const options={viewport:{width:393,height:851},deviceScaleFactor:3,isMobile:true,hasTouch:true,
      timezoneId:'America/Denver'};
    const context=await browser.newContext(options);
    for(let sample=1;sample<=3;sample++) {
      for(const cache of ['cold','warm']) {
        const page=await context.newPage();
        page.on('pageerror',error=>report.errors.push(sanitize(error.message)));
        const cdp=await throttle(context,page,cache==='cold');
        await page.goto(`http://127.0.0.1:${server.address().port}`,{waitUntil:'domcontentloaded'});
        await page.waitForFunction(()=>window.calendarResult);
        const data=await page.evaluate(()=>window.calendarResult);
        report.runs.push({sample,cache,...data});
        console.log(JSON.stringify({sample,cache,rendered_ms:data.rendered_ms,calculation_ms:data.calculation_ms}));
        if(sample===3 && cache==='warm') {
          await cdp.send('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
          report.offline_recheck=await page.evaluate(async()=>{
            const clock=await import('/market_status.js');
            const start=performance.now(), status=clock.statusAt();
            return {state:status.state,elapsed_ms:performance.now()-start,label:status.label};
          });
        }
        await page.close();
      }
    }
    await context.close();
    // Probe after the isolated timed runs; setup latency is never mixed in.
    const url=appUrl();
    if(url) {
      const context=await browser.newContext(options);
      const page=await context.newPage();
      const errors=[];
      page.on('pageerror',error=>errors.push(sanitize(error.message)));
      await throttle(context,page,true);
      try {
        await page.addInitScript(()=>{
          window.recoveryFrames={};
          const observer=new MutationObserver(()=>{
            const state=document.querySelector('[data-portfolio-state]')?.getAttribute('data-portfolio-state');
            const market=document.querySelector('.anvil-role-market-status-title')?.textContent;
            if(state && !window.recoveryFrames.portfolio_state_ms) {
              window.recoveryFrames.portfolio_state_ms=performance.now();
              window.recoveryFrames.portfolio_state=state;
            }
            if(market && !market.includes('Checking') && !window.recoveryFrames.market_ms)
              window.recoveryFrames.market_ms=performance.now();
          });
          observer.observe(document,{childList:true,subtree:true,characterData:true,attributes:true});
        });
        await page.goto(url,{waitUntil:'domcontentloaded',timeout:90000});
        await page.waitForFunction(()=>window.recoveryFrames.market_ms,null,{timeout:60000});
        const data=await page.evaluate(()=>({frames:window.recoveryFrames,
          layout:document.querySelector('.portfolio-app')?.getAttribute('data-startup-layout'),
          market:document.querySelector('.anvil-role-market-status-title')?.textContent,
          state:document.querySelector('[data-portfolio-state]')?.getAttribute('data-portfolio-state'),
          marks:Object.fromEntries(performance.getEntriesByType('mark').filter(x=>x.name.startsWith('folio:')).map(x=>[x.name.slice(6),x.startTime]))}));
        report.actual_app={status:data.layout==='startup-recovery-v4'?'guest_run_completed':'outdated_source',...data,errors};
      } catch(error) {
        report.actual_app={status:'browser_check_failed',reason:sanitize(error.message),errors};
      } finally {await context.close();}
    }
    fs.writeFileSync(output,JSON.stringify(report,null,2)+'\n');
    console.log(JSON.stringify({isolated_calendar_runs:report.runs.length,offline:report.offline_recheck,actual_app:report.actual_app}));
  } finally {await browser.close(); server.close();}
}
main().catch(error=>{console.error(sanitize(error.stack));server.close();process.exitCode=1;});
