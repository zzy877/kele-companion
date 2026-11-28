'use strict';
let creativeData=null,creativeBusy=false,creativeStatus='',creativeGeneration=0,creativeReader=null,creativeError=false;
const storyDrafts=new Map();
let shelfData=null,shelfBusy=false,shelfStatus='',shelfGeneration=0,shelfQuery='',shelfKind='all',shelfBefore=null,shelfReader=null;
function creativeButton(label,fn,disabled=false){const b=makeNode('button',label,'quiet-button');b.type='button';b.disabled=creativeBusy||disabled;b.onclick=fn;return b;}
function renderCreative(){
 const root=$('creativePanel');if(!root)return;const oldDraft=$('storyDraft');if(oldDraft)storyDrafts.set(oldDraft.dataset.storyId,oldDraft.value);const draft=storyDrafts.get(creativeData?.current?.id)||'',theme=$('storyTheme')?.value||'station',opened=root.querySelector('details')?.open||false;root.replaceChildren();
 root.append(makeNode('div','ONE LINE FROM YOU, ONE FROM ME','eyebrow'),makeNode('h2','我们一人一句，编一个小世界。'),makeNode('p','故事随时可以暂停，前面的人物和原句都会保留。普通聊天照常聊，只有明确接故事才推进。'));
 if(!creativeData){root.append(makeNode('p',creativeStatus||'正在翻开故事小本子…'));return;}
 const current=creativeData.current,story=creativeReader||current,can=creativeData.enabled,viewing=creativeReader&&creativeReader.id!==current?.id;
 if(story){root.append(makeNode('h3',story.title),makeNode('p','共同虚构创作 · '+({active:'正在写',paused:'停在这一页',finished:'已收成册'}[story.state])+' · '+story.rounds+'轮'));
 for(const turn of story.turns.slice(-6)){const row=makeNode('article',undefined,'creative-turn');row.append(makeNode('small',turn.origin==='opening_template'?'故事引子':turn.actor==='user'?'你写的':'可乐接的'),makeNode('div',turn.text,'shared-quote'));root.append(row);}
 const details=makeNode('details');details.open=opened;details.append(makeNode('summary','从开篇读完整故事'));for(const turn of story.turns){details.append(makeNode('small',turn.origin==='opening_template'?'故事引子':turn.actor==='user'?'你':'可乐'),makeNode('div',turn.text,'shared-quote'));}root.append(details);
 if(story.artifact){const link=artifactLink(story.artifact,'打开已保存的故事册');if(link)root.append(link);}
 }
 if(!current||current.state==='finished'){
 const tools=makeNode('div',undefined,'shared-tools'),select=makeNode('select');select.id='storyTheme';select.setAttribute('aria-label','新故事的主题');for(const [key,value] of Object.entries(creativeData.themes)){const o=makeNode('option',value.title);o.value=key;select.append(o);}select.value=theme;select.disabled=creativeBusy||!can;tools.append(select,creativeButton('一起开个篇',()=>creativeOperation('start',{theme:select.value}),!can));root.append(tools);
 }else if(!viewing){
 if(current.state==='active'){
 const form=makeNode('form'),input=makeNode('textarea');input.id='storyDraft';input.dataset.storyId=current.id;input.oninput=()=>storyDrafts.set(current.id,input.value);input.maxLength=800;input.rows=3;input.value=draft;input.placeholder='接住前面的线索，写一小段…';input.setAttribute('aria-label','你接的故事段落');input.disabled=creativeBusy||!can||current.rounds>=creativeData.max_rounds;const button=creativeButton('轮到可乐接一句',()=>{},!can||current.rounds>=creativeData.max_rounds);button.type='submit';form.append(input,button);form.onsubmit=e=>{e.preventDefault();if(!input.value.trim())return;creativeOperation('step',{text:input.value.trim()});};root.append(form);
 }
 const tools=makeNode('div',undefined,'shared-tools');tools.append(creativeButton(current.state==='paused'?'接着这篇写':'先停在这一页',()=>creativeOperation(current.state==='paused'?'resume':'pause'),!can),creativeButton('先留一份故事册',()=>creativeOperation('save'),!can),creativeButton('收好这一篇',()=>creativeOperation('finish'),!can));root.append(tools);
 }
 if(viewing)root.append(creativeButton('回到正在写的故事',()=>{creativeReader=null;renderCreative();}));
 if(creativeData.history.length>1){const select=makeNode('select');select.setAttribute('aria-label','翻看以前的共同故事');select.id='storyHistory';for(const s of creativeData.history){const o=makeNode('option',s.title+' · '+s.rounds+'轮');o.value=s.id;select.append(o);}select.value=story?.id||current?.id;select.disabled=creativeBusy;select.onchange=()=>readCreative(select.value);root.append(select);}
 root.append(makeNode('p','聊天或语音可说“一起写故事”“接故事：……” “暂停故事”“继续故事”“把故事留成册”。这是创作，情节不会作为现实记忆或电脑指令。'));
 const status=makeNode('p',creativeStatus);status.id='creativeStatus';status.setAttribute('role','status');root.append(status);
}
async function refreshCreative(){const generation=++creativeGeneration;try{const data=await api('/api/shared-story');if(generation!==creativeGeneration)return;creativeData=data;if(creativeError){creativeStatus='';creativeError=false;}if(creativeReader?.id===data.current?.id)creativeReader=null;renderCreative();}catch(e){if(generation===creativeGeneration){creativeError=true;creativeStatus=e.message;renderCreative();}}}
async function creativeOperation(action,extra={}){
 if(creativeBusy)return;creativeBusy=true;creativeStatus=action==='step'?'正在接这一小段…':'正在留住这一页…';renderCreative();
 const current=creativeData.current,payload={action,version:current?.version||0,...(action==='start'?{}:{id:current?.id}),...extra};
 try{const response=await post('/api/shared-story/action',payload);creativeReader=null;if(action==='step'){storyDrafts.delete(current?.id);if($('storyDraft'))$('storyDraft').value='';}await refreshCreative();creativeStatus=action==='step'?'这一段接好了，原文留在故事里。':response.result.reply;await refreshShelf();}
 catch(e){await refreshCreative();creativeStatus=e.message;}
 finally{creativeBusy=false;renderCreative();}
}
async function readCreative(id){if(creativeBusy)return;creativeBusy=true;renderCreative();try{creativeReader=await api('/api/shared-story?id='+encodeURIComponent(id));creativeStatus='翻开的是原来的故事，后来的新篇也还在。';}catch(e){creativeStatus=e.message;}finally{creativeBusy=false;renderCreative();}}
function shelfButton(label,fn){const b=makeNode('button',label,'quiet-button');b.type='button';b.disabled=shelfBusy;b.onclick=fn;return b;}
function renderShelf(){
 const root=$('bookshelfPanel');if(!root)return;const draft=$('shelfQuery')?.value??shelfQuery;root.replaceChildren();root.append(makeNode('div','LITTLE THINGS SHE HAS MADE','eyebrow'),makeNode('h2','她留下的，都有地方慢慢翻。'),makeNode('p','旧日记、共同故事、自己的旋律和画作，都可以找回来。这里只翻看可乐的专用作品空间。'));
 const form=makeNode('form',undefined,'shared-tools'),search=makeNode('input');search.id='shelfQuery';search.maxLength=80;search.value=draft;search.placeholder='记得一句话，或一个标题';search.setAttribute('aria-label','搜索可乐作品');search.disabled=shelfBusy;const select=makeNode('select');select.id='shelfKind';select.setAttribute('aria-label','作品类别');for(const [key,label] of Object.entries(shelfData?.kinds||{all:'全部作品'})){const o=makeNode('option',label);o.value=key;select.append(o);}select.value=shelfKind;select.disabled=shelfBusy;const go=shelfButton('找找这一页',()=>{});go.type='submit';form.append(search,select,go);form.onsubmit=e=>{e.preventDefault();shelfQuery=search.value.trim();shelfKind=select.value;shelfBefore=null;shelfReader=null;refreshShelf();};root.append(form);
 if(shelfData){root.append(makeNode('p','找到 '+shelfData.total+' 份 · '+shelfData.search_scope));const grid=makeNode('div',undefined,'bookshelf-grid');for(const item of shelfData.items){const row=makeNode('article',undefined,'shared-box');row.append(makeNode('small',item.label+' · '+item.format.toUpperCase()),makeNode('h3',item.title));if(item.preview)row.append(makeNode('p',item.preview));row.append(shelfButton(item.format==='md'?'在这里翻开':'看看作品信息',()=>readShelf(item.artifact)));const link=artifactLink(item.artifact,item.format==='wav'?'打开声音文件，按需播放':'打开原作品');if(link)row.append(link);grid.append(row);}root.append(grid);if(!shelfData.items.length)root.append(makeNode('p','这一页没有找到，换个词或类别再看看。'));const tools=makeNode('div',undefined,'shared-tools');if(shelfData.next_before)tools.append(shelfButton('再翻一页作品',()=>{shelfBefore=shelfData.next_before;refreshShelf();}));if(shelfBefore)tools.append(shelfButton('回到最新作品',()=>{shelfBefore=null;refreshShelf();}));root.append(tools);}
 if(shelfReader){const box=makeNode('section',undefined,'shared-reader');box.append(shelfButton('合上这份作品',()=>{shelfReader=null;renderShelf();}),makeNode('p',shelfReader.note));if(shelfReader.text)box.append(makeNode('div',shelfReader.text,'shared-quote'));else box.append(makeNode('p',shelfReader.format==='wav'?'这是一份已保存的声音文件，点击原文件后再选择播放。':'这是一幅已保存的画作，点击原作品查看。'));if(shelfReader.truncated)box.append(makeNode('p','这份作品较长，这里显示前20万字，完整内容仍在原文件里。'));root.append(box);}
 const status=makeNode('p',shelfStatus);status.id='shelfStatus';status.setAttribute('role','status');root.append(status);
}
async function refreshShelf(){const generation=++shelfGeneration;shelfBusy=true;renderShelf();try{const query=new URLSearchParams({q:shelfQuery,kind:shelfKind});if(shelfBefore)query.set('before',shelfBefore);const data=await api('/api/bookshelf?'+query);if(generation!==shelfGeneration)return;shelfData=data;shelfStatus='';}catch(e){if(generation===shelfGeneration)shelfStatus=e.message;}finally{if(generation===shelfGeneration){shelfBusy=false;renderShelf();}}}
async function readShelf(artifact){if(shelfBusy)return;shelfBusy=true;renderShelf();try{shelfReader=await api('/api/bookshelf/read?'+new URLSearchParams({kind:artifact.kind,name:artifact.filename}));shelfStatus='';}catch(e){shelfStatus=e.message;}finally{shelfBusy=false;renderShelf();}}
refreshCreative();refreshShelf();setInterval(()=>{if(document.hidden)return;const active=$('creativePanel')?.closest('.view')?.classList.contains('active');if(!active)return;if(!creativeBusy&&!$('creativePanel').contains(document.activeElement))refreshCreative();if(!shelfBusy&&!$('bookshelfPanel').contains(document.activeElement))refreshShelf();},30000);
