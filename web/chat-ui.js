'use strict';
(()=>{
 const icons={chat:'M21 11.5a8.5 8.5 0 0 1-8.5 8.5H4l-2 2V11.5A8.5 8.5 0 0 1 10.5 3h2A8.5 8.5 0 0 1 21 11.5Z M7 10h9M7 14h6',heart:'M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z',book:'M4 4h6a3 3 0 0 1 3 3v14a4 4 0 0 0-4-2H3V4ZM13 7a3 3 0 0 1 3-3h5v15h-5a4 4 0 0 0-3 2',calendar:'M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM8 14h2M14 14h2',settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM9 3h6l.5 3 2 1 2.5-1.5 3 5-2.5 1.5v2L23 15.5l-3 5-2.5-1.5-2 1L15 23H9l-.5-3-2-1L4 20.5l-3-5L3.5 14v-2L1 10.5l3-5L6.5 7l2-1Z',leaf:'M20 3C9 2 3 7 4 14c1 7 11 8 14 1 2-4 2-9 2-12ZM5 19l10-10',listen:'M4 13v-2a8 8 0 0 1 16 0v2M4 12H3v6h4v-6ZM20 12h1v6h-4v-6ZM17 18q0 4-5 4',spark:'m12 2 3 7 7 3-7 3-3 7-3-7-7-3 7-3Z',smile:'M21 12a9 9 0 1 0-18 0 9 9 0 0 0 18 0ZM8 14q4 5 8 0M8 9h.01M16 9h.01',refresh:'M20 7v5h-5M4 17v-5h5M5 7a8 8 0 0 1 13-2l2 2M4 17l2 2a8 8 0 0 0 13-2',pause:'M8 5v14M16 5v14',plus:'M12 5v14M5 12h14',send:'m21 3-7 18-4-7-7-4 18-7ZM10 14 21 3'};
 function icon(name){const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.classList.add('room-icon');const p=document.createElementNS(svg.namespaceURI,'path');p.setAttribute('d',icons[name]);svg.append(p);return svg;}
 for(const [id,name] of [['btnRefresh','refresh'],['btnPause','pause'],['btnSharePhoto','plus']]){const button=$(id);button.replaceChildren(icon(name));}
 const send=$('btnSend');send.replaceChildren(document.createTextNode('发送'),icon('send'));
 for(const [view,name] of [['viewChat','chat'],['viewTogether','heart'],['viewMemory','book'],['viewReminder','calendar'],['viewSetting','settings']]){const button=document.querySelector('.tab[data-view='+view+']');const label=document.createElement('span');label.textContent=button.textContent;button.replaceChildren(icon(name),label);}
 for(const [mode,name] of [['daily','leaf'],['listen','listen'],['ideas','spark'],['play','smile']]){const button=document.querySelector('[data-mode='+mode+']');button.prepend(icon(name));button.setAttribute('aria-pressed',String(button.classList.contains('selected')));}
 $('hubTheme').querySelector('[value=rose]').textContent='暖桃玫瑰';
 const fontKeys=['normal','large','larger'];
 function setFont(value){const key=fontKeys.includes(value)?value:'normal';document.body.dataset.chatFont=key;$('chatFont').value=key;try{localStorage.setItem('kele-chat-font',key);}catch(e){}requestAnimationFrame(scrollBottom);}
 let savedFont;try{savedFont=localStorage.getItem('kele-chat-font');}catch(e){}setFont(savedFont);
 $('chatFont').onchange=()=>setFont($('chatFont').value);
 function toggleLook(open){$('chatLookPanel').hidden=!open;$('btnChatLook').setAttribute('aria-expanded',String(open));if(open)$('chatTheme').focus();else $('btnChatLook').focus();}
 $('btnChatLook').onclick=()=>toggleLook($('chatLookPanel').hidden);$('btnChatLookClose').onclick=()=>toggleLook(false);
 $('chatLookPanel').addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();toggleLook(false);}});
 $('chatTheme').onchange=async()=>{const select=$('chatTheme');select.disabled=true;try{await chooseCompanionPreferences({theme:select.value});}catch(e){select.value=document.body.dataset.theme||'rose';toast(e.message,true);}finally{select.disabled=false;}};
 for(const [id,name,target] of [['btnChatStory','spark','creativePanel'],['btnChatShelf','book','bookshelfPanel']]){const button=$(id);button.prepend(icon(name));button.onclick=()=>{switchCompanionView('viewTogether');requestAnimationFrame(()=>$(target)?.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'}));};}
 $('btnChatTogether').onclick=()=>{switchCompanionView('viewTogether');refreshCompanion();};$('btnChatArchive').onclick=()=>{$('btnOpenArchive').click();};
 const draftKey='kele-chat-draft-v1',input=$('input');
 function readDraft(){try{const item=JSON.parse(localStorage.getItem(draftKey)||'null');return item&&typeof item.text==='string'?item.text:'';}catch(e){return '';}}
 function saveDraft(text){try{localStorage.setItem(draftKey,JSON.stringify({text,updated_at:new Date().toISOString()}));}catch(e){}}
 function restoreDraft(){const text=readDraft();if(text&&!input.value){input.value=text;input.style.height='auto';input.style.height=Math.min(input.scrollHeight,140)+'px';}}
 restoreDraft();input.addEventListener('input',()=>saveDraft(input.value));
 window.addEventListener('kele:compose-sent',e=>{if(!e.detail?.voice&&!e.detail?.direct)saveDraft('');});
 window.addEventListener('pagehide',()=>{if(!state.webVoiceActive)saveDraft(input.value);});
 document.querySelectorAll('[data-starter]').forEach(button=>button.onclick=()=>{if(input.value.trim()){toast('输入框里还有你的话，先留着它。');input.focus();return;}input.value=button.dataset.starter;input.dispatchEvent(new Event('input'));input.focus();});
 const messages=$('messages'),latest=$('btnLatestMessage');
 messages.addEventListener('scroll',()=>{state.readingHistory=messages.scrollHeight-messages.clientHeight-messages.scrollTop>80;latest.hidden=!state.readingHistory;},{passive:true});
 latest.onclick=()=>{state.readingHistory=false;scrollBottom(true);latest.hidden=true;};
 function placeLatest(){const pane=messages.closest('.conversation-pane').getBoundingClientRect(),box=messages.getBoundingClientRect();latest.style.bottom=Math.max(8,pane.bottom-box.bottom+12)+'px';}
 const layoutObserver=new ResizeObserver(placeLatest);layoutObserver.observe(messages);layoutObserver.observe(messages.closest('.conversation-pane'));placeLatest();
 if(window.visualViewport){const resize=()=>document.documentElement.style.setProperty('--app-height',window.visualViewport.height+'px');window.visualViewport.addEventListener('resize',resize,{passive:true});resize();}
 function syncAppearance(){
  const theme=document.body.dataset.theme||'rose';$('chatTheme').value=theme;
  document.querySelector('meta[name=theme-color]').content=({rose:'#fffcf9',day:'#fffdf8',night:'#242e39'})[theme]||'#f8efe7';
  const mode=document.querySelector('.mode-chip.selected')?.dataset.mode||'daily';
  const descriptions={daily:['自然地聊聊','今天的碎碎念，突然想到的小事，都可以。'],listen:['先听你说说','不急着给答案。想从哪里说起，就从哪里开始。'],ideas:['一起想想办法','把乱糟糟的想法，慢慢理成下一小步。'],play:['轻轻松松一会','接个故事，猜个小谜题，或者随意聊聊。']};
  $('chatModeTitle').textContent=descriptions[mode][0];$('chatModeDescription').textContent=descriptions[mode][1];
  document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
 }
 new MutationObserver(syncAppearance).observe(document.body,{attributes:true,attributeFilter:['data-theme']});
 new MutationObserver(syncAppearance).observe($('chatModes'),{subtree:true,attributes:true,attributeFilter:['class']});
 new MutationObserver(()=>{document.body.dataset.voiceActive=String(state.webVoiceActive===true);if(!state.webVoiceActive)restoreDraft();}).observe($('btnWebVoice'),{childList:true,subtree:true});
 syncAppearance();
 document.querySelectorAll('.tab').forEach(button=>button.addEventListener('click',()=>requestAnimationFrame(()=>{document.querySelectorAll('.tab').forEach(b=>b.setAttribute('aria-current',b.classList.contains('active')?'page':'false'));})));
})();
