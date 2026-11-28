'use strict';
let agencyData=null,agencyWindows=[],agencyGameBusy=false;
const agencyStatus={completed:'完成',started:'开始',failed:'未完成'};
async function refreshAgency(){
  try{const data=await api('/api/agency');renderAgency(data);}catch(e){$('agencyLatest').textContent='行动空间暂未连接：'+e.message;}
}
function renderAgency(data){
  agencyData=data;$('agencyRhythm').textContent=data.rhythm.label;
  const stages=['种子','萌芽','小苗','枝叶舒展','开花/结果'];
  $('agencyGarden').textContent=data.garden.plants.map(p=>p.name+' · '+stages[p.stage]).join('，')+'。已照料 '+data.garden.days+' 天。';
  $('agencyInterests').textContent=data.interests.length?'最近做得多的小事：'+data.interests.slice(0,4).map(i=>i.name+' '+i.count+'次').join(' · '):'新知识、颜色和小棋盘，慢慢试出自己的喜欢。';
  const latest=data.actions.find(a=>a.status==='completed'&&a.data.artifact);
  const summary=latest?.data.summary||'她新完成的小事会留在这里。';
  $('agencyLatest').textContent=summary.slice(0,140)+(summary.length>140?'…':'');
  $('agencyLatestWork').replaceChildren();
  if(latest?.data.artifact){
    const actions=makeNode('div',undefined,'agency-work-actions');const link=artifactLink(latest.data.artifact,'读读这份作品');if(link)actions.append(link);
    if(latest.data.artifact.filename.endsWith('.md')){
      const open=makeNode('button','用记事本打开副本','quiet-button');open.onclick=async()=>{open.disabled=true;try{await post('/api/agency/open-work',latest.data.artifact);toast('已请求用记事本打开新副本');await refreshAgency();}catch(e){toast(e.message);}finally{open.disabled=false;}};actions.append(open);
    }$('agencyLatestWork').append(actions);
  }
  // 编辑权限时保留尚未保存的选择；后台刷新只更新状态与活动。
  if(!$('agencyPermissionList').children.length){
    for(const [key,label] of Object.entries(data.capabilities)){
      const row=makeNode('label',undefined,'check'),input=document.createElement('input');input.type='checkbox';input.dataset.agencyCapability=key;input.checked=!!data.permissions[key];row.append(input,document.createTextNode(' '+label));$('agencyPermissionList').append(row);
    }$('agencyInterval').value=data.permissions.interval_minutes;$('agencyDaily').value=data.permissions.daily_limit;
  }
  $('btnAgencyPause').textContent=data.permissions.paused?'恢复电脑操作与自主活动':'暂停电脑操作与自主活动';
  $('agencyAudit').replaceChildren();
  for(const action of data.actions){const row=makeNode('div',undefined,'agency-audit-row');row.append(makeNode('span',action.data.summary||'更新了行动权限'),makeNode('small',(agencyStatus[action.status]||action.status)+' · '+new Date(action.created_at).toLocaleString()));$('agencyAudit').append(row);}
  renderAgencyGame(data.game);
}
function renderAgencyGame(game){
  $('agencyBoard').replaceChildren();
  $('agencyGameStatus').textContent=!game?'你执 X，可乐执 O；点“开一局新棋”开始。':game.result==='draw'?'平局啦，下一局换个开局试试。':game.result==='X'?'这一局你赢啦。':game.result==='O'?'这局可乐连成一线了。':'轮到你了，你执 X，可乐执 O。';
  for(let i=0;i<9;i++){
    const button=makeNode('button',game?.board[i]||'','agency-cell');button.type='button';button.setAttribute('aria-label','第'+(i+1)+'格'+(game?.board[i]?'，'+game.board[i]:'，空格'));
    button.disabled=agencyGameBusy||!game||!!game.result||!!game.board[i];
    button.onclick=async()=>{if(agencyGameBusy)return;agencyGameBusy=true;renderAgencyGame(game);try{const res=await post('/api/agency/game',{id:game.id,version:game.version,cell:i});agencyData.game=res.game;}catch(e){toast(e.message);}finally{agencyGameBusy=false;await refreshAgency();}};
    $('agencyBoard').append(button);
  }
}
$('btnAgencyNewGame').onclick=async()=>{if(agencyGameBusy)return;agencyGameBusy=true;$('btnAgencyNewGame').disabled=true;try{await post('/api/agency/game',{action:'new'});}catch(e){toast(e.message);}finally{agencyGameBusy=false;$('btnAgencyNewGame').disabled=false;await refreshAgency();}};
$('btnAgencySave').onclick=async()=>{const patch={interval_minutes:Number($('agencyInterval').value),daily_limit:Number($('agencyDaily').value)};document.querySelectorAll('[data-agency-capability]').forEach(n=>patch[n.dataset.agencyCapability]=n.checked);try{await post('/api/agency/permissions',patch);toast('行动权限已保存');await refreshAgency();}catch(e){toast(e.message);}};
$('btnAgencyPause').onclick=async()=>{try{await post('/api/agency/permissions',{paused:!agencyData?.permissions.paused});await refreshAgency();toast(agencyData.permissions.paused?'后续电脑操作与自主活动已暂停':'已恢复之前开启的权限');}catch(e){toast(e.message);}};
document.querySelectorAll('[data-agency-activity]').forEach(button=>button.onclick=async()=>{
  const buttons=[...document.querySelectorAll('[data-agency-activity]')];buttons.forEach(b=>b.disabled=true);const old=button.textContent;button.textContent='正在做这件小事…';
  try{await post('/api/agency/activity',{kind:button.dataset.agencyActivity||null});await refreshAgency();await refreshCompanion();toast('完成了，记录已留下');}catch(e){toast(e.message);}finally{buttons.forEach(b=>b.disabled=false);button.textContent=old;}
});
$('btnAgencyWindows').onclick=async()=>{const button=$('btnAgencyWindows');button.disabled=true;try{const res=await api('/api/agency/windows');agencyWindows=res.windows;$('agencyWindows').replaceChildren();for(let i=0;i<agencyWindows.length;i++){const option=makeNode('option',agencyWindows[i].title+' · '+agencyWindows[i].process);option.value=i;$('agencyWindows').append(option);}if(!agencyWindows.length){const o=makeNode('option','没有可读取的普通窗口');o.value='';$('agencyWindows').append(o);}}catch(e){toast(e.message);}finally{button.disabled=false;}};
$('btnAgencyObserve').onclick=async()=>{const selected=$('agencyWindows').value,button=$('btnAgencyObserve');if(selected===''||!agencyWindows[Number(selected)])return toast('先刷新并选择一个窗口');button.disabled=true;$('agencyReadResult').textContent='正在只读指定窗口…';try{const res=await post('/api/agency/observe',agencyWindows[Number(selected)]);$('agencyReadResult').textContent=res.result.understanding||res.result.observation.text||'窗口没有返回可读文字';await refreshAgency();}catch(e){$('agencyReadResult').textContent=e.message;}finally{button.disabled=false;}};
document.querySelectorAll('[data-window-action]').forEach(button=>button.onclick=async()=>{const selected=$('agencyWindows').value,item=agencyWindows[Number(selected)];if(selected===''||!item)return toast('先刷新并选择一个窗口');button.disabled=true;try{const res=await post('/api/agency/window-action',{...item,action:button.dataset.windowAction});toast(res.result.foreground_confirmed===false?'Windows未确认前台切换，窗口已请求还原':'已请求调整指定窗口');await refreshAgency();}catch(e){toast(e.message);}finally{button.disabled=false;}});
$('btnAgencyRead').onclick=async()=>{const button=$('btnAgencyRead');button.disabled=true;try{const res=await post('/api/agency/read-text',{path:$('agencyTextPath').value});$('agencyReadResult').textContent=res.result.name+' · '+res.result.coverage+'\n\n'+res.result.text;await refreshAgency();}catch(e){$('agencyReadResult').textContent=e.message;}finally{button.disabled=false;}};
refreshAgency();setInterval(()=>{if(document.visibilityState==='visible'&&['viewTogether','viewSetting'].some(id=>$(id).classList.contains('active')))refreshAgency();},30000);
