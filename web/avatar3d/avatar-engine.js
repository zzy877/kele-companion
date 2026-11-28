import * as THREE from 'three';
import {GLTFLoader} from './vendor/GLTFLoader.js';
import {VRMLoaderPlugin, VRMUtils} from './vendor/three-vrm.module.js';
import {WARDROBES} from './appearance.js';

export const ACTIONS={idle:{duration:5,frames:120,loop:true},walk:{duration:1.25,frames:60,loop:true},turn:{duration:.8,frames:40},
 wave:{duration:2.8,frames:100},stretch:{duration:3.8,frames:120},look:{duration:3.4,frames:100},happy:{duration:3.0,frames:100},
 yawn:{duration:3.8,frames:120},nod:{duration:2.6,frames:90},hair:{duration:3.6,frames:110},heart:{duration:3.4,frames:110},
 sitdown:{duration:1.8,frames:80},sit:{duration:5,frames:120,loop:true},standup:{duration:1.8,frames:80},
 listen:{duration:3.8,frames:110},ponder:{duration:4.2,frames:120},explain:{duration:4.0,frames:120},
 greet:{duration:3.8,frames:120},settle:{duration:5.8,frames:160},breeze:{duration:5.2,frames:140},shoulder:{duration:4.6,frames:130},read:{duration:5.6,frames:150},reassure:{duration:4.4,frames:130},sway:{duration:5.2,frames:150}};
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
const ease=x=>{x=clamp(x);return x*x*x*(x*(x*6-15)+10)};
const lerp=THREE.MathUtils.lerp;

export class KeleAvatar extends EventTarget {
 constructor(container,{manual=false,transparent=true,width,height,view='full',modelUrl='/avatar3d/sample.vrm',customModel=false}={}){
  super();this.modelUrl=modelUrl;this.customModel=customModel;this.container=container;this.manual=manual;this.view=view;this.clock=0;this.gesture=null;this.state='idle';this.energy=0;
  this.gaze=new THREE.Vector2();this.smoothGaze=new THREE.Vector2();this.targetMouth=0;this.mouth=0;this.facing=0;
  this.reaction='neutral';this.reactionUntil=0;this.softMotion=false;this.face={happy:.13,relaxed:.08};this.nextBlink=3+Math.random()*3;this.blinkAt=-10;this.wardrobe='rose';this.detailVisible=true;
  this.eyeDrift=new THREE.Vector2();this.eyeTarget=new THREE.Vector2();this.nextEyeShift=2;this.eyeSeed=Math.random()*Math.PI*2;
  this.materials=new Map();this.poseTargets={};this.poseEuler=new THREE.Euler(0,0,0,'XYZ');
  this.fingerEuler=new THREE.Euler();this.fingerQuaternion=new THREE.Quaternion();
  this.renderer=new THREE.WebGLRenderer({alpha:transparent,antialias:true,powerPreference:'low-power',preserveDrawingBuffer:manual});
  this.renderer.setPixelRatio(manual?1:Math.min(devicePixelRatio||1,1.8));this.renderer.setClearColor(0x000000,0);
  this.renderer.outputColorSpace=THREE.SRGBColorSpace;this.renderer.toneMapping=THREE.NoToneMapping;
  this.renderer.domElement.setAttribute('aria-label','可乐的3D虚拟形象');this.renderer.domElement.className='kele-3d-canvas';
  container.append(this.renderer.domElement);this.scene=new THREE.Scene();
  this.contextLost=false;
  this.renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();this.contextLost=true;this.dispatchEvent(new Event('render-unavailable'));});
  this.renderer.domElement.addEventListener('webglcontextrestored',()=>{if(this.stopped)return;this.contextLost=false;this.last=performance.now();this.resize();this.dispatchEvent(new Event('render-restored'));});
  this.scene.add(new THREE.HemisphereLight(0xfff4e7,0x8793a0,1.0));
  const key=new THREE.DirectionalLight(0xfff2e1,1.45);key.position.set(-2,3,4);this.scene.add(key);this.keyLight=key;
  const rim=new THREE.DirectionalLight(0xe3ecff,.55);rim.position.set(2,2,-2);this.scene.add(rim);this.rimLight=rim;
  const fill=new THREE.DirectionalLight(0xffe6dc,.22);fill.position.set(2,1.5,3);this.scene.add(fill);
  this.camera=new THREE.PerspectiveCamera(27,1,.01,30);this.bones={};this.base={};this.pose={};
  this.resize=()=>{const w=width||this.container.clientWidth||360,h=height||this.container.clientHeight||520;this.renderer.setSize(w,h,false);this.camera.aspect=w/h;this.camera.updateProjectionMatrix();this.frameCamera()};
  this.observer=new ResizeObserver(this.resize);this.observer.observe(container);this.resize();
  this.pointer=e=>{const b=this.container.getBoundingClientRect();this.gaze.set(clamp((e.clientX-b.left)/b.width*2-1,-1,1),clamp((e.clientY-b.top)/b.height*2-1,-1,1))};
  this.renderer.domElement.addEventListener('pointermove',this.pointer);this.renderer.domElement.addEventListener('pointerleave',()=>this.gaze.set(0,0));
  this.ready=this.load();this.last=performance.now();this.stopped=false;this.lastIdleGesture=0;this.nextIdle=18+Math.random()*14;
  this.animate=now=>{if(this.stopped)return;this.raf=requestAnimationFrame(this.animate);if(this.contextLost||document.hidden||!this.container.getClientRects().length){this.last=now;return;}if(now-this.last<30)return;const dt=Math.min(.08,Math.max(.001,(now-this.last)/1000));this.last=now;this.update(dt);};
  if(!manual)this.raf=requestAnimationFrame(this.animate);
 }
 async load(){
  const loader=new GLTFLoader();loader.register(parser=>new VRMLoaderPlugin(parser));
  const gltf=await loader.loadAsync(this.modelUrl);this.vrm=gltf.userData.vrm;
  VRMUtils.removeUnnecessaryVertices(gltf.scene);VRMUtils.combineSkeletons(gltf.scene);VRMUtils.rotateVRM0(this.vrm);
  this.scene.add(this.vrm.scene);
  this.cushion=new THREE.Mesh(new THREE.CylinderGeometry(.29,.31,.48,40),new THREE.MeshStandardMaterial({color:0xc3b7a3,roughness:1}));
  this.cushion.position.set(0,.24,-.07);this.scene.add(this.cushion);this.cushion.visible=false;
  this.vrm.scene.traverse(object=>{
   if(object.isMesh){object.frustumCulled=false;for(const material of Array.isArray(object.material)?object.material:[object.material]){
    if(!material)continue;
    this.materials.set(material.name,material);
    if(!this.customModel&&material.name==='Bottoms_01_CLOTH'){material.map=null;material.color?.set('#89988a');material.shadeMultiplyTexture=null;material.shadeColorFactor?.set('#65796b');material.needsUpdate=true;}
    if(!this.customModel&&(material.name==='HairBack_00_HAIR'||material.name==='Hair_00_HAIR')){material.color?.set('#d9c9c0');material.shadeColorFactor?.set('#a39793');}
    if(!this.customModel&&material.outlineColorFactor){material.outlineColorFactor.set('#74645e');material.outlineWidthFactor*=.72;}
   }}
  });
  for(const [name,{node}]of Object.entries(this.vrm.humanoid.normalizedHumanBones)){this.bones[name]=node;this.base[name]={position:node.position.clone(),quaternion:node.quaternion.clone()};this.poseTargets[name]=new THREE.Quaternion();}
  if(!this.customModel)this.addAccessories();
  this.addBook();
  this.setAppearance({wardrobe:this.wardrobe,details:this.detailVisible});
  this.baseHips=this.bones.hips.position.clone();this.vrm.expressionManager.setValue('happy',.15);
  for(let i=0;i<24;i++)this.sample('idle',0,1/60,true);
  if(this.customModel){const box=new THREE.Box3().setFromObject(this.vrm.scene);const height=box.max.y-box.min.y;if(height>0&&Number.isFinite(height)){const factor=1.62/height;this.vrm.scene.scale.multiplyScalar(factor);this.vrm.scene.position.y-=box.min.y*factor;}}
  this.height=1.62;this.frameCamera();this.loaded=true;this.renderer.render(this.scene,this.camera);this.dispatchEvent(new Event('ready'));return this;
 }
 addAccessories(){
  const gold=new THREE.MeshStandardMaterial({color:0xc7a678,roughness:.38,metalness:.35});
  const rose=new THREE.MeshStandardMaterial({color:0xcfaea6,roughness:.72});this.ribbonMaterial=rose;
  const pearl=new THREE.MeshStandardMaterial({color:0xffeee1,roughness:.28,metalness:.08});
  const clip=new THREE.Group();this.hairpin=clip;this.accessories=[clip];clip.name='kele-rose-hairpin';clip.position.set(-.115,.112,.04);clip.rotation.z=-.35;
  for(const side of [-1,1]){
   const petal=new THREE.Mesh(new THREE.SphereGeometry(1,18,12),rose);petal.scale.set(.017,.011,.005);petal.position.set(side*.014,0,0);petal.rotation.z=side*.32;clip.add(petal);
   const tail=new THREE.Mesh(new THREE.SphereGeometry(1,14,10),rose);tail.scale.set(.005,.016,.003);tail.position.set(side*.009,-.014,-.002);tail.rotation.z=side*.34;clip.add(tail);
  }
  const center=new THREE.Mesh(new THREE.SphereGeometry(.0045,14,10),gold);center.position.z=.006;clip.add(center);
  const bead=new THREE.Mesh(new THREE.SphereGeometry(.003,14,10),pearl);bead.position.set(0,0,.009);clip.add(bead);this.bones.head.add(clip);
  for(const side of [-1,1]){
   const earring=new THREE.Group();earring.name='kele-pearl';earring.position.set(side*.106,-.024,.008);this.bones.head.add(earring);this.accessories.push(earring);
   const ring=new THREE.Mesh(new THREE.TorusGeometry(.0045,.0008,6,16),gold);earring.add(ring);
   const drop=new THREE.Mesh(new THREE.SphereGeometry(.004,14,10),pearl);drop.scale.y=1.18;drop.position.set(0,-.007,.001);earring.add(drop);
  }
  const pendant=new THREE.Group();pendant.name='kele-small-keepsake';
  const chest=this.bones.upperChest||this.bones.chest;
  if(chest){
   const arc=new THREE.Mesh(new THREE.TorusGeometry(.046,.0007,6,36,Math.PI),gold);arc.rotation.z=Math.PI;arc.position.set(0,.085,.09);pendant.add(arc);
   const stone=new THREE.Mesh(new THREE.SphereGeometry(.0045,14,12),pearl);stone.scale.set(.8,1.2,.5);stone.position.set(0,.034,.093);pendant.add(stone);
   chest.add(pendant);this.accessories.push(pendant);this.pendant=pendant;
  }
 }
 setAppearance({wardrobe=this.wardrobe,details=this.detailVisible,scene='linen',colors={}}={}){
  this.wardrobe=typeof wardrobe==='string'&&Object.hasOwn(WARDROBES,wardrobe)?wardrobe:'rose';this.detailVisible=typeof details==='boolean'?details:true;const p=wardrobe==='custom'?{top:colors.top,topShade:colors.top,bottom:colors.bottom,bottomShade:colors.bottom,ribbon:colors.accent}:WARDROBES[this.wardrobe];
  if(!this.customModel&&wardrobe==='custom'){for(const name of ['HairBack_00_HAIR','Hair_00_HAIR']){const hair=this.materials.get(name);if(/^#[0-9a-fA-F]{6}$/.test(colors.hair||''))hair?.color?.set(colors.hair);}}
  for(const [name,color,shade]of [['Tops_01_CLOTH',p.top,p.topShade],['Bottoms_01_CLOTH',p.bottom,p.bottomShade]]){
   const material=this.materials.get(name);if(!this.customModel){material?.color?.set(color);material?.shadeColorFactor?.set(shade);}
  }
  this.ribbonMaterial?.color.set(p.ribbon);for(const item of this.accessories||[])item.visible=this.detailVisible;
  this.bookCover?.color.set(p.bottom);
  this.lightTarget=scene==='night'?{key:1.06,rim:.72,color:0xffe6d0}:scene==='garden'?{key:1.32,rim:.48,color:0xf7f3de}:{key:1.45,rim:.55,color:0xfff2e1};
 }
 addBook(){
  this.book=new THREE.Group();this.scene.add(this.book);this.book.visible=false;
  const cover=new THREE.MeshStandardMaterial({color:0x83968a,roughness:.9});this.bookCover=cover;
  const paper=new THREE.MeshStandardMaterial({color:0xf8efd9,roughness:1});
  for(const side of [-1,1]){
   const half=new THREE.Group();half.rotation.y=side*.16;half.position.x=side*.075;
   const pages=new THREE.Mesh(new THREE.BoxGeometry(.147,.20,.014),paper);half.add(pages);
   const shell=new THREE.Mesh(new THREE.BoxGeometry(.154,.207,.006),cover);shell.position.z=-.011;half.add(shell);
   for(let i=0;i<5;i++){const line=new THREE.Mesh(new THREE.BoxGeometry(.105,.001,.001),cover);line.position.set(0,.064-i*.025,.008);half.add(line);}
   this.book.add(half);
  }
 }
 mount(container){this.container=container;container.append(this.renderer.domElement);this.observer.disconnect();this.observer.observe(container);this.resize();}
 setView(view){this.view=view;this.frameCamera();}
 frameCamera(){
  const portrait=this.view==='portrait';const y=portrait?1.36:.85;
  let distance=portrait?1.58:4.45;
  if(!portrait&&this.camera.aspect<.55)distance*=.55/this.camera.aspect;
  this.camera.position.set(0,y+.015,distance);this.camera.lookAt(0,y,0);
 }
 setState(state){this.state=state||'idle';}
 setMouth(value){this.targetMouth=Number.isFinite(value)?clamp(value):0;}
 react(kind){this.reaction=['bright','gentle','thoughtful'].includes(kind)?kind:'neutral';this.reactionUntil=this.clock+8;}
 setSoftMotion(value){this.softMotion=!!value;}
 play(name){if(typeof name!=='string'||!Object.hasOwn(ACTIONS,name))return;this.gesture={name,start:this.clock};return ACTIONS[name].duration;}
 update(dt){
  if(!this.vrm)return;dt=Number.isFinite(dt)?clamp(dt,.001,.08):1/60;this.clock+=dt;
  if(this.lightTarget){const f=1-Math.exp(-dt*2);this.keyLight.intensity=lerp(this.keyLight.intensity,this.lightTarget.key,f);this.rimLight.intensity=lerp(this.rimLight.intensity,this.lightTarget.rim,f);this.keyLight.color.lerp(new THREE.Color(this.lightTarget.color),f);}
  if(this.clock>this.nextBlink){this.blinkAt=this.clock;this.nextBlink=this.clock+3.2+Math.random()*4;}
  if(this.clock>this.nextEyeShift){const angle=this.clock*1.73+this.eyeSeed;this.eyeTarget.set(Math.sin(angle)*.8,Math.cos(angle*.71)*.35);this.nextEyeShift=this.clock+2.1+Math.random()*2.6;}
  this.eyeDrift.lerp(this.softMotion?new THREE.Vector2():this.eyeTarget,1-Math.exp(-dt*6));
  if(this.clock>this.reactionUntil)this.reaction='neutral';
  let action='idle',time=this.clock;
  if(this.gesture){action=this.gesture.name;time=this.clock-this.gesture.start;if(time>ACTIONS[action].duration&&!ACTIONS[action].loop){this.gesture=null;action='idle';time=this.clock;}}
  else if(this.state==='idle'&&this.reaction==='neutral'&&!this.softMotion&&this.clock-this.lastIdleGesture>this.nextIdle){const names=['look','hair','nod','listen','ponder','read','settle','greet','breeze','shoulder'].filter(n=>n!==this.lastIdleName);const name=names[Math.floor(Math.random()*names.length)];this.play(name);this.lastIdleName=name;this.lastIdleGesture=this.clock;this.nextIdle=28+Math.random()*24;}
  this.sample(action,time,dt,false);this.renderer.render(this.scene,this.camera);
 }
 sample(action,time,dt=1/60,immediate=false){
  if(!this.vrm)return;const clip=ACTIONS[action]||ACTIONS.idle;
  let u=clip.loop?(time/clip.duration)%1:clamp(time/clip.duration),a=Math.PI*2*u;
  const e=ease(u/.24)*ease((1-u)/.28),s=Math.sin,c=Math.cos,t=this.clock||time;
  const b=action==='walk'?a:t*1.25;
  const p={hips:[0,s(b)*.015,s(b)*.008],spine:[s(b)*.009,0,0],chest:[s(b)*.009,0,s(b)*.008],
   neck:[0,0,0],head:[s(b)*.014,s(b+.8)*.025,s(b+.4)*.015],
   leftUpperArm:[s(b)*.035,0,-1.32+s(b)*.015],rightUpperArm:[-s(b)*.035,0,1.32+s(b)*.015],
   leftLowerArm:[-.12,0,-.12],rightLowerArm:[-.12,0,.12],leftHand:[0,0,.02],rightHand:[0,0,-.02],
   leftUpperLeg:[0,0,-.015],rightUpperLeg:[0,0,.015],leftLowerLeg:[.025,0,0],rightLowerLeg:[.025,0,0],leftFoot:[-.025,0,0],rightFoot:[-.025,0,0]};
  let hipY=0;let smile=.13,relaxed=.08;
  if(action==='walk'){
   const phase=a;p.leftUpperLeg[0]=s(phase)*.34;p.rightUpperLeg[0]=-s(phase)*.34;
   p.leftLowerLeg[0]=Math.max(0,-s(phase))*.58;p.rightLowerLeg[0]=Math.max(0,s(phase))*.58;
   p.leftFoot[0]=-p.leftLowerLeg[0]*.32;p.rightFoot[0]=-p.rightLowerLeg[0]*.32;
   p.leftUpperArm[0]=-s(phase)*.24;p.rightUpperArm[0]=s(phase)*.24;p.leftLowerArm[0]=-.20;p.rightLowerArm[0]=-.20;
   p.hips[2]=s(phase)*.025;p.chest[1]=-s(phase)*.035;hipY=-Math.pow(s(phase),2)*.008;
  }else if(action==='wave'){
   p.rightUpperArm=[-.18,0,lerp(1.32,-.25,e)];p.rightLowerArm=[-.25*e,0,lerp(.12,-1.12,e)];p.rightHand=[-.1*e,s(a*2.5)*.24*e,s(a*3)*.18*e];p.head[2]-=.07*e;smile+=.32*e;
  }else if(action==='stretch'){
   p.leftUpperArm=[-.1,0,lerp(-1.32,1.23,e)];p.rightUpperArm=[-.1,0,lerp(1.32,-1.23,e)];p.leftLowerArm=[-.12,0,.28*e];p.rightLowerArm=[-.12,0,-.28*e];p.spine[0]-=.055*e;p.head[0]-=.065*e;relaxed+=.7*e;hipY=.006*e;
  }else if(action==='look'){
   p.head[1]+=s(a)*.27*e;p.head[2]+=s(a+.5)*.07*e;p.chest[1]+=s(a)*.04*e;
  }else if(action==='happy'){
   p.hips[2]+=s(a*2)*.035*e;p.chest[2]-=s(a*2)*.035*e;p.head[2]+=s(a*2-.4)*.08*e;
   p.leftLowerArm[0]-=.14*e;p.rightLowerArm[0]-=.14*e;smile+=.6*e;relaxed+=.12*e;hipY=-Math.pow(s(a*2),2)*.008*e;
  }else if(action==='yawn'||action==='hair'){
   const hair=action==='hair';p.rightUpperArm=[-.4*e,-.15*e,lerp(1.32,hair?-.45:.05,e)];p.rightLowerArm=[-.35*e,lerp(0,-.6,e),lerp(.12,-1.55,e)];p.rightHand=[.25*e,.15*e,.1*e];p.head[2]+=(hair?-.08:.04)*e;if(!hair){relaxed+=.85*e;this.targetMouth=.3*e;}
  }else if(action==='nod'){
   p.head[0]+=s(a*2)*.12*e;p.chest[0]+=s(a*2)*.018*e;smile+=.1*e;
  }else if(action==='heart'){
   p.leftUpperArm=[-.65*e,.2*e,lerp(-1.32,-1.05,e)];p.rightUpperArm=[-.65*e,-.2*e,lerp(1.32,1.05,e)];p.leftLowerArm=[-1.25*e,0,-.5*e];p.rightLowerArm=[-1.25*e,0,.5*e];p.head[2]-=.08*e;smile+=.5*e;
  }else if(action==='listen'){
   p.head[2]-=.085*e;p.head[0]+=.035*e;p.chest[0]+=.025*e;p.head[0]+=s(a*1.5)*.035*e;
   p.rightLowerArm[0]-=.12*e;p.leftLowerArm[0]-=.10*e;smile+=.09*e;relaxed+=.08*e;
  }else if(action==='ponder'){
   p.head[0]-=.035*e;p.head[1]+=.12*e;p.head[2]+=.04*e;
   p.rightUpperArm=[-.3*e,-.1*e,lerp(1.32,.9,e)];p.rightLowerArm=[-.75*e,-.1*e,.16];p.rightHand=[-.08*e,.12*e,-.12*e];
   p.chest[1]+=.035*e;smile=.08;relaxed+=.15*e;
  }else if(action==='explain'){
   const beat=s(a*1.3)*e;
   p.leftUpperArm=[-.3*e,.08*e,lerp(-1.32,-1.05,e)];p.rightUpperArm=[(-.35+.07*s(a))*e,-.08*e,lerp(1.32,1.02,e)];
   p.leftLowerArm=[-.55*e,.15*e,-.14];p.rightLowerArm=[(-.65+.10*s(a-.4))*e,-.15*e,.14];
   p.leftHand=[.1*e,.2*e,-.08*e];p.rightHand=[.1*e,-.2*e,.08*e];p.head[0]+=.035*beat;p.head[2]-=.025*e;smile+=.18*e;
  }else if(action==='greet'){
   p.head[2]-=.06*e;p.chest[0]+=.045*e;p.spine[0]+=.025*e;
   p.leftUpperArm=[-.22*e,.08*e,lerp(-1.32,-1.10,e)];p.rightUpperArm=[-.22*e,-.08*e,lerp(1.32,1.10,e)];
   p.leftLowerArm=[-.72*e,.20*e,-.18];p.rightLowerArm=[-.72*e,-.20*e,.18];
   p.leftHand=[.08*e,.10*e,-.08*e];p.rightHand=[.08*e,-.10*e,.08*e];smile+=.28*e;
  }else if(action==='settle'){
   const breath=s(a)*e;p.chest[0]+=.04*breath;p.spine[0]-=.018*breath;p.head[0]+=.04*e;
   p.leftUpperArm[0]-=.025*e;p.rightUpperArm[0]-=.025*e;p.hips[2]+=.012*e;
   relaxed+=.45*e;smile+=.08*e;
  }else if(action==='breeze'){
   const turn=s(Math.PI*u)*e;p.head[1]+=.22*turn;p.head[0]-=.055*turn;p.head[2]-=.025*e;
   p.chest[1]+=.065*turn;p.spine[2]+=.015*e;p.hips[2]-=.012*e;
   p.leftLowerArm[0]-=.06*e;p.rightLowerArm[0]-=.06*e;relaxed+=.32*e;smile+=.08*e;
  }else if(action==='shoulder'){
   const roll=s(a)*e;p.chest[0]+=.035*roll;p.spine[0]-=.02*roll;p.head[2]+=s(a-.35)*.04*e;
   p.leftUpperArm[0]-=.07*roll;p.rightUpperArm[0]-=.07*roll;
   p.leftUpperArm[2]+=.065*e;p.rightUpperArm[2]-=.065*e;p.leftLowerArm[0]-=.10*e;p.rightLowerArm[0]-=.10*e;
   p.leftHand[1]+=.08*roll;p.rightHand[1]-=.08*roll;relaxed+=.28*e;smile+=.07*e;
  }else if(action==='read'){
   p.head[0]+=.19*e;p.head[1]+=s(a*.6)*.035*e;p.neck[0]+=.035*e;
   p.leftUpperArm=[-.487*e,.246*e,lerp(-1.32,-1.10,e)];p.rightUpperArm=[-.487*e,-.246*e,lerp(1.32,1.10,e)];
   p.leftLowerArm=[lerp(-.12,-.30,e),-1.456*e,lerp(-.12,-.90,e)];p.rightLowerArm=[lerp(-.12,-.30,e),1.456*e,lerp(.12,.90,e)];
   p.leftHand=[-.12*e,-.10*e,.06*e];p.rightHand=[-.12*e,.10*e,-.06*e];smile=.09;relaxed=.18;
  }else if(action==='reassure'){
   const flutter=s(a*1.4)*e;
   p.rightUpperArm=[-.30*e,0,lerp(1.32,.92,e)];p.rightLowerArm=[-.85*e,-.12*e,.12];
   p.rightHand=[.07*e,.20*flutter,.10*flutter];p.head[2]-=.055*e;p.head[0]+=.035*e;smile+=.14*e;relaxed+=.16*e;
  }else if(action==='sway'){
   const sway=s(a*1.5)*e;p.hips[2]+=.045*sway;p.chest[2]-=.035*sway;p.chest[1]+=.06*sway;p.head[2]+=.045*s(a*1.5-.5)*e;
   p.leftUpperArm[0]-=.08*e;p.rightUpperArm[0]-=.08*e;p.leftLowerArm[0]-=.32*e;p.rightLowerArm[0]-=.32*e;
   p.leftHand[1]+=.12*sway;p.rightHand[1]-=.12*sway;hipY-=.006*Math.pow(s(a*1.5),2)*e;smile+=.35*e;
  }
  let seated=action==='sit'?1:action==='sitdown'?ease(u):action==='standup'?1-ease(u):0;
  this.cushion.visible=seated>.01;this.cushion.scale.setScalar(Math.max(.01,seated));
  if(seated){hipY-=.33*seated;p.leftUpperLeg=[-1.25*seated,-.18*seated,-.12*seated];p.rightUpperLeg=[-1.25*seated,.18*seated,.12*seated];p.leftLowerLeg=[1.5*seated,0,0];p.rightLowerLeg=[1.5*seated,0,0];p.leftFoot=[-.2*seated,0,0];p.rightFoot=[-.2*seated,0,0];p.spine[0]+=.05*seated;p.leftUpperArm[0]-=.4*seated;p.rightUpperArm[0]-=.4*seated;p.leftLowerArm[0]-=.25*seated;p.rightLowerArm[0]-=.25*seated;}
  if(action==='turn'){p.hips[1]+=(ease(u)-.5)*.16;p.head[1]+=(ease(u)-.5)*.25;}
  if(this.state==='listening'){p.head[2]-=.035;p.head[0]+=.02+s(t*.85)*.009;p.chest[0]+=.008;}
  if(this.state==='thinking'){p.head[0]-=.035;p.head[1]+=.08;}
  if(this.state==='speaking'){const emphasis=.4+this.mouth*.6;p.head[0]+=s(t*2.5)*.022*emphasis;p.head[2]+=s(t*1.1)*.012;p.leftUpperArm[0]+=s(t*1.8)*.045*emphasis;p.rightUpperArm[0]-=s(t*1.8-.6)*.04*emphasis;}
  const follow=immediate?1:1-Math.exp(-dt*11);this.smoothGaze.lerp(this.gaze,immediate?1:1-Math.exp(-dt*3.3));p.head[1]+=this.smoothGaze.x*.12;p.head[0]+=this.smoothGaze.y*.055;
  if(!this.manual&&this.softMotion){for(const [name,angles]of Object.entries(p))for(let axis=0;axis<3;axis++){const rest=axis===2&&name==='leftUpperArm'?-1.32:axis===2&&name==='rightUpperArm'?1.32:0;angles[axis]=rest+(angles[axis]-rest)*.35;}}
  for(const [name,angles]of Object.entries(p)){const bone=this.bones[name];if(!bone)continue;this.poseEuler.set(...angles,'XYZ');const target=this.poseTargets[name].setFromEuler(this.poseEuler).premultiply(this.base[name].quaternion);const speed=/Hand|Arm/.test(name)?7:/head|neck/.test(name)?9:6;bone.quaternion.slerp(target,immediate?1:1-Math.exp(-dt*speed));}
  this.bones.hips.position.y=lerp(this.bones.hips.position.y,this.baseHips.y+hipY,follow);
  for(const side of ['left','right'])for(const [index,finger]of ['Index','Middle','Ring','Little'].entries())for(const part of ['Proximal','Intermediate','Distal']){const name=side+finger+part,bone=this.bones[name];if(bone){let curl=.08+index*.008+s(b*.65+index*.5)*.006;if(action==='read')curl+=.12*e;if(action==='reassure')curl*=1-.5*e;const amount=(side==='left'?-curl:curl)*(part==='Proximal'?1:.7);this.fingerEuler.set(0,0,amount);this.fingerQuaternion.setFromEuler(this.fingerEuler).premultiply(this.base[name].quaternion);bone.quaternion.slerp(this.fingerQuaternion,immediate?1:1-Math.exp(-dt*8));}}
  const blinkPhase=this.manual?(t%5.1)-4.35:this.clock-this.blinkAt;
  // A quick close and slower release looks softer than a symmetric flash.
  const blink=blinkPhase>0&&blinkPhase<.27?(blinkPhase<.085?ease(blinkPhase/.085):1-ease((blinkPhase-.085)/.185)):0;
  if(this.state!=='speaking'&&action!=='yawn')this.targetMouth=0;
  this.mouth=lerp(this.mouth,this.targetMouth,immediate?1:1-Math.exp(-dt*18));
  if(!this.manual){
   if(this.reaction==='gentle'){smile=.04;relaxed=.23;}
   else if(this.reaction==='bright'){smile=Math.max(smile,.42);relaxed=.12;}
   else if(this.reaction==='thoughtful'){smile=.06;relaxed=.18;}
   this.face.happy=lerp(this.face.happy,smile,1-Math.exp(-dt*3));this.face.relaxed=lerp(this.face.relaxed,relaxed,1-Math.exp(-dt*3));
   smile=this.face.happy;relaxed=this.face.relaxed;
  }
  for(const [name,value]of Object.entries({happy:smile,relaxed,blink,aa:this.mouth*.8,ou:this.mouth*.12,ih:this.mouth*.08}))this.vrm.expressionManager.setValue(name,value);
  if(this.vrm.lookAt){const micro=this.softMotion?0:1;const eyes=this.manual?{x:0,y:0}:this.eyeDrift;this.vrm.lookAt.yaw=this.smoothGaze.x*4+(s(b*.5)*.9+eyes.x)*micro+(action==='ponder'?3*e:action==='breeze'?2*e:0);this.vrm.lookAt.pitch=this.smoothGaze.y*2+(s(b)*.35+eyes.y)*micro;}
  if(this.hairpin)this.hairpin.rotation.z=-.35+s(b-.35)*.018*(this.softMotion ? .25 : 1);
  if(this.book){this.book.visible=action==='read'&&e>.03;this.book.position.set(0,1.12+s(b)*.002,.23);this.book.rotation.set(-.45+s(a*.6)*.015,0,0);this.book.scale.setScalar(action==='read'?Math.max(.001,e):.001);}
  // Constraints refer to raw world transforms. Updating matrices first avoids stiff shirt seams.
  this.vrm.scene.updateMatrixWorld(true);this.vrm.update(dt);this.vrm.scene.updateMatrixWorld(true);
 }
 renderPose(action,time,dt=1/60){this.clock=time;this.sample(action,time,dt,true);this.vrm.scene.updateMatrixWorld(true);this.vrm.update(dt);this.renderer.render(this.scene,this.camera);}
 dispose(){this.stopped=true;cancelAnimationFrame(this.raf);this.observer.disconnect();VRMUtils.deepDispose(this.scene);this.renderer.dispose();this.renderer.domElement.remove();}
}
