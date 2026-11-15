// Real UI -> HTTP -> raw Responses parser -> validation -> review -> acceptance.
// All storage and model responses are fictitious. No personal server is used.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const { resolve } = require('node:path');
const { mkdir } = require('node:fs/promises');
const assert = require('node:assert/strict');
const root = resolve(__dirname, '../..');
const port = Number(process.env.GUEDIN_TEST_PORT || 8879);
const base = `http://127.0.0.1:${port}`;
const server = spawn(resolve(root,'.venv/Scripts/python.exe'),['-B',resolve(__dirname,'planning_fixture.py'),'--port',String(port)],{cwd:root,stdio:['ignore','pipe','pipe'],windowsHide:true});
let stderr = '';
server.stderr.on('data', chunk => stderr += chunk);
let browser, page;
async function state() { return (await fetch(base+'/api/planning')).json(); }
(async () => {
  // Wait for this process's readiness, so a pre-existing service cannot be used.
  await new Promise((ready,reject) => {
    const timer=setTimeout(()=>reject(new Error('Fixture startup timed out: '+stderr)),15000);
    server.stdout.once('data',()=>{clearTimeout(timer);ready();});
    server.once('exit',code=>{clearTimeout(timer);reject(new Error(`Fixture exited ${code}: ${stderr}`));});
  });
  browser = await chromium.launch({channel:'msedge',headless:true});
  page = await browser.newPage({viewport:{width:1440,height:1100},locale:'fr-FR'});
  await page.goto(base+'/#coach');
  const input = page.getByRole('textbox',{name:'Message au coach connecté'});
  await input.waitFor();
  await input.fill('Prépare mon entraînement pour la semaine du 16 novembre. Je souhaite 2 sorties de course : vendredi et dimanche, et mardi escalade. Programme de test fictif.');
  await page.getByRole('button',{name:'Envoyer au coach connecté',exact:true}).click();
  const retry = page.getByRole('button',{name:'Reprendre cette proposition',exact:true});
  await retry.waitFor();
  assert.equal((await state()).proposals.length,0);
  assert.equal((await state()).revision,0);
  await retry.click();
  const review = page.getByRole('button',{name:'Examiner le programme et décider',exact:true});
  await review.waitFor();
  const pending = await state();
  assert.equal(pending.revision,0);
  assert.equal(pending.proposals.length,1);
  assert.equal(pending.proposals[0].status,'pending');
  assert.deepEqual(pending.proposals[0].sessions.map(s=>[s.date,s.sport]),[
    ['2026-11-17','climbing'],['2026-11-20','running'],['2026-11-22','running']]);
  await review.click();
  await page.getByRole('heading',{name:'Le détail des séances'}).waitFor();
  const preview = page.locator('.plan-preview');
  assert.equal(await preview.locator('details').count(),3);
  await mkdir(resolve(root,'docs/previews'),{recursive:true});
  await page.screenshot({path:resolve(root,'docs/previews/multisport-recovery.png'),fullPage:true});
  await page.getByRole('button',{name:'Accepter et mettre à jour le calendrier',exact:true}).click();
  await page.waitForURL('**/#week');
  await page.locator('[data-plan-action="session"]').first().waitFor();
  assert.equal((await state()).revision,1);
  await page.reload();
  await page.getByRole('button',{name:/^Semaine prochaine/}).click();
  await page.locator('[data-plan-action="session"]').first().waitFor();
  assert.equal((await state()).weeks[1].sessions.length,3);
  console.log(JSON.stringify({blocked_then_recovered:true,reviewed_three_distinct_days:true,accepted_in_isolated_database:true,persisted_after_reload:true}));
})().catch(async error=>{
  console.error(error);
  if(page) {
    console.error((await page.locator('body').innerText()).slice(-5000));
    await mkdir(resolve(root,'.local'),{recursive:true});
    await page.screenshot({path:resolve(root,'.local/multisport-browser-failure.png'),fullPage:true});
  }
  process.exitCode=1;
}).finally(async()=>{
  if(browser) await browser.close();
  server.kill();
});
