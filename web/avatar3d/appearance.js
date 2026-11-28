// Only presentation preferences are stored here; persona and conversation are untouched.
export const WARDROBES={
 custom:{label:'自己搭配',top:'#e6d2cc',topShade:'#e6d2cc',bottom:'#83968a',bottomShade:'#83968a',ribbon:'#bf9695'},
 cocoa:{label:'暖可可与奶油',top:'#eadbc8',topShade:'#c4ab93',bottom:'#a18b80',bottomShade:'#7e685e',ribbon:'#ba9282'},
 mist:{label:'薄雾蓝与杏白',top:'#d6e1e5',topShade:'#a4b9c4',bottom:'#c5b7a6',bottomShade:'#9e8d7b',ribbon:'#96acb8'},
 rose:{label:'玫瑰奶茶',top:'#e6d2cc',topShade:'#bba19d',bottom:'#83968a',bottomShade:'#61776a',ribbon:'#bf9695'},
 sage:{label:'雨后鼠尾草',top:'#cedbd0',topShade:'#9eb4a5',bottom:'#c1b3a3',bottomShade:'#998879',ribbon:'#86a18d'},
 lavender:{label:'晚风浅藤',top:'#d8d0e4',topShade:'#afa1bf',bottom:'#8f949f',bottomShade:'#6e7382',ribbon:'#ad99be'}
};
const defaults={wardrobe:'rose',scene:'linen',framing:'full',details:true,colors:{top:'#e6d2cc',bottom:'#83968a',hair:'#594033',accent:'#bf9695'}};
export function normalize(value){
 const v=value&&typeof value==='object'&&!Array.isArray(value)?value:{};
 return {wardrobe:typeof v.wardrobe==='string'&&Object.hasOwn(WARDROBES,v.wardrobe)||v.wardrobe==='custom'?v.wardrobe:'rose',
         scene:['linen','garden','night'].includes(v.scene)?v.scene:'linen',
         framing:['full','portrait'].includes(v.framing)?v.framing:'full',
         details:typeof v.details==='boolean'?v.details:true,colors:Object.fromEntries(Object.entries(defaults.colors).map(([k,d])=>[k,typeof v.colors?.[k]==='string'&&/^#[0-9a-fA-F]{6}$/.test(v.colors[k])?v.colors[k]:d]))};
}
const key='kele.avatar.appearance.v1';
function read(){try{return normalize(JSON.parse(localStorage.getItem(key)));}catch{return {...defaults};}}
let current=read();
export const appearance={get:()=>({...current}),update(value){
 current=normalize({...current,...(value&&typeof value==='object'?value:{})});
 try{localStorage.setItem(key,JSON.stringify(current));}catch{}
 dispatchEvent(new CustomEvent('kele:appearance',{detail:{...current}}));return {...current};
}};
addEventListener('storage',e=>{if(e.key===key){current=read();dispatchEvent(new CustomEvent('kele:appearance',{detail:{...current}}));}});
