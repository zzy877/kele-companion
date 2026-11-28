'use strict';
let voiceStream=null,voiceContext=null,voiceRecorder=null,voiceHeartbeat=null,voiceGeneration=0;
let voiceTextJob=null,voiceTranscription=null,voicePauseRevision=0;
function setVoiceInputPaused(paused,{internal=false}={}){
  if(!internal)voicePauseRevision++;
  state.voiceInputPaused=!!paused;
  if(state.voiceInputPaused){
    voiceTranscription?.abort();
    if(voiceRecorder?.state==='recording')voiceRecorder.stop();
    voiceStream?.getAudioTracks().forEach(track=>track.enabled=false);
    window.dispatchEvent(new CustomEvent('kele:input-level',{detail:{level:0}}));
  }
  window.dispatchEvent(new CustomEvent('kele:input-paused',{detail:{paused:state.voiceInputPaused}}));
}
function settleVoiceText(job,ok){if(!job)return;if(voiceTextJob===job)voiceTextJob=null;job.resolve(ok);}
function sendVoiceText(text){
  if(!state.webVoiceActive||state.streaming||voiceTextJob)return Promise.resolve(false);
  return new Promise(resolve=>{
    voiceTextJob={text,resolve,started:false};
    // The typed sentence takes this turn; discard an unfinished recording/transcript.
    voiceTranscription?.abort();
    if(voiceRecorder?.state==='recording')voiceRecorder.stop();
    state.voiceReply?.cancel();
  });
}
const voiceRequests=new Set();
async function voiceRequest(path,body,timeout=45000,signal){
  const controller=new AbortController();voiceRequests.add(controller);const timer=setTimeout(()=>controller.abort(),timeout);
  const abort=()=>controller.abort();signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted)controller.abort();
  try{return await api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:controller.signal});}
  catch(e){if(e.name==='AbortError')throw new Error('连接已取消或等待超时，可以重新开始语音');throw e;}
  finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);voiceRequests.delete(controller);}
}
function voicePauseLength(){
  try{const value=Number(localStorage.getItem('kele.voice.pause'));return [650,900,1300,1800].includes(value)?value:900;}catch(e){return 900;}
}
function voiceExitIntent(text){
  const value=String(text||'').trim();
  if(/^(?:可乐[，, ]*)?(?:挂断|挂电话|结束通话|结束视频(?:通话)?)(?:吧)?[。！!？?]*$/u.test(value))return 'call';
  if(/^(?:可乐[，, ]*)?(?:结束语音|停止语音|退出语音|先不聊了)(?:吧)?[。！!？?]*$/u.test(value))return 'voice';
  return null;
}
if($('voicePauseLength')){
  $('voicePauseLength').value=String(voicePauseLength());
  $('voicePauseLength').onchange=()=>{try{localStorage.setItem('kele.voice.pause',$('voicePauseLength').value);toast('语音接话节奏已保存');}catch(e){toast('浏览器暂时不能保存设置，本次沿用自然节奏');}};
}
async function transcribeVoice(audio,generation,signal){
  const payload={audio:await audioToBase64(audio),mime:audio.type};
  for(let attempt=0;attempt<2;attempt++){
    if(!state.webVoiceActive||generation!==voiceGeneration||signal?.aborted)return null;
    try{return await voiceRequest('/api/hub/transcribe',payload,45000,signal);}
    catch(err){
      if(!state.webVoiceActive||generation!==voiceGeneration||signal?.aborted)return null;
      if(attempt||/401|403|密钥|权限|未配置|不支持/u.test(err.message))throw err;
      voiceStatus('刚刚连接有点慢，我再听一次这句话…');await voiceSleep(450);
    }
  }
}
class VoiceReplyQueue {
  constructor(generation){this.generation=generation;this.pending='';this.flushTimer=null;this.closed=false;this.cancelled=false;this.error=null;this.synthTail=Promise.resolve();this.playTail=Promise.resolve();this.count=0;this.slots=[];this.controller=new AbortController();this.cancelledSignal=new Promise(resolve=>{this.resolveCancelled=resolve;});}
  current(){return !this.cancelled && state.webVoiceActive && this.generation===voiceGeneration;}
  async synthesize(text){
    for(let attempt=0;attempt<2;attempt++){
      if(!this.current()||this.error||this.controller.signal.aborted)return null;
      try{
        const data=await voiceRequest('/api/hub/speech',{text},20000,this.controller.signal);
        if(!this.current())return null;
        if(!data.result?.audio||!data.result?.mime)throw new Error('这句语音没有完整收到');
        return data.result;
      }catch(e){
        // Only transient transport/service failures are retried; permission,
        // missing configuration and playback errors need another remedy.
        const transient=/超时|网络|连接|fetch|network|timeout|502|503|504|429|temporar/iu.test(e.message||'');
        if(attempt||!transient||!this.current()||this.controller.signal.aborted)throw e;
        voiceStatus('这句声音连接有点慢，正在接上…','recovering');
        await new Promise(resolve=>setTimeout(resolve,250));
      }
    }
    return null;
  }
  feed(text){
    if(this.closed||!this.current())return;this.pending+=text;
    let match;
    while((match=this.pending.match(/^([\s\S]*?[。！？!?\n])([\s\S]*)$/u))){
      const chunk=match[1];this.pending=match[2];if(chunk.trim())this.enqueue(chunk);
    }
    const first=this.count===0;
    const limit=first?38:85;
    const comma=this.pending.search(/[，,；;：:]/u);
    if(first&&comma>=12){this.enqueue(this.pending.slice(0,comma+1));this.pending=this.pending.slice(comma+1);}
    while(this.pending.length>=limit){const cut=this.pending.lastIndexOf('，',limit);const point=cut>16?cut+1:limit;this.enqueue(this.pending.slice(0,point));this.pending=this.pending.slice(point);}
    // A slow stream without punctuation must not hold a whole short reply silent.
    // Start one timer for the first useful phrase, never debounce it indefinitely.
    if(!this.count&&this.pending.trim().length>=12&&!this.flushTimer){
      this.flushTimer=setTimeout(()=>{this.flushTimer=null;if(!this.closed&&this.current()&&!this.error&&!this.count&&this.pending.trim().length>=12){const phrase=this.pending;this.pending='';this.enqueue(phrase);}},650);
    }
  }
  enqueue(text){
    if(this.closed||!this.current()||this.error)return;
    text=cleanReplyMetadata(text).replace(/[\u{1F300}-\u{1FAFF}]/gu,'').trim();if(!text)return;
    // A single stream delta can contain a long sentence; bound each speech request too.
    const limit=this.count===0?38:85;
    if(text.length>limit){const comma=text.lastIndexOf('，',limit-1);const point=comma>12?comma+1:limit;this.enqueue(text.slice(0,point));this.enqueue(text.slice(point));return;}
    this.count++;
    // Keep at most the playing phrase and two synthesized phrases in flight.
    const available=this.slots.length>=2?this.slots[this.slots.length-2]:Promise.resolve();
    const synthesis=Promise.all([this.synthTail,available]).then(()=>this.synthesize(text));
    this.synthTail=synthesis.catch(e=>{this.error=e;return null;});
    this.playTail=this.playTail.then(async()=>{
      const result=await synthesis.catch(e=>{this.error=e;return null;});if(!result||!this.current())return;
      voiceStatus('可乐在说话…','speaking');
      const audio=new Audio('data:'+result.mime+';base64,'+result.audio);speakingAudio=audio;
      audio.muted=!!window.KeleCall?.muted;
      audio.volume=window.KeleCallPreferences?.get().volume??1;
      audio.playbackRate=window.KeleCallPreferences?.get().rate??1;
      window.dispatchEvent(new CustomEvent('kele:speech-phrase',{detail:{text,active:true}}));
      try{await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{reject(new Error('音频播放等待超时'));audio.pause();},60000);
        const finish=fn=>()=>{clearTimeout(timer);fn();};audio.onended=finish(resolve);audio.onpause=finish(resolve);audio.onerror=finish(()=>reject(new Error('音频播放失败')));audio.play().catch(finish(()=>reject(new Error('浏览器未能播放声音，请点击页面后重试'))));});}
      finally{if(speakingAudio===audio)speakingAudio=null;window.dispatchEvent(new CustomEvent('kele:speech-phrase',{detail:{text,active:false}}));}
    }).catch(e=>{this.error=e;});
    this.slots.push(this.playTail);if(this.slots.length>3)this.slots.shift();
  }
  async finish(fallback=''){
    clearTimeout(this.flushTimer);this.flushTimer=null;
    if(!this.closed){if(!this.count && !this.pending.trim())this.pending=fallback;if(this.pending.trim())this.enqueue(this.pending);this.pending='';this.closed=true;}
    await Promise.race([this.playTail,this.cancelledSignal]);if(this.error && this.current())throw this.error;
  }
  cancel(){clearTimeout(this.flushTimer);this.flushTimer=null;this.cancelled=true;this.closed=true;this.pending='';this.controller.abort();this.resolveCancelled();if(speakingAudio){speakingAudio.pause();speakingAudio=null;}}
}
function voiceStatus(text,phase){
  const previous=state.voicePhase;if(phase)state.voicePhase=phase;
  const node=$('webVoiceStatus');node.hidden=false;
  if(node.textContent===text&&previous===state.voicePhase)return;
  node.textContent=text;window.dispatchEvent(new CustomEvent('kele:voice-status',{detail:{text,phase:state.voicePhase||'idle'}}));
}
function voiceSleep(ms){return new Promise(resolve=>setTimeout(resolve,ms));}
async function audioToBase64(blob){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(blob);});}
function captureUtterance(stream,analyser,generation){
  return new Promise((resolve,reject)=>{
    const supported=['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(type=>MediaRecorder.isTypeSupported(type));
    const recorder=new MediaRecorder(stream,supported?{mimeType:supported}:undefined);voiceRecorder=recorder;
    const chunks=[],buffer=new Float32Array(analyser.fftSize);let lastCheck=performance.now(),valid=false;
    const detector=new window.KeleVoiceEndpoint({pause:voicePauseLength(),soft:window.KeleCallPreferences?.get().sensitivity==='soft'});
    const finish=()=>{if(recorder.state!=='inactive')recorder.stop();};
    recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
    recorder.onerror=e=>{clearInterval(timer);if(voiceRecorder===recorder)voiceRecorder=null;reject(new Error('麦克风录音失败'));};
    recorder.onstop=()=>{clearInterval(timer);if(voiceRecorder===recorder)voiceRecorder=null;resolve(valid?new Blob(chunks,{type:recorder.mimeType||'audio/webm'}):null);};
    recorder.start(250);
    const timer=setInterval(()=>{
      const now=performance.now(),elapsed=now-lastCheck;lastCheck=now;
      if(!state.webVoiceActive||generation!==voiceGeneration){finish();return;}
      analyser.getFloatTimeDomainData(buffer);let sum=0;for(const sample of buffer)sum+=sample*sample;
      const rms=Math.sqrt(sum/buffer.length);
      window.dispatchEvent(new CustomEvent('kele:input-level',{detail:{level:Math.min(1,rms*8)}}));
      const endpoint=detector.step(rms,elapsed);valid=endpoint.valid;
      if(endpoint.started)voiceStatus('我在听，你慢慢说…');
      if(endpoint.done)finish();
    },50);
  });
}
async function stopWebVoice(){
  state.webVoiceActive=false;voiceGeneration++;
  setVoiceInputPaused(false);
  window.dispatchEvent(new CustomEvent('kele:input-level',{detail:{level:0}}));
  settleVoiceText(voiceTextJob,false);voiceTranscription?.abort();voiceTranscription=null;
  for(const controller of voiceRequests)controller.abort();voiceRequests.clear();
  state.voiceReply?.cancel();state.voiceReply=null;$('btnVoiceInterrupt').hidden=true;
  if(voiceHeartbeat){clearInterval(voiceHeartbeat);voiceHeartbeat=null;}
  if(voiceRecorder?.state==='recording')voiceRecorder.stop();
  if(voiceStream){voiceStream.getTracks().forEach(t=>t.stop());voiceStream=null;}
  if(voiceContext){voiceContext.close().catch(()=>{});voiceContext=null;}
  if(speakingAudio){speakingAudio.pause();speakingAudio=null;}
  if(state.streaming){state.stopRequested=true;post('/api/chat/stop',{request_id:state.requestId}).catch(()=>{});}
  $('btnWebVoice').textContent='语音聊聊';$('btnWebVoice').disabled=false;voiceStatus('语音已结束，麦克风已释放。','idle');
  post('/api/hub/voice-session',{active:false}).catch(()=>{});
}
async function startWebVoice(){
  if(state.webVoiceActive){await stopWebVoice();return;}
  if(state.streaming){toast('等这句话说完再开始语音吧');return;}
  if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder){toast('当前浏览器不支持录音，请使用Edge或原来的桌面语音窗口');return;}
  const generation=++voiceGeneration;
  setVoiceInputPaused(false);
  $('btnWebVoice').disabled=true;voiceStatus('正在连接麦克风…','connecting');
  try{
    const device=window.KeleCallPreferences?.get().microphone;
    const constraints={audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,...(device?{deviceId:{exact:device}}:{})},video:false};
    let acquired;
    try{acquired=await navigator.mediaDevices.getUserMedia(constraints);}catch(e){
      if(!device||!['NotFoundError','OverconstrainedError'].includes(e.name))throw e;
      acquired=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
      if(generation===voiceGeneration)voiceStatus('原麦克风不在了，已使用系统默认麦克风。','connecting');
    }
    if(generation!==voiceGeneration){acquired.getTracks().forEach(t=>t.stop());return;}
    voiceStream=acquired;
    acquired.getAudioTracks().forEach(track=>track.onended=()=>{if(voiceStream===acquired){stopWebVoice();voiceStatus('麦克风已断开，重新连接后可以继续。');}});
    voiceContext=new(window.AudioContext||window.webkitAudioContext)();await voiceContext.resume();
    if(generation!==voiceGeneration||!voiceStream)return;
    const source=voiceContext.createMediaStreamSource(voiceStream),analyser=voiceContext.createAnalyser();analyser.fftSize=2048;source.connect(analyser);
    state.webVoiceActive=true;$('btnWebVoice').textContent='结束语音';$('btnWebVoice').disabled=false;$('btnVoiceInterrupt').hidden=false;
    await voiceRequest('/api/hub/voice-session',{active:true},10000);
    if(generation!==voiceGeneration||!state.webVoiceActive)return;
    voiceHeartbeat=setInterval(()=>post('/api/hub/voice-session',{active:true}).catch(()=>{}),30000);
    let connectionFailures=0;
    while(state.webVoiceActive && generation===voiceGeneration){
      if(state.streaming){await voiceSleep(150);continue;}
      if(state.voiceReplay&&!voiceTextJob){await voiceSleep(120);continue;}
      if(!voiceTextJob&&state.voiceInputPaused){voiceStatus('暂时不收音，点“继续听”再接着聊。','paused');await voiceSleep(120);continue;}
      if(voiceContext?.state==='suspended')await voiceContext.resume();
      let text='',typed=voiceTextJob;
      if(typed){typed.started=true;text=typed.text;}
      else{
        voiceStream.getAudioTracks().forEach(t=>t.enabled=true);voiceStatus('我在听。说完会自动回复，不用按回车。','listening');
        const audio=await captureUtterance(voiceStream,analyser,generation);
        if(!state.webVoiceActive||generation!==voiceGeneration)break;
        if(state.voiceInputPaused||state.voiceReplay)continue;
        if(voiceTextJob)continue;
        if(!audio){await voiceSleep(300);continue;}
        voiceStream.getAudioTracks().forEach(t=>t.enabled=false);voiceStatus('听到了，正在听清这句话…','recognizing');
        let recognized;const transcription=new AbortController();voiceTranscription=transcription;
        try{recognized=await transcribeVoice(audio,generation,transcription.signal);}catch(e){
          if(!state.webVoiceActive||generation!==voiceGeneration)break;
          if(voiceTextJob)continue;
          if(++connectionFailures>=3||/401|403|密钥|权限|未配置|不支持/u.test(e.message))throw e;
          voiceStatus('这句暂时没听清，你可以再说一次；麦克风继续开着。','recovering');await voiceSleep(1200);continue;
        }finally{if(voiceTranscription===transcription)voiceTranscription=null;}
        if(voiceTextJob)continue;
        if(state.voiceInputPaused||state.voiceReplay)continue;
        if(!recognized||!state.webVoiceActive||generation!==voiceGeneration)break;
        text=(recognized.result.text||'').trim();
        const exit=voiceExitIntent(text);
        if(window.KeleCall?.active&&exit==='call'){await window.KeleCall.end();break;}
        if(exit==='voice'){await stopWebVoice();break;}
      }
      voiceStream.getAudioTracks().forEach(t=>t.enabled=false);
      if(!text){voiceStatus('刚刚没听清，再说一次就好。');await voiceSleep(600);continue;}
      voiceStatus('听清了，正在接你的话…','thinking');
      const reply=new VoiceReplyQueue(generation);state.voiceReply=reply;
      await send(text);
      settleVoiceText(typed,state.lastSendSucceeded===true);
      if(!state.webVoiceActive||generation!==voiceGeneration)break;
      if(state.lastSendSucceeded===false){
        reply.cancel();if(state.voiceReply===reply)state.voiceReply=null;
        if(++connectionFailures>=3)throw new Error('连续几句连接没有完成，原话已保留。请点通话设置中的“重新连接语音”。');
        voiceStatus('这句连接没完成，原话已保留；我继续听下一句。','recovering');await voiceSleep(1200);continue;
      }
      connectionFailures=0;
      try{await reply.finish(state.lastAssistant);}catch(e){if(reply.current()){voiceStatus('这句声音没播放好，文字已保留，我继续听你说。','recovering');await voiceSleep(900);}}
      if(state.voiceReply===reply)state.voiceReply=null;
      await voiceSleep(250);
    }
  }catch(err){if(generation===voiceGeneration){await stopWebVoice();voiceStatus(err.name==='NotAllowedError'?'浏览器没有授予麦克风权限，可在地址栏开启；桌面语音仍可使用。':'这次语音暂停了：'+err.message,'error');}}
  finally{if(generation===voiceGeneration)$('btnWebVoice').disabled=false;}
}
$('btnWebVoice').onclick=startWebVoice;
$('btnVoiceInterrupt').onclick=()=>{
  if(!state.webVoiceActive)return;
  state.voiceReply?.cancel();
  if(state.streaming){state.stopRequested=true;post('/api/chat/stop',{request_id:state.requestId}).catch(e=>toast(e.message));}
  voiceStatus('好，换你说。当前一句收住后，我继续听。');
};
window.addEventListener('pagehide',()=>{
  voiceGeneration++;
  for(const controller of voiceRequests)controller.abort();voiceRequests.clear();
  state.voiceReply?.cancel();
  if(voiceStream)voiceStream.getTracks().forEach(t=>t.stop());
  if(voiceHeartbeat){clearInterval(voiceHeartbeat);voiceHeartbeat=null;}
  if(voiceContext){voiceContext.close().catch(()=>{});voiceContext=null;}
  if(state.streaming&&state.webVoiceActive)navigator.sendBeacon('/api/chat/stop',new Blob([JSON.stringify({request_id:state.requestId})],{type:'application/json'}));
  if(state.webVoiceActive)navigator.sendBeacon('/api/hub/voice-session',new Blob([JSON.stringify({active:false})],{type:'application/json'}));
  state.webVoiceActive=false;
});
