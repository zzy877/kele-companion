'use strict';
let languagePreferences=null;
function showLanguagePreferences(pref){
  languagePreferences=pref;
  $('languageQuestions').value=pref.questions;$('languageColloquial').value=pref.colloquial;$('languageEmoji').value=pref.emoji;
}
async function loadLanguagePreferences(){
  try{const data=await api('/api/language');showLanguagePreferences(data.preferences);}catch(e){$('languageHint').textContent='表达习惯暂未连接：'+e.message;}
}
async function saveLanguagePreferences(patch){
  const buttons=[$('btnSaveLanguage'),$('btnResetLanguage')];buttons.forEach(b=>b.disabled=true);
  try{const result=await post('/api/language/preferences',patch);showLanguagePreferences(result.preferences);$('languageHint').textContent='已记下表达习惯。继续聊就会用上，人格、称呼和关系保持原样。';toast('表达习惯已保存');}
  catch(e){$('languageHint').textContent=e.message;}finally{buttons.forEach(b=>b.disabled=false);}
}
$('btnSaveLanguage').onclick=()=>saveLanguagePreferences({questions:$('languageQuestions').value,colloquial:$('languageColloquial').value,emoji:$('languageEmoji').value});
$('btnResetLanguage').onclick=()=>saveLanguagePreferences({questions:'relaxed',colloquial:'natural',emoji:'sparse'});
document.querySelector('[data-view="viewSetting"]').addEventListener('click',()=>loadLanguagePreferences());
loadLanguagePreferences();
