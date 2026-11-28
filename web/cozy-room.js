'use strict';
(()=>{
 const root=document.querySelector('#cozyRoom');if(!root)return;
 const make=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 let data=null,generation=0,requestedDay=null,timer=null,remaining=180,deadline=0,resting=false,lastLoadAt=0;
 const toolbar=root.querySelector('.room-day-tools'),date=root.querySelector('#roomDay'),status=root.querySelector('#roomLoadStatus');
 const list=root.querySelector('#roomTimeline'),search=root.querySelector('#roomSearch'),filters=root.querySelector('#roomFilters');
 let filter='all';
 function url(a){return '/api/life/artifact/'+encodeURIComponent(a.kind)+'/'+encodeURIComponent(a.filename);}
 async function get(path){const r=await fetch(path);const d=await r.json();if(!r.ok)throw Error(d.error||'小客厅暂时没连上');return d;}
 function filtered(){return (data?.items||[]).filter(r=>(filter==='all'||r.kind===filter)&&[r.title,r.summary,r.label].join(' ').toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()));}
 function renderItems(){
  list.replaceChildren();const items=filtered();
  if(!items.length){list.append(make('p',data?.total?'这一类还没有匹配的记录，换个词看看。':'这一天的小本子还是空的。实际完成的活动会留在这里。','room-empty'));return;}
  for(const r of items){
   const item=make('article',undefined,'room-moment'),time=make('time',r.time);item.append(time);
   const body=make('div'),head=make('div',undefined,'room-moment-head');head.append(make('strong',r.title),make('span',r.label));body.append(head,make('p',r.summary));
   if(r.clarification)body.append(make('p',r.clarification,'room-clarification'));
   if(r.preview){const img=make('img');img.src=url(r.preview);img.alt=r.title+'的作品预览';img.loading='lazy';body.append(img);}
   if(r.artifact){const b=make('button','翻开这一页','room-text-button');b.onclick=()=>read(r.artifact,r.title);body.append(b);}
   item.append(body);list.append(item);
  }
 }
 const reader=root.querySelector('#roomReader'),readerTitle=root.querySelector('#roomReadTitle'),readerBody=root.querySelector('#roomReadBody');let readGeneration=0;
 async function read(a,title){
  const version=++readGeneration;readerTitle.textContent=title;readerBody.replaceChildren(make('p','正在翻开…'));reader.showModal();
  try{
   const result=await get('/api/bookshelf/read?'+new URLSearchParams({kind:a.kind,name:a.filename}));if(version!==readGeneration||!reader.open)return;
   readerBody.replaceChildren();
   if(result.format==='md')readerBody.append(make('pre',result.text));
   else if(result.format==='svg'){const img=make('img');img.src=url(a);img.alt=title;readerBody.append(img);}
   else {const audio=make('audio');audio.controls=true;audio.preload='none';audio.src=url(a);readerBody.append(audio);}
   if(result.truncated)readerBody.append(make('p','这一页很长，这里展示前20万字。'));
   const link=make('a','打开原文件');link.href=url(a);link.target='_blank';link.rel='noopener';readerBody.append(link);
  }catch(e){if(version===readGeneration&&reader.open)readerBody.replaceChildren(make('p',e.message));}
 }
 root.querySelector('#roomReaderClose').onclick=()=>reader.close();reader.addEventListener('close',()=>{readGeneration++;readerBody.querySelector('audio')?.pause();});
 function render(){
  date.value=data.day;date.max=data.today;requestedDay=data.day;
  root.querySelector('#roomCount').textContent=String(data.total);
  root.querySelector('#roomCountCopy').textContent=data.day===data.today?'今天留下的小片刻':'这一天留下的小片刻';
  root.querySelector('#roomDayNext').disabled=data.day>=data.today;
  const sky=data.journeys.sky,chess=data.journeys.reversi;
  root.querySelector('#roomSkyProgress').textContent=sky?sky.pages+'页 · '+sky.seen.length+'/'+data.journeys.constellations+'种星形':'第一张星图，等一个好奇的念头';
  root.querySelector('#roomChessProgress').textContent=chess?'黑 '+chess.black+' · 白 '+chess.white+' · '+(chess.state==='finished'?'这一局已收好':'第'+chess.moves+'步，下次继续'):'摆好一盘棋，随时可以开始';
  const old=filter;filters.replaceChildren();
  for(const [key,label]of [['all','全部片刻'],...Object.keys(data.counts).map(k=>[k,data.items.find(r=>r.kind===k)?.label||'其他'])]){
   const b=make('button',label);b.type='button';b.dataset.kind=key;b.onclick=()=>{filter=key;updateFilters();renderItems();};filters.append(b);
  }
  filter=data.counts[old]||old==='all'?old:'all';updateFilters();renderItems();
  status.textContent=data.has_earlier?'最近40条 · 当天共'+data.total+'条，完整依据保留在日记中。':'';
 }
 function updateFilters(){for(const b of filters.children)b.setAttribute('aria-pressed',String(b.dataset.kind===filter));}
 async function refresh(day=requestedDay){
  const version=++generation;lastLoadAt=Date.now();status.textContent='正在翻开这一天…';root.setAttribute('aria-busy','true');
  try{const d=await get('/api/cozy-room'+(day?'?'+new URLSearchParams({day}):''));if(version!==generation)return;data=d;render();}
  catch(e){if(version===generation)status.textContent=e.message;}
  finally{if(version===generation)root.removeAttribute('aria-busy');}
 }
 function move(delta){if(!data)return;const d=new Date(data.day+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+delta);refresh(d.toISOString().slice(0,10));}
 root.querySelector('#roomDayPrev').onclick=()=>move(-1);root.querySelector('#roomDayNext').onclick=()=>move(1);date.onchange=()=>{if(date.value)refresh(date.value);};
 root.querySelector('#roomRefresh').onclick=()=>refresh();search.oninput=renderItems;
 for(const b of root.querySelectorAll('[data-room-go]'))b.onclick=()=>document.getElementById(b.dataset.roomGo)?.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});
 let scene='sunset';try{const saved=localStorage.getItem('kele.room.scene');if(['day','sunset','night'].includes(saved))scene=saved;}catch{}
 const sceneSelect=root.querySelector('#roomScene');sceneSelect.value=scene;root.dataset.scene=scene;
 sceneSelect.onchange=()=>{root.dataset.scene=sceneSelect.value;try{localStorage.setItem('kele.room.scene',sceneSelect.value);}catch{}};
 const restButton=root.querySelector('#roomRestToggle'),restTime=root.querySelector('#roomRestTime'),restCopy=root.querySelector('#roomRestCopy');
 function tick(){
  if(resting)remaining=Math.max(0,(deadline-performance.now())/1000);
  restTime.textContent=Math.floor(Math.ceil(remaining)/60)+':'+String(Math.ceil(remaining)%60).padStart(2,'0');
  if(resting&&remaining<=0){resting=false;clearInterval(timer);timer=null;root.dataset.resting='false';restButton.textContent='再歇三分钟';restCopy.textContent='小休息结束了，按你自己的节奏继续。';}
 }
 restButton.onclick=()=>{
  if(resting){tick();resting=false;clearInterval(timer);timer=null;restButton.textContent='接着歇一会';restCopy.textContent='先停在这里。';}
  else {if(remaining<=0)remaining=180;deadline=performance.now()+remaining*1000;resting=true;restButton.textContent='先暂停';restCopy.textContent='把肩膀放松一点，怎么舒服怎么坐。';timer=setInterval(tick,250);}
  root.dataset.resting=String(resting);tick();
 };
 root.querySelector('#roomRestReset').onclick=()=>{resting=false;clearInterval(timer);timer=null;remaining=180;root.dataset.resting='false';restButton.textContent='安静歇三分钟';restCopy.textContent='留一盏灯，让思绪慢一点。';tick();};
 const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)&&Date.now()-lastLoadAt>15000)refresh();},{rootMargin:'180px'});observer.observe(root);
 addEventListener('pagehide',()=>{clearInterval(timer);observer.disconnect();generation++;readGeneration++;},{once:true});tick();
})();
