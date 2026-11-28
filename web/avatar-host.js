import {KeleAvatar} from './avatar3d/avatar-engine.js';
import {reactionFor} from './avatar3d/reactions.js';
import {appearance,WARDROBES} from './avatar3d/appearance.js';
const desktop=document.querySelector('#keleAvatarStage');
const mobile=document.querySelector('#avatarCardMobile .avatar-stage');
const media=matchMedia('(max-width: 1099px)');
await window.KelePersonalization?.ready;
let personal=window.KelePersonalization?.current()?.appearance||{};
let portrait=personal.portrait_url||'/avatar3d/portrait.png';
for(const img of document.querySelectorAll('.avatar-stage img')){img.src=portrait;img.alt='可乐的新形象';}
const top=document.querySelector('#avatar');top.style.backgroundImage=`url(${portrait})`;top.style.backgroundSize='cover';top.style.backgroundPosition='center';
const dialog=document.createElement('dialog');dialog.className='kele-avatar-dialog';dialog.setAttribute('aria-label','可乐的形象与衣橱');
dialog.innerHTML=`<div class="avatar-wardrobe-head"><div><span class="eyebrow">A FAMILIAR FACE, A LITTLE CLOSER</span><h2>可乐，在你身边。</h2></div><button class="avatar-preview-close" aria-label="合上衣橱，继续聊天">×</button></div>
<div class="avatar-wardrobe-body"><div class="avatar-preview-stage"><img class="preview-fallback" src="/avatar3d/portrait.png" alt="可乐的新形象" /><div class="avatar-preview-floor" aria-hidden="true"></div><div class="avatar-room-plant" aria-hidden="true"><i></i><i></i><i></i><i></i></div><div class="avatar-room-label" aria-hidden="true">A QUIET MOMENT · 可乐的小角落</div></div>
<div class="avatar-wardrobe-controls"><p class="avatar-wardrobe-note">换一点颜色，还是熟悉的她。</p>
<label>今天想穿什么<select id="avatarWardrobe"></select></label><label>窗边的布景<select id="avatarBackdrop"><option value="linen">亚麻日光</option><option value="garden">绿意窗边</option><option value="night">柔和夜灯</option></select></label>
<label>看看她的样子<select id="avatarFraming"><option value="full">自然全身</option><option value="portrait">靠近一点</option></select></label>
<label class="avatar-detail-option"><input id="avatarDetails" type="checkbox" /> 戴上蝴蝶结与珍珠耳饰</label>
<div class="avatar-action-caption">一点自然的小动作</div><div class="avatar-actions"><button data-action="greet">温柔招呼</button><button data-action="settle">放松呼吸</button><button data-action="breeze">望望窗外</button><button data-action="shoulder">松松肩膀</button><button data-action="wave">挥挥手</button><button data-action="hair">理理头发</button><button data-action="listen">侧耳听听</button><button data-action="ponder">想一会儿</button><button data-action="explain">轻轻比划</button><button data-action="stretch">伸个懒腰</button><button data-action="read">翻翻小书</button><button data-action="reassure">轻轻摆手</button><button data-action="sway">小小舞步</button></div>
<p id="avatarRenderNote" class="avatar-render-note">正在请她过来…</p><p class="avatar-wardrobe-note">衣着配色会沿用到网页聊天与视频通话。桌宠使用玫瑰奶茶常服。</p></div></div>
<small>3D形象基于 pixiv VRM 授权模型修改 · <a href="https://vrm.dev/licenses/1.0/" target="_blank" rel="noopener">模型许可</a></small>`;document.body.append(dialog);
const wardrobe=dialog.querySelector('#avatarWardrobe'),backdrop=dialog.querySelector('#avatarBackdrop'),framing=dialog.querySelector('#avatarFraming'),details=dialog.querySelector('#avatarDetails');
for(const [key,value]of Object.entries(WARDROBES)){const option=document.createElement('option');option.value=key;option.textContent=value.label;wardrobe.append(option);}
const callWardrobe=document.createElement('select');callWardrobe.id='callWardrobe';callWardrobe.setAttribute('aria-label','可乐的衣着配色');
for(const option of wardrobe.options)callWardrobe.append(option.cloneNode(true));
const callWardrobeLabel=document.createElement('label');callWardrobeLabel.textContent='可乐的衣着配色';callWardrobeLabel.append(callWardrobe);document.querySelector('#callSettingsPanel')?.append(callWardrobeLabel);
async function saveAppearance(value){appearance.update(value);try{await post('/api/personalization/appearance',value);await window.KelePersonalization?.refresh();}catch(error){toast(error.message,true);}}
wardrobe.onchange=()=>saveAppearance({wardrobe:wardrobe.value});callWardrobe.onchange=()=>saveAppearance({wardrobe:callWardrobe.value});
backdrop.onchange=()=>saveAppearance({scene:backdrop.value});framing.onchange=()=>saveAppearance({framing:framing.value});details.onchange=()=>saveAppearance({details:details.checked});
let modelRevision=0;
let avatar=null,override=null,connectedAudio=null,audioContext=null,analyser=null,audioSource=null;
const audioNodes=new WeakMap();let samples=null,lastMood='';
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');let lastReactionAt=-Infinity;
function applyMotion(){avatar?.setSoftMotion(reducedMotion.matches||window.KeleCallPreferences?.get().motion==='calm');}
function applyAppearance(){const value=appearance.get();avatar?.setAppearance(value);dialog.dataset.scene=value.scene;dialog.dataset.framing=value.framing;wardrobe.value=callWardrobe.value=value.wardrobe;backdrop.value=value.scene;framing.value=value.framing;details.checked=value.details;if(dialog.open)mount();}
addEventListener('kele:appearance',applyAppearance);applyAppearance();
function react(text){
 if(window.KeleCallPreferences?.get().reactions===false)return;
 const kind=reactionFor(text);avatar?.react(kind);
 const now=performance.now();if(kind==='bright'&&now-lastReactionAt>15000&&!reducedMotion.matches&&window.KeleCallPreferences?.get().motion!=='calm'){avatar?.play('nod');lastReactionAt=now;}
}
window.addEventListener('kele:speech-phrase',e=>{if(e.detail.active)react(e.detail.text);});
window.addEventListener('kele:turn-end',e=>{if(e.detail.ok&&!state.webVoiceActive)react(e.detail.text);});
window.addEventListener('kele:call-preferences',()=>{applyMotion();if(window.KeleCallPreferences?.get().reactions===false)avatar?.react('neutral');});
reducedMotion.addEventListener('change',applyMotion);
function home(){return media.matches?mobile:desktop;}
function renderAvailability(ready){
 window.KeleAvatarHost.ready=ready;
 for(const img of document.querySelectorAll('.avatar-stage img'))img.hidden=ready;
 dialog.querySelector('.preview-fallback').hidden=ready;
 if(avatar)avatar.renderer.domElement.style.display=ready?'':'none';
 for(const control of [wardrobe,callWardrobe,details,...dialog.querySelectorAll('[data-action]')])control.disabled=!ready;
 dialog.querySelector('#avatarRenderNote').textContent=ready?'眼神、呼吸与小动作，跟着相处轻轻变化。':'暂用静态形象，聊天和声音照常。';
}
const staticFallback=document.createElement('img');staticFallback.className='kele-personal-static';staticFallback.alt='当前伙伴的静态形象';
function mount(){
 if(avatar){staticFallback.remove();avatar.mount(override||home());avatar.setView(override?.classList.contains('avatar-preview-stage')?appearance.get().framing:'portrait');}
 else if(override&&!override.classList.contains('avatar-preview-stage')){staticFallback.src=portrait;override.append(staticFallback);}
 else staticFallback.remove();
}
function sync(){
 const speaking=typeof speakingAudio!=='undefined'&&speakingAudio&&!speakingAudio.paused&&!speakingAudio.ended;
 const status=speaking?'speaking':state.streaming||(state.webVoiceActive&&['recognizing','thinking'].includes(state.voicePhase))?'thinking':state.webVoiceActive?'listening':'idle';
 avatar?.setState(status);
 const labels={speaking:'正在和你说话。',thinking:'认真接着你的话…',listening:'我在听，你慢慢说。',idle:'在这里，陪你慢慢过日常。'};
 if(status!==lastMood){for(const id of ['avatarStatus','avatarStatusMobile']){const node=document.getElementById(id);if(node)node.textContent=labels[status];}lastMood=status;}
 window.dispatchEvent(new CustomEvent('kele:avatar-state',{detail:{status,label:labels[status]}}));
 if(speaking&&connectedAudio!==speakingAudio){
  connectedAudio=speakingAudio;
  try{
   audioContext ||= new (window.AudioContext||window.webkitAudioContext)();audioContext.resume().catch(()=>{});
   analyser ||= audioContext.createAnalyser();analyser.fftSize=256;samples ||= new Float32Array(256);
   audioSource?.disconnect();audioSource=audioNodes.get(speakingAudio);
   // Tap a copy for lip sync. Never reroute audible playback through a suspended context.
   if(!audioSource){const stream=speakingAudio.captureStream?.();if(stream?.getAudioTracks().length){audioSource=audioContext.createMediaStreamSource(stream);audioNodes.set(speakingAudio,audioSource);}}
   if(audioSource)audioSource.connect(analyser);
  }catch(e){console.warn('口型音量采样暂不可用',e.message);}
 }
 let mouth=0;if(speaking&&analyser){analyser.getFloatTimeDomainData(samples);mouth=Math.min(1,Math.sqrt(samples.reduce((s,x)=>s+x*x,0)/samples.length)*6);}avatar?.setMouth(mouth);
}
window.KeleAvatarHost={mount(container){override=container;mount();},restore(){override=null;mount();},play(name){avatar?.play(name);},get avatar(){return avatar;},appearance};
top.setAttribute('role','button');top.tabIndex=0;top.setAttribute('aria-label','看看可乐的新形象');
function open(){dialog.showModal();override=dialog.querySelector('.avatar-preview-stage');mount();}
top.onclick=open;top.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open();}};
dialog.querySelector('.avatar-preview-close').onclick=()=>dialog.close();dialog.onclose=()=>{override=window.KeleCall?.active?document.querySelector('#callAvatar'):null;mount();};
dialog.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>avatar?.play(b.dataset.action));
media.addEventListener('change',mount);
async function rebuild(){
 const revision=++modelRevision;avatar?.dispose();avatar=null;renderAvailability(false);
 if(personal.mode==='portrait'){mount();return;}
 let candidate;
 try{candidate=new KeleAvatar(home(),{modelUrl:personal.mode==='vrm'?personal.model_url:'/avatar3d/sample.vrm',customModel:personal.mode==='vrm'});
  await candidate.ready;if(revision!==modelRevision){candidate.dispose();return;}avatar=candidate;
  avatar.addEventListener('render-unavailable',()=>renderAvailability(false));avatar.addEventListener('render-restored',()=>renderAvailability(true));
  applyMotion();applyAppearance();renderAvailability(!avatar.contextLost);if(window.KeleCall?.active)override=document.querySelector('#callAvatar');mount();
 }catch(error){candidate?.dispose();if(revision===modelRevision){window.KeleAvatarHost.error=error.message;renderAvailability(false);mount();console.warn('形象暂用静态预览',error.message);}}
}
function updatePersonal(value){
 const previous=personal;personal=value||{};portrait=personal.portrait_url||'/avatar3d/portrait.png';
 for(const img of document.querySelectorAll('.avatar-stage img,.preview-fallback'))img.src=portrait;
 top.style.backgroundImage=`url(${portrait})`;
 appearance.update(personal);
 if(previous.mode!==personal.mode||previous.model_url!==personal.model_url)rebuild();
}
addEventListener('kele:personalization',event=>updatePersonal(event.detail.appearance));
updatePersonal(personal);await rebuild();
const timer=setInterval(()=>{if(!document.hidden)sync();},80);
addEventListener('pagehide',()=>{clearInterval(timer);avatar?.dispose();audioContext?.close().catch(()=>{});},{once:true});
