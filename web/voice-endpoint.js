'use strict';
// Hysteresis keeps a breath or a quiet syllable from repeatedly opening a new phrase.
class KeleVoiceEndpoint {
 constructor({pause=900,soft=false}={}){this.pause=Number.isFinite(pause)?Math.min(2500,Math.max(450,pause)):900;this.soft=!!soft;this.noise=.003;this.elapsed=0;this.lastSpeech=null;this.audible=0;this.onset=0;this.started=false;}
 step(rms,ms){
  const elapsed=Number.isFinite(ms)?Math.max(0,ms):0;this.elapsed+=elapsed;
  // Wall time bounds recording even in background tabs. Sparse samples only
  // prove one short observation, never a long stretch of continuous speech.
  ms=elapsed>250?50:Math.min(200,elapsed);if(elapsed>2000)this.onset=0;
  rms=Number.isFinite(rms)?Math.max(0,rms):0;
  const threshold=Math.max(this.soft?.0045:.008,Math.min(this.soft?.016:.025,this.noise*(this.soft?1.8:2.4)));
  const voiced=rms>threshold*(this.started?.72:1);
  if(voiced){this.onset+=ms;this.audible+=ms;if(this.onset>=100)this.started=true;if(this.started)this.lastSpeech=this.elapsed;}
  else {this.onset=0;if(!this.started)this.noise=this.noise*.98+Math.min(rms,.015)*.02;}
  return {voiced,started:this.started,valid:this.started&&this.audible>=200,
   done:this.elapsed>=32000||(!this.started&&this.elapsed>=12000)||(this.started&&this.elapsed-this.lastSpeech>=this.pause)};
 }
}
window.KeleVoiceEndpoint=KeleVoiceEndpoint;
