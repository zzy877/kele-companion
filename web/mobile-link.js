'use strict';
(() => {
  const open = document.getElementById('btnPhoneLink');
  if(!open) return;
  let dialog, body, generation = 0, timer;
  const node = (tag, text, className) => { const el = document.createElement(tag); if(text) el.textContent=text; if(className) el.className=className; return el; };
  async function api(path, payload) {
    const options = { cache:'no-store', signal:AbortSignal.timeout(12000) };
    if(payload !== undefined) Object.assign(options,{ method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload) });
    const response = await fetch(path,options), result = await response.json();
    if(!response.ok) throw Error(result.error || '手机连接暂时没有准备好');
    return result;
  }
  async function render() {
    const serial = ++generation; clearTimeout(timer); body.replaceChildren(node('p','正在查看手机连接…'));
    try {
      const data = await api('/api/mobile-link'); if(serial !== generation || !dialog.open) return;
      body.replaceChildren();
      if(!data.enabled) { body.append(node('p','手机入口尚未启动，请查看项目中的「手机连接说明.md」。电脑端聊天不受影响。')); return; }
      if(data.firewall === 'administrator_required') {
        body.append(node('p','首次启用还差 Windows 防火墙确认：在下面文件夹双击「双击启用手机连接.cmd」，确认系统管理员提示，然后再连接手机。'));
        body.append(node('p',data.setup_folder,'phone-link-fingerprint'));
      }
      const security=data.security||{},exclusive=security.exclusive===true;
      body.append(node('p',exclusive?'已开启「已授权设备专用」：现有手机可继续使用，其他设备需要你在这台电脑上临时授权。':'① 手机和电脑连接同一个 Wi-Fi，或电脑连接你的手机热点。\n② 在手机浏览器打开下面的地址。\n③ 生成配对码，在手机上输入。'));
      if(security.storage_encryption==='windows_user_dpapi')body.append(node('p','设备会话凭据已由 Windows 当前账户加密保存；传输使用 HTTPS。','phone-link-note'));
      for(const url of data.urls) { const p=node('p'), a=node('a',url); a.href=url; a.target='_blank'; a.rel='noopener noreferrer'; p.append(a); body.append(p); }
      const helpers=node('div',null,'phone-link-actions'),copy=node('button','复制手机地址'),refresh=node('button','重新检查连接'),feedback=node('p',null,'phone-link-note');
      copy.type=refresh.type='button';copy.disabled=!data.urls.length;
      copy.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(data.urls[0]);feedback.textContent='地址已复制；请通过你自己的方式传给手机。';}catch(_){feedback.textContent='浏览器未允许复制，请长按或选中上方地址。';}});
      refresh.addEventListener('click',render);helpers.append(copy,refresh);body.append(helpers,feedback);
      const qr=node('img'); qr.src='/mobile/connection-qr.png';qr.alt='用手机扫描打开连接地址，二维码不含配对凭据';qr.width=168;qr.height=168;qr.addEventListener('error',()=>qr.remove());body.append(qr);
      body.append(node('p','首次连接使用本机签发的 HTTPS 证书。只信任本机证书：可将「手机连接」文件夹里的 kele-phone-ca.cer 导入手机；遇到其他地址或不相符的证书时不要输入配对码。','phone-link-note'));
      body.append(node('p','服务器证书 SHA-256：'+data.fingerprint,'phone-link-fingerprint'));
      const actions=node('div',null,'phone-link-actions'), create=node('button',exclusive?'临时授权新设备（2分钟）':'生成 10 分钟配对码'), code=node('div'), hint=node('p',null,'phone-link-note');
      create.type='button'; create.addEventListener('click',async()=>{create.disabled=true;try{const result=await api(exclusive?'/api/mobile-link/enroll':'/api/mobile-link/pair',exclusive?{confirm:'allow_one_device'}:{}); if(!dialog.open || serial!==generation)return;code.className='phone-link-code';code.textContent=result.code;hint.textContent='仅限一台设备、一次有效，'+Math.ceil(result.expires_in/60)+' 分钟后过期；只在自己的设备输入，配对后自动关闭临时入口。';clearTimeout(timer);timer=setTimeout(()=>{code.textContent='配对码已过期';hint.textContent='临时入口已关闭；需要时在这台电脑重新授权。';},result.expires_in*1000);}catch(error){hint.textContent=error.message;}finally{create.disabled=false;}});
      actions.append(create);
      if(!exclusive&&data.devices.length){const lock=node('button','锁定现有设备');lock.type='button';lock.addEventListener('click',async()=>{lock.disabled=true;try{await api('/api/mobile-link/lock',{confirm:'lock_current_devices'});await render();}catch(error){hint.textContent=error.message;lock.disabled=false;}});actions.append(lock);}
      body.append(actions,code,hint,node('p','配对的设备','phone-link-note'));
      if(!data.devices.length)body.append(node('p','还没有配对设备。','phone-link-note'));
      for(const device of data.devices) { const row=node('div',null,'device'), label=node('span'),name=node('strong',device.label),details=node('small',null,'phone-link-note'), revoke=node('button','移除此设备');
        name.style.display='block';details.style.display='block';details.textContent='最近使用：'+new Date(device.last_seen*1000).toLocaleString()+' · 到期：'+new Date(device.expires*1000).toLocaleDateString();label.append(name,details);
        revoke.type='button';revoke.addEventListener('click',async()=>{revoke.disabled=true;try{await api('/api/mobile-link/revoke',{id:device.id});await render();}catch(error){hint.textContent=error.message;revoke.disabled=false;}});row.append(label,revoke);body.append(row); }
      body.append(node('p','配对有效期 30 天，可随时移除。退出账号、清除浏览器数据或到期后，需要在这台电脑临时授权。设备许可依靠当前浏览器的加密会话凭据，请给手机设置系统锁屏。电脑需保持开机；校园 Wi-Fi 若隔离设备，可让电脑连接手机热点后更新地址。手机流量与外网访问尚未配置。','phone-link-note'));
      body.append(node('p','手机新版「更多」中可以切换夜间配色、大字模式、查看主屏幕添加方法与连接诊断。完整使用说明和成品预览位于「手机连接/手机版成品与使用说明.html」。','phone-link-note'));
    } catch(error) { body.replaceChildren(node('p',error.message)); }
  }
  open.addEventListener('click',()=>{
    if(!dialog) {dialog=node('dialog',null,'phone-link-dialog');dialog.setAttribute('aria-label','手机连接');const header=node('header'),title=node('h2','把可乐带到手机上'),close=node('button','关闭');close.type='button';close.addEventListener('click',()=>dialog.close());header.append(title,close);body=node('div');dialog.append(header,body);document.body.append(dialog);dialog.addEventListener('close',()=>{generation++;clearTimeout(timer);body.replaceChildren();});}
    dialog.showModal();render();
  });
})();
