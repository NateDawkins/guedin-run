const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const escapeHTML=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function setup(){const ctx={escapeHTML,planCategories:{},planDuration:()=>{},planSessionMarkup:()=>{},planProposalCard:()=>{},week:()=>{},showPlanningProposal:()=>{},workoutCard:()=>{},iso:d=>d.toISOString().slice(0,10)};vm.createContext(ctx);vm.runInContext(fs.readFileSync('web/coach-format.js','utf8'),ctx);vm.runInContext(fs.readFileSync('web/training-ui.js','utf8'),ctx);return ctx;}
test('Markdown formats explanations without executing HTML or model links',()=>{const c=setup(),html=c.coachMarkdown('## Pourquoi\n\n**Seuil**\n\n- Première raison\n- <img src=x onerror=alert(1)>\n\n[piège](javascript:alert(1))');assert.match(html,/<h3>Pourquoi<\/h3>/);assert.match(html,/<strong>Seuil<\/strong>/);assert.match(html,/<ul>/);assert.doesNotMatch(html,/<img|<script|<a /);assert.match(html,/&lt;img/);});
test('Markdown table is readable and every cell is escaped',()=>{const c=setup(),html=c.coachMarkdown('| Jour | Contenu |\n| --- | --- |\n| Mardi | <script> |');assert.match(html,/<thead>/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);});
test('Distance without a known pace never displays zero minutes or NaN',()=>{const c=setup();assert.equal(c.planTime({total_seconds:null,known_distance_m:6000,known_seconds:1980}),'6 km + 33 min');assert.equal(c.planTime({total_seconds:null,estimated_seconds_min:3528,estimated_seconds_max:3552}),'≈ 59 min');assert.equal(c.planTime({total_seconds:3540}),'59 min');assert.equal(c.planDuration(null),'À préciser');});
