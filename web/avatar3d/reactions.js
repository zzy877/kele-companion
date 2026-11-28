// Display cues from the current line only; these never change persona or stored emotion.
export function reactionFor(text){
 const value=String(text||'').slice(0,2000)
  .replace(/“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"/g,'')
  .replace(/(?:已经|现在|其实)?(?:没有|没|并不|不再|不怎么|不太|不)(?:那么|很)?(?:难过|难受|委屈|伤心|担心|喜欢你|想你)(?:了)?/g,'')
  .replace(/(?:没有|并没有|不是|不再)不开心(?:了)?/g,'');
 if(/难过|难受|不(?:太|怎么)?开心|委屈|伤心|别着急|慢慢来|辛苦|累了|心疼|担心|没关系|不舒服|抱抱/.test(value))return 'gentle';
 if(/哈哈|嘿嘿|太好了|真好|恭喜|开心|好耶|喜欢你|想你|谢谢|好喜欢/.test(value))return 'bright';
 if(/让我想想|想一下|我想了想|或许|可能是|想一想/.test(value))return 'thoughtful';
 return 'neutral';
}
