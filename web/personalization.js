'use strict';
(() => {
  const el=id=>document.getElementById(id);
  let current=null,locked=false;
  const stateEvent=()=>window.dispatchEvent(new CustomEvent('kele:personalization',{detail:current}));
  function show(value){
    current=value;
    const name=value.persona.name||'可乐';
    for(const node of document.querySelectorAll('[data-companion-name]'))node.textContent=name;
    for(const node of document.querySelectorAll('.avatar-card-copy h2'))node.textContent=name+'在这里';
    el('profileSummary').textContent=value.editable?'本机独立档案 · '+value.profile.id:'原有个人版本 · 记忆与身份保持保护';
    el('editPersonalProfile').disabled=!value.editable;
    const hint=el('personaProtectionHint');
    hint.textContent=value.editable?'这是你自己的伙伴，可以调整名字、个性与相处方式。修改不会清空已有记忆。':'已有身份保持保护。使用新的独立档案可以创建另一位伙伴，原记忆不会迁移或清除。';
    const a=value.appearance;
    el('personalPortraitPreview').src=a.portrait_url||'/avatar3d/portrait.png';
    el('personalPortraitPreview').alt=name+'的形象预览';
    for(const id of ['avatarMode','personalWardrobe','personalScene','personalFraming']){
      const key={avatarMode:'mode',personalWardrobe:'wardrobe',personalScene:'scene',personalFraming:'framing'}[id];el(id).value=a[key];
    }
    for(const key of ['top','bottom','hair','accent'])el('color_'+key).value=a.colors[key];
    el('personalDetails').checked=a.details;
    el('avatarAssetHint').textContent=a.mode==='vrm'?'使用你导入的 3D 形象。模型只保存在当前档案。':a.mode==='portrait'?'使用你选择的静态头像。原图不会被修改。':'正在使用内置形象，可以换色，也可以导入自己的头像或模型。';
    stateEvent();
  }
  async function refresh(){const value=await api('/api/personalization');show(value);return value;}
  function openSetup(){
    if(!current?.editable)return;
    el('personalName').value=current.persona.name||'可乐';
    el('personalCallName').value=current.persona.user_call_name||'';
    el('personalTraits').value=(current.persona.traits||[]).join('，');
    el('personalRelationship').value=current.relationship||'companion';
    el('personalApiKey').value='';el('personalConnect').checked=false;
    el('personalConnectionFields').hidden=true;
    el('personalSetupError').textContent='';el('personalSetupDialog').showModal();el('personalName').focus();
  }
  el('personalConnect').onchange=()=>{el('personalConnectionFields').hidden=!el('personalConnect').checked;};
  el('editPersonalProfile').onclick=openSetup;
  el('personalSetupSkip').onclick=()=>el('personalSetupDialog').close();
  el('personalSetupForm').onsubmit=async event=>{
    event.preventDefault();if(locked)return;
    const request={name:el('personalName').value.trim(),call_name:el('personalCallName').value.trim(),
      traits:el('personalTraits').value.split(/[,，]/).map(v=>v.trim()).filter(Boolean),relationship:el('personalRelationship').value};
    if(el('personalConnect').checked)request.connection={base_url:el('personalBaseUrl').value.trim(),model:el('personalModel').value.trim(),api_key:el('personalApiKey').value.trim()};
    locked=true;el('personalSetupSave').disabled=true;
    try{const value=await post('/api/personalization/setup',request);show(value);el('personalSetupDialog').close();el('personalApiKey').value='';await loadStatus();toast('这是你们自己的开始。');}
    catch(error){el('personalSetupError').textContent=error.message;}
    finally{locked=false;el('personalSetupSave').disabled=false;}
  };
  el('personalSetupDialog').addEventListener('close',()=>{el('personalApiKey').value='';});
  el('personalAppearanceSave').onclick=async()=>{
    const button=el('personalAppearanceSave');button.disabled=true;
    try{const value=await post('/api/personalization/appearance',{mode:el('avatarMode').value,wardrobe:el('personalWardrobe').value,
      scene:el('personalScene').value,framing:el('personalFraming').value,details:el('personalDetails').checked,
      colors:Object.fromEntries(['top','bottom','hair','accent'].map(k=>[k,el('color_'+k).value]))});
      show({...current,appearance:value.appearance});toast('外观已保存在你的档案里。');}
    catch(error){toast(error.message,true);}finally{button.disabled=false;}
  };
  for(const [id,kind,limit] of [['personalPortraitFile','portrait',4],['personalModelFile','model',16]]){
    el(id).onchange=async()=>{
      const file=el(id).files[0];el(id).value='';if(!file)return;
      if(!el('avatarRights').checked)return toast('先确认你有权使用这个形象。',true);
      if(file.size>limit*1024*1024||!file.size)return toast('请选择 '+limit+' MB 以内的文件。',true);
      if(locked)return toast('上一份形象还在处理，请稍等。');
      locked=true;el('avatarAssetHint').textContent='正在读取你选择的形象…';
      try{
        const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(Error('文件读取失败'));reader.readAsDataURL(file);});
        const result=await post('/api/personalization/avatar',{kind,data,license_confirmed:true});
        show({...current,appearance:result.appearance});toast(kind==='portrait'?'头像已换好，原图保持不变。':'模型已存入当前档案，正在切换预览。');
      }catch(error){el('avatarAssetHint').textContent=error.message;toast(error.message,true);}finally{locked=false;}
    };
  }
  el('choosePersonalPortrait').onclick=()=>el('personalPortraitFile').click();
  el('choosePersonalModel').onclick=()=>el('personalModelFile').click();
  const ready=refresh().then(value=>{if(value.setup_required)openSetup();return value;}).catch(error=>{el('profileSummary').textContent='个人设置暂时无法读取：'+error.message;return null;});
  window.KelePersonalization={ready,current:()=>current,refresh};
})();
