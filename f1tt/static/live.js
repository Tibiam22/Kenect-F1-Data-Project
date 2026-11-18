const $=id=>document.getElementById(id);
const fmt=ms=>!(ms>0)?'—':`${Math.floor(ms/60000)}:${(ms%60000/1000).toFixed(3).padStart(6,'0')}`;
const hostPage=document.body.dataset.page==='host';
const artKey='kenect-recovered-art',referenceKey='kenect-reference-mode';
const ns='http://www.w3.org/2000/svg';
let state=null, gaugeState=null, selectedSplits=[], reference=null, leaders=[];
let standingsVersion='',attemptsVersion='',rosterVersion='';
let benchmarks=new Map();
const columnKey='kenect-recovered-columns';
let columns={1:true,2:true,3:true};
try{Object.assign(columns,JSON.parse(localStorage.getItem(columnKey)||'{}'))}catch{}
const fresh=(live,kind)=>live.updated?.[kind]!=null&&state.server_now-live.updated[kind]<5;
function element(tag,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;return e}
function svg(tag,attributes){const e=document.createElementNS(ns,tag);Object.entries(attributes).forEach(([k,v])=>e.setAttribute(k,v));return e}
if(!hostPage){
 function setView(view){
  document.body.dataset.view=view;
  $('tv').setAttribute('aria-pressed',String(view==='tv'));
  try{sessionStorage.setItem('kenect-view',view)}catch{}
 }
 $('tv').onclick=()=>setView(document.body.dataset.view==='tv'?'dashboard':'tv');
 $('full').onclick=async()=>{
  try{
   if(document.fullscreenElement)await document.exitFullscreen();
   else await document.documentElement.requestFullscreen();
  }catch{$('error').textContent='Use your browser full-screen control.'}
 };
 document.addEventListener('fullscreenchange',()=>{
  $('full').setAttribute('aria-pressed',String(Boolean(document.fullscreenElement)));
 });
 try{setView(sessionStorage.getItem('kenect-view')==='dashboard'?'dashboard':'tv')}catch{}
}
async function post(path,body){
 try{
  const response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw Error(data.error);
  $('error').textContent='';
  return true;
 }catch(error){
  $('error').textContent=error.message;
  return false;
 }
}
let noticeTimer;
function showEmployeeNotice(message){
 clearTimeout(noticeTimer);
 const notice=$('employee-notice');
 notice.textContent=message;
 noticeTimer=setTimeout(()=>{notice.textContent=''},4000);
}
const deleteDialog=$('delete-confirmation');
let pendingDeletion=null, deleting=false, referenceMode='driver';
try{referenceMode=localStorage.getItem(referenceKey)||'driver'}catch{}
function applyArt(art){
 $('car-art').src=art&&/^data:image\/(png|jpeg|webp);base64,/.test(art)?art:'/car.svg';
}
if(hostPage){
$('employee-form').onsubmit=async event=>{
 event.preventDefault();
 const input=$('employee-name'),name=input.value.trim();
 $('add-employee').disabled=true;
 try{
  if(await post('employees',{name,admin_practice:$('admin-practice').checked})){
   if(input.value.trim()===name)input.value='';
   $('admin-practice').checked=false;
   showEmployeeNotice('Added '+name+'.');
  }
 }finally{$('add-employee').disabled=false}
};
$('delete-employee').onclick=()=>{
 const employee=state?.employees.find(person=>person.id===$('employee').value);
 if(!employee)return;
 pendingDeletion=employee;
 $('delete-message').textContent='Remove '+employee.name+' from the driver list? Recorded results will stay.';
 deleteDialog.returnValue='cancel';
 deleteDialog.showModal();
};
deleteDialog.onclose=async()=>{
 const employee=pendingDeletion;
 pendingDeletion=null;
 if(deleteDialog.returnValue!=='delete'||!employee)return;
 deleting=true;
 $('delete-employee').disabled=true;
 try{
  if(await post('delete-employee',{employee_id:employee.id})){
   showEmployeeNotice('Deleted '+employee.name+' from the driver list.');
  }
 }finally{
  deleting=false;
  $('delete-employee').disabled=!streamConnected||$('employee').disabled||!$('employee').value;
 }
};
$('employee').onchange=()=>{if($('employee').value)post('select',{employee_id:$('employee').value})};
$('start').onclick=()=>post('start',{employee_id:$('employee').value});
$('end').onclick=()=>post('end',{});
$('reference-mode').value=referenceMode;
$('reference-mode').onchange=()=>localStorage.setItem(referenceKey,$('reference-mode').value);
$('art-input').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>2*1024*1024)throw Error('Choose PNG/JPEG/WebP up to 2 MB');
 const image=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file)});
 const probe=new Image();probe.src=image;await probe.decode();localStorage.setItem(artKey,image);
 }catch(error){$('error').textContent=error.message}
};
$('art-reset').onclick=()=>{try{localStorage.removeItem(artKey)}catch{}$('art-input').value=''};
document.querySelectorAll('[data-column]').forEach(input=>{input.checked=columns[input.dataset.column];input.onchange=()=>{columns[input.dataset.column]=input.checked;try{localStorage.setItem(columnKey,JSON.stringify(columns))}catch{}applyColumns()}});
}else{
 try{applyArt(localStorage.getItem(artKey))}catch{}
}
window.addEventListener('storage',event=>{
 if(event.key===artKey&&!hostPage)applyArt(event.newValue);
 if(event.key===referenceKey){
  referenceMode=event.newValue||'driver';
  if(hostPage)$('reference-mode').value=referenceMode;
  else if(state)render(state);
 }
 if(event.key===columnKey){
  columns={1:true,2:true,3:true,...JSON.parse(event.newValue||'{}')};
  document.querySelectorAll('[data-column]').forEach(input=>{input.checked=columns[input.dataset.column]});
  applyColumns();
 }
});
function applyColumns(){document.querySelectorAll('[data-sector]').forEach(e=>e.hidden=!columns[e.dataset.sector])}
function employeeId(active){return active?.employee_id||state.selected_employee_id}
function trackKey(trackId,session){
 return trackId==null?'session:'+session:'track:'+trackId;
}
function calculateBenchmarks(s){
 benchmarks=new Map();
 for(const attempt of s.attempts){
  const key=trackKey(attempt.track_id,attempt.session);
  if(!benchmarks.has(key))benchmarks.set(key,{event:[Infinity,Infinity,Infinity],personal:new Map()});
  const {event,personal}=benchmarks.get(key);
  if(!personal.has(attempt.employee_id))personal.set(attempt.employee_id,[Infinity,Infinity,Infinity]);
  const driver=personal.get(attempt.employee_id);
  for(const lap of attempt.laps){
   if(!lap.scored||!lap.sectors)continue;
   lap.sectors.forEach((time,index)=>{
    if(!(time>0))return;
    if(!attempt.admin_practice)event[index]=Math.min(event[index],time);
    driver[index]=Math.min(driver[index],time);
   });
  }
 }
}
function comparison(time,index,id,valid=true,excluded=false,key){
 if(excluded)return{colour:'gray',label:excluded};
 if(!valid)return{colour:'gray',label:'Invalid lap'};
 if(!(time>0))return{colour:'gray',label:'Awaiting sector'};
 if(!id)return{colour:'gray',label:'Select a driver'};
 const track=benchmarks.get(key);
 const eventBest=track?.event[index]??Infinity;
 const admin=state.employees.find(person=>person.id===id)?.admin_practice||
  state.attempts.some(attempt=>attempt.employee_id===id&&attempt.admin_practice);
 if(admin&&Number.isFinite(eventBest)&&time<=eventBest)
  return{colour:'green',label:time<eventBest?'Faster than event best (practice)':'Matched event best (practice)'};
 if(!admin&&time<=eventBest)return{colour:'purple',label:'Event best'};
 if(time<=(track?.personal.get(id)?.[index]??Infinity))return{colour:'green',label:'Personal best'};
 return{colour:'yellow',label:'Slower than personal best'};
}
function updateDrs(open){
 const active=open===true;
 const status=open==null?'DRS unavailable':'DRS inactive';
 $('speed-panel').classList.toggle('drs-active',active);
 $('drs-active-label').hidden=!active;
 $('drs-status').hidden=active;
 if($('drs-status').textContent!==status)$('drs-status').textContent=status;
}
function updateAttemptControls(active, id, lapFresh, live, blocked){
 const reason=!streamConnected?'Connect to the receiver to start an attempt.':
  active?.phase==='finish_current_lap'?'Let the driver finish this lap. The attempt will end automatically at the line.':
  active?'Attempt in progress. Use End attempt to stop early.':
  !id?'Add or select an employee.':
  blocked||(!lapFresh?'Waiting for fresh lap data from F1 25. Enter Time Trial to begin.':
  !live.car.team||!fresh(live,4)?'Waiting for car and team data from F1 25.':'');
 $('start').disabled=Boolean(reason);
 $('end').disabled=!streamConnected||!active;
 $('employee').disabled=!streamConnected||!!active;
 $('delete-employee').disabled=deleting||$('employee').disabled||!id;
 const message=reason||'Ready to start.';
 if($('attempt-readiness').textContent!==message)$('attempt-readiness').textContent=message;
}
function rpmFill(telemetry,live,session){
 if(!fresh(live,6)||!(telemetry.gear>0)){gaugeState=null;return{fill:0,shift:true}}
 const key=JSON.stringify(session),rpm=telemetry.engine_rpm;
 const shift=!gaugeState||gaugeState.gear!==telemetry.gear||gaugeState.key!==key;
 if(shift)gaugeState={gear:telemetry.gear,key,baseline:rpm};
 const reported=live.status?.max_rpm||15000;
 const limit=reported>gaugeState.baseline?reported:Math.max(15000,gaugeState.baseline+1000);
 return{fill:Math.max(0,Math.min(100,(rpm-gaugeState.baseline)/(limit-gaugeState.baseline)*100)),shift};
}
function sectorValues(s,active,id){
 const live=s.live,lap=live.lap;
 const relevantAttempts=active?[active]:s.attempts.filter(a=>a.employee_id===id);
 const previousLap=relevantAttempts.flatMap(a=>a.laps).find(l=>
  l.session===s.session?.[0]&&l.car===s.session?.[1]&&l.lap===lap.number-1);
 selectedSplits=[];
 for(let i=0;i<3;i++){
  let value=null,number=null,valid=true,excluded='';
  if(active&&fresh(live,2)&&i<2&&lap.sector>i+1&&lap.sectors_ms?.[i]>0){
   value=lap.sectors_ms[i];number=lap.number;valid=!lap.invalid;
   if(active.phase==='practice'||active.phase==='expired_outlap')excluded='Excluded outlap';
   else if(active.timed_lap>active.scored_limit)excluded='Beyond scoring limit';
  }else if(previousLap){
   value=previousLap.sectors?.[i];number=previousLap.lap;valid=Boolean(previousLap.valid);
   if(previousLap.practice)excluded='Excluded outlap';
   else if(!previousLap.eligible)excluded='Beyond scoring limit';
   else if(previousLap.time_ms==null)excluded='Pending game history';
  }
  if(!fresh(live,2))excluded='Lap data stale';
  selectedSplits.push({value,valid,excluded,number});
  const result=comparison(value,i,id,valid,excluded,trackKey(live.track.id,s.session?.[0]));
  $('s'+(i+1)).textContent=fmt(value);
  $('s'+(i+1)+'-card').className='card sector '+result.colour;
  $('s'+(i+1)+'-note').textContent=(number?'Lap '+number+' · ':'')+result.label;
 }
}
function chooseReference(s,id){
 let best=null;
 for(const a of s.attempts){if(!['running','completed'].includes(a.status))continue;if(referenceMode==='event'?a.admin_practice:a.employee_id!==id)continue;
 for(const l of a.laps){if(!l.scored||!l.sectors?.every(value=>value>0))continue;if(!best||l.time_ms<best.time_ms)best={...l,name:a.name}}}
 return best;
}
function delta(index){
 const split=selectedSplits[index];
 if(!split||!(split.value>0))return{text:'Awaiting sector',colour:'var(--muted)'};
 if(split.excluded)return{text:split.excluded,colour:'var(--muted)'};
 if(!split.valid)return{text:'Invalid lap',colour:'var(--muted)'};
 if(!reference)return{text:'No reference lap',colour:'var(--muted)'};
 const diff=split.value-reference.sectors[index];
 return{text:diff<0?`−${(-diff/1000).toFixed(3)}s gained`:diff>0?`+${(diff/1000).toFixed(3)}s lost`:'0.000s · matched',colour:diff<0?'var(--green)':diff>0?'var(--red)':'var(--yellow)'};
}
function makeTerrain(){
 if($('terrain').childElementCount)return;
 let grid='', ticks='';
 for(let x=30;x<=390;x+=30)grid+=`M${x},0 V300 `;
 for(let y=0;y<=300;y+=30)grid+=`M20,${y} H400 `;
 for(let x=30;x<=390;x+=30)for(let y=0;y<=300;y+=30)ticks+=`M${x-2},${y}h4 M${x},${y-2}v4 `;
 $('terrain').append(svg('path',{d:grid,stroke:'#26463a','stroke-width':.6,opacity:.6}),
  svg('path',{d:ticks,stroke:'#00a478','stroke-width':.8,opacity:.6}));
 for(let ring=0;ring<8;ring++){let d='';for(let i=0;i<=96;i++){const a=i/96*Math.PI*2,r=42+ring*18+12*Math.sin(a*3+ring*.2)+7*Math.cos(a*5);d+=`${i?'L':'M'}${210+r*Math.cos(a)},${150+r*.65*Math.sin(a)} `}$('terrain').append(svg('path',{d,fill:'none',stroke:'#7d8780','stroke-width':ring%3? .65:1.3,opacity:.45}))}
}
function updateMap(){
 if(!state||!mapVisible||document.hidden)return;
 const {live,session}=state;
 $('map').classList.toggle('stale',!fresh(live,0));
 const version=JSON.stringify([session,live.track.id,live.track.name,live.updated?.[0],
  selectedSplits,reference?.sectors]);
 if(version===mapVersion)return;
 mapVersion=version;
 drawMap(live);
 positionMap(performance.now());
 scheduleRotation();
}
function drawMap(live){
 const track=live.track,points=track.points||[],tags=track.point_sectors||[],samples=points.filter(Boolean);
 leaders=[];['segments','boundaries','cars','boxes'].forEach(id=>$(id).replaceChildren());$('track-name').textContent=track.name||'Driven path';
 if(!samples.length){$('road').setAttribute('d','');$('shadow').setAttribute('d','');return}
 makeTerrain();const xs=samples.map(p=>p[0]),zs=samples.map(p=>p[1]);const minX=Math.min(...xs),maxX=Math.max(...xs),minZ=Math.min(...zs),maxZ=Math.max(...zs);
 const scale=Math.min(220/Math.max(maxX-minX,50),160/Math.max(maxZ-minZ,50));
 const project=(x,z)=>[210+(x-(minX+maxX)/2)*scale,150+(z-(minZ+maxZ)/2)*scale];
 let d='',previous=null,previousTag=null;const paths=['','',''],anchors=[[],[],[]],palette=['var(--blue)','#6385ff','var(--purple)'];
 for(let i=0;i<points.length;i++){const p=points[i];if(!p){previous=null;previousTag=null;continue}const xy=project(...p),tag=tags[i];d+=`${previous?'L':'M'}${xy[0]},${xy[1]} `;
 if(tag>=1&&tag<=3){anchors[tag-1].push(xy);if(previous)paths[tag-1]+=`M${previous[0]},${previous[1]} L${xy[0]},${xy[1]} `;
 if(previousTag&&tag!==previousTag)$('boundaries').append(svg('circle',{cx:xy[0],cy:xy[1],r:4,fill:'var(--text)',stroke:'var(--bg)','stroke-width':2}))}
 previous=xy;previousTag=tag}
 $('road').setAttribute('d',d);$('shadow').setAttribute('d',d);
 paths.forEach((path,i)=>{if(path)$('segments').append(svg('path',{d:path,fill:'none',stroke:palette[i],'stroke-width':5,'stroke-linecap':'round'}))});
 for(const car of [...(track.cars||[])].sort((a,b)=>Number(a.player)-Number(b.player))){const [x,y]=project(car.x,car.z);if(x<0||x>420||y<0||y>300)continue;$('cars').append(svg('circle',{cx:x,cy:y,r:car.player?6:3.5,fill:car.player?'var(--yellow)':'var(--muted)',stroke:'var(--bg)','stroke-width':2}))}
 [[5,7],[282,7],[282,243]].forEach(([x,y],i)=>{
 const group=svg('g',{}),result=delta(i);if(anchors[i].length){const anchor=anchors[i][Math.floor(anchors[i].length/2)],line=svg('path',{stroke:palette[i],'stroke-width':1,'stroke-dasharray':'3 3',fill:'none'});leaders.push({line,from:[x+65,y+25],anchor});group.append(line)}
 group.append(svg('rect',{x,y,width:133,height:47,rx:5,fill:'var(--panel)',stroke:palette[i]}));
 const label=svg('text',{x:x+8,y:y+15,fill:palette[i],'font-size':12,'font-weight':700});label.textContent=`S${i+1} · vs best lap`;
 const value=svg('text',{x:x+8,y:y+34,fill:result.colour,'font-size':14,'font-weight':700});value.textContent=result.text;group.append(label,value);$('boxes').append(group)});
}
const rotationStarted=performance.now(),reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
let mapVisible=false,mapVersion='',rotationFrame=null,lastRotation=0;

function positionMap(now){
 const angle=reducedMotion.matches?0:(now-rotationStarted)*.003;
 const rad=angle*Math.PI/180,c=Math.cos(rad),s=Math.sin(rad);
 $('rotor').setAttribute('transform',`matrix(${c} ${s*.58} ${-s} ${c*.58} ${210-210*c+150*s} ${158-210*s*.58-150*c*.58})`);
 for(const {line,from,anchor}of leaders){
  const dx=anchor[0]-210,dy=anchor[1]-150;
  line.setAttribute('d',`M${from[0]},${from[1]} L${210+dx*c-dy*s},${158+(dx*s+dy*c)*.58}`);
 }
 lastRotation=now;
}
function scheduleRotation(){
 if(mapVisible&&!document.hidden&&!reducedMotion.matches&&leaders.length){
  if(rotationFrame===null)rotationFrame=requestAnimationFrame(now=>{
   rotationFrame=null;
   if(now-lastRotation>=32)positionMap(now);
   scheduleRotation();
  });
 }else if(rotationFrame!==null){
  cancelAnimationFrame(rotationFrame);
  rotationFrame=null;
 }
}
function syncMapVisibility(){
 updateMap();
 scheduleRotation();
}
if(!hostPage)new IntersectionObserver(([entry])=>{
 mapVisible=entry.isIntersecting;
 syncMapVisibility();
}).observe($('map'));
document.addEventListener('visibilitychange',syncMapVisibility);
reducedMotion.addEventListener('change',()=>{
 if(mapVisible)positionMap(performance.now());
 scheduleRotation();
});
function tableRow(parent,values){const tr=element('tr');for(const value of values){const td=element('td',value?.text??value);if(value&&typeof value==='object'){td.dataset.sector=value.sector;td.className=value.colour||'';td.append(element('small',value.label))}tr.append(td)}parent.append(tr);return tr}
function sectorCells(values,attempt,valid=true,excluded=false){
 const key=trackKey(attempt.track_id,attempt.session);
 return [0,1,2].map(i=>({text:fmt(values?.[i]),sector:i+1,...comparison(values?.[i],i,attempt.employee_id,valid,excluded,key)}));
}
const attemptDialog=$('attempt-dialog');
let openedAttemptId=null, attemptDetailVersion='';
function attemptLabel(attempt){
 return attempt.attempt_number==null?'Unnumbered attempt':'Attempt '+attempt.attempt_number;
}
function attemptStatus(attempt){
 return attempt.provisional?'In progress':attempt.status==='completed'?'Completed':'Aborted';
}
function attemptEmail(attempt,recipient){
 const subject=`Kenect Racing results · ${attemptLabel(attempt)}`;
 const text=[
  `Hi ${attempt.name},`,'',
  `${subject} · ${attempt.team}`,
  `Status: ${attemptStatus(attempt)}`,
  `Best scored lap: ${fmt(attempt.best_ms)}`,'',
  ...attempt.laps.map(lap=>{
   const sectors=(lap.sectors||[null,null,null]).map(fmt).join(' / ');
   const status=lap.practice?'Excluded outlap':!lap.eligible?'Beyond scoring limit':
    lap.time_ms==null?'Pending game history':lap.valid?'Valid':'Invalid';
   return `Lap ${lap.ordinal}: ${fmt(lap.time_ms)} | ${sectors} | ${status}`;
  }),
 ].join('\r\n');
 return `mailto:${encodeURIComponent(recipient)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text)}`;
}
if(hostPage){
 $('attempt-filter').oninput=()=>{if(state)renderAttemptList(state.attempts)};
 $('attempt-email').onsubmit=event=>{
  event.preventDefault();
  const attempt=state?.attempts.find(attempt=>attempt.id===openedAttemptId);
  if(attempt)location.href=attemptEmail(attempt,$('email').value.trim());
 };
 $('attempt-delete-form').onsubmit=async event=>{
  event.preventDefault();
  const attemptId=openedAttemptId;
  if(!attemptId)return;
  const input=$('attempt-password'),button=$('confirm-attempt-delete'),feedback=$('attempt-delete-error');
  button.disabled=true;
  feedback.textContent='';
  try{
   const response=await fetch('/api/delete-attempt',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({attempt_id:attemptId,password:input.value})});
   if(!response.ok)throw Error((await response.json()).error);
   if(openedAttemptId===attemptId&&attemptDialog.open)attemptDialog.close();
   showEmployeeNotice('Attempt deleted.');
  }catch(error){
   if(openedAttemptId===attemptId)feedback.textContent=error.message;
  }finally{
   input.value='';
   button.disabled=false;
  }
 };
 attemptDialog.onclose=()=>{
  const row=[...$('attempts').querySelectorAll('button')]
   .find(button=>button.dataset.attemptId===openedAttemptId);
  (row||$('attempt-filter')).focus({preventScroll:true});
  $('attempt-password').value='';
  $('attempt-delete-error').textContent='';
  $('attempt-delete').open=false;
  openedAttemptId=null;
  attemptDetailVersion='';
 };
}
function renderAttemptList(attempts){
 const query=$('attempt-filter').value.trim().toLocaleLowerCase();
 const matches=attempts.filter(attempt=>attempt.name.toLocaleLowerCase().includes(query));
 const list=$('attempts');
 list.replaceChildren();
 $('attempt-empty').hidden=Boolean(matches.length);
 $('attempt-empty').textContent=query?'No attempts match this driver.':'No attempts recorded.';
 for(const attempt of [...matches].reverse()){
  const item=element('li'),button=element('button');
  button.type='button';
  button.className='attempt-row';
  button.dataset.attemptId=attempt.id;
  const name=element('span');
  name.append(element('strong',attempt.name),element('small',
   `${attemptLabel(attempt)} · ${attempt.team} · ${new Date(attempt.started*1000).toLocaleString()}`));
  button.append(name,element('span',attemptStatus(attempt)+(attempt.admin_practice?' · Practice':'')),element('span',attempt.best_ms==null?'—':'Best '+fmt(attempt.best_ms)));
  button.onclick=()=>{
   openedAttemptId=attempt.id;
   $('email').value='';
   renderAttemptDetails(attempt);
   attemptDialog.showModal();
  };
  item.append(button);
  list.append(item);
 }
}
function renderAttemptDetails(attempt){
 const eventBest=attempt.admin_practice?state.standings[0]?.best_ms:null;
 const version=JSON.stringify([attempt.id,attempt.status,attempt.reason,attempt.best_ms,attempt.laps,eventBest,attemptsVersion]);
 if(version===attemptDetailVersion)return;
 attemptDetailVersion=version;
 $('attempt-title').textContent=`${attempt.name} · ${attemptLabel(attempt)}`;
 $('attempt-delete').hidden=attempt.provisional;
 const details=$('attempt-detail');
 details.replaceChildren(element('p',`${attempt.team} · ${attemptStatus(attempt)}${attempt.admin_practice?' · Admin practice':''}${attempt.reason?' · '+attempt.reason:''}`),
  element('p',(attempt.admin_practice?'Personal best for this attempt: ':'Best scored lap: ')+fmt(attempt.best_ms)));
 if(eventBest!=null&&attempt.best_ms!=null){
  const gap=attempt.best_ms-eventBest;
  const sign=gap>0?'+':gap<0?'−':'';
  details.append(element('p',`${sign}${(Math.abs(gap)/1000).toFixed(3)} s vs official event best`));
 }
 const report=$('attempt-report');
 report.href='/api/attempts/'+encodeURIComponent(attempt.id)+'/report';
 report.download='kenect-'+attempt.id+'.html';
 if(!attempt.laps.length){
  details.append(element('p','No laps recorded.'));
  return;
 }
 const table=element('table'),head=element('thead'),body=element('tbody');
 tableRow(head,['Lap','Time','S1','S2','S3','Status']);
 for(const lap of attempt.laps){
  const exclusion=lap.practice?'Excluded outlap':!lap.eligible?'Beyond scoring limit':
   lap.time_ms==null?'Pending game history':'';
  const sectors=sectorCells(lap.sectors,attempt,Boolean(lap.valid),exclusion);
  tableRow(body,[lap.ordinal,fmt(lap.time_ms),...sectors,exclusion||(lap.valid?'Valid':'Invalid')]);
 }
 table.append(head,body);
 const area=element('div');
 area.className='scroll';
 area.append(table);
 details.append(area);
 applyColumns();
}
function render(s){
 state=s;
 const active=s.attempts.find(a=>a.provisional),id=employeeId(active),person=s.employees.find(e=>e.id===id),live=s.live;
 const t=fresh(live,6)?s.telemetry:{},lap=live.lap;
 const remaining=active?.remaining_seconds;
 $('timer').textContent=remaining==null?'08:00':`${Math.floor(Math.ceil(remaining)/60).toString().padStart(2,'0')}:${(Math.ceil(remaining)%60).toString().padStart(2,'0')}`;
 const stage=active?.phase==='finish_current_lap'?'00:00 reached · finish this lap':
  active?.phase==='expired_outlap'?'Time expired during outlap':
  active?.phase==='practice'?'Practice · excluded outlap':
  active?.timed_lap>active?.scored_limit?'Extra lap · unscored':
  active?.timed_lap?'Timed lap '+active.timed_lap+' of '+active.scored_limit:'Timed attempt';
 const lapFresh=!!lap.number&&fresh(live,2),telemetryFresh=fresh(live,6);
 const pendingCount=active?.laps.filter(l=>l.eligible&&l.time_ms==null).length;
 $('stage').textContent=active?`${live.car.team||active.team} · ${stage}${pendingCount?' · '+pendingCount+' pending':''}`:'Ready';
 const freshness=lapFresh&&telemetryFresh?'Live telemetry':
  s.last_packet_at==null?'Waiting for telemetry':!lapFresh?'Lap data stale':'Driving telemetry stale';
 const connection=streamConnected?freshness+(s.blocked?' · '+s.blocked:''):'Dashboard disconnected · reconnecting';
 if($('connection').textContent!==connection)$('connection').textContent=connection;
 $('connection').dataset.fresh=String(streamConnected&&lapFresh&&telemetryFresh);
 if(hostPage){
  renderHost(s,active,id,lapFresh,live);
  return;
 }
 $('driver-name').textContent=active?.name||person?.name||'Select a driver';
 const hasSpeed=Number.isFinite(t.speed);$('speed').textContent=hasSpeed?t.speed:'—';$('gear').textContent=t.gear==null?'—':t.gear===-1?'R':t.gear===0?'N':t.gear;$('rpm').textContent=t.engine_rpm==null?'—':t.engine_rpm.toLocaleString();
 const fill=rpmFill(t,live,s.session);$('arc').style.transition=fill.shift?'none':'';$('arc').setAttribute('stroke-dasharray',`${fill.fill} 100`);
 $('gauge').setAttribute('aria-label',`Speed ${t.speed??'unavailable'} kilometres per hour, gear-relative RPM bar ${fill.fill.toFixed(0)} percent`);
 updateDrs(telemetryFresh?live.status.drs_open:null);
 for(const pedal of ['throttle','brake']){const v=Number.isFinite(t[pedal])?Math.round(Math.max(0,Math.min(1,t[pedal]))*100):null;$(pedal).style.width=(v||0)+'%';$(pedal+'-value').textContent=v==null?'—':v+'%'}
 $('lap').textContent=lap.number||'—';$('lap-time').textContent=fmt(lap.time_ms);$('validity').textContent=!fresh(live,2)?'Lap data stale':lap.invalid?'Current lap invalid':'Current lap valid';
 const rank=s.standings.findIndex(r=>r.employee_id===id);$('position').textContent=active?.admin_practice||person?.admin_practice?'Admin practice':rank<0?'Unranked':'P'+s.standings[rank].position;$('position-name').textContent=person?person.name+(s.standings[rank]?.provisional?' · provisional':''):'Select a driver';
 calculateBenchmarks(s);sectorValues(s,active,id);reference=chooseReference(s,id);$('reference').textContent=reference?`vs ${reference.name} · best lap ${fmt(reference.time_ms)}`:'No valid reference lap yet';updateMap();
 $('car-team').textContent=live.car.team?`${live.car.team} · ${live.car.driver||''}`:'Waiting for participant data';
 const display=(v,suffix='')=>Number.isFinite(v)?v.toFixed(0)+suffix:'—',tyres=live.tyres,status=live.status;
 const conditions=[['Engine temp',display(status.engine_c,' °C')],['DRS',status.drs_open==null?'—':status.drs_open?'Open':'Closed'],['Front tyres',`${display(tyres.surface_c?.[2])} / ${display(tyres.surface_c?.[3])} °C`],['Rear tyres',`${display(tyres.surface_c?.[0])} / ${display(tyres.surface_c?.[1])} °C`],['Brake bias',display(status.brake_bias,'% front')],['Fuel',Number.isFinite(status.fuel_kg)?status.fuel_kg.toFixed(1)+' kg':'—']];
 const conditionCells=$('conditions');
 for(const [index,[label,value]] of conditions.entries()){
  let cell=conditionCells.children[index];
  if(!cell){
   cell=element('div');
   cell.append(element('small',label),element('strong'));
   conditionCells.append(cell);
  }
  if(cell.lastElementChild.textContent!==value)cell.lastElementChild.textContent=value;
 }
 const rowsVersion=JSON.stringify([id,s.standings,[...benchmarks].map(([key,value])=>[key,value.event,[...value.personal]])]);
 if(rowsVersion!==standingsVersion){
  standingsVersion=rowsVersion;
 const scroll=$('ranks').closest('.scroll'),scrollTop=scroll.scrollTop,scrollLeft=scroll.scrollLeft;$('ranks').replaceChildren();
 s.standings.forEach(r=>{const tr=tableRow($('ranks'),[r.position,r.name+(r.provisional?' (live)':''),r.team,fmt(r.best_ms),r.gap_ms?'+'+(r.gap_ms/1000).toFixed(3)+' s':'0.000 s',...sectorCells(r.best_sectors,r)]);if(r.employee_id===id)tr.className='current'});
 applyColumns();scroll.scrollTop=scrollTop;scroll.scrollLeft=scrollLeft;
 }
}
function updateDriverHandoff(s,active,lapFresh,live){
 const message=$('driver-handoff');
 const previous=s.attempts.at(-1);
 let text='';
 if(!active&&previous){
  const pending=previous.status==='completed'&&previous.laps.some(lap=>lap.eligible&&lap.time_ms==null);
  const sameSession=s.session?.[0]===previous.session;
  if(pending){
   text=sameSession
    ? `Waiting for ${previous.name}’s final lap data. Check Attempts before restarting Time Trial.`
    : `${previous.name} still has pending lap data. Check their attempt before finalizing results.`;
  }else if(sameSession){
   text=`Restart Time Trial in F1 25 before starting the next driver. ${previous.name}’s attempt is saved.`;
  }else if(s.session){
   text=lapFresh&&live.car.team&&fresh(live,4)&&!s.blocked
    ? 'New Time Trial session detected. Start when the next driver is ready.'
    : 'New Time Trial session detected. Waiting for fresh lap and car data.';
  }
 }
 if(message.textContent!==text)message.textContent=text;
 message.hidden=!text;
}
function renderHost(s,active,id,lapFresh,live){
 const roster=JSON.stringify(s.employees);
 if(roster!==rosterVersion){
  rosterVersion=roster;
  $('employee').replaceChildren(new Option('Select an employee',''));
  for(const person of s.employees)$('employee').add(new Option(person.name+(person.admin_practice?' · Admin practice':''),person.id));
 }
 const selected=s.selected_employee_id||'';
 if($('employee').value!==selected)$('employee').value=selected;
 $('receiver-status').textContent=`${s.receiver.received} datagrams received · ${s.receiver.rejected} rejected${s.receiver.last_error?' · '+s.receiver.last_error:''}`;
 updateAttemptControls(active,id,lapFresh,live,s.blocked);
 updateDriverHandoff(s,active,lapFresh,live);
 const completed=s.completed_counts[id]||0;
 $('completed-attempts').textContent=id?`${completed} completed ${completed===1?'attempt':'attempts'}`:'';
 const version=JSON.stringify(s.attempts.map(attempt=>[
  attempt.id,attempt.attempt_number,attempt.status,attempt.reason,attempt.best_ms,attempt.laps
 ]));
 if(version===attemptsVersion)return;
 attemptsVersion=version;
 calculateBenchmarks(s);
 const focused=$('attempts').contains(document.activeElement)?document.activeElement.dataset.attemptId:null;
 renderAttemptList(s.attempts);
 if(focused){
  const button=[...$('attempts').querySelectorAll('button')].find(row=>row.dataset.attemptId===focused);
  button?.focus({preventScroll:true});
 }
 if(attemptDialog.open){
  const attempt=s.attempts.find(attempt=>attempt.id===openedAttemptId);
  if(attempt)renderAttemptDetails(attempt);
  else attemptDialog.close();
 }
}
let streamConnected=false;
const stream=new EventSource('/api/events');
stream.onmessage=event=>{
 streamConnected=true;
 render(JSON.parse(event.data));
};
stream.onerror=()=>{
 streamConnected=false;
 $('connection').textContent='Dashboard disconnected · reconnecting';
 $('connection').dataset.fresh='false';
 if(hostPage){
  updateAttemptControls(null,null,false,null,null);
  $('driver-handoff').hidden=true;
  return;
 }
 for(const id of ['speed','gear','rpm','throttle-value','brake-value'])$(id).textContent='—';
 for(const id of ['throttle','brake'])$(id).style.width='0';
 $('arc').setAttribute('stroke-dasharray','0 100');
 updateDrs(null);
};
