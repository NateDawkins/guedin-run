// Small Markdown subset. Escape all model content before adding formatting.
function coachInline(value){return escapeHTML(String(value)).replace(/`([^`\n]+)`/g,'<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>');}
function coachMarkdown(value){
 const lines=String(value||'').replace(/\r\n/g,'\n').split('\n');let html='',paragraph=[],list=null;
 const flush=()=>{if(paragraph.length){html+='<p>'+paragraph.map(coachInline).join('<br>')+'</p>';paragraph=[];}if(list){html+='</'+list+'>';list=null;}};
 for(let i=0;i<lines.length;i++){
  const line=lines[i].trim();if(!line){flush();continue;}
  const heading=line.match(/^#{1,4}\s+(.+)$/);if(heading){flush();html+='<h3>'+coachInline(heading[1])+'</h3>';continue;}
  const bullet=line.match(/^[-*]\s+(.+)$/),ordered=line.match(/^\d+[.)]\s+(.+)$/);
  if(bullet||ordered){const tag=bullet?'ul':'ol';if(paragraph.length||list&&list!==tag)flush();if(!list){html+='<'+tag+'>';list=tag;}html+='<li>'+coachInline((bullet||ordered)[1])+'</li>';continue;}
  if(line.includes('|')&&i+1<lines.length&&/^\|?\s*:?-{3,}/.test(lines[i+1].trim())){
   flush();const cells=s=>s.replace(/^\||\|$/g,'').split('|').map(c=>c.trim());html+='<div class="coach-table-wrap"><table><thead><tr>'+cells(line).map(c=>'<th>'+coachInline(c)+'</th>').join('')+'</tr></thead><tbody>';i+=2;while(i<lines.length&&lines[i].includes('|')&&lines[i].trim()){html+='<tr>'+cells(lines[i]).map(c=>'<td>'+coachInline(c)+'</td>').join('')+'</tr>';i++;}i--;html+='</tbody></table></div>';continue;
  }
  if(list)flush();paragraph.push(line);
 }
 flush();return html;
}

function planningTurnStatus(turn){
 if(turn.planning?.reused_from)return '<p class="chat-hint">Programme repris depuis le brouillon conservé, sans nouvelle génération API.</p>';
 const p=turn.planning;if(!p||!['blocked','incomplete'].includes(p.status))return '';
 const recovered=typeof liveCoach!=='undefined'&&liveCoach.turns.some(t=>t.planning?.recovery_of===turn.request_id&&t.planning?.status==='proposed'&&t.proposal_id);
 return `<div class="planning-recovery"><strong>${recovered?'Programme repris dans une réponse plus récente':'Programme à reprendre'}</strong><p>Le calendrier a été conservé. Les nouvelles tentatives gardent la proposition et les vérifications pour permettre une reprise.</p>${recovered?'':`<button type="button" class="button secondary full" data-live-retry="${escapeHTML(turn.request_id)}" ${liveCoach.busy?'disabled':''}>Reprendre cette proposition</button>`}</div>`;
}
