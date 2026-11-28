'use strict';
(()=>{
 const defaults={scene:'day',volume:.85,rate:1,captions:true,reactions:true,microphone:'',camera:'',motion:'natural',sensitivity:'natural'};
 const key='kele.call.preferences.v1';
 function normalize(value){
  value=value&&typeof value==='object'?value:{};
  return {scene:['day','sunset','night'].includes(value.scene)?value.scene:defaults.scene,
   volume:typeof value.volume==='number'&&Number.isFinite(value.volume)?Math.max(0,Math.min(1,value.volume)):defaults.volume,
   rate:typeof value.rate==='number'&&Number.isFinite(value.rate)?Math.max(.75,Math.min(1.25,value.rate)):1,
   captions:typeof value.captions==='boolean'?value.captions:true,reactions:typeof value.reactions==='boolean'?value.reactions:true,
   microphone:typeof value.microphone==='string'?value.microphone.slice(0,256):'',camera:typeof value.camera==='string'?value.camera.slice(0,256):'',
   motion:['natural','calm'].includes(value.motion)?value.motion:'natural',sensitivity:value.sensitivity==='soft'?'soft':'natural'};
 }
 let values;try{values=normalize(JSON.parse(localStorage.getItem(key)));}catch(e){values={...defaults};}
 function update(patch){values=normalize({...values,...patch});try{localStorage.setItem(key,JSON.stringify(values));}catch(e){/* Session settings still work without storage. */}window.dispatchEvent(new CustomEvent('kele:call-preferences',{detail:{...values}}));return {...values};}
 window.KeleCallPreferences={get:()=>({...values}),update};
})();
