'use strict';
(()=>{
 const composer=document.querySelector('.composer'),messages=$('messages');if(!composer)return;
 let selected=null,references={};
 const pending=new Set(),known=new Set();let referenceTimer=null;
 function requestReference(id){
  id=String(id);if(!/^[1-9]\d*$/.test(id)||known.has(id)||pending.has(id))return;
  pending.add(id);if(referenceTimer===null)referenceTimer=setTimeout(fetchReferences,0);
 }
 async function fetchReferences(){
  referenceTimer=null;const ids=[...pending].slice(0,200);if(!ids.length)return;
  ids.forEach(id=>pending.delete(id));
  try{const data=await api('/api/chat/references?ids='+ids.join(','));Object.assign(references,data.references||{});ids.forEach(id=>known.add(id));
   for(const wrap of messages.querySelectorAll('[data-message-id]'))showReference(wrap,references[wrap.dataset.messageId]);
  }catch{}
  if(pending.size&&referenceTimer===null)referenceTimer=setTimeout(fetchReferences,0);
 }
 const strip=document.createElement('div');strip.className='chat-quote-compose';strip.id='chatQuoteCompose';strip.hidden=true;
 const label=document.createElement('span'),cancel=document.createElement('button');cancel.type='button';cancel.textContent='取消引用';strip.append(label,cancel);composer.before(strip);
 function quote(message){if(state.webVoiceActive){toast('先暂停语音聊天，再引用文字消息。');return;}selected={...message};label.textContent='回复'+(message.role==='user'?'自己':'可乐')+'：'+String(message.content).slice(0,100);strip.hidden=false;$('input').focus();}
 function clear(){selected=null;strip.hidden=true;label.textContent='';}cancel.onclick=clear;
 function showReference(wrap,ref){if(!ref||wrap.querySelector('.chat-reference'))return;const q=document.createElement('button');q.type='button';q.className='chat-reference';q.textContent=(ref.role==='user'?'你':'可乐')+'：'+String(ref.content).slice(0,160);q.title='查看被引用的消息';q.onclick=()=>{
  const target=[...messages.querySelectorAll('[data-message-id]')].find(e=>e.dataset.messageId===String(ref.id));
  if(target){target.scrollIntoView({block:'center',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});target.classList.add('chat-quoted-target');setTimeout(()=>target.classList.remove('chat-quoted-target'),2200);}
  else {const dialog=document.createElement('dialog');dialog.className='quoted-message-dialog';const title=document.createElement('h3'),text=document.createElement('p'),close=document.createElement('button');title.textContent='引用的原话 · '+(ref.role==='user'?'你':'可乐');text.textContent=ref.content;close.textContent='看完了';close.onclick=()=>dialog.close();dialog.append(title,text,close);dialog.addEventListener('close',()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();}
 };wrap.querySelector('.bubble')?.prepend(q);}
 function decorate(wrap,msg){
  if(msg.reply_reference){references[msg.id]=msg.reply_reference;known.add(String(msg.id));}
  showReference(wrap,references[msg.id]);requestReference(msg.id);
  if(wrap.querySelector('.quote-action'))return;const b=document.createElement('button');b.type='button';b.className='quote-action';b.textContent='引用';b.onclick=()=>quote(msg);
  // Existing message actions are attached just after this hook.
  queueMicrotask(()=>{if(wrap.isConnected)wrap.querySelector('.message-actions')?.append(b);});
 }
 addEventListener('kele:compose-sent',e=>{if(!e.detail.direct)clear();});
 addEventListener('kele:voice-status',()=>{if(state.webVoiceActive)clear();});
 const focus=document.createElement('button');focus.id='chatFocus';focus.type='button';focus.className='quiet-button';
 document.querySelector('.chat-heading-actions').prepend(focus);
 let focused=false;try{focused=localStorage.getItem('kele.chat.focus')==='true';}catch{}
 function apply(){document.body.classList.toggle('chat-focused',focused);focus.textContent=focused?'恢复布置':'专心聊天';focus.setAttribute('aria-pressed',String(focused));}
 focus.onclick=()=>{focused=!focused;apply();try{localStorage.setItem('kele.chat.focus',String(focused));}catch{}};apply();
 window.KeleChatComfort={quote,reference:()=>selected?{...selected}:null,decorate};
 api('/api/chat/references').then(data=>{Object.assign(references,data.references||{});for(const wrap of messages.querySelectorAll('[data-message-id]')){showReference(wrap,references[wrap.dataset.messageId]);requestReference(wrap.dataset.messageId);}}).catch(()=>{});
})();
