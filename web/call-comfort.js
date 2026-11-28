'use strict';
(()=>{
 const dialog=document.getElementById('keleCall');if(!dialog)return;
 const $call=id=>document.getElementById(id),prefs=window.KeleCallPreferences;
 const tools=document.createElement('div');tools.className='call-top-tools';tools.innerHTML='<button id="callExpand" type="button" title="全屏显示通话">全屏</button><button id="callSettings" type="button" aria-expanded="false" aria-controls="callSettingsPanel">通话设置</button>';
 dialog.querySelector('.call-header').append(tools);
 const panel=document.createElement('section');panel.id='callSettingsPanel';panel.className='call-settings-panel';panel.hidden=true;
 panel.innerHTML=`<div class="call-settings-heading"><strong>舒服地聊一会儿</strong><button type="button" id="callSettingsClose" aria-label="关闭通话设置">×</button></div>
 <label>房间光线<select id="callScene"><option value="day">奶油日光</option><option value="sunset">温柔落日</option><option value="night">安静夜色</option></select></label>
 <label>可乐的音量<input id="callVolume" type="range" min="0" max="1" step="0.05" /></label>
 <label class="call-option"><input type="checkbox" id="callCaptions" /> 显示说话字幕</label>
 <label class="call-option"><input type="checkbox" id="callReactions" /> 表情和小动作跟着对话变化</label>
 <label>动作幅度<select id="callMotion"><option value="natural">自然舒展</option><option value="calm">轻柔安静</option></select></label>
 <label>接话节奏<select id="callPause"><option value="650">快一些</option><option value="900">自然</option><option value="1300">慢慢说</option><option value="1800">给我多留一点停顿</option></select></label>
 <label>收音灵敏度<select id="callSensitivity"><option value="natural">日常说话</option><option value="soft">轻声说话</option></select></label>
 <label>麦克风<select id="callMicrophone"><option value="">系统默认</option></select></label>
 <label>摄像头<select id="callCameraDevice"><option value="">系统默认</option></select></label>
 <div class="call-device-actions"><button type="button" id="callRefreshDevices">刷新设备</button><button type="button" id="callReconnect">重新连接语音</button></div><p id="callDeviceHint">设备选择在下次打开麦克风或摄像头时生效。授权后可显示设备名称。听不到声音时，也检查音量与底部“声音开”。</p>`;
 dialog.querySelector('.call-room').append(panel);
 const pauseButton=document.createElement('button');pauseButton.id='callPauseInput';pauseButton.type='button';pauseButton.textContent='暂停收音';pauseButton.setAttribute('aria-pressed','false');pauseButton.title='暂时不收音，保留通话；可乐仍可朗读文字回复';tools.prepend(pauseButton);
 pauseButton.onclick=()=>{if(state.webVoiceActive)setVoiceInputPaused(!state.voiceInputPaused);};
 function syncPause(){pauseButton.disabled=!state.webVoiceActive;pauseButton.textContent=state.voiceInputPaused?'继续听':'暂停收音';pauseButton.setAttribute('aria-pressed',String(!!state.voiceInputPaused));}
 addEventListener('kele:input-paused',syncPause);addEventListener('kele:voice-status',syncPause);syncPause();
 const level=document.createElement('div');level.className='call-input-meter';level.setAttribute('aria-label','麦克风音量');level.innerHTML='<span></span><small>你的声音</small>';dialog.querySelector('.call-room').append(level);
 const gestures=document.createElement('div');gestures.className='call-gestures';gestures.innerHTML='<button type="button" data-call-gesture="wave">挥挥手</button><button type="button" data-call-gesture="nod">点点头</button><button type="button" data-call-gesture="hair">理理头发</button><button type="button" data-call-gesture="reassure">轻轻摆手</button><button type="button" data-call-gesture="read">翻翻书</button><button type="button" data-call-gesture="sway">小舞步</button>';dialog.querySelector('.call-room').append(gestures);
 gestures.querySelectorAll('button').forEach(b=>b.onclick=()=>window.KeleAvatarHost?.play(b.dataset.callGesture));
 let spoken='',lastReply='',wakeLock=null,wakeGeneration=0;
 function apply(){const p=prefs.get();dialog.dataset.scene=p.scene;dialog.classList.toggle('captions-off',!p.captions);
  $call('callScene').value=p.scene;$call('callVolume').value=p.volume;$call('callCaptions').checked=p.captions;$call('callReactions').checked=p.reactions;$call('callMotion').value=p.motion;$call('callSensitivity').value=p.sensitivity;$call('callPause').value=String(voicePauseLength());
  if(typeof speakingAudio!=='undefined'&&speakingAudio)speakingAudio.volume=p.volume;
 }
 function showSettings(value){panel.hidden=!value;$call('callSettings').setAttribute('aria-expanded',String(value));if(value){apply();refreshDevices();}}
 async function refreshDevices(){
  if(!navigator.mediaDevices?.enumerateDevices){$call('callDeviceHint').textContent='当前浏览器不能枚举设备，可以沿用系统默认。';return;}
  try{const devices=await navigator.mediaDevices.enumerateDevices(),p=prefs.get();
   for(const [id,kind,selected]of [['callMicrophone','audioinput',p.microphone],['callCameraDevice','videoinput',p.camera]]){
    const select=$call(id);select.replaceChildren(new Option('系统默认',''));let i=0;
    for(const device of devices.filter(x=>x.kind===kind)){if(device.deviceId)select.add(new Option(device.label||`设备 ${++i}`,device.deviceId));}
    if(selected&&![...select.options].some(x=>x.value===selected))select.add(new Option('此前设备（当前不可用）',selected));select.value=selected;
   }
  }catch(e){$call('callDeviceHint').textContent='暂时读不到设备列表，可以继续使用系统默认。';}
 }
 async function releaseWake(){wakeGeneration++;const lock=wakeLock;wakeLock=null;await lock?.release().catch(()=>{});}
 async function acquireWake(){
  if(!window.KeleCall?.active||document.hidden||wakeLock||!navigator.wakeLock)return;const token=++wakeGeneration;
  try{const lock=await navigator.wakeLock.request('screen');if(token!==wakeGeneration||!KeleCall.active||document.hidden){await lock.release();return;}wakeLock=lock;lock.addEventListener('release',()=>{if(wakeLock===lock)wakeLock=null;});}catch(e){/* Screen wake support is optional. */}
 }
 $call('callSettings').onclick=()=>showSettings(panel.hidden);$call('callSettingsClose').onclick=()=>showSettings(false);$call('callRefreshDevices').onclick=refreshDevices;
 dialog.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden&&!e.isComposing){e.preventDefault();e.stopPropagation();showSettings(false);$call('callSettings').focus();}});
 for(const [id,field]of [['callScene','scene'],['callMicrophone','microphone'],['callCameraDevice','camera'],['callMotion','motion'],['callSensitivity','sensitivity']])$call(id).onchange=()=>prefs.update({[field]:$call(id).value});
 $call('callReconnect').onclick=async()=>{const button=$call('callReconnect');if(button.disabled||!KeleCall.active)return;button.disabled=true;try{await stopWebVoice();if(KeleCall.active){showSettings(false);startWebVoice();}}finally{button.disabled=false;}};
 for(const [id,field]of [['callCaptions','captions'],['callReactions','reactions']])$call(id).onchange=()=>prefs.update({[field]:$call(id).checked});
 $call('callVolume').oninput=()=>prefs.update({volume:Number($call('callVolume').value)});
 $call('callPause').onchange=()=>{try{localStorage.setItem('kele.voice.pause',$call('callPause').value);}catch(e){}if(document.getElementById('voicePauseLength'))document.getElementById('voicePauseLength').value=$call('callPause').value;};
 $call('callExpand').onclick=async()=>{try{if(document.fullscreenElement===dialog)await document.exitFullscreen();else if(dialog.requestFullscreen)await dialog.requestFullscreen();else throw new Error('unsupported');}catch(e){$call('callNote').textContent='浏览器暂不支持全屏，可以直接放大窗口。';}};
 addEventListener('fullscreenchange',()=>{$call('callExpand').textContent=document.fullscreenElement===dialog?'退出全屏':'全屏';});
 addEventListener('kele:call-preferences',apply);
 addEventListener('kele:input-level',e=>{const value=state.webVoiceActive?e.detail.level:0;level.style.setProperty('--input-level',String(value));});
 addEventListener('kele:reply-notice',e=>{if(KeleCall.active)$call('callNote').textContent=e.detail.text;});
 addEventListener('kele:voice-status',e=>{if(KeleCall.active&&['error','recovering'].includes(e.detail.phase))$call('callNote').textContent=e.detail.text;});
 addEventListener('kele:speech-phrase',e=>{if(!KeleCall.active)return;spoken=e.detail.active?e.detail.text:'';if(spoken){$call('callCaption').textContent=spoken;$call('callCaption').dataset.speaking='true';}else delete $call('callCaption').dataset.speaking;});
 addEventListener('kele:turn-start',e=>{if(!KeleCall.active)return;spoken='';$call('callUserCaption').textContent='你：'+e.detail.text;lastReply='';});
 addEventListener('kele:turn-end',e=>{if(KeleCall.active&&e.detail.ok)lastReply=e.detail.text;});
 addEventListener('kele:call-open',()=>{spoken='';lastReply='';$call('callUserCaption').textContent='';showSettings(false);apply();syncPause();acquireWake();});
 addEventListener('kele:call-close',()=>{spoken='';showSettings(false);releaseWake();level.style.setProperty('--input-level','0');if(document.fullscreenElement===dialog)document.exitFullscreen().catch(()=>{});});
 addEventListener('online',()=>{if(KeleCall.active)$call('callNote').textContent='网络恢复了，可以继续说或重新打开麦克风。';});
 addEventListener('offline',()=>{if(KeleCall.active)$call('callNote').textContent='网络断开了，你们的聊天仍保留；恢复后可以继续。';});
 addEventListener('visibilitychange',()=>{if(document.hidden)releaseWake();else acquireWake();});
 navigator.mediaDevices?.addEventListener?.('devicechange',()=>{if(!panel.hidden)refreshDevices();});
 addEventListener('pagehide',releaseWake,{once:true});
 const caption=document.createElement('small');caption.id='callUserCaption';dialog.querySelector('.call-caption').prepend(caption);
 window.KeleCallComfort={get spoken(){return spoken;},get lastReply(){return lastReply;}};
 if(window.KeleCall?.active){apply();acquireWake();}else apply();
})();
