'use strict';

const MEM_TYPE_LABEL = {
  profile: '资料', preference: '喜好', event: '经历过',
  commitment: '约定', emotion: '情绪', temporary: '近期状态', fact: '事实',
};

const state = {
  stage: '熟悉',
  personaName: '可乐',
  streaming: false,
  liveBubble: null,
  liveText: '',
  notifiedReady: false,
};

const $ = (id) => document.getElementById(id);

/* ---------------- 基础工具 ---------------- */
async function api(path, options = {}) {
  const res = await fetch(path, options);
  const ctype = res.headers.get('content-type') || '';
  if (!ctype.includes('application/json')) {
    const text = await res.text();
    throw new Error(text.slice(0, 300) || ('HTTP ' + res.status));
  }
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}

const post = (path, body) => api(path, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}),
});

let toastTimer = null;
function toast(msg, isError) {
  const el = $('toast');
  el.textContent = msg;
  el.className = 'toast' + (isError ? ' err' : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
}

function showBanner(text, isError) {
  const el = $('banner');
  if (!text) { el.hidden = true; return; }
  el.textContent = text;
  el.className = 'banner' + (isError ? ' err' : '');
  el.hidden = false;
}

function hhmm(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return '';
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  return sameDay ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}

function scrollBottom(force = false) {
  if (force !== true && state.readingHistory) return;
  const box = $('messages');
  box.scrollTop = box.scrollHeight;
}

/* ---------------- 聊天 ---------------- */
function addSysNote(text, level) {
  const el = document.createElement('div');
  el.className = 'sys-note' + (level ? ' ' + level : '');
  el.textContent = text;
  $('messages').appendChild(el);
  scrollBottom();
  return el;
}

function memoryDetails(list) {
  if (!list || !list.length) return null;
  const details = document.createElement('details');
  details.className = 'mem-note';
  const summary = document.createElement('summary');
  summary.textContent = `用到了 ${list.length} 条记忆`;
  details.appendChild(summary);
  const ul = document.createElement('ul');
  for (const mem of list) {
    const li = document.createElement('li');
    const tag = MEM_TYPE_LABEL[mem.type] || mem.type;
    li.textContent = `[${tag}] ${mem.content}`;
    ul.appendChild(li);
  }
  details.appendChild(ul);
  return details;
}

function addMessage(msg, opts = {}) {
  const wrap = document.createElement('div');
  wrap.className = 'msg ' + (msg.role === 'user' ? 'me' : 'her');
  if (msg.id) wrap.dataset.messageId = msg.id;
  if (msg.source === 'proactive') wrap.classList.add('proactive');

  if (msg.role !== 'user') {
    const portrait = document.createElement('span');
    portrait.className = 'message-portrait';
    portrait.setAttribute('aria-hidden', 'true');
    portrait.textContent = (state.personaName || '可乐').slice(0, 1);
    wrap.appendChild(portrait);
  }

  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  if (msg.source === 'proactive') {
    const tag = document.createElement('div');
    tag.className = 'tag';
    tag.textContent = '她主动找你';
    bubble.appendChild(tag);
  }
  const text = document.createElement('div');
  text.textContent = msg.role === 'assistant' ? cleanReplyMetadata(msg.content) : (msg.content || '');
  bubble.appendChild(text);

  if (opts.usedMemory && opts.usedMemory.length) {
    const details = memoryDetails(opts.usedMemory);
    if (details) bubble.appendChild(details);
  }

  const time = document.createElement('div');
  time.className = 'time';
  time.textContent = hhmm(msg.created_at);

  wrap.appendChild(bubble);
  wrap.appendChild(time);
  $('messages').appendChild(wrap);
  if (typeof decorateMessage === 'function' && msg.id) decorateMessage(wrap,msg);
  scrollBottom();
  return { wrap, text, time };
}

function cleanReplyMetadata(text) {
  return (text || '').replace(/[（(]\s*(?:消息时间|回复时间|总耗时)\s*[:：]?[^）)\n]{0,180}[）)]\s*/g, '');
}

async function loadHistory() {
  const data = await api('/api/history?limit=200');
  state.stage = data.stage;
  $('messages').innerHTML = '';
  if (!data.messages.length) {
    addSysNote('还没有聊天记录。说句「你好」开始吧。');
  }
  for (const msg of data.messages) {
    addMessage(msg, { usedMemory: msg.used_memory });
  }
}

async function send(directText) {
  const input = $('input');
  const direct=typeof directText==='string';
  const documentAttachment = direct ? null : window.KeleDocument?.current();
  const text = (direct?directText:input.value).trim() || (!direct&&documentAttachment ? '请总结这个文件，概括核心内容、关键结论和需要注意的地方。' : !direct&&state.pendingPhoto ? '看看我分享的这张图片，和我聊聊吧。' : '');
  if (!text || state.streaming) return;
  const replyReference=direct?null:window.KeleChatComfort?.reference();

  state.readingHistory = false;

  if(!direct){input.value = '';input.style.height = 'auto';}
  window.dispatchEvent(new CustomEvent('kele:compose-sent', {detail: {voice: !!state.webVoiceActive,direct}}));
  state.streaming = true;
  state.stopRequested = false;
  state.lastSendSucceeded = false;
  state.lastAssistant = '';
  state.requestId = crypto.randomUUID();
  window.dispatchEvent(new CustomEvent('kele:turn-start',{detail:{text,requestId:state.requestId,voice:!!state.webVoiceActive}}));
  const photo = direct?null:state.pendingPhoto;
  if(!direct){state.pendingPhoto = null;if (typeof clearPhotoPreview === 'function') clearPhotoPreview();}
  $('btnSend').disabled = true;
  $('btnSend').hidden = true;
  $('btnStopReply').hidden = false;
  $('btnStopReply').textContent = '停止';
  $('typing').hidden = false;

  state.pendingUserWrap = addMessage({ role: 'user', content: text, created_at: new Date().toISOString() }).wrap;
  if (photo && typeof showMessagePhoto === 'function') showMessagePhoto(state.pendingUserWrap,photo.id);

  state.liveBubble = null;
  state.liveText = '';

  const requestController=new AbortController();
  let idleTimer=setTimeout(()=>requestController.abort(),60000);
  try {
    const res = await fetch('/api/chat/stream', {
      method: 'POST',
      signal:requestController.signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, reply_to:replyReference?.id, request_id:state.requestId, photo_id:photo?.id, voice_mode:!!state.webVoiceActive,
        call_active:!!window.KeleCall?.active, call_frame:window.KeleCall?.active&&!photo?window.KeleCall.frame():null,
        attachment:documentAttachment }),
    });
    if (!res.ok || !res.body) {
      let detail = 'HTTP ' + res.status;
      try { const j = await res.json(); detail = j.error || detail; } catch (e) { /* ignore */ }
      throw new Error(detail);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let completed = false;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      clearTimeout(idleTimer);idleTimer=setTimeout(()=>requestController.abort(),45000);
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split('\n\n');
      buffer = parts.pop();
      for (const part of parts) {
        const line = part.split('\n').find((l) => l.startsWith('data:'));
        if (!line) continue;
        let event;
        try { event = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
        if (event.type === 'error') throw new Error(event.message || '这次回复没有完成');
        handleStreamEvent(event);
        if (event.type === 'done') {
          if (['empty','failed','interrupted'].includes(event.reply_status)) throw new Error('这次没有收到完整回复，已经保留原话和收到的内容');
          completed = true;
        }
      }
    }
    if (!completed && !state.stopRequested) throw new Error('连接中断，这句话的回复还没完成');
    state.lastSendSucceeded = completed || state.stopRequested;
  } catch (err) {
    state.voiceReply?.cancel();
    if(err.name==='AbortError'){
      post('/api/chat/stop',{request_id:state.requestId}).catch(()=>{});
      err=new Error('连接等待超时；已经收到的内容和原话都保留了，可以找回后再试');
    }
    const note = addSysNote('这次没有聊完：' + err.message, 'err');
    const recover = document.createElement('button');
    recover.type = 'button';recover.className = 'recover-message';recover.textContent = '找回这句话';
    recover.onclick = () => {
      input.value = input.value ? input.value + '\n' + text : text;
      if(replyReference)window.KeleChatComfort?.quote(replyReference);
      if (photo && !state.pendingPhoto) {
        state.pendingPhoto = photo;
        if (typeof renderPendingPhoto === 'function') renderPendingPhoto(photo);
      }
      input.dispatchEvent(new Event('input'));input.focus();
      recover.disabled = true;recover.textContent = '已放回输入框';
      toast('已找回原话，确认后再发送；聊天记录中的原话仍保留');
    };
    note.append(document.createTextNode(' '),recover);
  } finally {
    clearTimeout(idleTimer);
    state.streaming = false;
    window.dispatchEvent(new CustomEvent('kele:turn-end',{detail:{text:state.lastAssistant,requestId:state.requestId,ok:state.lastSendSucceeded===true}}));
    window.KeleDocument?.finish(state.lastSendSucceeded===true);
    $('btnSend').disabled = false;
    $('btnSend').hidden = false;
    $('btnStopReply').hidden = true;
    $('typing').hidden = true;
    state.liveBubble = null;
    if(!window.KeleCall?.active&&!state.webVoiceActive)input.focus();
    requestAnimationFrame(() => scrollBottom());
    if (typeof refreshCompanion === 'function') refreshCompanion();
  }
}

function handleStreamEvent(event) {
  switch (event.type) {
    case 'user_saved':
      if (state.stopRequested) post('/api/chat/stop',{request_id:state.requestId}).catch(()=>{});
      if (state.pendingUserWrap && event.message && typeof decorateMessage === 'function') decorateMessage(state.pendingUserWrap,event.message);
      break;
    case 'memory_saved': {
      const lines = event.memories
        .map((m) => `已记住（${MEM_TYPE_LABEL[m.type] || m.type}）：${m.content}`)
        .join('\n');
      if (lines) addSysNote(lines);
      break;
    }
    case 'recall':
      if (event.stage) { state.stage = event.stage; updateTop(); }
      break;
    case 'emotion': {
      // 心情变化：只在有明显起伏时提示，避免每轮都刷屏
      if (event.reason) {
        const mood = Number(event.mood) || 0;
        addSysNote(`💗 ${event.reason}（心情 ${mood >= 0 ? '+' : ''}${mood.toFixed(2)}）`).classList.add('emotion-detail');
      }
      break;
    }
    case 'delta': {
      if(state.webVoiceActive && state.voiceReply)state.voiceReply.feed(event.text);
      if (!state.liveBubble) {
        const created = addMessage({ role: 'assistant', content: '', created_at: new Date().toISOString() });
        state.liveBubble = created.text;
        state.liveWrap = created.wrap;
        state.liveTime = created.time;
      }
      state.liveText += event.text;
      state.liveBubble.textContent = state.liveText;
      scrollBottom();
      break;
    }
    case 'ack':
      addSysNote(event.text);
      break;
    case 'notice':
      addSysNote(event.message, event.level === 'warn' ? 'warn' : '');
      window.dispatchEvent(new CustomEvent('kele:reply-notice',{detail:{text:event.message,level:event.level}}));
      break;
    case 'done': {
      state.lastAssistant = event.message?.content || state.liveText;
      if (state.liveBubble) {
        state.liveBubble.textContent = cleanReplyMetadata((event.message && event.message.content) || state.liveText);
        if (state.liveTime && event.message) state.liveTime.textContent = hhmm(event.message.created_at);
        if (event.message && state.liveWrap && typeof decorateMessage === 'function') decorateMessage(state.liveWrap,event.message);
        if (event.used_memory && event.used_memory.length && state.liveWrap) {
          const details = memoryDetails(event.used_memory);
          if (details && !state.liveWrap.querySelector('.mem-note')) {
            state.liveWrap.querySelector('.bubble').appendChild(details);
          }
        }
      } else if (event.message) {
        addMessage(event.message, { usedMemory: event.used_memory });
      }
      state.liveBubble = null;
      state.liveText = '';
      break;
    }
    case 'error':
      addSysNote('出错：' + event.message, 'err');
      break;
    default:
      break;
  }
}

/* ---------------- SSE：主动消息 ---------------- */
function connectStream() {
  const es = new EventSource('/api/stream');
  es.onmessage = (ev) => {
    let data;
    try { data = JSON.parse(ev.data); } catch (e) { return; }
    if (data.type === 'mobile_sync') {
      if (!state.streaming) loadHistory().catch(() => {});
      else window.addEventListener('kele:turn-end', () => loadHistory().catch(() => {}), {once:true});
    }
    if (data.type === 'entertainment') refreshProactiveHint();
    if (data.type === 'computer_observation') refreshComputerObservation();
    if (data.type === 'kele_life' || data.type === 'kele_video') { refreshLife(); refreshCompanion(); }
    if (data.type === 'hub_focus') { toast('这段专注完成啦，休息一下。'); refreshCompanion(); }
    if (data.type === 'proactive_voice') {
      if (data.ok) addSysNote('🔊 她刚才是说出来的');
      else if (data.skipped) addSysNote('正在语音聊天，这条主动消息仅显示文字');
    }
    if (data.type === 'memory_updated') {
      loadStatus();
      if (document.querySelector('.tab.active')?.dataset.view === 'viewMemory') loadMemories();
    }
    if (data.type === 'proactive' && data.message) {
      addMessage(data.message);
      // 通知标题用她当前的名字，改名后不该还弹旧名字
      notify(state.personaName, data.text);
      // 出声由本机服务端负责（网页端不播音频，避免同一句话两个音源）
      if (data.voice_on_proactive) {
        addSysNote('已安排本机朗读');
      }
      if (document.querySelector('.tab.active').dataset.view !== 'viewChat') {
        toast('她主动发来一条消息');
      }
      refreshProactiveHint();
    }
  };
  es.onerror = () => {
    showBanner('与本地服务的推送连接已断开，正在重连…', true);
    setTimeout(() => { es.close(); connectStream(); }, 4000);
  };
  es.onopen = () => showBanner('');
}

function notify(title, body) {
  if (!state.notifiedReady || !('Notification' in window)) return;
  if (Notification.permission !== 'granted') return;
  try {
    new Notification(title, { body: (body || '').slice(0, 120) });
  } catch (e) { /* 某些环境不支持 */ }
}

/* ---------------- 顶栏与状态 ---------------- */
function updateTop() {
  const stage = state.stage || '熟悉';
  $('topStage').textContent = stage;
}

async function loadStatus() {
  const data = await api('/api/status');
  state.stage = data.stage;
  state.personaName = data.persona.name || '可乐';
  $('topName').textContent = state.personaName;
  $('avatar').textContent = state.personaName.slice(0, 1);
  document.title = state.personaName + ' · 我们的小日常';
  updateTop();

  const stats = data.stats;
  const parts = [`一起相处 ${stats.days_together || 1} 天`, `记得 ${stats.memories} 件事`];
  $('topSub').textContent = parts.join(' · ');

  if (!data.llm.available) {
    showBanner('当前是离线模式：在「设置 → 模型连接」里填 base_url 和 api_key，就能用真正的模型对话了。');
  } else if (data.llm.last_error) {
    showBanner('上次模型调用失败：' + data.llm.last_error, true);
  } else {
    showBanner('');
  }

  $('btnPause').classList.toggle('on', !!data.proactive.paused);
  $('statusBox').textContent = JSON.stringify({
    persona: data.persona.name,
    stage: data.stage,
    stage_style: data.stage_style,
    llm: data.llm,
    stats: data.stats,
    proactive: {
      enabled: data.proactive.enabled,
      paused: data.proactive.paused,
      quiet_now: data.proactive.quiet_now,
      count_today: data.proactive.count_today,
      daily_limit: data.proactive.daily_limit,
      last_user_ago: data.proactive.last_user_ago,
      triggers_now: data.proactive.triggers_now,
      last_result: data.proactive.last_result,
    },
    server_time: data.server_time,
  }, null, 2);

  fillSettings(data.config, data);
  return data;
}

/* ---------------- 记忆面板 ---------------- */
async function loadMemories() {
  const type = $('memTypeFilter').value;
  const expired = $('memShowExpired').checked ? '1' : '0';
  const data = await api(`/api/memories?type=${encodeURIComponent(type)}&include_expired=${expired}`);
  const list = $('memoryList');
  list.innerHTML = '';
  $('memoryCount').textContent = `共 ${data.memories.length} 条`;

  if (!data.memories.length) {
    list.innerHTML = '<div class="empty">还没有记忆。多聊几句，或者在上面手动加一条。</div>';
    return;
  }

  for (const mem of data.memories) {
    const item = document.createElement('div');
    item.className = 'item';

    const line1 = document.createElement('div');
    line1.className = 'line1';
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = MEM_TYPE_LABEL[mem.type] || mem.type;
    line1.appendChild(pill);

    const imp = document.createElement('span');
    imp.className = 'pill dim';
    imp.textContent = '重要度 ' + Number(mem.importance).toFixed(2);
    line1.appendChild(imp);

    if (mem.pinned) {
      const pin = document.createElement('span');
      pin.className = 'pill ok';
      pin.textContent = '置顶';
      line1.appendChild(pin);
    }
    if (mem.expires_at) {
      const exp = document.createElement('span');
      const expired = new Date(mem.expires_at) < new Date();
      exp.className = 'pill ' + (expired ? 'warn' : 'dim');
      exp.textContent = (expired ? '已过期 ' : '有效期至 ') + (mem.expires_at_local || '');
      line1.appendChild(exp);
    }

    const acts = document.createElement('div');
    acts.className = 'acts';
    const pinBtn = document.createElement('button');
    pinBtn.className = 'mini';
    pinBtn.textContent = mem.pinned ? '取消置顶' : '置顶';
    pinBtn.onclick = async () => {
      await post(`/api/memories/${mem.id}`, { pinned: !mem.pinned });
      loadMemories();
    };
    const delBtn = document.createElement('button');
    delBtn.className = 'mini danger';
    delBtn.textContent = '删除';
    delBtn.onclick = async () => {
      if (!confirm('删除这条记忆？她会立刻忘掉这件事。')) return;
      await api(`/api/memories/${mem.id}`, { method: 'DELETE' });
      toast('已删除');
      loadMemories();
      loadStatus();
    };
    acts.appendChild(pinBtn);
    acts.appendChild(delBtn);
    line1.appendChild(acts);

    const content = document.createElement('div');
    content.className = 'content';
    content.textContent = mem.content;

    const meta = document.createElement('div');
    meta.className = 'meta';
    const bits = [`来源 ${mem.source}`, `记录于 ${mem.created_at_local || ''}`];
    const statusLabel = { planned: '计划，尚未确认完成', not_done: '未做或已取消', happened: '已发生' };
    if (statusLabel[mem.event_status]) bits.push(statusLabel[mem.event_status]);
    if (mem.use_count) bits.push(`被引用 ${mem.use_count} 次`);
    meta.textContent = bits.join(' · ');

    item.appendChild(line1);
    item.appendChild(content);
    item.appendChild(meta);
    if (mem.evidence) {
      const evidence = document.createElement('div');
      evidence.className = 'meta';
      evidence.textContent = '你当时说：“' + mem.evidence + '”';
      item.appendChild(evidence);
    }
    list.appendChild(item);
  }
}

/* ---------------- 提醒面板 ---------------- */
async function loadReminders() {
  const data = await api('/api/reminders');
  const list = $('reminderList');
  list.innerHTML = '';
  if (!data.reminders.length) {
    list.innerHTML = '<div class="empty">还没有约定。比如「明天 8:00 交实验报告」。</div>';
    return;
  }
  for (const rem of data.reminders) {
    const item = document.createElement('div');
    item.className = 'item';

    const line1 = document.createElement('div');
    line1.className = 'line1';
    const title = document.createElement('strong');
    title.textContent = rem.title;
    line1.appendChild(title);

    const timePill = document.createElement('span');
    timePill.className = 'pill ' + (rem.acknowledged ? 'ok' : rem.overdue ? 'warn' : 'dim');
    timePill.textContent = rem.acknowledged ? '已完成' : (rem.overdue ? '已过期' : rem.due_at_local);
    line1.appendChild(timePill);

    const acts = document.createElement('div');
    acts.className = 'acts';
    if (!rem.acknowledged) {
      const ack = document.createElement('button');
      ack.className = 'mini';
      ack.textContent = '完成';
      ack.onclick = async () => {
        await post(`/api/reminders/${rem.id}/ack`, {});
        loadReminders();
      };
      acts.appendChild(ack);
    }
    const del = document.createElement('button');
    del.className = 'mini danger';
    del.textContent = '删除';
    del.onclick = async () => {
      await api(`/api/reminders/${rem.id}`, { method: 'DELETE' });
      loadReminders();
    };
    acts.appendChild(del);
    line1.appendChild(acts);

    item.appendChild(line1);
    if (rem.detail) {
      const detail = document.createElement('div');
      detail.className = 'content';
      detail.textContent = rem.detail;
      item.appendChild(detail);
    }
    list.appendChild(item);
  }
}

/* ---------------- 设置 ---------------- */
function fillSettings(config, status) {
  $('cfgBaseUrl').value = config.llm.base_url || '';
  // 接口只会返回占位符，这里显示成提示，真正的密钥留在服务端
  const keyConfigured = !!config.llm.api_key;
  $('cfgApiKey').value = '';
  $('cfgApiKey').dataset.dirty = '0';
  $('cfgApiKey').placeholder = keyConfigured
    ? '已保存（长度 ' + (config.llm.key_length || '?') + '）· 留空则不改动，想换才填写'
    : 'sk-...（留空则为离线模式）';
  $('cfgModel').value = config.llm.model || '';
  $('cfgTemp').value = config.llm.temperature;
  $('cfgTempVal').textContent = Number(config.llm.temperature).toFixed(2);
  $('cfgMaxTokens').value = config.llm.max_tokens;
  $('llmHint').textContent = status.llm.available
    ? `已连接配置：${status.llm.model} @ ${status.llm.base_url}`
    : '未配置 api_key，当前为离线模式。';

  $('cfgName').value = config.persona.name || '';
  $('cfgCallName').value = config.persona.user_call_name || '';
  $('cfgTraits').value = (config.persona.traits || []).join('，');
  $('cfgCatch').value = (config.persona.catchphrases || []).join('，');
  $('cfgExtra').value = config.persona.extra_prompt || '';
  $('cfgStage').value = (config.persona && config.persona.stage_override) || 'auto';

  $('cfgProactiveOn').checked = !!config.proactive.enabled;
  $('cfgQuietStart').value = (config.proactive.quiet_hours || [23, 8])[0];
  $('cfgQuietEnd').value = (config.proactive.quiet_hours || [23, 8])[1];
  $('cfgDailyLimit').value = config.proactive.daily_limit;
  $('cfgMaxPerHour').value = config.proactive.max_per_hour ?? 2;
  $('cfgMinGap').value = config.proactive.min_gap_minutes ?? 70;
  $('cfgReengage').value = config.proactive.reengage_hours ?? 2.5;
  $('cfgInactivity').value = config.proactive.inactivity_hours;
  $('cfgLead').value = config.proactive.reminder_lead_minutes;
  $('cfgMorning').checked = !!config.proactive.morning_greeting;
  $('cfgEvening').checked = !!config.proactive.evening_greeting;
  $('cfgMealtime').checked = config.proactive.mealtime_checkin !== false;
  $('cfgWindingDown').checked = config.proactive.winding_down !== false;
  $('cfgFollowup').checked = config.proactive.followup_enabled !== false;
  $('cfgRandom').checked = !!config.proactive.random_enabled;
  $('cfgVoiceOnProactive').checked = config.proactive.voice_on_proactive !== false;
  $('cfgEntertainment').checked = config.proactive.entertainment_enabled !== false;
  $('cfgEntertainmentInterval').value = config.proactive.entertainment_interval_minutes ?? 20;
  $('cfgEntertainmentIdle').value = config.proactive.entertainment_idle_minutes ?? 10;
  $('cfgComputer').checked = !!config.computer?.enabled;
  $('cfgAutonomousApps').checked = !!config.computer?.autonomous_apps;
  $('cfgObserveWindows').checked = !!config.computer?.observe_windows;
  $('cfgControlEntertainment').checked = !!config.computer?.control_entertainment;
  $('cfgAutonomousContent').checked = !!config.computer?.autonomous_content;
  $('cfgEntertainmentTopics').value = (config.computer?.entertainment_topics || []).join('，');
  refreshComputerObservation();
  api('/api/computer/apps').then(data => {
    $('computerApps').replaceChildren();
    for (const app of data.apps || []) {
      const option = document.createElement('option');
      option.value = app.name; option.textContent = app.name;
      $('computerApps').appendChild(option);
    }
  }).catch(() => {});
  $('cfgWebhook').value = config.proactive.webhook_url || '';

  $('cfgAutoExtract').checked = !!config.memory.auto_extract;
  $('cfgLlmExtract').checked = !!config.memory.use_llm_extract;
  $('cfgShowMemUsed').checked = !!(config.ui && config.ui.show_memory_used);
}

async function refreshComputerObservation() {
  try {
    const data = await api('/api/computer/observation');
    const hint = $('computerObservationHint');
    hint.replaceChildren();
    if (!data.last) { hint.textContent = '还没有读取过娱乐界面。'; return; }
    const item = data.last;
    hint.textContent = `最近实际读取：${item.app || ''} · ${item.title || ''}（${item.created_at || ''}）`;
    for (const [index, result] of (item.results || []).slice(0, 8).entries()) {
      const button = document.createElement('button');
      button.className = 'btn'; button.textContent = `${index+1}. ${result.title}`;
      button.onclick = async () => {
        button.disabled = true;
        try {
          await post('/api/computer/action', {action:'open_result',app:item.app,index:index+1});
          await refreshComputerObservation();
        } catch(e) { toast(e.message,true); }
        finally { button.disabled = false; }
      };
      hint.appendChild(document.createElement('br')); hint.appendChild(button);
    }
  } catch(e) { /* 服务重连后刷新 */ }
}

async function refreshProactiveHint() {
  try {
    const p = await api('/api/proactive');
    const bits = [];
    bits.push(p.paused ? '已暂停' : (p.enabled ? '运行中' : '已关闭'));
    bits.push(p.quiet_now ? '当前处于安静时段' : '当前可打扰');
    bits.push(`今日已发 ${p.count_today}/${p.daily_limit}`);
    if (p.last_user_ago) bits.push(`上次互动 ${p.last_user_ago}`);
    if (p.last_entertainment) bits.push(`最近活动：${p.last_entertainment.title || '已完成'}`);
    if (p.triggers_now && p.triggers_now.length) {
      bits.push('命中：' + p.triggers_now.map((t) => t.detail || t.reason).join('；'));
    }
    $('proactiveHint').textContent = bits.join(' · ');
    const activity = $('entertainmentHint');
    activity.replaceChildren();
    if (p.last_entertainment) {
      const a = p.last_entertainment;
      activity.append(document.createTextNode((a.summary || a.title) + ' '));
      for (const [file, label] of [[a.filename, '查看活动记录'], [a.artwork, '查看作品']]) {
        if (!file) continue;
        const link = document.createElement('a');
        link.href = '/api/entertainment/artifact/' + encodeURIComponent(file);
        link.target = '_blank'; link.rel = 'noopener'; link.textContent = label;
        activity.append(link, document.createTextNode(' '));
      }
    }
  } catch (err) {
    $('proactiveHint').textContent = '读取主动联系状态失败：' + err.message;
  }
}

/* ---------------- 事件绑定 ---------------- */
function bind() {
  // 视图切换
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll('.tab').forEach((t) => t.classList.remove('active'));
      document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
      tab.classList.add('active');
      $(tab.dataset.view).classList.add('active');
      const view = tab.dataset.view;
      if (view === 'viewMemory') loadMemories();
      if (view === 'viewReminder') loadReminders();
      if (view === 'viewSetting') { loadStatus().then(refreshProactiveHint); }
      if (view === 'viewChat') { scrollBottom(); $('input').focus(); }
    };
  });

  // 输入框
  const input = $('input');
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 140) + 'px';
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send();
    }
  });
  $('composer').addEventListener('submit', (e) => { e.preventDefault(); send(); });

  // 顶栏
  $('btnRefresh').onclick = async () => {
    await loadStatus();
    await loadHistory();
    toast('已刷新');
  };
  $('btnPause').onclick = async () => {
    const p = await api('/api/proactive');
    const res = await post('/api/proactive/pause', { paused: !p.paused });
    $('btnPause').classList.toggle('on', res.paused);
    toast(res.paused ? '已暂停她主动找你' : '已恢复主动联系');
    refreshProactiveHint();
  };

  // 记忆
  $('memTypeFilter').onchange = loadMemories;
  $('memShowExpired').onchange = loadMemories;
  $('memAdd').onclick = async () => {
    const content = $('memNewContent').value.trim();
    if (!content) return toast('先写点内容', true);
    try {
      await post('/api/memories', { content, type: $('memNewType').value, importance: 0.8 });
      $('memNewContent').value = '';
      toast('已添加');
      loadMemories();
      loadStatus();
    } catch (err) { toast(err.message, true); }
  };

  // 提醒
  $('remAdd').onclick = async () => {
    const title = $('remTitle').value.trim();
    const due = $('remDue').value.trim();
    if (!title || !due) return toast('标题和时间都要填', true);
    try {
      await post('/api/reminders', { title, due_at: due, detail: $('remDetail').value.trim() });
      $('remTitle').value = ''; $('remDue').value = ''; $('remDetail').value = '';
      toast('已记下');
      loadReminders();
    } catch (err) { toast(err.message, true); }
  };

  // 设置：模型
  $('cfgTemp').oninput = () => { $('cfgTempVal').textContent = Number($('cfgTemp').value).toFixed(2); };
  const saveLlmFields = () => {
    const patch = {
      base_url: $('cfgBaseUrl').value.trim(),
      model: $('cfgModel').value.trim(),
    };
    // 密钥只在真的改了才提交，避免把占位符写回去覆盖掉已保存的 key
    const keyInput = $('cfgApiKey').value.trim();
    const dirty = $('cfgApiKey').dataset.dirty === '1';
    if (keyInput === '' && dirty) patch.api_key = '';
    else if (keyInput && dirty) patch.api_key = keyInput;
    return post('/api/settings', { config: { llm: patch } });
  };
  $('cfgApiKey').addEventListener('input', () => { $('cfgApiKey').dataset.dirty = '1'; });
  $('btnListModels').onclick = async () => {
    const box = $('llmModels');
    $('btnListModels').disabled = true;
    box.hidden = false;
    box.textContent = '正在拉取模型清单…';
    try {
      await saveLlmFields();
      const res = await post('/api/llm/models', {});
      if (!res.ok) {
        box.textContent = '拉取失败：' + res.message;
      } else {
        box.textContent = `这个接口支持 ${res.count} 个模型，把想用的名字填到上面的「模型名」里：` +
          res.models.slice(0, 40).join('、') + (res.count > 40 ? ' …' : '');
      }
    } catch (err) {
      box.textContent = '拉取失败：' + err.message;
    } finally {
      $('btnListModels').disabled = false;
    }
  };
  $('btnSaveLlm').onclick = async () => {
    const patch = {
      base_url: $('cfgBaseUrl').value.trim(),
      model: $('cfgModel').value.trim(),
      temperature: Number($('cfgTemp').value),
      max_tokens: Number($('cfgMaxTokens').value),
    };
    if ($('cfgApiKey').dataset.dirty === '1') patch.api_key = $('cfgApiKey').value.trim();
    try {
      await post('/api/settings', { config: { llm: patch } });
      $('cfgApiKey').dataset.dirty = '0';
      toast('已保存');
      await loadStatus();
    } catch (err) { toast(err.message, true); }
  };
  $('btnTestLlm').onclick = async () => {
    $('btnTestLlm').disabled = true;
    $('llmHint').textContent = '正在测试…';
    try {
      await saveLlmFields();
      $('cfgApiKey').dataset.dirty = '0';
      const res = await post('/api/llm/test', {});
      $('llmHint').textContent = res.message;
      toast(res.ok ? '模型连通正常' : '连接失败，看下面的提示', !res.ok);
    } catch (err) {
      $('llmHint').textContent = err.message;
    } finally {
      $('btnTestLlm').disabled = false;
      loadStatus();
    }
  };

  // 设置：人格
  $('btnSavePersona').onclick = async () => {
    const splitList = (v) => v.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
    try {
      await post('/api/settings', {
        config: { persona: {
          name: $('cfgName').value.trim() || '可乐',
          user_call_name: $('cfgCallName').value.trim(),
          traits: splitList($('cfgTraits').value),
          catchphrases: splitList($('cfgCatch').value),
          extra_prompt: $('cfgExtra').value.trim(),
        } },
      });
      const stage = $('cfgStage').value;
      await post('/api/stage', { stage });
      toast('已保存人格设定');
      await loadStatus();
    } catch (err) { toast(err.message, true); }
  };

  // 设置：主动联系
  $('btnSaveProactive').onclick = async () => {
    try {
      await post('/api/settings', {
        config: { proactive: {
          enabled: $('cfgProactiveOn').checked,
          quiet_hours: [Number($('cfgQuietStart').value), Number($('cfgQuietEnd').value)],
          daily_limit: Number($('cfgDailyLimit').value),
          max_per_hour: Number($('cfgMaxPerHour').value),
          min_gap_minutes: Number($('cfgMinGap').value),
          reengage_hours: Number($('cfgReengage').value),
          inactivity_hours: Number($('cfgInactivity').value),
          reminder_lead_minutes: Number($('cfgLead').value),
          morning_greeting: $('cfgMorning').checked,
          evening_greeting: $('cfgEvening').checked,
          mealtime_checkin: $('cfgMealtime').checked,
          winding_down: $('cfgWindingDown').checked,
          followup_enabled: $('cfgFollowup').checked,
          random_enabled: $('cfgRandom').checked,
          voice_on_proactive: $('cfgVoiceOnProactive').checked,
          webhook_url: $('cfgWebhook').value.trim(),
          entertainment_enabled: $('cfgEntertainment').checked,
          entertainment_interval_minutes: Number($('cfgEntertainmentInterval').value),
          entertainment_idle_minutes: Number($('cfgEntertainmentIdle').value),
        }, computer: {
          enabled: $('cfgComputer').checked,
          autonomous_apps: $('cfgAutonomousApps').checked,
          observe_windows: $('cfgObserveWindows').checked,
          control_entertainment: $('cfgControlEntertainment').checked,
          autonomous_content: $('cfgAutonomousContent').checked,
          entertainment_topics: $('cfgEntertainmentTopics').value.split(/[,，]/).map(s=>s.trim()).filter(Boolean),
        } },
      });
      toast('已保存');
      refreshProactiveHint();
    } catch (err) { toast(err.message, true); }
  };
  $('btnTestProactive').onclick = async () => {
    $('btnTestProactive').disabled = true;
    try {
      const res = await post('/api/proactive/run', {});
      if (res.sent && res.message) {
        addMessage(res.message);
        toast('她主动发了一条：' + res.text.slice(0, 20));
      } else {
        toast('没有发送：' + (res.why || '未知原因'));
      }
      refreshProactiveHint();
      loadStatus();
    } catch (err) { toast(err.message, true); }
    finally { $('btnTestProactive').disabled = false; }
  };
  $('btnOpenComputerApp').onclick = async () => {
    try {
      const result = await post('/api/computer/launch', {name:$('computerApps').value});
      toast('已发起打开 ' + result.action.name);
    } catch(e) { toast(e.message, true); }
  };
  $('btnComputerSearch').onclick = async () => {
    $('btnComputerSearch').disabled = true;
    try {
      await post('/api/computer/action', {action:'search', app:$('computerWebSite').value,query:$('computerSearch').value.trim() || '自然风景'});
      await refreshComputerObservation();
    } catch(e) { toast(e.message,true); }
    finally { $('btnComputerSearch').disabled = false; }
  };
  $('btnComputerObserve').onclick = async () => {
    $('btnComputerObserve').disabled = true;
    try {
      await post('/api/computer/action', {action:'observe', app:$('computerApps').value || '哔哩哔哩'});
      await refreshComputerObservation();
    } catch(e) { toast(e.message,true); }
    finally { $('btnComputerObserve').disabled = false; }
  };
  $('btnEntertainment').onclick = async () => {
    $('btnEntertainment').disabled = true;
    try {
      const res = await post('/api/entertainment/run', {});
      toast('可乐完成了：' + (res.activity?.title || '一件小事'));
      refreshProactiveHint();
    } catch (err) { toast(err.message, true); }
    finally { $('btnEntertainment').disabled = false; }
  };
  $('btnNotify').onclick = async () => {
    if (!('Notification' in window)) return toast('这个浏览器不支持桌面通知', true);
    const perm = await Notification.requestPermission();
    state.notifiedReady = perm === 'granted';
    toast(perm === 'granted' ? '桌面通知已开启（页面开着时才有效）' : '你拒绝了通知权限', perm !== 'granted');
  };

  // 设置：记忆
  const saveMemoryCfg = async () => {
    await post('/api/settings', {
      config: {
        memory: {
          auto_extract: $('cfgAutoExtract').checked,
          use_llm_extract: $('cfgLlmExtract').checked,
        },
        ui: { show_memory_used: $('cfgShowMemUsed').checked },
      },
    });
    toast('已保存');
  };
  $('cfgAutoExtract').onchange = saveMemoryCfg;
  $('cfgLlmExtract').onchange = saveMemoryCfg;
  $('cfgShowMemUsed').onchange = saveMemoryCfg;

  $('btnPurge').onclick = async () => {
    const res = await post('/api/memories/purge', {});
    toast('已清理 ' + (res.deleted || 0) + ' 条');
    loadMemories();
  };
  $('btnClearChat').onclick = async () => {
    if (!confirm('清空所有聊天记录？记忆会保留。')) return;
    await post('/api/chat/clear', {});
    toast('聊天记录已清空');
    loadHistory();
    loadStatus();
  };
}

/* ---------------- 启动 ---------------- */
async function boot() {
  bind();
  try {
    await loadHistory();
    await loadStatus();
    await refreshProactiveHint();
  } catch (err) {
    showBanner('初始化失败：' + err.message, true);
  }
  connectStream();
  $('input').focus();
}

boot();

// 可乐自己的生活和整段视频后台任务。
async function refreshLife(loadSettings = false) {
  try {
    const data = await api('/api/life');
    if (loadSettings) {
      const c = data.settings || {}, v = data.video_settings || {};
      $('cfgLifeEnabled').checked = !!c.enabled;
      $('cfgAutoCamera').checked = !!c.autonomous_camera;
      $('cfgCameraGap').value = c.camera_interval_minutes ?? 90;
      $('cfgCameraLimit').value = c.camera_daily_limit ?? 4;
      $('cfgCreative').checked = !!c.creative_activities;
      $('cfgOwnMusic').checked = !!c.play_own_music;
      $('cfgDailyDiary').checked = !!c.daily_diary;
      $('cfgWholeVideo').checked = !!v.enabled;
      $('cfgAutoWholeVideo').checked = !!v.autonomous;
      $('cfgVideoMax').value = v.max_minutes ?? 30;
    }
    const bits = [];
    if (data.last) bits.push('最近生活：' + data.last.text);
    if (data.camera) bits.push('最近摄像头观察：' + data.camera.text);
    if (data.video) bits.push('视频分析：' + (data.video.message || data.video.state) + ' · ' + (data.video.progress || 0) + '%');
    if (data.video?.summary) bits.push(data.video.summary);
    if (data.diary) bits.push('日记：' + data.diary.day + ' · ' + data.diary.excerpt);
    $('lifeHint').textContent = bits.join('\n\n') || '她的新作品和生活记录会出现在这里。';
    $('lifeHint').style.whiteSpace = 'pre-wrap';
    const works = $('lifeWorks'); works.replaceChildren();
    for (const kind of ['diary','music','video','activities']) {
      for (const item of (data.works?.[kind] || []).filter(x => !x.filename.endsWith('.json')).slice(0, 8)) {
        const link = document.createElement('a');
        link.href = '/api/life/artifact/' + kind + '/' + encodeURIComponent(item.filename);
        link.textContent = ({diary:'生活日记',music:'原创旋律',video:'视频理解',activities:'休闲作品'})[kind] + ' · ' + item.created_at;
        link.target = '_blank'; link.rel = 'noopener';
        const row = document.createElement('div'); row.append(link); works.append(row);
      }
    }
  } catch (err) { $('lifeHint').textContent = err.message; }
}
$('btnSaveLife').addEventListener('click', async () => {
  try {
    await post('/api/life/settings', {
      life: {enabled:$('cfgLifeEnabled').checked,autonomous_camera:$('cfgAutoCamera').checked,
        camera_interval_minutes:Number($('cfgCameraGap').value),camera_daily_limit:Number($('cfgCameraLimit').value),
        creative_activities:$('cfgCreative').checked,play_own_music:$('cfgOwnMusic').checked,daily_diary:$('cfgDailyDiary').checked},
      video:{enabled:$('cfgWholeVideo').checked,autonomous:$('cfgAutoWholeVideo').checked,max_minutes:Number($('cfgVideoMax').value)}
    });
    toast('可乐的生活设置已保存'); await refreshLife(true);
  } catch (err) { toast(err.message); }
});
for (const [id, route] of [['btnLifeDiary','diary'],['btnLifeRelax','relax'],['btnLifeCamera','camera']]) {
  $(id).addEventListener('click', async () => {
    $(id).disabled = true;
    try { await post('/api/life/' + route, {}); await refreshLife(); }
    catch (err) { toast(err.message); }
    finally { $(id).disabled = false; }
  });
}
$('btnWholeVideo').addEventListener('click', async () => {
  try { const result=await post('/api/video/start', {source:$('wholeVideoSource').value.trim() || null}); if(result.task?.need){toast(result.task.message);window.refreshCompanionNeeds?.();$('webSafetyCard').scrollIntoView({behavior:'smooth',block:'start'});} await refreshLife(); }
  catch (err) { toast(err.message); }
});
$('btnStopVideo').addEventListener('click', async () => {
  try { await post('/api/video/stop', {}); await refreshLife(); } catch (err) { toast(err.message); }
});
$('btnRefreshLife').addEventListener('click', () => refreshLife());
refreshLife(true);
setInterval(() => { if (!document.hidden) refreshLife(); }, 15000);
