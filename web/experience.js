'use strict';
let experienceData=null,episodeBefore=null,episodeLoading=false,episodeQuery='';
const interestNames={serial:'汽水森林 · 连载',sketchbook:'色彩手账',puzzle:'逻辑谜题',reflection:'作品感想'};
function renderExperience(data){
  if(!data)return;experienceData=data;
  $('feelingLine').textContent=data.feeling?.label||'自在地陪着你';
  const details={care:'先听听你，把眼前这段日子慢慢聊过去。',joy:'好消息值得多开心一会儿。',mixed:'开心和牵挂，也可以同时在。',repair:'听清楚你说的，再接着聊。',space:'不着急回应，各自待一会儿也好。',calm:'有时聊点什么，有时一起安静。'};
  $('feelingSub').textContent=details[data.feeling?.tone]||details.calm;
  $('interestProjects').replaceChildren();
  if(!data.projects.length)$('interestProjects').append(makeNode('p','从一个小故事、一页颜色开始，慢慢有自己的喜欢。','hint'));
  for(const item of data.projects){
    const card=makeNode('div',undefined,'interest-card');card.append(makeNode('strong',interestNames[item.kind]+' · '+item.step));
    if(item.kind==='sketchbook'){
      const image=document.createElement('img');image.alt='可乐自己的色彩手账';image.loading='lazy';image.src=artifactLink(item.artifact,'作品').href;card.append(image);
    }
    const preview=item.summary.replace(/^#{1,6}\s+/gm,'').replace(/\*\*/g,'');
    card.append(makeNode('p',preview.slice(0,105)+(preview.length>105?'…':'')));
    const link=artifactLink(item.artifact,'看看这一份');if(link)card.append(link);$('interestProjects').append(card);
  }
  $('experienceThreads').replaceChildren();
  if(!data.threads.length)$('experienceThreads').append(makeNode('p','没有需要挂念的未完事项，轻轻松松聊就好。','hint'));
  for(const item of data.threads.slice(0,5)){
    const row=makeNode('div',undefined,'experience-thread');row.append(makeNode('p',item.text));
    const button=makeNode('button','先不聊这个','quiet-button');button.onclick=async()=>{try{await post('/api/experience/snooze',{id:item.id});await refreshCompanion();}catch(e){toast(e.message);}};row.append(button);$('experienceThreads').append(row);
  }
  $('recentEpisodes').replaceChildren();
  for(const item of (data.episodes?.items||[]).slice(0,4)){
    const card=makeNode('div',undefined,'episode-card');card.append(makeNode('strong',item.title),makeNode('p',new Date(item.started_at).toLocaleDateString()+' · '+item.turns+'句原话'));
    const button=makeNode('button','翻开这一段','quiet-button');button.onclick=()=>{switchCompanionView('viewEpisodes');$('episodeQuery').value='';loadEpisodes(true,item.id);};card.append(button);$('recentEpisodes').append(card);
  }
}
async function loadEpisodes(reset=true,openId=null){
  if(episodeLoading)return;episodeLoading=true;
  try{
    if(reset){episodeBefore=null;episodeQuery=$('episodeQuery').value.trim();$('episodeResults').replaceChildren();}
    const args=new URLSearchParams({q:episodeQuery});if(episodeBefore)args.set('before',episodeBefore);
    const data=await api('/api/experience/episodes?'+args);episodeBefore=data.next_before;$('btnMoreEpisodes').hidden=!data.has_more;
    if(!data.items.length && reset)$('episodeResults').append(makeNode('p','这一段暂时没找到，换个更短的词看看。','hint'));
    for(const item of data.items){
      const card=makeNode('details',undefined,'episode-detail');card.dataset.episodeId=item.id;card.open=item.id===openId;
      card.append(makeNode('summary',item.title),makeNode('small',new Date(item.started_at).toLocaleString()+' · '+item.turns+'句原话'));
      for(const quote of item.quotes){
        const row=makeNode('div',undefined,'episode-quote'+(quote.role==='user'?' user-quote':''));row.append(makeNode('span',quote.role==='user'?'你':state.personaName),makeNode('p',quote.text));card.append(row);
      }
      $('episodeResults').append(card);
    }
    if(openId)document.querySelector('[data-episode-id="'+openId+'"]')?.scrollIntoView({block:'start'});
  }catch(e){toast(e.message);}finally{episodeLoading=false;}
}
$('btnOurEpisodes').onclick=()=>{switchCompanionView('viewEpisodes');loadEpisodes();};
$('episodeSearch').onsubmit=e=>{e.preventDefault();loadEpisodes();};$('btnMoreEpisodes').onclick=()=>loadEpisodes(false);
document.querySelectorAll('[data-pastime]').forEach(button=>button.onclick=async()=>{
  const buttons=[...document.querySelectorAll('[data-pastime]')];buttons.forEach(b=>b.disabled=true);const original=button.textContent;button.textContent='正在做这一份…';
  try{await post('/api/experience/pastime',{kind:button.dataset.pastime});await refreshCompanion();toast('她的新作品做好了');}
  catch(e){toast(e.message);}finally{buttons.forEach(b=>b.disabled=false);button.textContent=original;}
});
if(hubData?.experience)renderExperience(hubData.experience);
