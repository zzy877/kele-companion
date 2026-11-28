'use strict';
(()=>{
 const pause=document.createElement('button');pause.type='button';pause.className='quiet-button';pause.id='btnVoicePauseInput';pause.hidden=true;
 document.getElementById('btnVoiceInterrupt').after(pause);
 function sync(){pause.hidden=!state.webVoiceActive;pause.textContent=state.voiceInputPaused?'继续听':'暂停收音';pause.setAttribute('aria-pressed',String(!!state.voiceInputPaused));}
 pause.onclick=()=>setVoiceInputPaused(!state.voiceInputPaused);
 addEventListener('kele:voice-status',sync);addEventListener('kele:input-paused',sync);
 const pacing=document.getElementById('voicePauseLength');if(pacing&&!pacing.querySelector('[value="1800"]'))pacing.add(new Option('给我多留一点停顿','1800'));
 // Suspend page audio players while either person speaks, then leave resuming to the user.
 addEventListener('kele:turn-start',()=>{if(state.webVoiceActive)for(const audio of document.querySelectorAll('audio'))if(!audio.paused)audio.pause();});
 sync();
})();
