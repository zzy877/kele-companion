'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const preview = $('studyFilePreview');
  if (!preview) return;
  let attachment = null, lastCalculation = null;
  const labelFor = op => ({
    differentiate:'求导', integrate:'积分', limit:'极限',
    solve:'解方程', series:'泰勒展开', simplify:'化简', definite:'定积分'
  })[op] || op;
  function renderFile() {
    preview.replaceChildren();
    if (!attachment) { preview.hidden = true; return; }
    preview.hidden = false;
    const name = document.createElement('strong'); name.textContent = attachment.name;
    const detail = document.createElement('span');
    detail.textContent = ' · 已提取 '+attachment.characters+' 字'+(attachment.truncated?'，仅发送前 60000 字':'')+' · 只读，不保存';
    const remove = document.createElement('button'); remove.type = 'button';
    remove.textContent = '移除'; remove.setAttribute('aria-label','移除附件');
    remove.onclick = () => { attachment = null; $('studyFile').value = ''; renderFile(); };
    preview.append(name, detail, remove);
  }
  $('btnAttachStudyFile').onclick = () => $('studyFile').click();
  $('studyFile').onchange = async () => {
    const file = $('studyFile').files[0];
    $('studyFile').value = '';
    if (!file) return;
    if (file.size < 1 || file.size > 6 * 1024 * 1024) return toast('请选择 6 MB 以内的文件');
    $('btnAttachStudyFile').disabled = true;
    try {
      const dataUrl = await new Promise((resolve,reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error('读取所选文件失败'));
        reader.readAsDataURL(file);
      });
      const response = await fetch('/api/files/read',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name:file.name,data:String(dataUrl).split(',')[1]||''})
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error||'文件暂时无法读取');
      attachment = result.file; renderFile(); toast('文件已读入本轮；按发送后可乐才会分析');
    } catch (error) { toast(error.message,true); }
    finally { $('btnAttachStudyFile').disabled = false; }
  };
  window.KeleDocument = {
    current: () => attachment,
    finish: success => { if (success) { attachment = null; renderFile(); } }
  };

  const dialog=$('mathDialog'), operation=$('mathOperation');
  const target=$('mathTargetWrap'),bounds=$('mathBounds'),orderWrap=$('mathOrderWrap');
  function updateFields() {
    target.hidden=!['limit','series'].includes(operation.value);
    bounds.hidden=operation.value!=='definite';
    orderWrap.hidden=!['differentiate','series'].includes(operation.value);
    $('mathOrder').min=operation.value==='series'?'2':'1';
    $('mathOrder').max=operation.value==='series'?'8':'4';
    if(operation.value==='series'&&Number($('mathOrder').value)<2)$('mathOrder').value='5';
    if(operation.value==='differentiate'&&Number($('mathOrder').value)>4)$('mathOrder').value='1';
  }
  $('btnOpenMathTool').onclick=()=>{dialog.showModal();$('mathExpression').focus();};
  operation.onchange=updateFields;
  $('btnCalculateMath').onclick=async()=>{
    const expression=$('mathExpression').value.trim();
    if(!expression)return toast('先输入一道表达式');
    const request={operation:operation.value==='definite'?'integrate':operation.value,
      expression,variable:$('mathVariable').value};
    if(['differentiate','series'].includes(request.operation))request.order=Number($('mathOrder').value);
    if(['limit','series'].includes(request.operation))request.target=$('mathTarget').value.trim()||'0';
    if(operation.value==='definite'){request.lower=$('mathLower').value.trim();request.upper=$('mathUpper').value.trim();}
    const button=$('btnCalculateMath');button.disabled=true;
    try{
      const response=await fetch('/api/math/solve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
      const body=await response.json();if(!response.ok)throw new Error(body.error||'本次计算未完成');
      lastCalculation={request,result:body.result,label:labelFor(operation.value)};
      $('mathResult').textContent=lastCalculation.label+': '+body.result.exact+(body.result.approximate?'\n近似值: '+body.result.approximate:'')+'\n'+body.result.verified_by;
      $('mathResult').hidden=false;$('btnExplainMath').hidden=false;
    }catch(error){toast(error.message,true);}
    finally{button.disabled=false;}
  };
  $('btnExplainMath').onclick=()=>{
    if(!lastCalculation)return;
    const {request,result,label}=lastCalculation;
    const input=$('input');
    input.value='请按高数竞赛的严谨思路讲解并核验：'+label+' '+request.expression+'，变量 '+request.variable+'。'+result.exact+' 是本地符号计算得到的验算结果，请给出推导并说明适用条件。';
    input.dispatchEvent(new Event('input'));dialog.close();input.focus();
  };
  updateFields();
})();
