'use strict';
let innerData=null,innerBusy=false,innerReadGeneration=0,innerRefreshGeneration=0;
const innerStepNames={sketchbook:'画一页色彩手账',serial:'续写一章故事',puzzle:'设计并验证一道谜题',reading:'读一条公开科普摘要',music:'写一段原创旋律',arcade:'接着玩一局 2048',atelier:'画一张主题画',soundscape:'制作一段原创环境音',collect:'回看作品，整理成册'};
const innerStateNames={active:'慢慢进行中',paused:'先放一放',running:'正在做这一步',completed:'已经做成啦',shelved:'收进旧计划'};
async function refreshInnerLife(){const generation=++innerRefreshGeneration;try{const data=await api('/api/inner-life');if(generation!==innerRefreshGeneration)return;innerData=data;renderInnerLife();}catch(e){if(generation===innerRefreshGeneration)$('innerState').textContent='小本子暂未连接';}}
function renderInnerLife(){
  if(!innerData)return;const data=innerData,g=data.goal,can=data.capabilities;
  $('innerState').textContent=innerBusy?'正在做这件小事':g?innerStateNames[g.state]:'有一点新打算';
  $('innerIntro').textContent=g?.reason||'可以自己选一件喜欢的小事，分几次完成。你回来时，再慢慢讲给你听。';
  const box=$('innerGoal');box.replaceChildren();
  if(g){
    box.append(makeNode('h3',g.title));
    const progress=makeNode('div',undefined,'inner-progress');progress.setAttribute('role','progressbar');progress.setAttribute('aria-valuemin','0');progress.setAttribute('aria-valuemax',String(g.steps.length));progress.setAttribute('aria-valuenow',String(g.progress));progress.setAttribute('aria-label','个人计划进度');
    const bar=makeNode('span');bar.style.width=(g.progress/g.steps.length*100)+'%';progress.append(bar);box.append(progress);
    const steps=makeNode('ol',undefined,'inner-steps');g.steps.forEach((kind,i)=>{const row=makeNode('li',undefined,i<g.progress?'done':'');row.append(makeNode('span',i<g.progress?'✓':String(i+1),'inner-step-number'),document.createTextNode(innerStepNames[kind]||kind));steps.append(row);});box.append(steps);
    if(g.error)box.append(makeNode('p','这一步还没完成，之前的进度都在。'+g.error));
  }else box.append(makeNode('p','一册故事、一段旋律，或者几页颜色。每一次实际完成，都会留下自己的作品。','inner-empty'));
  if(!$('innerKind').dataset.loaded){for(const item of data.catalog){const option=makeNode('option',item.title+(item.available?'':'（当前未开启）'));option.value=item.kind;option.disabled=!item.available;$('innerKind').append(option);}$('innerKind').dataset.loaded='1';}
  for(const option of $('innerKind').options){if(option.value)option.disabled=!data.catalog.find(i=>i.kind===option.value)?.available;}
  $('btnInnerNew').hidden=!!g;$('innerKind').hidden=!!g;$('btnInnerNew').disabled=innerBusy||data.busy||!can.personal_goals||!data.catalog.some(i=>i.available);
  $('btnInnerAdvance').hidden=!g||g.state==='paused';$('btnInnerAdvance').disabled=innerBusy||data.busy||!can.personal_goals;
  $('btnInnerPause').hidden=!g;$('btnInnerPause').disabled=innerBusy||data.busy||g?.state==='running';$('btnInnerPause').textContent=g?.state==='paused'?'接着做':'先放一放';
  $('btnInnerShelve').hidden=!g;$('btnInnerShelve').disabled=innerBusy||data.busy;
  $('btnInnerReview').disabled=innerBusy||!can.own_notebooks;$('innerNoteForm').querySelector('button').disabled=innerBusy||!can.own_notebooks;
  $('innerInterests').replaceChildren();for(const item of data.interests){$('innerInterests').append(makeNode('span',item.name+' · '+item.label,'inner-interest'));}
  $('innerSources').replaceChildren();
  for(const choice of data.choices){const row=makeNode('div',undefined,'inner-source');row.append(makeNode('p',choice.reason),makeNode('small',choice.origin==='user_choice'?'这次是你选的方向':'这是她本次选的方向，可在下次改变'));$('innerSources').append(row);}
  for(const item of data.evidence.slice(0,3)){const row=makeNode('div',undefined,'inner-source');row.append(makeNode('p',item.data.summary||item.data.title||'一次真实活动'));const link=item.data.artifact&&artifactLink(item.data.artifact,'原作品');if(link)row.append(link);$('innerSources').append(row);}
  if(!data.choices.length&&!data.evidence.length)$('innerSources').append(makeNode('p','还没有选择或完成记录，先不替她编造喜欢。'));
  $('innerNotebooks').replaceChildren();
  if(!data.notebooks.length)$('innerNotebooks').append(makeNode('p','第一本小集子、第一篇回顾，会从真实做过的事情开始。','hint'));
  for(const page of data.notebooks.slice(0,6)){
    const card=makeNode('article',undefined,'inner-page');card.append(makeNode('small',page.kind==='collection'?'作品小集':page.kind==='day_review'?'一天的回顾':'留住的一笔'),makeNode('strong',page.title));
    const preview=page.preview.replace(/^#{1,6}\s+/gm,'').replace(/\*\*/g,'').replace(/\s+/g,' ').trim();card.append(makeNode('p',preview.slice(0,95)+(preview.length>95?'…':'')));
    const button=makeNode('button','翻开这一页','quiet-button');button.disabled=!can.review_own_works;button.onclick=()=>readInnerPage(page);card.append(button);$('innerNotebooks').append(card);
  }
  $('innerHistory').replaceChildren();for(const past of data.history.filter(i=>['completed','shelved'].includes(i.state)).slice(0,8)){
    const row=makeNode('div',undefined,'inner-past-goal');row.append(makeNode('strong',past.title),makeNode('p',innerStateNames[past.state]+' · '+past.progress+'/'+past.steps.length+'步'));
    const last=past.results.at(-1);if(last?.artifact){const link=artifactLink(last.artifact,'看看留下的作品');if(link)row.append(link);}
    if(past.state==='shelved'&&!g){const reopen=makeNode('button','沿着原进度继续','quiet-button');reopen.disabled=innerBusy||data.busy||!can.personal_goals;reopen.onclick=()=>innerOperation('/api/inner-life/goal',{action:'reopen',id:past.id,version:past.version});row.append(reopen);}$('innerHistory').append(row);
  }
  if(!$('innerHistory').children.length)$('innerHistory').append(makeNode('p','每个计划的旧进度都会留着。'));
}
async function innerOperation(path,payload){
  if(innerBusy)return;innerBusy=true;$('innerError').hidden=true;renderInnerLife();
  try{const result=await post(path,payload);await refreshAgency();await refreshInnerLife();toast(result.result?.existing?'今天这一页已经在小本子里了':'新记录已留下');return result;}
  catch(e){$('innerError').hidden=false;$('innerError').textContent=e.message;}
  finally{innerBusy=false;renderInnerLife();}
}
$('btnInnerNew').onclick=()=>innerOperation('/api/inner-life/goal',{action:'new',kind:$('innerKind').value||null});
$('btnInnerAdvance').onclick=()=>{const g=innerData?.goal;if(g)innerOperation('/api/inner-life/goal',{action:'advance',id:g.id,version:g.version});};
$('btnInnerPause').onclick=()=>{const g=innerData?.goal;if(g)innerOperation('/api/inner-life/goal',{action:g.state==='paused'?'resume':'pause',id:g.id,version:g.version});};
$('btnInnerShelve').onclick=()=>{const g=innerData?.goal;if(g)innerOperation('/api/inner-life/goal',{action:'shelve',id:g.id,version:g.version});};
$('btnInnerReview').onclick=()=>innerOperation('/api/inner-life/review',{});
$('innerNoteForm').onsubmit=async e=>{e.preventDefault();const res=await innerOperation('/api/inner-life/note',{title:$('innerNoteTitle').value,text:$('innerNoteText').value});if(res){$('innerNoteTitle').value='';$('innerNoteText').value='';}};
async function readInnerPage(page){
  const generation=++innerReadGeneration;
  $('innerReader').hidden=false;$('innerReadTitle').textContent=page.title;$('innerReadCoverage').textContent='正在翻开…';$('innerReadText').textContent='';
  try{const res=await post('/api/inner-life/read-work',{artifact:page.artifact});if(generation!==innerReadGeneration)return;$('innerReadCoverage').textContent='本次读取：'+res.result.coverage;$('innerReadText').textContent=res.result.text;}
  catch(e){if(generation===innerReadGeneration)$('innerReadCoverage').textContent=e.message;}
}
$('btnInnerClose').onclick=()=>{innerReadGeneration++;$('innerReader').hidden=true;};
refreshInnerLife();setInterval(()=>{if(document.visibilityState==='visible'&&$('viewTogether').classList.contains('active'))refreshInnerLife();},15000);
