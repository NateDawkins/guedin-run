const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
function environment(){
 const events={},modals=[],requests=[];let form=null;
 const preview={id:'preview-id',revision:3,fetched_at:'2026-11-02T12:00:00Z',notices:['Profil DEFAULT <texte>'],groups:[{key:'max_hr',label:'FC maximale',summary:'200 bpm',current_values:{max_hr:'195'},has_existing_value:true,selected_by_default:false,provenance:{source:'Garmin',measurement_date:null}}]};
 const button={disabled:false},error={textContent:''};
 const ctx={Date,console,FormData:class{constructor(f){this.form=f;}getAll(){return this.form.selected;}},
  liveCoach:{health:{garmin_references:true},athlete:{reference_imports:{}}},
  personalReady:()=>true,metricsPanel:()=>'<div class="runner-metrics-grid">cards</div>',
  document:{querySelector:()=>null},window:{addEventListener:(type,fn)=>events[type]=fn},
  modal:(title,html)=>modals.push({title,html}),closeModal(){},render(){},toast(){},hydrateAthlete(data){ctx.liveCoach.athlete=data;},
  escapeHTML:v=>String(v??'').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  coachRequest:async(path,body)=>{requests.push({path,body});return path.endsWith('preview')?preview:{profile:{max_hr:'200'}};}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('web/garmin-references-ui.js','utf8'),ctx);
 return {ctx,events,modals,requests,preview,button,error,run:s=>vm.runInContext(s,ctx),
  form:groups=>({id:'garmin-reference-form',selected:groups,querySelector:selector=>selector==='.form-error'?error:button})};
}
test('profile offers explicit Garmin refresh and does not call the API at opening',()=>{
 const e=environment();assert.match(e.run('metricsPanel()'),/Actualiser mes repères depuis Garmin/);assert.equal(e.requests.length,0);
});
test('refresh reads one preview, escapes data and leaves existing values unchecked without applying',async()=>{
 const e=environment();await e.run('refreshGarminReferences()');assert.equal(e.requests.length,1);assert.equal(e.requests[0].path,'/api/garmin/references/preview');
 const html=e.modals.at(-1).html;assert.match(html,/Profil DEFAULT &lt;texte&gt;/);assert.match(html,/195 bpm/);assert.doesNotMatch(html,/value="max_hr" checked/);assert.match(html,/date du repère non précisée/);
});
test('closing during a read prevents a late preview from reopening the dialog',async()=>{
 const e=environment();let finish;e.ctx.coachRequest=()=>new Promise(resolve=>finish=resolve);
 const read=e.run('refreshGarminReferences()');e.run('closeModal()');finish(e.preview);await read;assert.equal(e.modals.length,1);
});
test('apply sends only selected group identifiers and a blank selection does not save',async()=>{
 const e=environment();await e.run('refreshGarminReferences()');
 await e.events.submit({target:e.form([]),preventDefault(){},stopImmediatePropagation(){}});
 assert.equal(e.requests.length,1);assert.match(e.error.textContent,/Sélectionnez/);
 await e.events.submit({target:e.form(['max_hr']),preventDefault(){},stopImmediatePropagation(){}});
 const request=e.requests.at(-1);assert.equal(request.path,'/api/garmin/references/apply');
 assert.equal(JSON.stringify(request.body),JSON.stringify({preview_id:'preview-id',revision:3,groups:['max_hr']}));
 assert.equal(e.ctx.liveCoach.athlete.profile.max_hr,'200');
});
