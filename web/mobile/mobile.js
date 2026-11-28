'use strict';
(() => {
  const $ = id => document.getElementById(id);
  let csrf = '', paired = false, streaming = false, activeId = '', live = null, userSaved = false;
  let lastHistory = '', refreshBusy = false, noticeTimer = null, bootBusy = false;
  let historyEpoch = 0;
  let privacyHidden = false;
  function shade() {
    if(!paired) return;
    privacyHidden = true;
    if($('settings').open) $('settings').close();
    $('input').blur();
    $('privacyScreen').hidden = false;
    document.querySelector('.room').inert = true;
    $('privacyScreen').focus({preventScroll:true});
  }
  function unshade() {
    privacyHidden = false;
    $('privacyScreen').hidden = true;
    document.querySelector('.room').inert = false;
  }
  let deviceLabel = '', installPrompt = null, linkState = 'connecting';
  function updateSend() { $('send').disabled = !paired || streaming || !navigator.onLine || !$('input').value.trim(); }
  function updateLength() {
    const length = $('input').value.length;
    $('characterCount').hidden = length < 3000;
    $('characterCount').textContent = length + ' / 4000 · ';
  }
  function connection(state) {
    linkState = state; document.documentElement.dataset.connection = state;
    $('networkBanner').hidden = state !== 'offline';
    $('networkText').textContent = navigator.onLine ? '暂时连不上电脑，网络恢复后会自动重连。' : '手机目前离线，连接网络后继续聊。';
    $('deviceState').textContent = paired ? '当前设备：' + (deviceLabel || '我的手机') : '这台设备尚未配对。';
    $('hideChat').disabled = !paired;
    $('diagnostic').textContent = state === 'ready' ? '加密连接正常，聊天已与电脑同步。' : state === 'offline' ? '目前没有连接到电脑，请检查网络与电脑状态。' : state === 'locked' ? '请在电脑生成一次性配对码。' : '正在检查与电脑的连接…';
    updateSend();
  }
  const status = text => { $('connection').textContent = text; };
  function notice(text) { $('notice').textContent = text; $('notice').hidden = !text; clearTimeout(noticeTimer); if(text) noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 10000); }
  function locked() { unshade(); historyEpoch++; paired = false; csrf = ''; deviceLabel = ''; $('chatPanel').hidden = true; $('pairPanel').hidden = false; $('leave').hidden = true; $('messages').replaceChildren(); $('input').value = ''; updateLength(); lastHistory = ''; status('在电脑上生成配对码，带可乐到手机上'); connection('locked'); }
  async function request(path, body) {
    const options = { cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(15000) };
    if (body !== undefined) Object.assign(options, { method: 'POST', headers: { 'Content-Type':'application/json', 'X-Kele-CSRF': csrf }, body: JSON.stringify(body) });
    const response = await fetch(path, options);
    const data = await response.json();
    if (response.status === 401) locked();
    if (!response.ok) { const error = Error(data.error || '连接暂时不稳定，请稍后再试。'); error.status = response.status; throw error; }
    return data;
  }
  const nearBottom = () => { const box = $('messages'); return box.scrollHeight-box.scrollTop-box.clientHeight < 90; };
  function scroll(force = false) { if(force || nearBottom()) $('messages').scrollTop = $('messages').scrollHeight; }
  function bubble(message) {
    const row = document.createElement('article'); row.className = 'message ' + (message.role === 'user' ? 'user' : 'assistant');
    if(message.id != null) row.dataset.messageId = String(message.id);
    const label = document.createElement('span'); label.className = 'label'; label.textContent = message.role === 'user' ? '你' : '可乐';
    const body = document.createElement('div'); body.className = 'bubble'; body.textContent = message.content || '';
    row.append(label, body); $('messages').append(row); return { row, body };
  }
  async function history(force = false) {
    if(!paired || streaming || refreshBusy) return;
    refreshBusy = true;
    const epoch = historyEpoch;
    try {
      const data = await request('/m/history');
      if(!paired || streaming || epoch !== historyEpoch) return;
      const signature = JSON.stringify(data.messages);
      if(signature !== lastHistory) {
        const box = $('messages'), oldTop = box.scrollTop, oldHeight = box.scrollHeight;
        const bottom = force || nearBottom() || !lastHistory;
        box.replaceChildren(); for(const message of data.messages || []) bubble(message);
        lastHistory = signature;
        if(bottom) scroll(true); else box.scrollTop = Math.max(0, oldTop + box.scrollHeight-oldHeight);
      }
      status('在这里，和你慢慢聊。');
      connection('ready');
    } catch(error) { if(paired) { status('连接暂时中断，正在等电脑重新上线…'); connection('offline'); } if(force) notice(error.message); }
    finally { refreshBusy = false; }
  }
  async function boot() {
    if(bootBusy || streaming) return;
    bootBusy = true;
    try { const session = await request('/m/session'); csrf = session.csrf; deviceLabel = session.label; paired = true; $('pairPanel').hidden = true; $('chatPanel').hidden = false; $('leave').hidden = false; await history(); }
    catch(error) { if(error.status !== 401) { status('暂时连不上电脑，恢复网络后会重连。'); connection('offline'); } }
    finally { bootBusy = false; }
  }
  $('pairForm').addEventListener('submit', async event => {
    event.preventDefault(); $('pairButton').disabled = true;
    try { await request('/m/pair', { code:$('pairCode').value, label:$('phoneLabel').value }); $('pairCode').value = ''; await boot(); }
    catch(error) { notice(error.message); }
    finally { $('pairButton').disabled = false; }
  });
  function busy(value) { streaming = value; $('send').hidden = value; $('stop').hidden = !value; $('stop').disabled = false; $('typing').hidden = !value; updateSend(); }
  function incoming(event) {
    if(event.type === 'user_saved') { userSaved = true; }
    if(event.type === 'delta' || event.type === 'ack') {
      const bottom = nearBottom();
      if(event.type === 'delta') { if(!live) live = bubble({role:'assistant',content:''}); live.body.textContent += event.text || ''; }
      if(bottom) scroll(true);
    }
    if(event.type === 'done') { if(!live) live = bubble(event.message); else live.body.textContent = event.message.content || live.body.textContent; }
    if(event.type === 'error') notice(event.message);
  }
  async function send() {
    const text = $('input').value.trim();
    if(!text || streaming || !paired || !navigator.onLine) return;
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
    historyEpoch++; activeId = id; live = null; userSaved = false; busy(true); notice('');
    $('input').value = ''; $('input').style.height = '';
    updateLength();
    bubble({role:'user', content:text}); scroll(true);
    let receivedDone = false;
    const controller = new AbortController(); let idleTimer;
    const watch = () => { clearTimeout(idleTimer); idleTimer = setTimeout(() => controller.abort(), 120000); };
    watch();
    try {
      const response = await fetch('/m/chat', { method:'POST', cache:'no-store', credentials:'same-origin', signal:controller.signal, headers:{'Content-Type':'application/json','X-Kele-CSRF':csrf}, body:JSON.stringify({text,id}) });
      if(!response.ok) { const data = await response.json(); if(response.status === 401) locked(); throw Error(data.error || '消息暂时没有接通。'); }
      if(!response.body) throw Error('浏览器不支持实时回复，请换用系统浏览器。');
      const reader = response.body.getReader(), decoder = new TextDecoder(); let buffer = '';
      while(true) {
        const {value,done} = await reader.read();
        watch();
        buffer += decoder.decode(value || new Uint8Array(), {stream:!done});
        let boundary;
        while((boundary = buffer.indexOf('\n\n')) !== -1) {
          const part = buffer.slice(0,boundary); buffer = buffer.slice(boundary+2);
          for(const line of part.split('\n')) if(line.startsWith('data:')) { const item = JSON.parse(line.slice(5)); incoming(item); if(item.type === 'done') receivedDone = true; }
        }
        if(done) break;
      }
      if(!receivedDone) notice('连接中断了。已收到的内容会保留，请先刷新聊天记录。');
    } catch(error) {
      if(paired) { status('连接中断，请刷新查看已保存的聊天。'); connection('offline'); }
      notice(error.message + (userSaved ? ' 你的消息已收到，请先刷新记录。' : ' 消息可能已收到，请先刷新记录，避免重复发送。'));
      if(paired && !$('input').value && !userSaved) $('input').value = text;
      if(controller.signal.aborted && paired) request('/m/stop',{id}).catch(() => {});
    } finally {
      clearTimeout(idleTimer);
      busy(false); updateLength(); activeId = ''; live = null; lastHistory = ''; await history(true);
    }
  }
  $('composer').addEventListener('submit', event => { event.preventDefault(); send(); });
  $('input').addEventListener('keydown', event => { if($('enterSend').checked && event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); send(); } });
  $('input').addEventListener('input', () => { $('input').style.height = 'auto'; $('input').style.height = Math.min($('input').scrollHeight,130) + 'px'; updateSend(); updateLength(); });
  $('stop').addEventListener('click', async () => { if(!activeId) return; $('stop').disabled = true; try { const result = await request('/m/stop',{id:activeId}); if(!result.stopping) notice('这条回复已经结束，正在同步聊天。'); } catch(error) { notice(error.message); } finally { $('stop').disabled = false; } });
  $('refresh').addEventListener('click', () => { if(streaming) notice('可乐正在回复，可以先点停止再刷新。'); else if(paired) history(true); else boot(); });
  $('leave').addEventListener('click', async () => { if(streaming) { $('settings').close(); notice('先等当前回复结束，或点停止。'); return; } try { await request('/m/logout',{}); $('settings').close(); locked(); } catch(error) { $('diagnostic').textContent = error.message; } });
  $('messages').addEventListener('scroll', () => { $('latest').hidden = nearBottom(); });
  $('latest').addEventListener('click', () => { scroll(true); $('latest').hidden = true; });
  window.addEventListener('online', boot);
  window.addEventListener('offline', () => { status('网络暂时离开了，连上后接着聊。'); connection('offline'); });
  document.addEventListener('visibilitychange', () => { if(document.hidden && $('autoPrivacy').checked) shade(); else if(!document.hidden && !privacyHidden) boot(); });
  window.addEventListener('pagehide', () => { if($('autoPrivacy').checked) shade(); });
  window.addEventListener('pageshow', event => { if(event.persisted && !privacyHidden) boot(); });
  $('hideChat').addEventListener('click', shade);
  $('revealChat').addEventListener('click', () => { unshade(); boot(); });
  setInterval(() => { if(!document.hidden && !privacyHidden && navigator.onLine) { if(paired) history(); else if(linkState === 'offline') boot(); } }, 6000);
  if(window.visualViewport) {
    const fit = () => { document.querySelector('.room').style.height = window.visualViewport.height + 'px'; if(streaming) scroll(true); };
    window.visualViewport.addEventListener('resize', fit); fit();
  }
  const themeMedia = window.matchMedia('(prefers-color-scheme: dark)');
  function applyPreferences() {
    const dark = $('theme').value === 'dark' || ($('theme').value === 'auto' && themeMedia.matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.documentElement.dataset.font = $('fontSize').value;
    document.querySelector('meta[name="theme-color"]').content = dark ? '#291f29' : '#f5e9e4';
  }
  try {
    const prefs = JSON.parse(localStorage.getItem('kele.mobile.appearance') || '{}');
    if(['auto','light','dark'].includes(prefs.theme)) $('theme').value = prefs.theme;
    if(['normal','large'].includes(prefs.font)) $('fontSize').value = prefs.font;
    if(typeof prefs.enterSend === 'boolean') $('enterSend').checked = prefs.enterSend;
    if(typeof prefs.autoPrivacy === 'boolean') $('autoPrivacy').checked = prefs.autoPrivacy;
  } catch(_) {}
  for(const id of ['theme','fontSize','enterSend','autoPrivacy']) $(id).addEventListener('change', () => {
    applyPreferences();
    try { localStorage.setItem('kele.mobile.appearance', JSON.stringify({theme:$('theme').value, font:$('fontSize').value, enterSend:$('enterSend').checked, autoPrivacy:$('autoPrivacy').checked})); } catch(_) {}
  });
  themeMedia.addEventListener('change', applyPreferences); applyPreferences();
  function installGuide() {
    const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
    $('appBanner').hidden = standalone;
    $('appMode').textContent = standalone ? '已从可乐桌面入口打开，当前为独立窗口。' : '安装后，从手机桌面的可乐图标进入。';
    $('install').hidden = !installPrompt || standalone;
    const apple = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    $('androidInstallSteps').hidden = standalone || apple;
    $('installGuide').textContent = standalone ? '你已经在主屏幕入口中啦。' : apple ? '在 Safari 打开此页面，点分享按钮，再选择「添加到主屏幕」。若提示以网页 App 打开，可保持开启。' : installPrompt ? '这个浏览器已准备好安装。点「安装可乐」，在系统弹窗中确认。' : '安卓手机可以按照下面的步骤添加。浏览器没有弹出安装窗口时，也可以使用菜单。';
  }
  window.addEventListener('beforeinstallprompt', event => { event.preventDefault(); installPrompt = event; installGuide(); });
  window.addEventListener('appinstalled', () => { installPrompt = null; installGuide(); });
  window.matchMedia('(display-mode: standalone)').addEventListener('change', installGuide);
  async function installApp() {
    const prompt = installPrompt; if(!prompt) return;
    installPrompt = null; installGuide();
    try { await prompt.prompt(); const choice = await prompt.userChoice; $('installHint').textContent = choice.outcome === 'accepted' ? '已提交安装；系统完成后，请回到桌面查看可乐图标。' : '这次没有安装。之后可以从浏览器菜单再次添加。'; }
    catch(_) { $('installHint').textContent = '请从浏览器菜单选择「添加到主屏幕」。'; }
  }
  $('install').addEventListener('click', installApp);
  $('appInstall').addEventListener('click', () => { installGuide(); $('settings').showModal(); if(installPrompt) installApp(); });
  if('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/sw.js', {scope:'/', updateViaCache:'none'}).then(() => {
      $('installHint').textContent = '桌面入口已准备好。离线提示页只保存公开图标，不保存聊天。';
    }).catch(() => {
      $('installHint').textContent = '离线提示页尚未启用；聊天仍可使用。请确认浏览器已信任本机证书，再从菜单添加桌面入口。';
    });
  }
  $('openSettings').addEventListener('click', () => { installGuide(); $('settings').showModal(); });
  $('closeSettings').addEventListener('click', () => $('settings').close());
  $('retryConnection').addEventListener('click', boot);
  $('diagnose').addEventListener('click', async () => { $('diagnose').disabled = true; try { if(streaming) $('diagnostic').textContent = '可乐正在回复，连接检查会在回复结束后继续。'; else await boot(); } finally { $('diagnose').disabled = false; } });
  connection('connecting'); installGuide(); boot();
})();
