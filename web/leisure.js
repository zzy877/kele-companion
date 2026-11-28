'use strict';
(()=>{
 const root=document.getElementById('leisurePanel');if(!root)return;
 let data=null,busy=false,refreshVersion=0,galleryVersion='';
 const nodes={};
 function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
 function add(tag,text,cls){const n=el(tag,text,cls);root.append(n);return n;}
 async function request(url,body){const res=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const result=await res.json();if(!res.ok)throw new Error(result.error||'暂时没有连上');return result;}
 function artUrl(artifact){return '/api/life/artifact/'+encodeURIComponent(artifact.kind)+'/'+encodeURIComponent(artifact.filename);}
 const head=add('div',undefined,'leisure-head'),heading=el('div');heading.append(el('div','A LITTLE ROOM OF HER OWN','leisure-kicker'),el('h2','她的游乐工作室'));head.append(heading);
 const open=el('button','在电脑打开工作室','leisure-open');open.id='btnLeisureOpen';open.onclick=()=>perform('/api/leisure/open',{});head.append(open);
 add('p','一个棋盘，几页风景，一点自己的声音。独处时换着做，你回来也能一起看看。');
 const buttons=add('div',undefined,'leisure-buttons');
 for(const [kind,label] of [['arcade','接着玩2048'],['atelier','画一张新风景'],['soundscape','做一段环境音'],['reversi','练一局黑白棋'],['stargazing','添一页星座手账'],['maze','走一会迷宫'],['mosaic','拼一张像素风景'],['sudoku','解几格小数独'],['pairs','翻开几张小卡片']]){const b=el('button',label);b.dataset.leisureKind=kind;b.onclick=()=>perform('/api/leisure/activity',{kind});buttons.append(b);}
 nodes.status=add('p','正在打开小工作室…');nodes.status.id='leisureStatus';nodes.status.setAttribute('role','status');
 const body=add('div',undefined,'leisure-body'),game=el('div');game.append(el('strong','她的2048小棋盘','leisure-games-title'));nodes.score=el('p');game.append(nodes.score);nodes.board=el('div',undefined,'leisure-board');nodes.board.id='leisureBoard';nodes.board.setAttribute('aria-label','可乐的2048棋盘');game.append(nodes.board);body.append(game);
 nodes.gallery=el('div',undefined,'leisure-gallery');nodes.gallery.id='leisureGallery';body.append(nodes.gallery);
 const latest=add('div',undefined,'leisure-latest');latest.append(el('small','刚才确实做过的事'));nodes.latest=el('p');latest.append(nodes.latest);
 const details=add('details',undefined,'leisure-reading');details.append(el('summary','独处时怎么安排'));nodes.decisions=el('div');details.append(nodes.decisions);
 function render(){
  if(!data)return;const c=data.capabilities;
  open.disabled=busy||!c.desktop_studio;
  for(const b of buttons.children)b.disabled=busy||!c[{arcade:'own_arcade',atelier:'own_atelier',soundscape:'own_soundscapes',reversi:'own_games',stargazing:'own_atelier',maze:'own_games',mosaic:'own_atelier',sudoku:'own_games',pairs:'own_games'}[b.dataset.leisureKind]];
  nodes.board.replaceChildren();const g=data.game;
  nodes.score.textContent=g?'本局 '+g.score+' 分 · '+g.moves+'步 · 历史最高 '+data.personal_best+' 分'+(g.state==='finished'?' · 本局结束':' · 下次接着玩'):'先玩一小会，棋盘和分数会留在这里。';
  for(const value of g?.board||Array(16).fill(0)){const tile=el('div',value?String(value):'','leisure-tile');tile.dataset.full=String(!!value);nodes.board.append(tile);}
  const items=data.creations.filter(r=>['atelier','soundscape','reversi','stargazing','maze','mosaic','sudoku','pairs'].includes(r.kind)).slice(0,6);
  const version=items.map(r=>r.id).join(',');
  if(galleryVersion!==version||!nodes.gallery.children.length){
  galleryVersion=version;nodes.gallery.replaceChildren();
  if(!items.length)nodes.gallery.append(el('p','第一张画和第一段声音，会留在这里。'));
  for(const item of items){
   const record=item.data,card=el('article',undefined,'leisure-art');
   if(item.kind==='atelier'){const img=el('img');img.src=artUrl(record.artifact);img.alt=record.title;img.loading='lazy';card.append(img);}
   if(record.preview){const img=el('img');img.src=artUrl(record.preview);img.alt=record.title;img.loading='lazy';card.append(img);}
   card.append(el('strong',record.title));
   if(['maze','mosaic','sudoku','pairs'].includes(item.kind))card.append(el('p',record.summary));
   if(item.kind==='reversi')card.append(el('p','黑 '+record.game.black+' · 白 '+record.game.white+' · 累计 '+record.game.moves+'步，棋盘可继续'));
   if(item.kind==='stargazing')card.append(el('p','第 '+record.progress.pages+'页 · '+record.progress.seen.length+'/'+(data.journeys?.constellations||6)+' 种星形 · 星座示意'));
   if(item.kind==='soundscape'){const audio=el('audio');audio.controls=true;audio.preload='none';audio.src=artUrl(record.artifact);audio.setAttribute('aria-label',record.title);card.append(audio);const play=el('button','在电脑播放','leisure-open');play.dataset.leisurePlay='1';play.onclick=()=>perform('/api/leisure/play',{id:item.id});card.append(play);card.append(el('p','原创合成音 · 18秒 · 也可用上方播放器试听'));}
   const link=el('a','打开原作品');link.href=artUrl(record.artifact);link.target='_blank';link.rel='noopener';card.append(link);nodes.gallery.append(card);
  }
  }
  for(const button of nodes.gallery.querySelectorAll('[data-leisure-play]'))button.disabled=busy||!c.own_media_playback;
  nodes.latest.textContent=data.creations[0]?.data.summary||'实际完成的活动会在这里留下记录。';
  nodes.decisions.replaceChildren();for(const item of data.decisions){nodes.decisions.append(el('div',(item.data.failed?'这次未完成：':item.data.summary||'一次独处安排')+' · '+item.reason,'leisure-trace'));}
  if(!data.decisions.length)nodes.decisions.append(el('p','接着做自己的计划，也穿插游戏、画画、声音和休息。你在说话或专注时，独处调度会等待。'));
 }
 async function refresh(){const version=++refreshVersion;try{const result=await request('/api/leisure');if(version!==refreshVersion)return;data=result;render();if(!busy)nodes.status.textContent='棋盘和作品都已保存，下次从这里继续。';}catch(e){nodes.status.textContent=e.message;}}
 async function perform(url,payload){if(busy)return;busy=true;nodes.status.className='';nodes.status.textContent='正在做这件小事…';render();try{const res=await request(url,payload);await refresh();nodes.status.textContent=res.result.summary||'已经做好并保存。';if(typeof refreshInnerLife==='function')refreshInnerLife();if(typeof refreshAgency==='function')refreshAgency();}catch(e){nodes.status.className='leisure-error';nodes.status.textContent=e.message;}finally{busy=false;render();}}
 refresh();setInterval(()=>{if(document.visibilityState==='visible'&&!busy&&(root.closest('.view')?.classList.contains('active')||!root.closest('.view')))refresh();},20000);
})();
