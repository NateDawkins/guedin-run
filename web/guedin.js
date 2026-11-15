// Guedin Run identity. Mascot animation is a short, user-triggered propulsion cycle.
const mascot = (className='',label='Faire rouler la mascotte Guedin') => `<button class="mascot-button ${className}" data-mascot aria-label="${label}" title="Un petit coup de roues ?"><span class="mascot-sprite" aria-hidden="true"></span></button>`;
const guedinToday=today;
today=function(){return guedinToday()
 .replace(/<svg class="hero-art"[\s\S]*?<\/svg>/,`<div class="hero-track" aria-hidden="true"><i></i><i></i><i></i></div><div class="hero-mascot-wrap">${mascot('hero-mascot')}<span class="mascot-caption">UN PETIT COUP DE ROUES ?</span></div>`)
 .replace('Une sortie, un peu d’air.','Le club. Votre rythme.')
 .replace('<span class="coach-symbol">✳</span>',mascot('coach-mascot'))
 .replace('Un peu de constance. Beaucoup de chemin.','Un objectif sérieux. L’ego peut attendre son tour.')
 .replace('UNE SORTIE, UN PEU D’AIR.','ON AVANCE À NOTRE FAÇON.')
 .replace('Les dernières traces','Les dernières sorties')
 .replace('Le plan donne un cap.<br>Votre ressenti, la direction.','Un cap en tête.<br>Le club à vos côtés.');};
const guedinCoach=coach;
coach=function(){return guedinCoach().replace('<strong>✳ &nbsp; Coach IA</strong>',`<div class="guedin-coach-title">${mascot('chat-mascot')}<strong>Votre coach IA</strong></div>`);};
const guedinProfile=profile;
profile=function(){return guedinProfile().replace('<span class="avatar">N</span>',`<img class="profile-mascot" src="assets/guedin-mascot.png" alt="Mascotte Guedin en fauteuil sportif">`);};
const previousBrandRender=render;
render=function(){previousBrandRender();document.title=`Guedin Run — ${routes.find(r=>r.id===state.view)?.label||'Votre espace'}`;};

const mascotTimers=new WeakMap();
document.addEventListener('click',event=>{
 const button=event.target.closest('[data-mascot]');
 if(!button)return;
 if(!state.motion||window.matchMedia('(prefers-reduced-motion: reduce)').matches){
  toast('La mascotte prend la pose · animations réduites.');
  return;
 }
 if(button.classList.contains('is-rolling'))return;
 button.classList.add('is-rolling');
 toast('Cliquer sur la mascotte ne compte toujours pas dans le kilométrage.');
 button.setAttribute('aria-label','La mascotte Guedin pousse sur les roues');
 clearTimeout(mascotTimers.get(button));
 mascotTimers.set(button,setTimeout(()=>{
  button.classList.remove('is-rolling');
  button.setAttribute('aria-label','Faire rouler la mascotte Guedin');
 },1800));
});
render();
