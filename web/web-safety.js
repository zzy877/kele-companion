/* Public reading, transparent needs and explicit single-use download decisions. */
(() => {
  const el=id=>document.getElementById(id);
  let busy=false,loaded=false;
  function node(tag,text,cls){const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;}
  const states={pending:'等你看看',approved:'已同意，等待开始',used:'已用于一次下载',denied:'你已拒绝',dismissed:'已知晓',expired:'已过期'};
  async function refresh(load=false){
    if(busy)return;busy=true;
    try{
      const data=await api('/api/companion/needs');
      el('needsCount').textContent=data.pending_count;
      el('webGuardStatus').textContent=data.guard?.active?'公开浏览保护正在运行 · 已拦截 '+(data.guard.blocked||0)+' 次不符合规则的请求':'公开浏览保护会在专用网页启动前开启；保护未就绪时不会打开网页。';
      const list=el('companionNeeds');list.replaceChildren();
      const items=[...data.items].sort((a,b)=>(a.state!=='pending')-(b.state!=='pending')||b.created-a.created).slice(0,30);
      if(!items.length)list.append(node('p','暂时没有需要你处理的事，她可以安心去探索。','needs-empty'));
      for(const item of items){
        const row=node('article','','need-item');row.dataset.id=item.id;
        const head=node('div','','need-item-heading');head.append(node('strong',item.title),node('span',states[item.state]||item.state,'need-state'));row.append(head);
        row.append(node('p',item.purpose,'hint'));
        if(item.source)row.append(node('p',item.source,'need-source'));
        if(item.kind==='download'){
          const d=item.details||{};
          row.append(node('p',`文件：${d.file_type||'视频'} · ${d.estimated_size||'大小未知'} · 上限 ${d.max_download_mb} MB / ${d.max_minutes} 分钟\n保存：${d.destination} · 单次有效，申请后24小时过期`,'need-limits'));
        }
        if(item.state==='pending'||item.state==='approved'){
          const actions=node('div','','row gap');
          const entries=item.kind==='download'?[['approve',item.state==='approved'?'开始已批准的下载':'同意这一次下载'],['deny','拒绝 / 撤销']]:[['dismiss','我知道了']];
          for(const[decision,label]of entries){
            const button=node('button',label,'btn'+(decision==='approve'?' primary':''));button.type='button';
            button.addEventListener('click',async()=>{
              actions.querySelectorAll('button').forEach(b=>b.disabled=true);
              try{await post('/api/companion/needs/decision',{id:item.id,decision});toast(decision==='approve'?'已批准这一次，视频任务将核验批准后开始。':'已经记下你的决定。');}
              catch(e){toast(e.message,true);}
              finally{await refresh();}
            });actions.append(button);
          }row.append(actions);
        }
        list.append(row);
      }
      if(load||!loaded){
        const selected=el('computerWebSite').value;
        el('computerWebSite').replaceChildren();el('webInterestSites').replaceChildren(node('legend','独处时可以去的地方'));
        for(const site of data.policy.sites){
          const option=node('option',site.name);option.value=site.name;el('computerWebSite').append(option);
          const label=node('label','','check'),input=document.createElement('input');input.type='checkbox';input.value=site.name;input.checked=data.interests.sites.includes(site.name);label.append(input,document.createTextNode(' '+site.name));el('webInterestSites').append(label);
        }
        if([...el('computerWebSite').options].some(o=>o.value===selected))el('computerWebSite').value=selected;
        el('webInterestTopics').value=data.interests.topics.join('，');el('webExcludedTopics').value=data.interests.excluded.join('，');loaded=true;
      }
    }catch(e){el('webGuardStatus').textContent='需求清单暂时没连上；未处理的申请会保留。';}
    finally{busy=false;}
  }
  window.refreshCompanionNeeds=refresh;
  el('btnRefreshNeeds').onclick=()=>refresh();
  el('btnSaveWebInterests').onclick=async()=>{
    const parts=id=>el(id).value.split(/[,，、\n]/).map(s=>s.trim()).filter(Boolean);
    try{await post('/api/companion/interests',{topics:parts('webInterestTopics'),excluded:parts('webExcludedTopics'),sites:[...el('webInterestSites').querySelectorAll('input:checked')].map(x=>x.value)});toast('记好啦，她会换着探索这些兴趣。');await refresh(true);}catch(e){toast(e.message,true);}
  };
  el('btnComputerWebUrl').onclick=async()=>{
    const b=el('btnComputerWebUrl');b.disabled=true;
    try{await post('/api/computer/action',{action:'open_url',app:el('computerWebSite').value,url:el('computerWebUrl').value.trim()});await refreshComputerObservation();}
    catch(e){toast(e.message,true);}finally{b.disabled=false;await refresh();}
  };
  refresh();setInterval(()=>{if(!document.hidden)refresh();},10000);
})();
