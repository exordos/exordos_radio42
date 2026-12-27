'use strict';
const $=id=>document.getElementById(id);
const paths={
 radio:'M8.2 8.2a5.4 5.4 0 0 0 0 7.6m7.6 0a5.4 5.4 0 0 0 0-7.6M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
 book:'M12 5Q7 2 2 4v15q5-2 10 1 5-3 10-1V4q-5-2-10 1v15',
 heart:'M12 21 3.8 13A5.9 5.9 0 0 1 12 4.6 5.9 5.9 0 0 1 20.2 13Z',
 lyrics:'M3 5h14M3 10h10M3 15h7M3 20h5M19 17V9l3 1M19 17a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0',
 download:'M12 3v12m-5-5 5 5 5-5M4 16v4q0 1 1 1h14q1 0 1-1v-4',
 play:'M6 4.3Q6 2 8.2 3.3L20 10.6q2.1 1.4 0 2.8L8.2 20.7Q6 22 6 19.7Z',
 pause:'M5 4h5v16H5zM14 4h5v16h-5z',
 prev:'M20 5.1Q20 3 18.3 4.1L7 11Q5 12 7 13l11.3 6.9Q20 21 20 18.9ZM3 4h2.7v16H3z',
 next:'M4 5.1Q4 3 5.7 4.1L17 11q2 1 0 2L5.7 19.9Q4 21 4 18.9ZM21 4h-2.7v16H21z',
 volume:'M3 9h4l5-4v14l-5-4H3ZM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14',
 mute:'M3 9h4l5-4v14l-5-4H3ZM16 10l5 5m0-5-5 5',
 shuffle:'M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2q3 0 5-3M14 9q2-3 4-3h3m-3-3 3 3-3 3',
 close:'M6 6l12 12M6 18 18 6',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
 info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.4',
 queue:'M3 5h16M3 11h10M3 17h7M16 14l5 3-5 3z',arrow:'M9 5l7 7-7 7'
};
function icon(key){
 const filled=['prev','next','play','pause'].includes(key);
 return '<svg viewBox="0 0 24 24" aria-hidden="true" fill="'+(filled?'currentColor':'none')+'" stroke="'+(filled?'none':'currentColor')+'" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(i=>i.innerHTML=icon(i.dataset.icon));
let audio=$('audio'),pre=$('preload');
const tab=crypto.randomUUID(), mixer=new RadioMixer(audio,pre,err=>{
 if(err && err.name!=='AbortError')tip('Нажми «Слушать», чтобы продолжить');
 prime();
});
const colors=['#f34b20','#b186dd','#f8ae15','#76a8ff','#ec3826','#8bc2ad'];
const bars='<span class="bars" aria-hidden="true"><b></b><b></b><b></b><b></b><b></b></span>';
let library,keys,state,current,auto=localStorage.getItem('auto')!=='0',previous=[];
let requested=null,likesMode=false,dialogSong=null,desired=null,requests=0,applied=0,notifyTimer,retryTimer;
const fmt=t=>Math.floor(t/60)+':'+String(Math.floor(t%60)).padStart(2,'0');
const src=t=>'/audio/'+t.id+'.mp3';
const track=id=>state.tracks.find(t=>t.id===id);
const song=t=>library.songs[t.song];
const genreName=g=>library.genres[g];
// The initial rock recordings used the alternative rock preset before style IDs were stored.
const styleId=t=>t?.style||(t?.genre==='rock'?'alt':'');
const styleName=t=>library.rockStyles?.[styleId(t)]||'';
const band=s=>s.artist||s.author;
const channel=t=>styleName(t)||genreName(t.genre);
const catalogHeaders={'X-Radio-Catalog':'rock-1'};
const escape=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const norm=s=>s.trim().toLowerCase().replaceAll('ё','е');
const art=g=>'--x:'+(keys.indexOf(g)%3*50)+'%;--y:'+(keys.indexOf(g)>2?100:0)+'%;--vinyl:'+colors[keys.indexOf(g)];
function tip(msg){
 clearTimeout(notifyTimer); $('toast').textContent=msg; $('toast').hidden=false;
 notifyTimer=setTimeout(()=>$('toast').hidden=true,3600);
}
function label(b,t){b.title=t;b.setAttribute('aria-label',t)}
function save(k,v){localStorage.setItem(k,v)}
async function action(obj,quiet=false){
 const n=++requests;
 try{
  let response=await fetch(obj?'/api/action':'/api/state',obj?{method:'POST',headers:{...catalogHeaders,'Content-Type':'application/json'},body:JSON.stringify(obj)}:{headers:catalogHeaders});
  const newState=await response.json();
  if(!response.ok)throw Error(newState.error||'Радио недоступно');
  if(n<applied)return true;
  applied=n;
  const before=state;
  state=newState;
  if(current){
   const made=track(state.completed);
   if(desired && made && made.id!==desired.prev && made.song===desired.song && made.genre===desired.genre){
    desired=null;
    if($('dialog').open && dialogSong===made.song)$('dialog').close();
    if(!audio.paused){
     requested=made.id;
     tip('Новая версия прозвучит после текущей песни');
    }else{
     tip('Новая версия готова');
     start(made,true,false);
    }
   }
   if(desired && state.issue==='error' && !state.task && !state.manual){desired=null;tip('Генерация не удалась. Попробуй ещё раз.')}
   if(before?.likes.join()!==state.likes.join() || before?.tracks.length!==state.tracks.length)renderFavorites();
   refresh();prime();
  }
  return true;
 }catch(err){
  if(!quiet)tip(err.message==='Failed to fetch'?'Сервер радио недоступен':err.message);
  if(current && err.message==='Failed to fetch')$('status').textContent='Нет связи с сервером радио';
  return false;
 }
}
function pulse(){
 const id=audio.paused?null:current?.id;
 if(current)action({action:'pulse',tab,id,live:auto&&!likesMode},true);
}
function pick(genre,except){
 let options=state.tracks.filter(t=>t.genre===genre && t.id!==except);
 if(genre==='rock'){
  const last=track(except);
  const other=options.filter(t=>styleId(t)!==styleId(last));
  if(other.length)options=other;
  const fresh=options.filter(t=>!state.heard[t.id]);
  if(fresh.length)options=fresh;
  const newSongs=options.filter(t=>song(t).artist);
  // Start with the newly added releases, but allow older recordings between
  // repeats when the generator is busy and only a couple of styles are ready.
  if(newSongs.length && (fresh.length || !last))options=newSongs;
  if(!fresh.length && last){
   const recent=state.tracks.filter(t=>t.genre==='rock' && state.heard[t.id])
     .sort((a,b)=>state.heard[b.id]-state.heard[a.id]).slice(0,3).map(t=>t.id);
   const rested=options.filter(t=>!recent.includes(t.id));
   if(rested.length)options=rested;
  }
  const different=options.filter(t=>!last || (t.song!==last.song && band(song(t))!==band(song(last))));
  if(different.length)options=different;
 }
 options.sort((a,b)=>(state.heard[a.id]||0)-(state.heard[b.id]||0)||a.created-b.created);
 return options[0]||state.tracks.find(t=>t.genre===genre);
}
function following(){
 if(!current)return null;
 if(requested && track(requested))return track(requested);
 if(likesMode && state.likes.length)return track(state.likes[(state.likes.indexOf(current.id)+1)%state.likes.length]);
 return pick(current.genre,current.id);
}
function prime(){
 if(mixer.mix)return;
 const t=following();
 if(t && pre.getAttribute('src')!==src(t)){pre.src=src(t);pre.load()}
}
function refresh(){
 if(!current)return;
 for(const tile of document.querySelectorAll('.tile')){
  const waiting=!state.tracks.some(t=>t.genre===tile.dataset.genre);
  tile.disabled=waiting;
  tile.title=waiting?'Готовим первую полную песню':genreName(tile.dataset.genre);
 }
 const on=state.online;
 $('info').className=on==null?'':on?'online':'offline';
 $('model').textContent=on===false?'Локальная музыка':'ACE Music';
 const liked=state.likes.includes(current.id);
 $('like').setAttribute('aria-pressed',String(liked));
 label($('like'),liked?'Убрать из избранного':'В избранное');
 $('auto').setAttribute('aria-checked',String(auto));
 $('playLikes').disabled=!state.likes.length;
 const next=following();
 let status=next?.id===current.id?'Пока одна запись на станции':next?'Далее · '+song(next).title+' — '+band(song(next))+(styleName(next)?' · '+styleName(next):''):'';
 const j=state.task||state.manual;
 if(requested && next)status='Далее по заявке · '+song(next).title+' / '+channel(next);
 else if(j)status=(state.task?'Создаётся':'В очереди')+' · '+library.songs[j.song].title+' / '+channel(j)+(j.target?' · план '+fmt(j.target):'');
 else if(on===false)status='Модель недоступна · Играют сохранённые треки';
 else if(state.issue==='busy'&&!audio.paused&&auto)status='Модель занята · Играют сохранённые треки';
 else if(state.issue==='short')status='Версия короче трёх минут · Пробуем ещё раз';
 else if(state.issue==='error')status='Ошибка генерации · Играют сохранённые треки';
 $('status').textContent=status;
 if(dialogSong)updateOrder();
}
function renderPlayer(){
 const s=song(current);
 $('cover').style.cssText=art(current.genre);
 document.querySelector('.album').style.cssText=art(current.genre);
 $('station').textContent=styleName(current)?'Рок · '+styleName(current):genreName(current.genre);
 $('title').textContent=s.title;
 $('title').className=s.title.length>23?'longer':s.title.length>14?'long':'';
 $('author').textContent=s.artist?'Текст из песни · '+s.artist:'Слова · '+s.author;
 $('author').title='Слова · '+s.author;
 document.title=s.title+' — Радио 42';
 $('duration').textContent=fmt(Math.round(current.seconds));
 $('duration').title=(current.target?'План '+fmt(current.target)+' · ':'')+'Запись '+fmt(Math.round(current.seconds));
 $('download').href=src(current);
 $('download').download=s.title+' — '+channel(current)+' (Радио 42).mp3';
 document.querySelectorAll('.tile').forEach(b=>{
  const yes=b.dataset.genre===current.genre;
  b.classList.toggle('active',yes);b.setAttribute('aria-pressed',yes);
 });
 if('mediaSession' in navigator)navigator.mediaSession.metadata=new MediaMetadata({title:s.title,artist:band(s),album:'Радио 42 · '+channel(current)});
 refresh();progress();prime();
}
let attempt=0;
async function listen(){
 const a=++attempt;
 mixer.unlock();
 try{await audio.play()}catch(e){
  if(a===attempt && e.name!=='AbortError')tip('Нажми «Слушать», чтобы начать воспроизведение');
 }
}
function cue(deck,t){
 if(deck.getAttribute('src')!==src(t)){deck.src=src(t);deck.load()}
 else if(deck.currentTime>0)deck.currentTime=0;
}
function start(t,play=true,liked=false,history=true,automatic=false){
 if(!t){tip('Первая полная песня для этой станции ещё готовится');return}
 if(current && history && current.id!==t.id){previous.push(current.id);previous=previous.slice(-40)}
 const overlap=play && !audio.paused && !audio.ended && audio.readyState>=2;
 if(play)mixer.unlock();
 mixer.stop();
 ++attempt;
 current=t;likesMode=liked;requested=null;
 if(!automatic)desired=null;
 save('station',t.genre);save('track',t.id);
 if(overlap){
  [audio,pre]=[pre,audio];
  cue(audio,t);
  mixer.blend(pre,audio,automatic?mixer.tail:1.9,automatic);
 }else{
  cue(audio,t);
  mixer.reset(audio,1);
  if(play)listen();
 }
 renderPlayer();
}
function forward(automatic=false){
 const t=following();
 start(t,true,!requested&&likesMode&&state.likes.includes(t?.id),true,automatic===true);
}
function back(){
 let t;
 while(previous.length && !t)t=track(previous.pop());
 if(!t && audio.currentTime>3){audio.currentTime=0;return}
 start(t||following(),true,likesMode,false);
}
function toggle(){if(!current)return;desired=null;if(audio.paused)listen();else{mixer.stop();audio.pause()}}
function playback(){
 const running=!audio.paused;
 document.body.classList.toggle('playing',running);
 $('play').innerHTML=icon(running?'pause':'play');label($('play'),running?'Пауза':'Слушать');
 document.querySelectorAll('.tile').forEach(el=>{
  const pause=running && el.dataset.genre===current?.genre;
  el.querySelector('i').innerHTML=icon(pause?'pause':'play');
  label(el,(pause?'Пауза · ':'Слушать · ')+genreName(el.dataset.genre));
 });
 pulse();
}
function maybeAdvance(){
 if(!current||audio.paused||audio.seeking||audio.ended||mixer.mix)return;
 const left=audio.duration-audio.currentTime;
 if(left>0 && left<=mixer.tail && pre.readyState>=2)forward(true);
}
for(const deck of mixer.decks){
 deck.onplaying=()=>{if(deck===audio)playback()};
 deck.onpause=()=>{if(deck===audio && deck.paused && !deck.ended){mixer.stop();playback()}};
 deck.onended=()=>{if(deck===audio && deck.ended)forward(true)};
 deck.ontimeupdate=()=>{if(deck===audio){progress();maybeAdvance()}};
 deck.onloadedmetadata=()=>{if(deck===audio)progress()};
 deck.onerror=()=>{if(deck===audio && current)tip('Запись недоступна. Выбери другую песню.')};
}
function tune(g){if(!likesMode && current?.genre===g){toggle();return}start(pick(g))}
function setVolume(v){
 mixer.setVolume(v/100);$('volume').value=v;$('volume').style.setProperty('--vol',v+'%');
 $('mute').innerHTML=icon(v?'volume':'mute');label($('mute'),v?'Выключить звук':'Включить звук');
 save('volume',v);if(v)save('lastvol',v)
}
function progress(){
 if(!current)return;
 const canvas=$('wave').querySelector('canvas'),ctx=canvas.getContext('2d');
 const w=canvas.clientWidth,h=canvas.clientHeight,r=window.devicePixelRatio||1;
 if(!w||!h)return;
 if(canvas.width!==Math.round(w*r)||canvas.height!==Math.round(h*r)){canvas.width=Math.round(w*r);canvas.height=Math.round(h*r)}
 ctx.setTransform(r,0,0,r,0,0);ctx.clearRect(0,0,w,h);
 const sec=Number.isFinite(audio.duration)?audio.duration:current.seconds;
 const frac=Math.min(1,audio.currentTime/sec||0);
 $('now').textContent=fmt(audio.currentTime||0);$('duration').textContent=fmt(Math.round(sec));
 $('seek').value=frac*1000;$('seek').setAttribute('aria-valuetext',fmt(audio.currentTime||0)+' из '+fmt(Math.round(sec)));
 const count=Math.floor(w/4.85),p=current.peaks;
 for(let i=0;i<count;i++){
  const height=Math.max(3,h*Math.pow(p[Math.floor(i*p.length/count)]/100,2.4));
  ctx.fillStyle=i/count<=frac?'#eb4c1c':'#bcbab2';
  ctx.beginPath();ctx.roundRect(i*w/count,(h-height)/2,Math.max(1.5,w/count-2),height,1.5);ctx.fill();
 }
}
$('seek').oninput=e=>{mixer.stop();prime();if(Number.isFinite(audio.duration))audio.currentTime=audio.duration*e.target.value/1000;progress()};
new ResizeObserver(progress).observe($('wave'));
$('volume').oninput=e=>setVolume(+e.target.value);
$('mute').onclick=()=>setVolume(mixer.volume?0:Number(localStorage.getItem('lastvol')||70));
setVolume(Number(localStorage.getItem('volume')??70));
$('prev').onclick=back;$('next').onclick=forward;$('play').onclick=toggle;
$('like').onclick=async()=>{if(!current)return;const id=current.id;if(await action({action:'like',id}))tip(state.likes.includes(id)?'В избранном':'Убрано из избранного')};
$('auto').onclick=()=>{
 auto=!auto;save('auto',auto?'1':'0');pulse();refresh();
 tip(auto?'Генерация во время эфира включена':'Новые песни автоматически создаваться не будут');
};
$('shuffle').onclick=()=>{
 const opts=keys.filter(g=>g!==current.genre);tune(opts[Math.floor(Math.random()*opts.length)]);
};
window.addEventListener('keydown',e=>{
 if(e.code!=='Space'||e.repeat||$('dialog').open||e.target.closest('button,input,select,a,textarea'))return;
 e.preventDefault();toggle();
});
window.addEventListener('pagehide',()=>{
 if(current)fetch('/api/action',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'pulse',tab,id:null})}).catch(()=>{});
});
if('mediaSession' in navigator){
 for(const [key,f] of Object.entries({play:listen,pause:()=>audio.pause(),nexttrack:forward,previoustrack:back})){
  try{navigator.mediaSession.setActionHandler(key,f)}catch{}
 }
}
let view='all';
$('sources').onclick=e=>{
 const b=e.target.closest('button');
 if(!b)return;
 view=b.dataset.list;
 for(const f of $('sources').querySelectorAll('button'))f.setAttribute('aria-pressed',String(f===b));
 renderCatalog();
};
function renderCatalog(){
 const q=norm($('query').value);
 const rows=Object.values(library.songs)
   .filter(s=>view==='all'||(view==='songs'?s.artist:!s.artist))
   .filter(s=>norm([s.title,s.author,s.artist,s.album,s.text].filter(Boolean).join(' ')).includes(q))
   .sort((a,b)=>Number(!!b.artist)-Number(!!a.artist)||a.title.localeCompare(b.title,'ru'));
 $('count').textContent=rows.length;
 $('catalog').innerHTML=rows.map((s,i)=>'<div class="listrow"><span class="index">'+String(i+1).padStart(2,'0')+'</span><button class="main" data-song="'+s.id+'"><strong>'+escape(s.title)+'</strong><span>'+escape(s.artist?s.artist+' · '+s.album:s.author)+'</span></button><button class="end" aria-label="Открыть текст '+escape(s.title)+'" data-song="'+s.id+'"><i>'+icon('arrow')+'</i></button></div>').join('')||'<p class="empty">Ничего не нашлось. Попробуй другое слово.</p>';
}
$('query').oninput=renderCatalog;
$('catalog').onclick=e=>{const b=e.target.closest('[data-song]');if(b)openWords(b.dataset.song)};
function renderFavorites(){
 $('likedCount').textContent=state.likes.length||'';
 $('favorites').innerHTML=state.likes.map(track).filter(Boolean).map(t=>
  '<div class="listrow"><button class="art" style="'+art(t.genre)+'" data-play="'+t.id+'" aria-label="Слушать"></button>'+
  '<button class="main" data-play="'+t.id+'"><strong>'+escape(song(t).title)+'</strong><span>'+escape(band(song(t)))+' · '+channel(t)+'</span></button><span>'+fmt(Math.round(t.seconds))+'</span>'+
  '<a class="end" title="Скачать" download="'+escape(song(t).title)+' — '+genreName(t.genre)+'.mp3" href="'+src(t)+'"><i>'+icon('download')+'</i></a>'+
  '<button class="end red" data-remove="'+t.id+'" aria-label="Убрать из избранного"><i>'+icon('heart')+'</i></button></div>').join('')||'<p class="empty">Нажми на сердечко в плеере, чтобы сохранить любимую версию песни.</p>';
}
$('favorites').onclick=e=>{
 const b=e.target.closest('button');
 if(!b)return;
 if(b.dataset.play)start(track(b.dataset.play),true,true);
 else if(b.dataset.remove)action({action:'like',id:b.dataset.remove});
};
$('playLikes').onclick=()=>start(track(state.likes[0]),true,true);
function page(id){
 document.querySelectorAll('nav button').forEach(b=>{b.classList.toggle('selected',b.dataset.tab===id);b.setAttribute('aria-pressed',String(b.dataset.tab===id))});
 document.querySelectorAll('.page').forEach(p=>p.hidden=p.id!==id);
 if(id==='book')renderCatalog();
 if(id==='likes')renderFavorites();
 if(innerWidth<701 && id!=='air')$(id).scrollIntoView({block:'start',behavior:'smooth'});
}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>page(b.dataset.tab));
document.querySelector('.brand').onclick=e=>{e.preventDefault();page('air');window.scrollTo(0,0)};
function show(category,markup){
 $('category').textContent=category;
 $('detail').innerHTML=markup;
 $('detail').scrollTop=0;
 $('order').replaceChildren();
 $('dialog').showModal();
}
function openWords(id){
 const s=library.songs[id];dialogSong=id;
 const source=s.artist?
  '<p>'+escape(s.artist)+' · '+escape(s.album)+' · '+s.year+'</p><p class="writer">Слова · '+escape(s.author)+'</p>'+
  '<div class="rights"><a target="_blank" rel="noopener noreferrer" href="'+s.url+'">Оригинал ↗</a> · <a target="_blank" rel="noopener noreferrer" href="'+s.license+'">'+s.rights+' ↗</a></div>'+
  (s.rights.includes('NC')?'<p class="writer">Для некоммерческого использования. При распространении адаптации сохрани авторство и ту же лицензию.</p>':''):
  '<p>'+escape(s.author)+'</p><a target="_blank" rel="noopener noreferrer" href="'+s.url+'">Библиотека Комарова ↗</a>';
 show('Текст песни','<h2>'+escape(s.title)+'</h2>'+source+'<pre>'+escape(s.text)+'</pre>');
 $('order').innerHTML='<select id="style" aria-label="Жанр">'+keys.map(g=>'<option value="'+g+'">'+genreName(g)+'</option>').join('')+'</select><button class="btn" id="make">Создать версию</button><div class="hint" id="versions"></div>';
 $('style').value=s.artist?'rock':current.genre;$('style').onchange=updateOrder;
 $('make').onclick=async()=>{
  const genre=$('style').value, prev=state.completed;
  mixer.unlock();$('make').disabled=true;
  const ok=await action({action:'order',song:id,genre});
  if(ok){requested=null;desired={song:id,genre,prev};$('dialog').close();tip('Заявка принята. Версия встанет в очередь без обрыва песни.')}
  else updateOrder();
 };
 updateOrder();
}
function updateOrder(){
 if(!$('style')||!dialogSong)return;
 const genre=$('style').value;
 const options=state.tracks.filter(t=>t.song===dialogSong && t.genre===genre).reverse();
 const blocked=state.manual||state.task?.manual;
 $('make').disabled=!!blocked || state.online===false;
 $('make').textContent=blocked?'Заявка в работе':state.online===false?'Нет связи с моделью':'Создать версию';
 const markup=options.length?'Готовые версии'+options.map((t,i)=>'<button data-uid="'+t.id+'">▶ '+(styleName(t)?styleName(t)+' · ':'')+fmt(Math.round(t.seconds))+'</button>').join(''):genre==='rock'?'3–7 минут · Поджанр выбирается случайно':'Случайная длина от 3 до 7 минут · Вокал и инструментальный финал.';
 if($('versions').innerHTML!==markup)$('versions').innerHTML=markup;
}
$('order').onclick=e=>{
 const id=e.target.closest('[data-uid]')?.dataset.uid;
 if(id){$('dialog').close();start(track(id))}
};
$('words').onclick=()=>{if(current)openWords(current.song)};
$('close').onclick=()=>$('dialog').close();
$('dialog').onclose=()=>{dialogSong=null};
$('dialog').onclick=e=>{
 if(e.target!==$('dialog'))return;
 const b=e.target.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)$('dialog').close();
};
$('info').onclick=()=>{
 dialogSong=null;
 show('Радио 42','<h2>Как устроен эфир</h2><p>Музыку и вокал создаёт <a href="https://acemusic.ai" target="_blank" rel="noopener">ACE Music</a> V1 Flash. '+(state?.online?'Модель доступна.':'Сохранённые записи играют и без подключения к модели.')+'</p>'+
 '<p>Текущая песня · '+escape(song(current).title)+'. '+(current.target?'План '+fmt(current.target)+' · ':'')+'Запись '+fmt(Math.round(current.seconds))+'.</p>'+
 '<p>Здесь шесть станций и '+Object.keys(library.songs).length+' текстов. Длину каждой песни радио случайно выбирает от 3 до 7 минут. Модель может закончить раньше. В эфир попадают только версии в этом диапазоне. В конце одной плавно вступает следующая. Во время прослушивания радио готовит новые версии. Когда модель занята, звучат готовые записи. На паузе текущая генерация завершится, новые автоматически не начнутся.</p>'+
 '<p>На станции «Рок» поджанры меняются в случайном порядке. В каждом круге по одному разу звучат '+Object.values(library.rockStyles).join(', ').toLowerCase()+'. Вокал и музыка создаются заново. Источник слов и лицензия указаны в карточке песни.</p>'+
 '<p>В «Текстах» выбери слова и жанр для своей версии. Вокал может отличаться от оригинального текста. Сердечко сохранит конкретное исполнение в избранном этой станции.</p>'+
 '<p>Пробел включает музыку и ставит её на паузу.</p>');
};
async function init(){
 try{
  library=await (await fetch('/api/library')).json();
  keys=Object.keys(library.genres);
  if(!await action(null,true))throw Error();
  if(!state.tracks.length){
   $('author').textContent='Готовим первую полную песню…';
   $('cover').style.cssText=art(keys[0]);
   retryTimer=setTimeout(init,3000);return;
  }
  $('stations').innerHTML=keys.map(g=>'<button class="tile" data-genre="'+g+'" style="'+art(g)+'"><span class="pic"><span class="art"></span><i>'+icon('play')+'</i></span><span class="name">'+genreName(g)+bars+'</span></button>').join('');
  document.querySelectorAll('.tile').forEach(el=>el.onclick=()=>tune(el.dataset.genre));
  const genre=localStorage.getItem('station')||'synth';
  start(track(localStorage.getItem('track'))||pick(genre)||state.tracks[0],false);
  playback();renderFavorites();page('air');
  setInterval(()=>{if(!audio.paused)pulse();else if(desired||state.task||state.manual||document.visibilityState==='visible')action(null,true)},5500);
 }catch(e){$('author').textContent='Подключаюсь к радио…';clearTimeout(retryTimer);retryTimer=setTimeout(init,3000)}
}
init();
