/* Real Chromium benchmark. Install Playwright outside the app, then run:
 * NODE_PATH=/tmp/folio-mobile-benchmark/node_modules node tests/measure_mobile_startup.cjs [output.json]
 * Run in an interactive terminal. Send JSON lines: {"action":"measure","label":"before","samples":3},
 * {"action":"measure","label":"after","samples":3}, {"action":"verify"},
 * {"action":"verify_recovery"}, {"action":"verify_empty"}, {"action":"finish"}.
 * Run verify_empty last: it removes saved fixture data.
 * Keep this process alive across app edits: same URL, login, data and browser.
 * No temporary app URL, password, cookie or account identifier is saved.
 */
const {chromium} = require('playwright');
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const {randomBytes, createHash} = require('node:crypto');
const readline = require('node:readline');
const input = readline.createInterface({input: process.stdin});
const email = `mobile-benchmark-${randomBytes(6).toString('hex')}@example.invalid`;
const password = randomBytes(24).toString('hex');
let appUrl, browser, context, page, fixture;
const historyDays = Number(process.env.FOLIO_BENCHMARK_DAYS || 1825);
// Saving inside the watched app during a run can trigger an app revision.
// Keep measurement output outside the app, then copy the finished report in.
const reportPath = process.argv[2] || '/tmp/folio-mobile-startup-results.json';
const report = {
  settings: {viewport: {width:393, height:851}, device_scale_factor:3,
    mobile:true, touch:true, fresh_tab_per_run:true, latency_ms:150, download_bits_per_second:1600000,
    upload_bits_per_second:750000, cpu_slowdown:4,
    cold_cache:'HTTP cache cleared; service-worker storage and remembered sign-in retained',
    warm_cache:'HTTP cache and service-worker storage retained'},
  scope: 'Headless Chromium in the agent environment, simulated mobile connection and CPU. Not a measurement on an actual iPhone or the production host. Synthetic saved portfolio; no external market fetches.',
  milestones: {portfolio_frame:'Paint opportunity after the portfolio Form attaches (framework opening screen cleared).',
    values_frame:'Paint opportunity after saved portfolio totals and holdings are applied.',
    market_status_ready_ms:'Market label resolved in the DOM; the existing phone layout hides this badge.',
    ready_frame:'Paint opportunity after deferred history is available.',
    first_contentful_paint:'Browser FCP can be the framework loading screen, not the app.'},
  runs: [],
  errors: []
};
const sanitize = value => String(value).replaceAll(password,'[password]').replaceAll(email,'[fixture]')
  .replace(/[\w.+-]+@[\w.-]+/g,'[email]')
  .replace(/https?:\/\/[^\s"'<>]+/g,'[URL]');
function configurePage(target) {
  target.setDefaultTimeout(30000);
  const recordError=(type,message)=>{
    const text=sanitize(message).slice(0,1200);
    report.errors.push({type,message:text});
    console.log(type+' '+text);
  };
  target.on('pageerror',e=>recordError('PAGE_ERROR',e.message));
  target.on('console',msg=>{if(msg.type()==='error')recordError('CONSOLE_ERROR',msg.text());});
  return target;
}
function cli(args, stdin) {
  let result=spawnSync('anvil',args,{input:stdin,encoding:'utf8',timeout:90000,maxBuffer:8*1024*1024});
  // Temporary workers and environment-URL reads can fail during a restart.
  // These fixture/setup operations are idempotent and outside timed runs.
  const setupFailure=output => (args[0]==='repl' && /RuntimeUnavailableError/.test(output)) ||
    (args.join(' ')==='--json env url' && /Failed to get environment URL: 5\d\d/.test(output));
  if(result.status!==0 && setupFailure(result.stderr+result.stdout)) {
    console.log('Retrying temporary environment setup once.');
    result=spawnSync('anvil',args,{input:stdin,encoding:'utf8',timeout:90000,maxBuffer:8*1024*1024});
  }
  if(result.status!==0) throw new Error(sanitize(result.stderr || result.stdout || result.error));
  return result.stdout;
}
function fixtureAction(action) {
  const code=`benchmark_email=${JSON.stringify(email)}\nbenchmark_password=${JSON.stringify(password)}\nbenchmark_action=${JSON.stringify(action)}\nbenchmark_history_days=${historyDays}\n`+
    fs.readFileSync('tests/mobile_startup_fixture.py','utf8');
  const output=cli(['repl','-'],code);
  const match=output.match(/FIXTURE (\{[^\n]+\})/);
  if(match) fixture=JSON.parse(match[1]);
  console.log(action==='create'?'Temporary benchmark portfolio ready.':sanitize(output));
}
function save() { fs.writeFileSync(reportPath,JSON.stringify(report,null,2)+'\n'); }
function sourceHashes() {
  const sections=['TransactionEditor','AllocationView','PerformanceView',
    'PortfolioHoldings','PortfolioHoldingTableRow'];
  return Object.fromEntries(['client_code/Router/__init__.py', 'client_code/Router/form_template.html', 'client_code/Form1/__init__.py', 'client_code/portfolio_charts.py', 'server_code/portfolios.py', 'anvil.yaml', 'client_code/Form1/form_template.html', 'theme/assets/theme.css',
    'client_code/portfolio_sections.py','client_code/portfolio_actions.py','client_code/workspace_cache.py',
    'client_code/site_tracking.py','client_code/startup_transport.py','theme/assets/market_status.js',
    ...sections.flatMap(name=>['__init__.py','form_template.html'].map(file=>`client_code/Components/${name}/${file}`))].map(name => [
    name, fs.existsSync(name) ? createHash('sha256').update(fs.readFileSync(name)).digest('hex') : null
  ]));
}
async function diagnostics() {
  const errorLink=page.getByText('Click for more information',{exact:true});
  if(await errorLink.isVisible()) await errorLink.click();
  return await page.evaluate(() => ({
    marks:Object.fromEntries(performance.getEntriesByType('mark').filter(x=>x.name.startsWith('folio:')).map(x=>[x.name.slice(6),Math.round(x.startTime)])),
    body:document.body.innerText.slice(-4500),
    holdings:document.querySelectorAll('.portfolio-holdings-table-row').length
  }));
}
async function navigate() {
  await page.goto(appUrl,{waitUntil:'domcontentloaded',timeout:90000});
}
async function login() {
  await navigate();
  await page.waitForFunction(()=>window.folioStartupTimings,null,{timeout:60000});
  await page.getByText('Account & plan',{exact:true}).click();
  await page.getByText('Sign in / Create account',{exact:true}).click();
  for(let attempt=0;attempt<2;attempt++) {
    await page.getByPlaceholder('Username or email').fill(email);
    await page.locator('.username-setup input[title="Password"]').fill(password);
    await page.getByRole('button',{name:'Sign in',exact:true}).click();
    try {
      await page.locator('.username-setup').waitFor({state:'hidden',timeout:15000});
      console.log('Signed in with remembered session.');
      return;
    } catch(error) {
      if(attempt===1) throw error;
      console.log('Retrying test login after unavailable temporary server worker.');
    }
  }
}
function refreshAppUrl() {
  const lines=cli(['--json','env','url']).split('\n').filter(Boolean).map(line=>JSON.parse(line));
  const next=lines.find(line=>line.data?.url)?.data.url;
  if(!next) throw new Error('No environment URL returned');
  if(appUrl && new URL(next).origin!==new URL(appUrl).origin) {
    throw new Error('The environment origin changed during the comparison');
  }
  appUrl=next;
}
function expectedSource() {
  const template=fs.readFileSync('client_code/Form1/form_template.html','utf8');
  const holdings=fs.readFileSync('client_code/Components/PortfolioHoldings/form_template.html','utf8');
  return {
    layout: template.match(/data-startup-layout="([^"]+)"/)?.[1] || null,
    holdings: holdings.match(/data-holdings-render="([^"]+)"/)?.[1] || null,
    builtInInputs: (template.match(/'folio-input'/g) || []).length,
    sharedAnimationClock: fs.readFileSync('anvil.yaml','utf8').includes('incoming.startTime = outgoing.startTime')
  };
}
function observedSource() {
  return {
    layout: document.querySelector('.portfolio-app')?.getAttribute('data-startup-layout') || null,
    holdings: document.querySelector('.portfolio-holdings')?.getAttribute('data-holdings-render') || null,
    builtInInputs: document.querySelectorAll('.portfolio-app input.anvil-role-folio-input').length,
    sharedAnimationClock: Array.from(document.scripts).some(script=>script.textContent.includes('incoming.startTime = outgoing.startTime'))
  };
}
async function waitForCurrentSource() {
  const expected=expectedSource();
  for(let attempt=0;attempt<4;attempt++) {
    refreshAppUrl();
    await page.close();
    page=configurePage(await context.newPage());
    await navigate();
    await page.waitForFunction(()=>performance.getEntriesByName('folio:portfolio_frame').length>0,null,{timeout:60000});
    const observed=await page.evaluate(observedSource);
    if(JSON.stringify(observed)===JSON.stringify(expected)) {
      console.log('Verified the expected startup code in the browser.');
      return expected;
    }
    console.log('Waiting for the environment to serve the updated startup code.');
  }
  throw new Error('The browser did not receive the current startup source');
}
async function measure(label, samples, empty=false, desktop=false) {
  const expected=await waitForCurrentSource();
  for(let sample=1;sample<=samples;sample++) {
    for(const cache of ['cold','warm']) {
      // Release the previous app heap. Keep this context's HTTP cache and
      // remembered sign-in, as when opening a new tab in the same browser.
      await page.close();
      page=configurePage(await context.newPage());
      const cdp=await context.newCDPSession(page);
      await cdp.send('Network.enable');
      await cdp.send('Network.emulateNetworkConditions',{offline:false,latency:desktop ? 0 : 150,
        downloadThroughput:desktop ? -1 : 1600000/8,uploadThroughput:desktop ? -1 : 750000/8,connectionType:desktop ? 'ethernet' : 'cellular4g'});
      await cdp.send('Emulation.setCPUThrottlingRate',{rate:desktop ? 1 : 4});
      if(cache==='cold') await cdp.send('Network.clearBrowserCache');
      console.log(`Measuring ${label} ${cache} sample ${sample}...`);
      await navigate();
      // Read marks directly as well as the complete report: early values must
      // remain measurable if a later history request or UI action fails.
      try {
        await page.waitForFunction(empty=>performance.getEntriesByName(empty ? 'folio:portfolio_frame' : 'folio:values_frame').length>0,empty,{timeout:60000});
      } catch(error) {
        console.log('STARTUP_DIAGNOSTIC '+sanitize(JSON.stringify(await diagnostics())));
        throw error;
      }
      await page.waitForFunction(()=>window.folioMarketStatusReadyMs,null,{timeout:30000});
      const data=await page.evaluate(()=>({
        marks:Object.fromEntries(performance.getEntriesByType('mark').filter(x=>x.name.startsWith('folio:')).map(x=>[x.name.slice(6),Math.round(x.startTime*10)/10])),
        paints:Object.fromEntries(performance.getEntriesByType('paint').map(x=>[x.name,Math.round(x.startTime*10)/10])),
        visible_frames:window.folioBenchmarkFrames,
        document:{response_end_ms:performance.getEntriesByType('navigation')[0].responseEnd,
          transfer_bytes:performance.getEntriesByType('navigation')[0].transferSize,
          service_worker_controlled:!!navigator.serviceWorker?.controller},
        summary:document.querySelector('.anvil-role-portfolio-summary-value')?.textContent.trim(),
        holdings:document.querySelectorAll('.portfolio-holdings-table-row').length,
        market_status:document.querySelector('.anvil-role-market-status-title')?.textContent.trim(),
        market_status_ready_ms:window.folioMarketStatusReadyMs,
        app_error:document.body.innerText.includes('This app has experienced an error'),
        resources:performance.getEntriesByType('resource').map(x=>({name:new URL(x.name).pathname.split('/').pop(),
          start_ms:Math.round(x.startTime),duration_ms:Math.round(x.duration),transfer_bytes:x.transferSize,
          encoded_bytes:x.encodedBodySize,decoded_bytes:x.decodedBodySize}))
      }));
      if(data.app_error || data.market_status.includes('unavailable')) throw new Error('Startup did not resolve cleanly: '+sanitize(JSON.stringify(await diagnostics())));
      if(empty ? data.holdings!==0 : data.holdings!==8 || !data.marks.values_frame) throw new Error('Unexpected portfolio state: '+sanitize(JSON.stringify(await diagnostics())));
      data.rendered_source=await page.evaluate(observedSource);
      if(JSON.stringify(data.rendered_source)!==JSON.stringify(expected)) {
        throw new Error('Startup code changed during a timed run; discard this comparison');
      }
      report.runs.push({label,cache,sample,scenario:empty ? 'guest_empty' : 'saved',profile:desktop ? 'desktop_unthrottled' : 'mobile_throttled',source_sha256:sourceHashes(),revision:spawnSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).stdout.trim(),...data});
      save();
      console.log(JSON.stringify({label,cache,sample,marks:data.marks,paints:data.paints,visible_frames:data.visible_frames,market_status_ready_ms:data.market_status_ready_ms,summary:data.summary,holdings:data.holdings}));
      // End this navigation after its requested milestones. Verify full
      // history and chart interactions with the separate verify command.
      await cdp.detach();
      await page.close();
      page=configurePage(await context.newPage());
    }
  }
}
async function observeFirstScreen(targetContext) {
  await targetContext.addInitScript(() => {
    const frames=window.folioBenchmarkFrames={};
    const pending=new Set();
    const selectors={opening_screen:'.share-router',portfolio_header:'.portfolio-app .brand-name',
      early_screen:'#folio-startup'};
    const observer=new MutationObserver(() => {
      const market=document.querySelector('.anvil-role-market-status-title')?.textContent.trim();
      if(market && !market.includes('Checking') && !window.folioMarketStatusReadyMs)
        window.folioMarketStatusReadyMs=Math.round(performance.now()*10)/10;
      for(const [key,selector] of Object.entries(selectors)) {
        if(frames[key] || pending.has(key)) continue;
        const node=document.querySelector(selector);
        if(!node || !node.getBoundingClientRect().height || getComputedStyle(node).visibility==='hidden') continue;
        pending.add(key);
        requestAnimationFrame(()=>requestAnimationFrame(()=>{
          if(node.isConnected && node.getBoundingClientRect().height) frames[key]=Math.round(performance.now()*10)/10;
          pending.delete(key);
        }));
      }
      if(frames.portfolio_header && window.folioMarketStatusReadyMs) observer.disconnect();
    });
    observer.observe(document,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['style','class']});
  });
}
async function measureEmpty(label,samples,desktop=false) {
  const previousContext=context;
  // Keep the authenticated cookies, but release the idle renderer. Keeping
  // two app heaps alive can exhaust the agent's 1 GB container and invalidate
  // the empty-account comparison.
  await page.close();
  context=await browser.newContext(desktop ? {viewport:{width:1440,height:900}} : {viewport:{width:393,height:851},deviceScaleFactor:3,isMobile:true,hasTouch:true});
  await observeFirstScreen(context);
  page=configurePage(await context.newPage());
  try { await measure(label,samples,true,desktop); }
  finally { await context.close(); context=previousContext; page=configurePage(await context.newPage()); }
}
async function verify() {
  await waitForCurrentSource();
  await page.waitForFunction(() => window.folioStartupTimings ||
    document.body.innerText.includes('This app has experienced an error'), null, {timeout:90000});
  if(await page.evaluate(() => !window.folioStartupTimings)) {
    throw new Error('Startup verification failed: '+sanitize(JSON.stringify(await diagnostics())));
  }
  await page.waitForFunction(() => document.querySelectorAll('.portfolio-holdings-table-row').length===8);
  // Deferred item templates must still support the table's normal controls.
  await page.locator('.portfolio-holdings-sort[data-sort="symbol"]').click();
  await page.waitForFunction(() => {
    const symbols=Array.from(document.querySelectorAll('.portfolio-holdings-table-row .anvil-role-portfolio-holdings-symbol'),n=>n.textContent.trim());
    return symbols.length===8 && symbols.every((name,i)=>!i || symbols[i-1].localeCompare(name)<=0);
  });
  await page.locator('.portfolio-holdings-sort[data-sort="symbol"]').click();
  await page.waitForFunction(() => {
    const symbols=Array.from(document.querySelectorAll('.portfolio-holdings-table-row .anvil-role-portfolio-holdings-symbol'),n=>n.textContent.trim());
    return symbols.length===8 && symbols.every((name,i)=>!i || symbols[i-1].localeCompare(name)>=0);
  });
  const search=page.locator('input.anvil-role-portfolio-holdings-search');
  await search.fill('NO_MATCH_BENCHMARK');
  await page.waitForFunction(()=>document.querySelectorAll('.portfolio-holdings-table-row').length===0);
  await page.getByText('No holdings match these filters. Try All traded securities or clear your search.',{exact:true}).waitFor({state:'visible'});
  await search.fill('');
  await page.waitForFunction(()=>document.querySelectorAll('.portfolio-holdings-table-row').length===8);
  await page.locator('.portfolio-holdings-sort[data-sort="weight"]').click();
  const history=page.locator('.portfolio-holdings-share-history').first();
  await history.locator('summary').click();
  await history.locator('.portfolio-holdings-history-row').first().waitFor({state:'visible'});
  await history.locator('summary').click();
  await history.locator('.portfolio-holdings-history-row').first().waitFor({state:'hidden'});
  const activity=page.locator('.portfolio-holdings-activity-details');
  await activity.locator('summary').click();
  await activity.locator('.portfolio-holdings-activity-group').first().waitFor({state:'visible'});
  await activity.locator('summary').click();
  await page.getByText('Performance History',{exact:true}).click();
  await page.locator('.comparison-card .js-plotly-plot').first().waitFor({state:'visible',timeout:60000});
  await page.getByRole('button',{name:'Custom',exact:true}).click();
  await page.locator('.comparison-custom-dates').waitFor({state:'visible'});
  await page.getByRole('button',{name:'1M',exact:true}).click();
  await page.locator('.comparison-custom-dates').waitFor({state:'hidden'});
  await page.getByRole('button',{name:/Expand charts/}).click();
  await page.locator('.performance-chart-panel[role="dialog"]').waitFor({state:'visible'});
  await page.getByRole('button',{name:/Restore chart size/}).click();
  await page.locator('.performance-chart-panel[role="region"]').waitFor({state:'visible'});
  await page.getByText('Portfolio Structure',{exact:true}).click();
  await page.locator('.allocation-page .js-plotly-plot').first().waitFor({state:'visible',timeout:60000});
  await page.locator('.allocation-view-control select').selectOption({label:'Securities'});
  await page.getByText('Security allocation',{exact:true}).waitFor({state:'visible'});
  await page.getByRole('button',{name:/Transactions/}).click();
  await page.getByRole('button',{name:/Import file/}).click();
  // A synthetic file is sufficient to exercise the file-change event and
  // reject page zero before PDF decoding, OCR or any external call starts.
  await page.locator('input[type="file"]').setInputFiles({name:'validation.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.4\n%%EOF')});
  const firstPage=page.locator('.pdf-import-page-range input').first();
  await firstPage.fill('0');
  await page.getByRole('button',{name:/Read file/}).click();
  await page.getByText('Enter a whole-number start page greater than zero.',{exact:true}).waitFor({state:'visible'});
  await firstPage.fill('3');
  await page.getByText('Top Holdings',{exact:true}).click();
  await page.getByRole('button',{name:/Transactions/}).click();
  if(await firstPage.inputValue()!=='3') throw new Error('Returning to Transactions reset an unsent input');
  await page.getByRole('button',{name:'Clear import',exact:true}).click();
  await page.getByText('Top Holdings',{exact:true}).click();
  report.verification = {passed:true, source_sha256:sourceHashes(),
    checks:['saved values','holdings sort in both directions','empty search and recovery',
      'quarterly history disclosure','activity disclosure','deferred history','performance chart','custom dates','chart expansion',
      'allocation chart and view selection','transaction editor','PDF page-zero rejection',
      'unsent input retained across tabs','clear import','return to holdings']};
  save();
  console.log('VERIFIED: '+report.verification.checks.join(', ')+'.');
}
async function verifyStartupRecovery() {
  await page.close();
  page=configurePage(await context.newPage());
  // The existing phone layout hides the market badge. Check its visible
  // state at desktop width while the portfolio request is withheld.
  await page.setViewportSize({width:1440,height:900});
  // Withhold the initial startup request to exercise the real deadline and
  // Retry loading button. Subsequent requests reach the real test server.
  await page.addInitScript(()=>{
    const NativeWebSocket=window.WebSocket;
    window.folioRecoveryProbe={block:sessionStorage.getItem('folioRecoveryResume')!=='1',blocked:0};
    window.WebSocket=class extends NativeWebSocket {
      send(data) {
        const probe=window.folioRecoveryProbe;
        if(probe.block && typeof data==='string' && data.includes('"get_portfolio_startup"')) {
          probe.blocked++;
          return;
        }
        return super.send(data);
      }
    };
  });
  await navigate();
  await page.waitForFunction(()=>performance.getEntriesByName('folio:portfolio_frame').length,null,{timeout:20000});
  await page.waitForFunction(()=>window.folioRecoveryProbe.blocked>0,null,{timeout:10000});
  await page.getByRole('button',{name:'Retry loading',exact:true}).waitFor({state:'visible',timeout:20000});
  await page.locator('.anvil-role-market-status-title').waitFor({state:'visible'});
  const failed=await page.evaluate(()=>({
    failed_ms:performance.now(),
    time_origin:performance.timeOrigin,
    screen_ms:performance.getEntriesByName('folio:portfolio_frame')[0].startTime,
    state:document.querySelector('[data-portfolio-state]')?.getAttribute('data-portfolio-state'),
    market_status:document.querySelector('.anvil-role-market-status-title')?.textContent.trim(),
    blocked_requests:window.folioRecoveryProbe.blocked,
    app_error:document.body.innerText.includes('This app has experienced an error')
  }));
  if(failed.state!=='failed' || failed.market_status.includes('Checking') ||
     failed.market_status.includes('unavailable') || failed.app_error) throw new Error('Startup deadline did not resolve cleanly');
  await page.evaluate(()=>{
    window.folioRecoveryProbe.block=false;
    sessionStorage.setItem('folioRecoveryResume','1');
  });
  const retryStart=Date.now();
  await page.getByRole('button',{name:'Retry loading',exact:true}).click();
  await page.waitForFunction(()=>window.folioStartupTimings && document.querySelectorAll('.portfolio-holdings-table-row').length===8,null,{timeout:90000});
  const recovered=await page.evaluate(()=>({
    state:document.querySelector('[data-portfolio-state]')?.getAttribute('data-portfolio-state'),
    summary:document.querySelector('.anvil-role-portfolio-summary-value')?.textContent.trim(),
    values_ms:performance.getEntriesByName('folio:values_frame')[0].startTime,
    time_origin:performance.timeOrigin,
    values_absolute_ms:performance.timeOrigin+performance.getEntriesByName('folio:values_frame')[0].startTime,
    app_error:document.body.innerText.includes('This app has experienced an error')
  }));
  if(recovered.state!=='ready' || recovered.app_error || recovered.time_origin===failed.time_origin ||
     await page.getByRole('button',{name:'Retry loading',exact:true}).isVisible()) throw new Error('Retry did not restore the saved portfolio');
  await page.evaluate(()=>sessionStorage.removeItem('folioRecoveryResume'));
  report.recovery_verification={passed:true,profile:'desktop_viewport_unthrottled',
    source_sha256:sourceHashes(),failed,recovered,retry_to_values_ms:recovered.values_absolute_ms-retryStart};
  save();
  console.log('VERIFIED: pending request times out, market status resolves independently, and Retry loading restores saved holdings.');
}
async function verifyEmptyAccount() {
  // Only remove this process's random synthetic fixture. Close the app before
  // the REPL touches it so there is no concurrent history request.
  await page.close();
  page=configurePage(await context.newPage());
  fixtureAction('empty');
  await waitForCurrentSource();
  await page.waitForFunction(()=>window.folioStartupTimings,null,{timeout:90000});
  await page.waitForFunction(()=>{
    const label=document.querySelector('.anvil-role-market-status-title')?.textContent.trim();
    return label && !label.includes('Checking');
  },null,{timeout:30000});
  const state=await page.evaluate(()=>({
    summary:document.querySelector('.anvil-role-portfolio-summary-value')?.textContent.trim(),
    holdings:document.querySelectorAll('.portfolio-holdings-table-row').length,
    empty_portfolio_picker:document.body.innerText.includes('No saved portfolios yet'),
    market_status:document.querySelector('.anvil-role-market-status-title')?.textContent.trim(),
    ready:!!window.folioStartupTimings,
    marks:Object.fromEntries(performance.getEntriesByType('mark').filter(x=>x.name.startsWith('folio:')).map(x=>[x.name.slice(6),Math.round(x.startTime*10)/10]))
  }));
  state.loading_saved_portfolio=await page.getByText('Loading your saved portfolio…',{exact:true}).isVisible();
  state.new_portfolio_enabled=await page.getByRole('button',{name:'New portfolio',exact:true}).isEnabled();
  if(state.summary!=='—' || state.holdings!==0 || !state.empty_portfolio_picker ||
     state.loading_saved_portfolio || !state.new_portfolio_enabled) {
    throw new Error('Empty account did not finish startup: '+sanitize(JSON.stringify(state)));
  }
  report.empty_account_verification={passed:true,source_sha256:sourceHashes(),
    profile:'mobile_viewport_unthrottled',...state};
  save();
  console.log('VERIFIED: authenticated empty account completes startup, enables controls and updates market status.');
}
async function main() {
  refreshAppUrl();
  fixtureAction('create');
  report.fixture=fixture;
  browser=await chromium.launch({headless:true,args:['--no-sandbox','--disable-features=BackForwardCache']});
  report.browser=browser.version();
  context=await browser.newContext({viewport:{width:393,height:851},deviceScaleFactor:3,isMobile:true,hasTouch:true});
  await observeFirstScreen(context);
  page=configurePage(await context.newPage());
  await login();
  console.log('READY: send a JSON measure command.');
  for await(const line of input) {
    if(!line.trim()) continue;
    const command=JSON.parse(line);
    if(command.action==='finish') break;
    if(command.action==='measure') await measure(command.label,command.samples || 3);
    if(command.action==='measure_empty') await measureEmpty(command.label,command.samples || 3,command.desktop || false);
    if(command.action==='verify') await verify();
    if(command.action==='verify_recovery') await verifyStartupRecovery();
    if(command.action==='verify_empty') await verifyEmptyAccount();
    if(command.action==='idle') await page.goto('about:blank');
    if(command.action==='inspect') console.log('INSPECT '+sanitize(JSON.stringify(await diagnostics())));
    if(command.action==='eval') console.log('EVAL '+sanitize(JSON.stringify(await page.evaluate(command.expression))));
    console.log('READY: send next command.');
  }
}
main().catch(async error=>{
  console.error('BENCHMARK_ERROR '+sanitize(error.message));
  if(page&&!page.isClosed()) console.log('FINAL_DIAGNOSTIC '+sanitize(JSON.stringify(await diagnostics())));
  process.exitCode=1;
}).finally(async()=>{
  input.close();
  if(browser) await browser.close();
  if(appUrl) fixtureAction('cleanup');
});
