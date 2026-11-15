const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function environment(){
 const nodes={'#voice-workspace':{innerHTML:''},'#voice-clock':{textContent:''},'#voice-transcript':{value:'Transcription relue'},'#voice-count':{textContent:''}};
 const events={},stops=[],requests=[];
 const stream={getTracks:()=>[{stop:()=>stops.push('stopped')}]};
 class Recorder{
  static isTypeSupported(type){return type==='audio/mp4';}
  constructor(stream,options){this.mimeType=options.mimeType;this.state='inactive';}
  start(){this.state='recording';}
  stop(){this.state='inactive';this.ondataavailable?.({data:new Blob(['audio'],{type:this.mimeType})});this.onstop?.();}
 }
 const context={Blob,Date,console,AbortController,crypto:require('node:crypto').webcrypto,
  URL:{createObjectURL:()=> 'blob:test',revokeObjectURL:()=>{}},MediaRecorder:Recorder,
  navigator:{mediaDevices:{getUserMedia:async()=>stream}},
  setInterval:()=>1,clearInterval:()=>{},setTimeout:()=>2,clearTimeout:()=>{},
  document:{querySelector:s=>s==='#modal'?{addEventListener:()=>{}}:nodes[s],addEventListener:(n,f)=>events[n]=f},
  window:{isSecureContext:true,MediaRecorder:Recorder,addEventListener:()=>{}},
  icon:()=>'',escapeHTML:v=>v,modal:()=>{},closeModal:()=>{},showRealNote:()=>{},
  location:{hash:''},navigate:()=>{},toast:()=>{},liveCoach:{draft:'Déjà écrit',enabled:true},
  fetch:async(...args)=>{requests.push(args);return {ok:true,json:async()=>({text:'Transcription reçue'})};}
 };
 vm.createContext(context);
 vm.runInContext(fs.readFileSync('web/voice.js','utf8'),context);
 return {context,nodes,stops,requests,run:code=>vm.runInContext(code,context)};
}

test('recording selects MP4, stops tracks, and never uploads automatically',async()=>{
 const e=environment();
 await e.run('startVoice()');
 assert.equal(e.run('voiceState.recorder.mimeType'),'audio/mp4');
 assert.equal(e.run('voiceState.phase'),'recording');
 e.run('stopVoice()');
 assert.equal(e.run('voiceState.phase'),'review');
 assert.ok(e.stops.length);
 assert.equal(e.requests.length,0);
 await e.run('transcribeVoice()');
 assert.equal(e.requests.length,1);
 assert.equal(e.run('voiceState.phase'),'transcribed');
 e.run('useVoice()');
 assert.equal(e.context.liveCoach.draft,'Déjà écrit\n\nTranscription relue');
 assert.equal(e.requests.length,1); // No chat send as a side effect.
});

test('permission failure restores controls without an upload',async()=>{
 const e=environment();
 e.context.navigator.mediaDevices.getUserMedia=async()=>{const error=new Error();error.name='NotAllowedError';throw error;};
 await e.run('startVoice()');
 assert.equal(e.run('voiceState.phase'),'idle');
 assert.match(e.run('voiceState.error'),/refusé/);
 assert.equal(e.requests.length,0);
});

test('closing during the permission prompt releases a stream that arrives late',async()=>{
 const e=environment();let resolve;
 e.context.navigator.mediaDevices.getUserMedia=()=>new Promise(r=>resolve=r);
 const pending=e.run('startVoice()');
 e.run('voiceDispose()');
 resolve({getTracks:()=>[{stop:()=>e.stops.push('late')}]});
 await pending;
 assert.deepEqual(e.stops,['late']);
 assert.equal(e.run('voiceState.phase'),'idle');
 assert.equal(e.requests.length,0);
});

test('transcription failure keeps the audio available to retry',async()=>{
 const e=environment();e.run("voiceSetBlob(new Blob(['audio'],{type:'audio/mp4'}))");
 e.context.fetch=async()=>{throw new Error('Réseau indisponible');};
 await e.run('transcribeVoice()');
 assert.equal(e.run('voiceState.phase'),'review');
 assert.ok(e.run('voiceState.blob'));
 assert.match(e.run('voiceState.error'),/Réseau/);
});

test('dictated activity note returns to the note form without saving or sending',()=>{
 const e=environment();let received;
 e.context.showRealNote=(id,text)=>received={id,text};
 e.run("voiceState.target='note';voiceState.noteId='activity-test';voiceState.base='Avant la dictée';useVoice()");
 assert.deepEqual(received,{id:'activity-test',text:'Avant la dictée\n\nTranscription relue'});
 assert.equal(e.context.liveCoach.draft,'Déjà écrit');
 assert.equal(e.requests.length,0);
});
test('dictated analysis question returns to its own field without replacing feedback or sending a message',()=>{
 const e=environment();let received;
 e.context.restoreAnalysisQuestion=(kind,id,text)=>received={kind,id,text};
 e.run("voiceState.target='analysis_question';voiceState.noteId='activity-test';voiceState.base='Question déjà écrite';useVoice()");
 assert.deepEqual(received,{kind:'activity',id:'activity-test',text:'Question déjà écrite\n\nTranscription relue'});
 assert.equal(e.context.liveCoach.draft,'Déjà écrit');assert.equal(e.requests.length,0);
});
test('dictated weekly question uses the weekly draft and the 1200-character limit',()=>{
 const e=environment();let received;
 e.context.restoreAnalysisQuestion=(kind,id,text)=>received={kind,id,text};
 e.run("voiceState.target='weekly_question';voiceState.noteId='2026-11-02';voiceState.base='';useVoice()");
 assert.deepEqual(received,{kind:'week',id:'2026-11-02',text:'Transcription relue'});
 assert.equal(e.run("voiceLimit('weekly_question')"),1200);assert.equal(e.requests.length,0);
});
test('an oversized dictated question stays editable and never leaves the voice draft',()=>{
 const e=environment();e.context.restoreAnalysisQuestion=()=>assert.fail('Must not apply oversized question');
 e.nodes['#voice-transcript'].value='x'.repeat(1201);
 e.run("voiceState.target='analysis_question';voiceState.phase='transcribed';useVoice()");
 assert.match(e.run('voiceState.error'),/1201.*1200/);assert.equal(e.run('voiceState.phase'),'transcribed');assert.equal(e.requests.length,0);
});

test('closing before a late transcript arrives cannot overwrite a new recording',async()=>{
 const e=environment();let resolve;
 e.run("voiceSetBlob(new Blob(['audio'],{type:'audio/mp4'}))");
 e.context.fetch=()=>new Promise(r=>resolve=r);
 const pending=e.run('transcribeVoice()');
 e.run('voiceDispose()');
 resolve({ok:true,json:async()=>({text:'Ancienne transcription'})});
 await pending;
 assert.equal(e.run('voiceState.phase'),'idle');
 assert.equal(e.run('voiceState.text'),'');
});
