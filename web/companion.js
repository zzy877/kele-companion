'use strict';
let hubData = null, archiveBefore = null, archiveQuery = '', archiveLoading = false;
let speakingAudio = null;
function switchCompanionView(id) {
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active',v.id===id));
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active',t.dataset.view===id));
  if (id==='viewChat') $('input').focus();
}
function makeNode(tag,text,cls) { const node=document.createElement(tag); if(text!==undefined)node.textContent=text; if(cls)node.className=cls; return node; }
function applyCompanionPreferences(pref) {
  document.body.dataset.theme=pref.theme;
  document.body.classList.toggle('show-chat-details',!!pref.show_details);
  $('hubTheme').value=pref.theme;$('hubLength').value=pref.length;$('hubDetails').checked=!!pref.show_details;
  document.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('selected',b.dataset.mode===pref.mode));
  $('composerModeHint').textContent=({daily:'原来的可乐，自然地聊',listen:'先听你说，不急着给建议',ideas:'一起找到下一小步',play:'轻松一点，一轮一轮来'})[pref.mode];
  if(typeof applyMindPaceHint==='function')applyMindPaceHint();
}
async function chooseCompanionPreferences(patch) {
  const res=await post('/api/hub/preferences',patch);
  if(hubData)hubData.preferences=res.result;
  applyCompanionPreferences(res.result);
  if(typeof refreshMind==='function')await refreshMind();
}
function artifactLink(artifact,label) {
  if(!artifact?.filename)return null;
  const a=makeNode('a',label);a.href='/api/life/artifact/'+encodeURIComponent(artifact.kind)+'/'+encodeURIComponent(artifact.filename);a.target='_blank';a.rel='noopener';return a;
}
async function refreshCompanion() {
  try {
    const data=await api('/api/hub');hubData=data;applyCompanionPreferences(data.preferences);
    if(typeof renderExperience==='function')renderExperience(data.experience);
    const hour=new Date().getHours();
    $('togetherGreeting').textContent=hour<11?'新的一天，慢慢来。':hour<18?'留一点时间，给我们。':'夜深之前，聊点心事。';
    $('togetherSub').textContent=data.identity.name+'今天的状态：'+data.mood+'。聊聊天，也各自做点喜欢的小事。';
    $('identityNote').textContent=data.identity.preserved?'还是原来的'+data.identity.name+' · 性格与关系已保留':'人格设置与升级时不同，请检查原设置';
    $('togetherStats').replaceChildren();
    for(const [value,label] of [[data.stats.days_together||1,'一起相处 / 天'],[data.stats.memories,'记得的事'],[data.stats.user_messages,'你分享的片段']]) {
      const tile=makeNode('div',undefined,'stat-tile');tile.append(makeNode('strong',String(value)),makeNode('small',label));$('togetherStats').append(tile);
    }
    $('togetherLife').textContent=data.life?.text || '她的新作品、观察和生活日记会慢慢积累在这里。';
    $('togetherDiary').replaceChildren();const diary=artifactLink(data.diary?.artifact,'读读她'+(data.diary?.day||'今天')+'的日记');if(diary)$('togetherDiary').append(diary);
    $('togetherVideo').replaceChildren();const video=artifactLink(data.video?.artifact,'她看过的视频 · '+(data.video?.title||''));if(video)$('togetherVideo').append(video);
    if(data.video && !['completed','partial','failed','cancelled','interrupted'].includes(data.video.state)) $('togetherVideo').append(makeNode('p','正在分析视频：'+(data.video.progress||0)+'%'));
    renderBookmarks(data.bookmarks);updateFocusClock();
    document.querySelectorAll('.msg[data-message-id]').forEach(w=>{
      const id=w.dataset.messageId;const marked=data.bookmarks.some(b=>String(b.message_id)===id);
      const button=w.querySelector('.bookmark-action');if(button){button.classList.toggle('saved',marked);button.textContent=marked?'♥ 已收藏':'♡ 收藏';}
      const photo=data.photo_messages[id];if(photo)showMessagePhoto(w,photo);
    });
  } catch(err) { $('identityNote').textContent='生活面板暂未连接：'+err.message; }
}
function renderBookmarks(items) {
  const root=$('togetherBookmarks');root.replaceChildren();
  if(!items.length){root.append(makeNode('p','把想留住的话收藏起来，过阵子还可以一起翻翻。','hint'));return;}
  for(const item of items.slice(0,8)){
    const card=makeNode('div',undefined,'bookmark-card');card.append(makeNode('p',cleanReplyMetadata(item.message.content)),makeNode('small',(item.message.role==='user'?'你':'可乐')+' · '+new Date(item.message.created_at).toLocaleDateString()));
    const remove=makeNode('button','取消收藏','quiet-button');remove.onclick=async()=>{try{await post('/api/hub/bookmark',{message_id:item.message_id,active:false});await refreshCompanion();}catch(e){toast(e.message);}};card.append(remove);root.append(card);
  }
}
function showMessagePhoto(wrap,id) {
  if(wrap.querySelector('.shared-photo'))return;
  const image=document.createElement('img');image.src='/api/hub/photo/'+encodeURIComponent(id);image.className='shared-photo';image.alt='你分享的照片';image.loading='lazy';
  image.onclick=()=>window.open(image.src,'_blank','noopener');wrap.querySelector('.bubble').prepend(image);
}
function decorateMessage(wrap,msg) {
  wrap.dataset.messageId=msg.id;
  window.KeleChatComfort?.decorate(wrap,msg);
  if(wrap.querySelector('.message-actions'))return;
  const actions=makeNode('div',undefined,'message-actions');
  const copy=makeNode('button','复制');copy.type='button';copy.onclick=async()=>{try{await navigator.clipboard.writeText(cleanReplyMetadata(msg.content));toast('已复制');}catch(e){toast('浏览器暂时不能复制，请选中文字复制');}};
  const bookmark=makeNode('button','♡ 收藏','bookmark-action');bookmark.type='button';
  bookmark.onclick=async()=>{try{const marked=bookmark.classList.contains('saved');await post('/api/hub/bookmark',{message_id:msg.id,active:!marked});await refreshCompanion();}catch(e){toast(e.message);}};
  actions.append(copy,bookmark);
  if(msg.role==='assistant'){
    const speak=makeNode('button','听一听');speak.type='button';speak.onclick=async()=>{speak.disabled=true;try{await speakCompanion(cleanReplyMetadata(msg.content));}catch(e){toast(e.message);}finally{speak.disabled=false;}};actions.append(speak);
  }
  wrap.append(actions);
  const photo=hubData?.photo_messages?.[String(msg.id)];if(photo)showMessagePhoto(wrap,photo);
}
async function speakCompanion(text, isCurrent = () => true) {
  if(speakingAudio){speakingAudio.pause();speakingAudio=null;}
  const result=await post('/api/hub/speech',{text});
  if(!isCurrent())return;
  const audio=new Audio('data:'+result.result.mime+';base64,'+result.result.audio);speakingAudio=audio;
  await new Promise((resolve,reject)=>{audio.onended=resolve;audio.onpause=resolve;audio.onerror=()=>reject(new Error('音频播放失败'));audio.play().catch(reject);});
  if(speakingAudio===audio)speakingAudio=null;
}
function clearPhotoPreview() {$('photoPreview').replaceChildren();$('photoPreview').hidden=true;$('sharePhotoFile').value='';}
function renderPendingPhoto(photo) {
  const preview=$('photoPreview');preview.replaceChildren();preview.hidden=false;
  const img=document.createElement('img');img.src=photo.url||'/api/hub/photo/'+encodeURIComponent(photo.id);img.alt='准备分享的图片';
  const remove=makeNode('button','移除本次附件');remove.type='button';remove.onclick=()=>{state.pendingPhoto=null;clearPhotoPreview();};
  preview.append(img,makeNode('span','配句话发给可乐，或直接发送图片'),remove);
}
async function sharePhoto(file) {
  if(!file)return;if(file.size>8*1024*1024)return toast('请选择8MB以内的图片');
  $('btnSharePhoto').disabled=true;
  try{
    const image=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file);});
    const res=await post('/api/hub/photo',{image,label:file.name});state.pendingPhoto=res.result;
    renderPendingPhoto(res.result);switchCompanionView('viewChat');
  }catch(e){toast(e.message);}finally{$('btnSharePhoto').disabled=false;}
}
async function loadArchive(reset=true) {
  if(archiveLoading)return;archiveLoading=true;
  try{
    if(reset){archiveQuery=$('archiveQuery').value.trim();archiveBefore=null;$('archiveResults').replaceChildren();}
    const q=new URLSearchParams({q:archiveQuery,limit:'30'});if(archiveBefore)q.set('before',archiveBefore);
    const data=await api('/api/hub/search?'+q);archiveBefore=data.next_before;$('btnMoreArchive').hidden=!data.has_more;
    if(!data.messages.length && reset)$('archiveResults').append(makeNode('p','没找到这一段，试试更短的词。','hint'));
    for(const msg of data.messages.slice().reverse()){
      const card=makeNode('div',undefined,'archive-entry');card.append(makeNode('small',(msg.role==='user'?'你':'可乐')+' · '+new Date(msg.created_at).toLocaleString()),makeNode('p',cleanReplyMetadata(msg.content)));
      const mark=makeNode('button','♡ 留住这句话','quiet-button');mark.onclick=async()=>{try{await post('/api/hub/bookmark',{message_id:msg.id,active:true});toast('已收藏');refreshCompanion();}catch(e){toast(e.message);}};card.append(mark);$('archiveResults').append(card);
    }
  }catch(e){toast(e.message);}finally{archiveLoading=false;}
}
async function olderMessages() {
  const ids=[...document.querySelectorAll('#messages .msg[data-message-id]')].map(w=>Number(w.dataset.messageId));
  const before=ids.length?Math.min(...ids):null;
  const root=$('messages'),view=root,height=view.scrollHeight,position=view.scrollTop;
  $('btnOlderMessages').disabled=true;
  try{
    const data=await api('/api/hub/search?limit=50'+(before?'&before='+before:''));
    const fragment=document.createDocumentFragment();
    for(const msg of data.messages){const item=addMessage(msg);fragment.append(item.wrap);}
    root.prepend(fragment);view.scrollTop=position+view.scrollHeight-height;$('btnOlderMessages').hidden=!data.has_more;
  }catch(e){toast(e.message);}finally{$('btnOlderMessages').disabled=false;}
}
function updateFocusClock() {
  const focus=hubData?.focus || {}, running=focus.state==='running';
  $('btnStartFocus').hidden=running;$('btnEndFocus').hidden=!running;$('focusMinutes').disabled=running;
  if(running){const left=Math.max(0,Math.ceil((new Date(focus.ends_at)-Date.now())/1000));$('focusStatus').textContent=focus.label+' · '+String(Math.floor(left/60)).padStart(2,'0')+':'+String(left%60).padStart(2,'0')+' 后休息';}
  else $('focusStatus').textContent=focus.state==='completed'?'这段专注完成啦，休息一下。':'各自做自己的事，也算在一起。';
}
for(const id of ['cfgName','cfgCallName','cfgTraits','cfgCatch','cfgExtra','cfgStage','btnSavePersona'])$(id).disabled=true;
for(const id of ['btnClearChat','btnPurge'])$(id).hidden=true;
$('btnSharePhoto').onclick=()=>$('sharePhotoFile').click();$('sharePhotoFile').onchange=e=>sharePhoto(e.target.files[0]);
$('input').addEventListener('paste',e=>{const file=[...e.clipboardData.items].find(i=>i.type.startsWith('image/'))?.getAsFile();if(file){e.preventDefault();sharePhoto(file);}});
$('viewChat').addEventListener('dragover',e=>{if(e.dataTransfer.types.includes('Files'))e.preventDefault();});
$('viewChat').addEventListener('drop',e=>{const file=e.dataTransfer.files[0];if(file?.type.startsWith('image/')){e.preventDefault();sharePhoto(file);}});
$('btnStopReply').onclick=async()=>{state.stopRequested=true;try{await post('/api/chat/stop',{request_id:state.requestId});if(state.streaming)$('btnStopReply').textContent='正在停止';}catch(e){toast(e.message);}};
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>chooseCompanionPreferences({mode:b.dataset.mode}).catch(e=>toast(e.message)));
document.querySelectorAll('[data-quick]').forEach(b=>b.onclick=async()=>{try{await chooseCompanionPreferences({mode:b.dataset.companionMode});switchCompanionView('viewChat');$('input').value=b.dataset.quick;await send();}catch(e){toast(e.message);}});
$('btnTogetherPhoto').onclick=()=>{switchCompanionView('viewChat');$('sharePhotoFile').click();};
$('btnTogetherVoice').onclick=()=>{switchCompanionView('viewChat');$('btnWebVoice').click();};
$('btnOpenArchive').onclick=()=>{switchCompanionView('viewArchive');loadArchive();};
$('archiveSearch').onsubmit=e=>{e.preventDefault();loadArchive();};$('btnMoreArchive').onclick=()=>loadArchive(false);
$('btnOlderMessages').onclick=olderMessages;
$('btnSeeLifeSettings').onclick=()=>{switchCompanionView('viewSetting');$('lifeHint').scrollIntoView({behavior:'smooth',block:'center'});};
$('hubTheme').onchange=()=>chooseCompanionPreferences({theme:$('hubTheme').value}).catch(e=>toast(e.message));
$('hubLength').onchange=()=>chooseCompanionPreferences({length:$('hubLength').value}).catch(e=>toast(e.message));
$('hubDetails').onchange=()=>chooseCompanionPreferences({show_details:$('hubDetails').checked}).catch(e=>toast(e.message));
$('btnStartFocus').onclick=async()=>{try{await post('/api/hub/focus/start',{minutes:Number($('focusMinutes').value)});await refreshCompanion();}catch(e){toast(e.message);}};
$('btnEndFocus').onclick=async()=>{try{await post('/api/hub/focus/stop',{});await refreshCompanion();}catch(e){toast(e.message);}};
document.querySelector('[data-view=viewTogether]').addEventListener('click',()=>refreshCompanion());
setInterval(updateFocusClock,1000);setInterval(()=>{if(!document.hidden)refreshCompanion();},30000);
refreshCompanion();
