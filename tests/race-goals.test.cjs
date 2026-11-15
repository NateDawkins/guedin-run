const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function fixture(){
 const handlers={},calls=[],notices=[];
 const goals=[{id:'one',name:'Backyard <script>',month:'2027-06',date:'',priority:'A',format:'backyard',target:'Tenir 12 boucles',notes:'<img src=x onerror=alert(1)>',status:'active',timing:'upcoming'},
  {id:'two',name:'Semi',month:'2027-09',date:'',priority:'B',format:'road',distance:'21.1',time:'1 h 40',status:'active',timing:'upcoming'}];
 const athlete={goals,goal:goals[0],goal_focus:{id:'one',mode:'automatic'},revision:7,as_of:'2026-11-09'};
 const ctx={Date,Intl,console,liveCoach:{athlete},state:{motion:false},personalReady:()=>true,escapeHTML:value=>String(value??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x])),icon:()=>'',mascot:()=>'',editGoal(){},sharedContextCard:()=>'',today:()=>'',week:()=>'',render(){},
  field:(label,name,value,type,extra)=>`<label>${label}<input name="${name}" type="${type}" value="${value}" ${extra}></label>`,
  modal:(title,html)=>ctx.opened={title,html},closeModal:()=>calls.push('close'),hydrateAthlete:data=>ctx.liveCoach.athlete=data,toast:text=>notices.push(text),
  window:{addEventListener:(type,handler)=>(handlers[type]??=[]).push(handler)},document:{querySelector:()=>null},location:{},navigate(){},
  FormData:class{constructor(form){this.entries=Object.entries(form.values)}[Symbol.iterator](){return this.entries[Symbol.iterator]()}},
  coachRequest:async(path,body)=>{calls.push({path,body});return athlete;}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('web/race-goals.js','utf8'),ctx);
 return {ctx,calls,handlers,notices};
}
test('portfolio escapes user text, separates priorities and shows both future races',()=>{
 const {ctx}=fixture(),html=ctx.raceGoalsPanel(ctx.liveCoach.athlete);
 assert.match(html,/Backyard &lt;script&gt;/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<script>|<img src=x/);
 assert.match(html,/Semi/);assert.match(html,/A · Prioritaire/);assert.match(html,/B · Secondaire/);
 assert.match(html,/juin 2027 · jour à confirmer/);assert.match(html,/septembre 2027/);
});
test('month-only and unknown dates never invent a countdown or a total distance',()=>{
 const {ctx}=fixture(),a=ctx.liveCoach.athlete;
 assert.match(ctx.raceGoalHero(a),/MOIS CONFIRMÉ/);assert.doesNotMatch(ctx.raceGoalHero(a),/J −|NaN|undefined|Invalid Date|12 km/);
 a.goal={name:'Future race',date:'',month:'',priority:'B'};
 assert.match(ctx.raceGoalHero(a),/DATE À CONFIRMER/);assert.doesNotMatch(ctx.raceGoalHero(a),/NaN|Invalid Date/);
});
test('saving a month-only goal sends the displayed fields and the revision captured at opening',async()=>{
 const {ctx,calls,handlers}=fixture();let error={textContent:''},button={disabled:false};
 const form={id:'race-goal-form',dataset:{id:'one',revision:'7'},values:{name:'Backyard',format:'backyard',priority:'A',precision:'month',month:'2027-06',target:'12 boucles'},querySelector:selector=>selector==='.form-error'?error:button};
 await handlers.submit[0]({target:form,preventDefault(){},stopImmediatePropagation(){}});
 const req=calls.find(c=>c.path==='/api/goals');assert.equal(req.body.revision,7);assert.equal(req.body.values.month,'2027-06');assert.equal(req.body.values.date,'');assert.equal(req.body.id,'one');assert.ok(!('precision' in req.body.values));assert.ok(calls.includes('close'));
});
test('a conflict leaves the editable draft open and never overwrites it',async()=>{
 const {ctx,calls,handlers}=fixture();let error={textContent:''},button={disabled:false};
 ctx.coachRequest=async()=>{throw new Error('Le profil a changé. Rechargez.')};
 const form={id:'race-goal-form',dataset:{id:'one',revision:'7'},values:{name:'My unsaved change',precision:'unknown'},querySelector:selector=>selector==='.form-error'?error:button};
 await handlers.submit[0]({target:form,preventDefault(){},stopImmediatePropagation(){}});
 assert.match(error.textContent,/Rechargez/);assert.equal(form.values.name,'My unsaved change');assert.equal(button.disabled,false);assert.ok(!calls.includes('close'));
});
