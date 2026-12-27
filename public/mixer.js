'use strict';
// Two independently buffered decks. Gain changes run on the audio thread, even in a hidden tab.
class RadioMixer {
 constructor(first,second,ready){
  this.decks=[first,second];
  this.ready=ready;
  this.context=null;
  this.nodes=new Map();
  this.mix=null;
  this.volume=.7;
  this.tail=5.5;
 }
 unlock(){
  if(!this.context && window.AudioContext){
   const ctx=this.context=new AudioContext();
   this.master=ctx.createGain();
   this.master.gain.value=this.volume;
   this.master.connect(ctx.destination);
   for(const deck of this.decks){
    const node=ctx.createGain();
    ctx.createMediaElementSource(deck).connect(node).connect(this.master);
    deck.volume=1;
    this.nodes.set(deck,node.gain);
   }
  }
  if(this.context?.state==='suspended')this.context.resume().catch(()=>{});
 }
 setVolume(value){
  this.volume=value;
  if(this.context)this.master.gain.setTargetAtTime(value,this.context.currentTime,.015);
  else this.decks.forEach(d=>d.volume=value);
 }
 reset(deck,v){
  if(this.context){
   const param=this.nodes.get(deck),now=this.context.currentTime;
   param.cancelScheduledValues(now);
   param.setValueAtTime(v,now);
  }else deck.volume=this.volume*v;
 }
 stop(){
  const m=this.mix;
  if(!m)return;
  this.mix=null;
  clearTimeout(m.timer);
  m.outgoing.pause();
  this.reset(m.outgoing,0);
  this.reset(m.incoming,1);
 }
 async blend(outgoing,incoming,duration,automatic){
  const m=this.mix={outgoing,incoming};
  this.reset(incoming,0);
  try{
   await incoming.play();
  }catch(e){
   if(m!==this.mix)return;
   this.stop();
   this.ready(e);
   return;
  }
  if(m!==this.mix)return;
  // The files already have a gentle 7.5 s release. Leave room for it in the radio mix.
  const length=Math.max(.08,Math.min(duration,outgoing.duration-outgoing.currentTime||duration));
  const curve=x=>[Math.cos(x*Math.PI/2),Math.sin(x*Math.PI/2)];
  const levels=x=>automatic?curve(x**1.25).map((v,i)=>i===0?Math.sqrt(v):Math.sin(x**.82*Math.PI/2)):curve(x);
  if(this.context){
   const t=this.context.currentTime;
   const a=this.nodes.get(outgoing),b=this.nodes.get(incoming);
   this.reset(outgoing,1);
   this.reset(incoming,0);
   for(let i=1;i<=64;i++){
    const [oldVol,newVol]=levels(i/64),end=t+length*i/64;
    a.linearRampToValueAtTime(oldVol,end);
    b.linearRampToValueAtTime(newVol,end);
   }
  }
  const start=performance.now();
  const finish=()=>{
   if(m!==this.mix)return;
   if(!this.context){
    const x=Math.min(1,(performance.now()-start)/(1000*length));
    const [a,b]=levels(x);
    outgoing.volume=this.volume*a;
    incoming.volume=this.volume*b;
    if(x<1){m.timer=setTimeout(finish,25);return}
   }
   this.stop();
   this.ready();
  };
  m.timer=setTimeout(finish,this.context?1000*length+35:20);
 }
}
