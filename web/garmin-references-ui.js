// Garmin reads are explicit. Applying a reviewed snapshot changes only the local profile.
const garminReferenceUI={preview:null,busy:false,generation:0};
function garminReferenceStatus(){
 const imports=liveCoach.athlete?.reference_imports||{},receipts=Object.values(imports);
 if(!receipts.length)return '<p class="settings-note">Récupérez vos repères disponibles dans Garmin Connect, puis choisissez ceux à appliquer à votre profil.</p>';
 const latest=receipts.map(r=>r.fetched_at).filter(Boolean).sort().at(-1),zones=imports.zones;
 return `<p class="settings-note">${receipts.length} repères issus de Garmin · dernière récupération ${escapeHTML(latest?new Date(latest).toLocaleString('fr-FR'):'date inconnue')}. Les valeurs restent modifiables dans votre profil.</p>${zones?`<p class="settings-note">Zones importées : ${zones.sport==='RUNNING'?'profil course Garmin':'profil général Garmin (DEFAULT) · héritage par la course non vérifié'}. Références utilisées : FC max ${zones.reference_bpm?.max_hr??'—'}, repos ${zones.reference_bpm?.resting_hr??'—'}, seuil ${zones.reference_bpm?.threshold_hr??'—'} bpm.</p>`:''}`;
}
const metricsBeforeGarminReferences=metricsPanel;
metricsPanel=function(){const html=metricsBeforeGarminReferences();if(!liveCoach.health?.garmin_references)return html;return html.replace('<div class="runner-metrics-grid">',`<div class="garmin-reference-toolbar"><button class="button" data-reference-action="refresh" ${garminReferenceUI.busy?'disabled':''}>${garminReferenceUI.busy?'Récupération des repères…':'Actualiser mes repères depuis Garmin'}</button>${garminReferenceStatus()}<p class="form-error" role="alert" id="garmin-reference-error"></p></div><div class="runner-metrics-grid">`);};
function referenceCurrentSummary(group){
 const p=group.current_values;
 if(group.key==='zones')return [1,2,3,4,5].filter(z=>p['hr_z'+z+'_min']&&p['hr_z'+z+'_max']).map(z=>`Z${z} ${p['hr_z'+z+'_min']}–${p['hr_z'+z+'_max']}`).join(' · ')||'Non renseignées';
 const value=p[group.key];return value?value+(group.key==='threshold'?' min/km':group.key==='vo2'?' ml/kg/min':' bpm'):'Non renseigné';
}
function referenceZoneBasis(group){if(group.key!=='zones')return '';const p=group.provenance,b=p.reference_bpm||{},method=zoneMethods[p.method]||'Méthode non précisée';return `<small>${escapeHTML(method)} · références des zones : FC max ${b.max_hr??'—'}, repos ${b.resting_hr??'—'}, seuil ${b.threshold_hr??'—'} bpm. Elles peuvent différer des références conservées dans votre profil.</small>`;}
function referencePreviewMarkup(preview){return `<form id="garmin-reference-form"><p class="settings-note">Récupéré le ${escapeHTML(new Date(preview.fetched_at).toLocaleString('fr-FR'))}. Choisissez les repères à utiliser dans votre profil et dans les prochaines demandes au coach.</p>${preview.notices.length?`<div class="garmin-reference-notices">${preview.notices.map(n=>`<p>${escapeHTML(n)}</p>`).join('')}</div>`:''}<div class="garmin-reference-options">${preview.groups.map(group=>`<label class="garmin-reference-option"><input type="checkbox" name="groups" value="${escapeHTML(group.key)}" ${group.selected_by_default?'checked':''}><span><strong>${escapeHTML(group.label)}</strong><small>Dans votre profil : ${escapeHTML(referenceCurrentSummary(group))}</small><span class="garmin-reference-value">Garmin : ${escapeHTML(group.summary)}</span>${referenceZoneBasis(group)}<small>${escapeHTML(group.provenance.source)} · ${group.provenance.measurement_date?'date du repère '+escapeHTML(group.provenance.measurement_date):'date du repère non précisée'}</small>${group.has_existing_value&&!group.selected_by_default?'<small class="garmin-reference-preserve">Votre valeur existante est conservée tant que cette case reste décochée.</small>':''}</span></label>`).join('')}</div><p class="settings-note">Une FC max configurée ne précise pas comment elle a été mesurée. Les données absentes restent inchangées. L’application ne modifie aucun réglage Garmin.</p><p class="form-error" role="alert"></p><button class="button full" type="submit">Appliquer les repères sélectionnés</button><button class="button secondary full" type="button" data-reference-action="cancel">Conserver mon profil actuel</button></form>`;}
async function refreshGarminReferences(){
 if(garminReferenceUI.busy)return;
 garminReferenceUI.busy=true;const generation=++garminReferenceUI.generation;
 modal('Vos repères Garmin', '<div id="garmin-reference-loading" role="status"><p>Récupération des zones, du seuil, de la VO₂ max et de la FC au repos…</p><p class="settings-note">Votre profil actuel est conservé pendant la lecture.</p></div>');
 try{const preview=await coachRequest('/api/garmin/references/preview',{});if(generation!==garminReferenceUI.generation)return;garminReferenceUI.preview=preview;modal('Vos repères Garmin',referencePreviewMarkup(preview));}
 catch(error){if(generation===garminReferenceUI.generation)modal('Vos repères Garmin',`<p class="form-error" role="alert">${escapeHTML(error.message)}</p><p>Votre profil est conservé.</p><button class="button secondary full" data-reference-action="cancel">Fermer</button>`);}
 finally{garminReferenceUI.busy=false;const button=document.querySelector('[data-reference-action="refresh"]');if(button){button.disabled=false;button.textContent='Actualiser mes repères depuis Garmin';}}
}
const closeBeforeReferenceImport=closeModal;
closeModal=function(){garminReferenceUI.generation++;return closeBeforeReferenceImport();};
window.addEventListener('click',event=>{const b=event.target.closest('[data-reference-action]');if(!b||!personalReady())return;event.stopImmediatePropagation();if(b.dataset.referenceAction==='refresh')refreshGarminReferences();if(b.dataset.referenceAction==='cancel')closeModal();},true);
window.addEventListener('submit',async event=>{
 const form=event.target;if(form.id!=='garmin-reference-form')return;event.preventDefault();event.stopImmediatePropagation();
 const button=form.querySelector('button[type="submit"]'),error=form.querySelector('.form-error');if(button.disabled)return;
 const groups=new FormData(form).getAll('groups');if(!groups.length){error.textContent='Sélectionnez au moins un repère, ou conservez votre profil actuel.';return;}
 button.disabled=true;error.textContent='';const preview=garminReferenceUI.preview,generation=garminReferenceUI.generation;
 try{const athlete=await coachRequest('/api/garmin/references/apply',{preview_id:preview.id,revision:preview.revision,groups});hydrateAthlete(athlete);if(typeof planReady==='function'&&planReady())await refreshPlanning(false);render();if(generation===garminReferenceUI.generation)closeModal();toast('Repères Garmin enregistrés. Ils seront utilisés lors de votre prochaine demande au coach.');}
 catch(problem){error.textContent=problem.message;button.disabled=false;}
},true);
