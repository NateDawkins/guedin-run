const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const files=['app','v2','v3','guedin','athlete-ui','profile-metrics','garmin-references-ui','coach-format','planning-ui','training-ui','garmin-ui','voice','coach-api','analysis-ui','history-ui','race-goals'];
async function start(route){
 const elements=new Map();
 const element=key=>{if(!elements.has(key))elements.set(key,{innerHTML:'',textContent:'',scrollTop:0,scrollHeight:0,classList:{toggle(){},add(){},remove(){}},addEventListener(){},querySelector(){return null},getBoundingClientRect(){return {top:0}},setAttribute(){}});return elements.get(key);};
 const athlete={profile:{frequency:'3',terrain:'plat'},goal:{name:'Objectif serveur',date:'2026-12-13',distance:'10',elevation:'0',time:'À définir'},activities:[],memories:[],source:'Test',revision:1};
 const planning={today:'2026-11-01',revision:0,proposals:[],weeks:[{week_start:'2026-10-26',sessions:[],accepted:false,coaching:{}},{week_start:'2026-11-02',sessions:[],accepted:false,coaching:{}}]};
 const responses={'/api/health':{mode:'personal',configured:true,voice:true,planning:true,context:{},max_output_tokens:6500},'/api/athlete':athlete,'/api/planning':planning,'/api/conversations':{conversations:[]}};
 const ctx={console,Date,Intl,setTimeout,clearTimeout,setInterval,clearInterval,URL,crypto:require('node:crypto').webcrypto,
  localStorage:{getItem(){return null;},setItem(){},removeItem(){}},location:{hash:'#'+route},history:{replaceState(){}},navigator:{},
  document:{querySelector:element,querySelectorAll:()=>[],documentElement:element('html'),addEventListener(){}},
  window:{addEventListener(){},scrollTo(){},matchMedia:()=>({matches:false,addEventListener(){}})},
  fetch:async path=>({ok:!!responses[path],json:async()=>responses[path]})};
 vm.createContext(ctx);
 for(const file of files)vm.runInContext(fs.readFileSync('web/'+file+'.js','utf8'),ctx,{filename:file+'.js'});
 await new Promise(resolve=>setImmediate(resolve));
 return element('#main').innerHTML;
}
test('a direct week URL replaces the demo after personal data loads',async()=>{const html=await start('week');assert.match(html,/Le programme,/);assert.match(html,/Objectif serveur/);assert.doesNotMatch(html,/PLANNING D’EXEMPLE/);});
test('profile and activity deep links also hydrate without requiring a navigation click',async()=>{assert.match(await start('profile'),/Objectif serveur/);assert.match(await start('activities'),/stockage local/);});
