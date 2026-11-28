'use strict';
(()=>{
 const tools=document.querySelector('.call-top-tools'),panel=document.getElementById('callSettingsPanel');if(!tools||!panel)return;
 const rate=document.createElement('label');rate.textContent='可乐的语速';
 const select=document.createElement('select');select.id='callSpeechRate';
 for(const [v,label]of [[.75,'慢一点'],[.9,'轻缓'],[1,'自然'],[1.1,'轻快'],[1.25,'快一点']])select.add(new Option(label,String(v)));
 rate.append(select);panel.insertBefore(rate,panel.children[2]);
 const syncRate=()=>{select.value=String(KeleCallPreferences.get().rate);if(speakingAudio)speakingAudio.playbackRate=KeleCallPreferences.get().rate;};
 select.onchange=()=>KeleCallPreferences.update({rate:Number(select.value)});addEventListener('kele:call-preferences',syncRate);syncRate();
 const finish=document.createElement('button');finish.type='button';finish.id='callFinishSentence';finish.textContent='我说完了';finish.title='立即结束当前这句录音，让可乐接话';
 const replay=document.createElement('button');replay.type='button';replay.id='callReplayReply';replay.textContent='重听上一轮';
 tools.prepend(finish,replay);let replaying=false;
 function sync(){finish.disabled=!state.webVoiceActive||state.voiceInputPaused||!['listening'].includes(state.voicePhase);replay.disabled=replaying||!state.webVoiceActive||state.streaming||!!state.voiceReply||!state.lastAssistant;}
 finish.onclick=()=>{if(!finish.disabled&&voiceRecorder?.state==='recording')voiceRecorder.stop();};
 replay.onclick=async()=>{
  if(replay.disabled)return;const paused=!!state.voiceInputPaused,generation=voiceGeneration,revision=voicePauseRevision;
  replaying=true;const queue=new VoiceReplyQueue(generation);state.voiceReplay=queue;
  setVoiceInputPaused(true,{internal:true});state.voiceReply=queue;sync();
  try{queue.feed(state.lastAssistant);await queue.finish();}
  catch(e){if(queue.current())voiceStatus('这次重听没有播放好，文字还在。','recovering');}
  finally{if(state.voiceReply===queue)state.voiceReply=null;if(state.voiceReplay===queue)state.voiceReplay=null;replaying=false;if(state.webVoiceActive&&generation===voiceGeneration&&revision===voicePauseRevision)setVoiceInputPaused(paused,{internal:true});sync();}
 };
 for(const event of ['kele:voice-status','kele:input-paused','kele:turn-end','kele:call-open','kele:call-close'])addEventListener(event,sync);
 // The queue is cleared just after its last status event; refresh once without polling.
 addEventListener('kele:speech-phrase',()=>setTimeout(sync,300));sync();
})();
