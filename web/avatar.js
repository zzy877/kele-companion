'use strict';
(() => {
  const cards = [...document.querySelectorAll('.avatar-card')];
  if (!cards.length) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'avatar-dialog';
  dialog.setAttribute('aria-label', '可乐的虚拟形象');
  const portrait = document.createElement('img');
  portrait.src = '/kele-avatar.svg';
  portrait.alt = '深棕色微翘头发、宽松毛衣、宽松长裤和小星星耳钉的可乐，盘腿坐着。';
  const heading = document.createElement('h2'); heading.textContent = '可乐的小星星形象';
  const description = document.createElement('p'); description.textContent = '按她喜欢的样子：软软的深棕头发，宽松毛衣，还有一颗很小的星星。';
  const close = document.createElement('button'); close.type = 'button'; close.textContent = '继续聊'; close.onclick = () => dialog.close();
  dialog.append(portrait, heading, description, close); document.body.append(dialog);
  const avatar = document.getElementById('avatar');
  avatar.setAttribute('role', 'button'); avatar.tabIndex = 0; avatar.setAttribute('aria-label', '看看可乐的虚拟形象');
  avatar.onclick = () => dialog.showModal();
  avatar.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); dialog.showModal(); } });
  dialog.addEventListener('click', event => { if (event.target === dialog) { const r = dialog.getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close(); } });
  let previous = '';
  function syncAvatar() {
    const speaking = typeof speakingAudio !== 'undefined' && speakingAudio && !speakingAudio.paused && !speakingAudio.ended;
    const thinking = state.streaming === true && !speaking;
    const listening = state.webVoiceActive === true && !thinking && !speaking;
    const mood = typeof hubData !== 'undefined' && hubData?.mood;
    const label = speaking ? '正在和你说话。' : thinking ? '正在认真接你的话…' : listening ? '我在听，你慢慢说。' : mood ? `现在的心情：${mood}。` : '安静地陪着你，等你说下一句。';
    const key = `${speaking}|${thinking}|${listening}|${label}`;
    if (key === previous) return;
    previous = key;
    cards.forEach(card => {
      card.classList.toggle('is-speaking', !!speaking);
      card.classList.toggle('is-thinking', thinking);
      card.classList.toggle('is-listening', listening);
    });
    for (const id of ['avatarStatus', 'avatarStatusMobile']) {
      const node = document.getElementById(id);
      if (node) node.textContent = label;
    }
  }
  syncAvatar();
  const timer = setInterval(() => { if (!document.hidden) syncAvatar(); }, 350);
  window.addEventListener('pagehide', () => clearInterval(timer), {once: true});
})();
