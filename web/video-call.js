'use strict';
(()=>{
 const dialog=document.createElement('dialog');dialog.id='keleCall';dialog.className='kele-call';dialog.setAttribute('aria-label','和可乐视频通话');
 dialog.innerHTML=`<div class="call-room"><header class="call-header"><div><span class="call-eyebrow">在你身边</span><h2>可乐</h2></div><div class="call-connection"><span id="callClock">准备见面</span><span class="call-dot"></span></div></header><div class="call-avatar" id="callAvatar"><img class="call-fallback" src="/avatar3d/portrait.png" alt="可乐" /></div><div class="call-self"><video id="callSelf" autoplay muted playsinline></video><span id="callCameraLabel">你的摄像头已关闭</span></div><div class="call-caption" aria-live="polite"><span id="callState">视频通话</span><p id="callCaption">要不要见个面？</p></div><div class="call-preflight" id="callPreflight"><h3>和可乐见个面</h3><p>打开后就能一人一句聊，不用按回车。画面按你每轮说话取一帧，交给现有视觉服务理解；不录制或保存视频。</p><button id="callConnect">接通视频</button><button id="callTextOnly">先只看可乐</button></div><div class="call-controls"><button id="callMic" aria-pressed="false">打开麦克风</button><button id="callCamera" aria-pressed="false">打开摄像头</button><button id="callSpeaker" aria-pressed="true">声音开</button><button id="callInterrupt">我来说</button><button id="callHangup" class="call-hangup">挂断</button></div><form id="callTextForm" class="call-text"><input id="callText" aria-label="通话中打字" placeholder="也可以打字说一句…" maxlength="6000" /><button>发送</button></form><p class="call-note" id="callNote">你说完，她接着说；随时可以关掉摄像头。</p></div>`;
 document.body.append(dialog);const el=id=>document.getElementById(id);
 let active=false,generation=0,stream=null,cameraPending=false,micPending=false,started=0,clock=null,muted=false,lastCaption='',previousFocus=null,sending=false,opening=false;
 const canvas=document.createElement('canvas');
 let leaseTimer=null,leaseId=null;
 function releaseLease(){clearInterval(leaseTimer);leaseTimer=null;if(leaseId){const session_id=leaseId;leaseId=null;post('/api/hub/call-session',{active:false,session_id}).catch(()=>{});}}
 function report(message){el('callNote').textContent=message;}
 function refresh(){el('callMic').textContent=state.webVoiceActive?'麦克风开':'打开麦克风';el('callMic').setAttribute('aria-pressed',String(!!state.webVoiceActive));const on=!!stream;el('callCamera').textContent=on?'摄像头开':'打开摄像头';el('callCamera').setAttribute('aria-pressed',String(on));el('callCameraLabel').hidden=on;el('callSelf').hidden=!on;}
 async function cameraOn(){
  if(!active||cameraPending||stream)return;const token=generation;cameraPending=true;el('callCamera').disabled=true;
  const device=window.KeleCallPreferences?.get().camera;
  try{const video={width:{ideal:640},height:{ideal:480},frameRate:{ideal:15,max:20}};let acquired;
   try{acquired=await navigator.mediaDevices.getUserMedia({video:{...video,...(device?{deviceId:{exact:device}}:{})},audio:false});}
   catch(e){if(!device||!['NotFoundError','OverconstrainedError'].includes(e.name)||!active||token!==generation)throw e;
    acquired=await navigator.mediaDevices.getUserMedia({video,audio:false});
    if(active&&token===generation)report('原摄像头不在了，已使用系统默认摄像头。');}
   if(!active||token!==generation){acquired.getTracks().forEach(t=>t.stop());return;}
   stream=acquired;el('callSelf').srcObject=stream;await el('callSelf').play();
   acquired.getVideoTracks().forEach(t=>t.onended=()=>{if(stream===acquired){cameraOff();report('摄像头已断开，可以重新打开。');}});
  }catch(e){if(token===generation){cameraOff();report(e.name==='NotAllowedError'?'摄像头未获授权，你仍可以看着可乐聊天。':'摄像头暂不可用，可继续语音或打字。');}}
  finally{if(token===generation){cameraPending=false;el('callCamera').disabled=false;refresh();}}
 }
 function cameraOff(){const old=stream;stream=null;old?.getTracks().forEach(t=>{t.onended=null;t.stop();});el('callSelf').srcObject=null;refresh();}
 function frame(){
  if(!active||!stream||!el('callSelf').videoWidth||el('callSelf').readyState<2||
     !stream.getVideoTracks().some(track=>track.readyState==='live'&&!track.muted))return null;
  try{const v=el('callSelf'),scale=Math.min(1,640/v.videoWidth);canvas.width=Math.round(v.videoWidth*scale);canvas.height=Math.round(v.videoHeight*scale);canvas.getContext('2d').drawImage(v,0,0,canvas.width,canvas.height);return canvas.toDataURL('image/jpeg',.72);}catch(e){return null;}
 }
 async function micOn(){
  if(!active||micPending||state.webVoiceActive)return;micPending=true;const token=generation;el('callMic').disabled=true;
  // startWebVoice owns its recording loop. Do not await that loop to update the camera UI.
  startWebVoice().finally(()=>{if(token===generation){micPending=false;el('callMic').disabled=false;refresh();}});
 }
 function open(){
  if(active){if(!dialog.open)dialog.showModal();return;}previousFocus=document.activeElement;active=true;generation++;started=Date.now();opening=true;lastCaption=state.lastAssistant||'';
  el('callPreflight').hidden=false;el('callConnect').disabled=false;el('callTextOnly').disabled=false;el('callCaption').textContent='要不要见个面？';el('callClock').textContent='准备见面';
  dialog.showModal();window.KeleAvatarHost?.mount(el('callAvatar'));clock=setInterval(tick,200);refresh();window.dispatchEvent(new Event('kele:call-open'));
  report('你说完，她接着说；也可以直接打字，不会关掉麦克风。');
 }
 async function connect(withDevices){
  if(!active||!opening)return;
  const token=generation;
  opening=false;el('callPreflight').hidden=true;el('callCaption').textContent='我在这里，慢慢说。';started=Date.now();window.KeleAvatarHost?.play('wave');
  const session_id=crypto.randomUUID();leaseId=session_id;
  try{await voiceRequest('/api/hub/call-session',{active:true,session_id},8000);}catch(e){report('连接可乐暂时有点慢，你可以先打字。');}
  if(!active||token!==generation){post('/api/hub/call-session',{active:false,session_id}).catch(()=>{});return;}
  leaseTimer=setInterval(()=>post('/api/hub/call-session',{active:true,session_id}).catch(()=>{}),30000);
  if(withDevices){micOn();cameraOn();}else report('可以打字聊天，也可以随时打开麦克风和摄像头。');
 }
 async function end(){
  if(!active)return;active=false;const token=++generation;cameraPending=false;micPending=false;cameraOff();clearInterval(clock);clock=null;
  releaseLease();
  el('callCamera').disabled=false;el('callMic').disabled=false;saveDraft();window.dispatchEvent(new Event('kele:call-close'));
  await stopWebVoice();if(token!==generation)return;window.KeleAvatarHost?.restore();if(dialog.open)dialog.close();previousFocus?.focus?.();
 }
 function tick(){
  refresh();el('callMic').disabled=micPending&&!state.webVoiceActive;
  if(!opening){const sec=Math.floor((Date.now()-started)/1000);el('callClock').textContent=`${String(Math.floor(sec/60)).padStart(2,'0')}:${String(sec%60).padStart(2,'0')}`;}
  const status=state.webVoiceActive?document.getElementById('webVoiceStatus')?.textContent:'';
  el('callState').textContent=status||(state.streaming?'正在接你的话…':state.voicePhase==='error'?'语音暂停了，可重新连接':'可乐在这里');
  dialog.dataset.phase=state.webVoiceActive?(state.voicePhase||'listening'):state.voicePhase==='error'?'error':'idle';
  const text=(state.streaming?state.liveText:state.lastAssistant)||'';
  if(text&&text!==lastCaption&&!window.KeleCallComfort?.spoken){lastCaption=text;el('callCaption').textContent=cleanReplyMetadata(text).slice(-240);}
  el('callAvatar').classList.toggle('has-3d',!!window.KeleAvatarHost?.ready);
  if(typeof speakingAudio!=='undefined'&&speakingAudio){speakingAudio.muted=muted;speakingAudio.volume=window.KeleCallPreferences?.get().volume??1;}
 }
 window.KeleCall={open,end,frame,get active(){return active;},get muted(){return muted;}};
 el('callConnect').onclick=()=>connect(true);el('callTextOnly').onclick=()=>connect(false);el('callHangup').onclick=end;
 el('callCamera').onclick=()=>stream?cameraOff():cameraOn();
 el('callMic').onclick=async()=>{if(state.webVoiceActive){await stopWebVoice();refresh();report('麦克风已关闭，还可以打字。');}else micOn();};
 el('callSpeaker').onclick=()=>{muted=!muted;el('callSpeaker').textContent=muted?'声音关':'声音开';el('callSpeaker').setAttribute('aria-pressed',String(!muted));if(typeof speakingAudio!=='undefined'&&speakingAudio)speakingAudio.muted=muted;};
 el('callInterrupt').onclick=()=>{if(state.webVoiceActive)document.getElementById('btnVoiceInterrupt').click();else if(state.streaming){state.stopRequested=true;post('/api/chat/stop',{request_id:state.requestId}).catch(()=>{});}report('好，换你说。');};
 el('callTextForm').onsubmit=async e=>{e.preventDefault();const input=el('callText'),text=input.value.trim();if(!active||!text||sending||state.streaming){if(state.streaming)report('等她说完，或先按“我来说”。');return;}sending=true;const token=generation;input.value='';saveDraft();
  try{let ok;if(state.webVoiceActive){report('这句用文字说，她说完后继续听你。');ok=await sendVoiceText(text);}else{await send(text);ok=state.lastSendSucceeded!==false;}
   if(!ok){input.value=input.value?text+'\n'+input.value:text;if(active&&token===generation)report('这句话还没聊完，已放回通话输入框，可稍后再试。');}
  }finally{sending=false;saveDraft();}
 };
 dialog.addEventListener('cancel',e=>{e.preventDefault();end();});dialog.addEventListener('close',()=>{if(active)end();});
 document.querySelectorAll('[data-video-call]').forEach(button=>button.onclick=open);
 function saveDraft(){try{localStorage.setItem('kele.call.draft',el('callText').value);}catch(e){}}
 try{el('callText').value=localStorage.getItem('kele.call.draft')||'';}catch(e){}
 el('callText').addEventListener('input',saveDraft);
 el('callText').addEventListener('keydown',e=>{if(e.isComposing||e.keyCode===229){if(e.key==='Enter'||e.key==='Escape'){e.preventDefault();e.stopPropagation();}}});
 addEventListener('pagehide',()=>{active=false;generation++;cameraOff();clearInterval(clock);clearInterval(leaseTimer);if(leaseId)navigator.sendBeacon('/api/hub/call-session',new Blob([JSON.stringify({active:false,session_id:leaseId})],{type:'application/json'}));},{once:true});
 if(new URLSearchParams(location.search).get('call')==='1')open();
})();
