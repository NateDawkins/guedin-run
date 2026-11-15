const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function environment(){
 const requests=[],modals=[],voices=[],events={};let form=null;
 const detail={evidence:{activity:{id:'1',date:'2026-11-02 12:00:00',sport:'running',distance_m:10000,duration_s:3000,average_hr_bpm:150,note:null}},review:{question:'Ma régularité ?'},analyses:[]};
 const ctx={console,Date,JSON,crypto:require('node:crypto').webcrypto,
  FormData:class{constructor(form){this.form=form;}*[Symbol.iterator](){yield* Object.entries(this.form.values);}},
  document:{querySelector:selector=>selector==='#activity-analysis-form'?form:null},
  window:{addEventListener:(name,callback)=>events[name]=callback},
  planReady:()=>true,personalReady:()=>true,liveCoach:{health:{analysis:true},athlete:{activities:[]}},
  realPlanning:{data:{analysis_flow:{reviews:[],analyses:[]},weeks:[],today:'2026-11-02'}},state:{weekOffset:0},
  week:()=>'',activityPage:()=>'',coach:()=>'<div class="chat-layout">',realizedActivity:()=>'',showRealActivity(){},showRealNote(){},closeModal(){},
  modal:(title,html)=>modals.push({title,html}),escapeHTML:v=>String(v??'').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  sportLabel:v=>v,activityMetric:()=> '10 km',activityDate:()=> '2 nov.',formatDuration:v=>v==null?'—':`${v} s`,
  calendarActivity:()=>detail.evidence.activity,calendarData:()=>({activities:[]}),planWeekLabel:()=> 'semaine',planDays:()=>[],
  icon:()=>'',activityAssociationMarkup:()=>'',coachMarkdown:v=>v,render(){},toast(){},refreshPlanning:async()=>{},
  openVoice:(...args)=>voices.push(args),coachRequest:async(path,body)=>{requests.push({path,body});return detail;}
 };
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('web/analysis-ui.js','utf8'),ctx);
 return {ctx,requests,modals,voices,events,detail,setForm:value=>form=value,run:code=>vm.runInContext(code,ctx)};
}
test('opening an activity offers optional feedback without triggering generation or recording',async()=>{
 const e=environment();assert.equal(e.requests.length,0);await e.run("openActivityAnalysis('1')");
 assert.equal(e.requests.length,1);assert.equal(e.requests[0].body,undefined);
 assert.match(e.modals.at(-1).html,/Enregistrer sans analyse/);assert.match(e.modals.at(-1).html,/Dicter mon ressenti/);assert.equal(e.voices.length,0);
});
test('dictation keeps the analysis question and returns text to an unsent reviewable draft',async()=>{
 const e=environment();await e.run("openActivityAnalysis('1')");
 e.setForm({dataset:{id:'1'},values:{text:'Déjà écrit',question:'Mon deuxième bloc ?'}});
 await e.events.click({target:{closest:()=>({dataset:{analysisAction:'dictate',id:'1'}})},stopImmediatePropagation(){}});
 assert.deepEqual(e.voices[0],['note','1','Déjà écrit']);
 await e.run("openActivityAnalysis('1','Déjà écrit puis transcrit')");
 assert.match(e.modals.at(-1).html,/Déjà écrit puis transcrit/);assert.match(e.modals.at(-1).html,/Mon deuxième bloc/);
 assert.ok(e.requests.every(r=>!r.body));
});
test('dictating the analysis angle preserves the activity feedback and restores the question draft',async()=>{
 const e=environment();await e.run("openActivityAnalysis('1')");
 e.setForm({dataset:{id:'1'},values:{text:'Mon ressenti conservé',question:'Mon deuxième bloc ?'}});
 await e.events.click({target:{closest:()=>({dataset:{analysisAction:'dictate-question',id:'1'}})},stopImmediatePropagation(){}});
 assert.deepEqual(e.voices[0],['analysis_question','1','Mon deuxième bloc ?']);
 await e.run("restoreAnalysisQuestion('activity','1','Mon deuxième bloc et sa régularité ?')");
 assert.match(e.modals.at(-1).html,/Mon ressenti conservé/);assert.match(e.modals.at(-1).html,/Mon deuxième bloc et sa régularité/);
 assert.ok(e.requests.every(r=>!r.body));
});
test('retry reuses the same analysis identifier after a lost response',async()=>{
 const e=environment();let fail=true;const bodies=[];
 e.ctx.coachRequest=async(path,body)=>{if(path.includes('generate')){bodies.push(body);if(fail){fail=false;throw new Error('network');}return {};}};
 e.run('analysisUI.generation=2');
 await assert.rejects(e.run("requestActivityAnalysis('activity','1','question','same',1)"));
 await e.run("requestActivityAnalysis('activity','1','question','same',1)");
 assert.equal(bodies[0].request_id,bodies[1].request_id);assert.equal(e.modals.length,0);
});
test('a late analysis never reopens a modal closed while it was being generated',async()=>{
 const e=environment();let finish;
 e.ctx.coachRequest=()=>new Promise(resolve=>finish=resolve);
 const pending=e.run("requestActivityAnalysis('activity','1','','request')");
 e.run('closeModal()');finish({});await pending;assert.equal(e.modals.length,0);
});
test('a linked discussion clearly identifies its analysis and escapes the original question',()=>{
 const e=environment();e.ctx.liveCoach.enabled=true;e.ctx.liveCoach.analysisContext={kind:'activity',question:'<script>Question</script>',stale:false};
 const html=e.run('coach()');assert.match(html,/DISCUSSION LIÉE À UNE ANALYSE/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
});
