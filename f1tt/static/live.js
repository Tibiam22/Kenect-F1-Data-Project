const $=id=>document.getElementById(id);
const fmt=ms=>ms==null?'â€”':`${Math.floor(ms/60000)}:${(ms%60000/1000).toFixed(3).padStart(6,'0')}`;
const ns='http://www.w3.org/2000/svg';
let state=null, gaugeState=null, selectedSplits=[], reference=null, leaders=[];
let benchmarks={event:[Infinity,Infinity,Infinity],personal:new Map()};
const columnKey='kenect-recovered-columns';
let columns={1:true,2:true,3:true};
try{Object.assign(columns,JSON.parse(localStorage.getItem(columnKey)||'{}'))}catch{}
const fresh=(live,kind)=>Date.now()/1000-(live.updated?.[kind]||0)<5;
function element(tag,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;return e}
function svg(tag,attributes){const e=document.createElementNS(ns,tag);Object.entries(attributes).forEach(([k,v])=>e.setAttribute(k,v));return e}
function setView(view){document.body.dataset.view=view;try{sessionStorage.setItem('kenect-view',view)}catch{}}
$('tv').onclick=()=>setView('tv');
$('host').onclick=()=>setView('host');
$('full').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}catch{$('error').textContent='Use your browser full-screen control.'}};
try{setView(sessionStorage.getItem('kenect-view')==='host'?'host':'tv')}catch{}
if(document.body.dataset.readOnly==='true')setView('tv');
async function post(path,body){try{const r=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error);$('error').textContent='';await refresh()}catch(e){$('error').textContent=e.message}}
$('employee-form').onsubmit=e=>{e.preventDefault();post('employees',{name:$('employee-name').value})};
$('employee').onchange=()=>post('select',{employee_id:$('employee').value});
$('start').onclick=()=>post('start',{employee_id:$('employee').value});
$('end').onclick=()=>post('end',{});
$('reference-mode').onchange=()=>{if(state)render(state)};
$('art-input').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>2*1024*1024)throw Error('Choose PNG/JPEG/WebP up to 2 MB');
 const image=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file)});
 const probe=new Image();probe.src=image;await probe.decode();localStorage.setItem('kenect-recovered-art',image);$('car-art').src=image;
 }catch(error){$('error').textContent=error.message}
};
$('art-reset').onclick=()=>{try{localStorage.removeItem('kenect-recovered-art')}catch{}$('car-art').src='/car.svg'};
try{const art=localStorage.getItem('kenect-recovered-art');if(art&&/^data:image\/(png|jpeg|webp);base64,/.test(art))$('car-art').src=art}catch{}
document.querySelectorAll('[data-column]').forEach(input=>{input.checked=columns[input.dataset.column];input.onchange=()=>{columns[input.dataset.column]=input.checked;try{localStorage.setItem(columnKey,JSON.stringify(columns))}catch{}applyColumns()}});
function applyColumns(){document.querySelectorAll('[data-sector]').forEach(e=>e.hidden=!columns[e.dataset.sector])}
function employeeId(active){return active?.employee_id||state.selected_employee_id||$('employee').value}
function calculateBenchmarks(s){
 benchmarks={event:[Infinity,Infinity,Infinity],personal:new Map()};
 for(const a of s.attempts){if(a.status!=='completed')continue;const personal=benchmarks.personal.get(a.employee_id)||[Infinity,Infinity,Infinity];
 for(const l of a.laps){if(l.practice||!l.valid||!l.sectors)continue;l.sectors.forEach((v,i)=>{benchmarks.event[i]=Math.min(benchmarks.event[i],v);personal[i]=Math.min(personal[i],v)})}
 benchmarks.personal.set(a.employee_id,personal)}
}
function comparison(time,index,id,valid=true,practice=false){
 if(!(time>0))return{colour:'',label:'Awaiting sector'};
 if(!valid)return{colour:'red',label:'Invalid'};
 if(practice)return{colour:'',label:'Excluded outlap'};
 if(!id)return{colour:'',label:'Select a driver'};
 if(time<=benchmarks.event[index])return{colour:'purple',label:'Event best'};
 if(time<=(benchmarks.personal.get(id)?.[index]??Infinity))return{colour:'green',label:'Personal best'};
 return{colour:'yellow',label:'Slower than personal best'};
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
 const live=s.live,lap=live.lap,last=live.last_completed;selectedSplits=[];
 for(let i=0;i<3;i++){
  let value=null,number=null,valid=true,practice=false;
  if(active&&lap.number>=active.baseline&&i<2&&lap.sector>i+1&&lap.sectors_ms?.[i]>0){value=lap.sectors_ms[i];number=lap.number;valid=!lap.invalid}
  else if(last){
   const owned=s.attempts.find(a=>a.employee_id===id&&a.session===s.session?.[0]&&a.car===s.session?.[1]&&a.laps.some(l=>l.lap===last.number));
   if(active&&last.number>=active.baseline||!active&&owned){value=last.sectors[i];number=last.number;valid=last.valid;practice=owned?.laps.find(l=>l.lap===number)?.practice||false}
  }
  if(active&&number===active.baseline)practice=true;
  selectedSplits.push({value,valid,practice,number});
  const result=comparison(value,i,id,valid,practice);
  $('s'+(i+1)).textContent=fmt(value);$('s'+(i+1)+'-card').className='card sector '+result.colour;
  $('s'+(i+1)+'-note').textContent=(number?'Lap '+number+' Â· ':'')+result.label;
 }
}
function chooseReference(s,id){
 let best=null;
 for(const a of s.attempts){if(!['running','completed'].includes(a.status))continue;if($('reference-mode').value!=='event'&&a.employee_id!==id)continue;
 for(const l of a.laps){if(l.practice||!l.valid||!l.sectors)continue;if(!best||l.time_ms<best.time_ms)best={...l,name:a.name}}}
 return best;
}
function delta(index){
 const split=selectedSplits[index];
 if(!split||!(split.value>0))return{text:'Awaiting sector',colour:'var(--muted)'};
 if(!split.valid)return{text:'Invalid lap',colour:'var(--red)'};
 if(split.practice)return{text:'Excluded outlap',colour:'var(--muted)'};
 if(!reference)return{text:'No reference lap',colour:'var(--muted)'};
 const diff=split.value-reference.sectors[index];
 return{text:diff<0?`âˆ’${(-diff/1000).toFixed(3)}s gained`:diff>0?`+${(diff/1000).toFixed(3)}s lost`:'0.000s Â· matched',colour:diff<0?'var(--green)':diff>0?'var(--red)':'var(--yellow)'};
}
function makeTerrain(){
 if($('terrain').childElementCount)return;
 for(let x=30;x<=390;x+=30)$('terrain').append(svg('path',{d:`M${x},0 V300`,stroke:'#26463a','stroke-width':.6,opacity:.6}));
 for(let y=0;y<=300;y+=30)$('terrain').append(svg('path',{d:`M20,${y} H400`,stroke:'#26463a','stroke-width':.6,opacity:.6}));
 for(let x=30;x<=390;x+=30)for(let y=0;y<=300;y+=30)$('terrain').append(svg('path',{d:`M${x-2},${y}h4 M${x},${y-2}v4`,stroke:'#00a478','stroke-width':.8,opacity:.6}));
 for(let ring=0;ring<8;ring++){let d='';for(let i=0;i<=96;i++){const a=i/96*Math.PI*2,r=42+ring*18+12*Math.sin(a*3+ring*.2)+7*Math.cos(a*5);d+=`${i?'L':'M'}${210+r*Math.cos(a)},${150+r*.65*Math.sin(a)} `}$('terrain').append(svg('path',{d,fill:'none',stroke:'#7d8780','stroke-width':ring%3? .65:1.3,opacity:.45}))}
}
function drawMap(live){
 const track=live.track,points=track.points||[],tags=track.point_sectors||[],samples=points.filter(Boolean);
 leaders=[];['segments','boundaries','cars','boxes'].forEach(id=>$(id).replaceChildren());$('track-name').textContent=track.name||'Driven path';$('map').classList.toggle('stale',!fresh(live,0));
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
 const label=svg('text',{x:x+8,y:y+15,fill:palette[i],'font-size':12,'font-weight':700});label.textContent=`S${i+1} Â· vs best lap`;
 const value=svg('text',{x:x+8,y:y+34,fill:result.colour,'font-size':14,'font-weight':700});value.textContent=result.text;group.append(label,value);$('boxes').append(group)});
}
const rotationStarted=performance.now(),reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
function rotate(now){const angle=reducedMotion.matches?0:(now-rotationStarted)*.003,rad=angle*Math.PI/180,c=Math.cos(rad),s=Math.sin(rad);
 $('rotor').setAttribute('transform',`matrix(${c} ${s*.58} ${-s} ${c*.58} ${210-210*c+150*s} ${158-210*s*.58-150*c*.58})`);
 for(const {line,from,anchor}of leaders){const dx=anchor[0]-210,dy=anchor[1]-150;line.setAttribute('d',`M${from[0]},${from[1]} L${210+dx*c-dy*s},${158+(dx*s+dy*c)*.58}`)}
 requestAnimationFrame(rotate)}
requestAnimationFrame(rotate);
function tableRow(parent,values){const tr=element('tr');for(const value of values){const td=element('td',value?.text??value);if(value&&typeof value==='object'){td.dataset.sector=value.sector;td.className=value.colour||'';td.title=value.label||''}tr.append(td)}parent.append(tr);return tr}
function sectorCells(values,id,valid=true,practice=false){return[0,1,2].map(i=>({text:fmt(values?.[i]),sector:i+1,...comparison(values?.[i],i,id,valid,practice)}))}
function reportActions(a,s){
 const wrap=element('p'),link=element('a','Download report');link.href='/api/attempts/'+encodeURIComponent(a.id)+'/report';link.download='kenect-'+a.id+'.html';
 const email=element('button','Draft results email');email.onclick=()=>{if(!$('email').reportValidity())return;const text=[`Hi ${a.name},`,'',`Kenect Racing results â€” ${a.team}`,`Attempt: ${a.id}`,`Status: ${a.status}`,`Best scored lap: ${fmt(a.best_ms)}`,...a.laps.map(l=>`Lap ${l.ordinal}${l.practice?' (excluded)':''}: ${fmt(l.time_ms)} | ${(l.sectors||[null,null,null]).map(fmt).join(' / ')} | ${l.time_ms==null?'Pending':l.valid?'Valid':'Invalid'}`),'','Attach the downloaded report or its printed PDF before sending.'].join('\n');location.href=`mailto:${encodeURIComponent($('email').value)}?subject=${encodeURIComponent('Your Kenect Racing session results')}&body=${encodeURIComponent(text)}`};
 wrap.append(link,email);return wrap;
}
function render(s){
 state=s;const selected=s.selected_employee_id||$('employee').value;$('employee').replaceChildren();
 for(const person of s.employees){const option=element('option',person.name);option.value=person.id;$('employee').append(option)}if(s.employees.some(e=>e.id===selected))$('employee').value=selected;
 const active=s.attempts.find(a=>['armed','running'].includes(a.status)),id=employeeId(active),person=s.employees.find(e=>e.id===id),live=s.live,t=s.telemetry,lap=live.lap;
 $('driver-name').textContent=active?.name||person?.name||'Select a driver';
 const remaining=active?.remaining_seconds;
 $('timer').textContent=remaining==null?'08:00':`${Math.floor(Math.ceil(remaining)/60).toString().padStart(2,'0')}:${(Math.ceil(remaining)%60).toString().padStart(2,'0')}`;
 $('stage').textContent=active?`${active.team} Â· ${active.phase==='finish_current_lap'?'Time up: finish eligible lap':active.phase==='expired_outlap'?'Time expired':active.status==='armed'?'Excluded outlap':'Timed attempt'} Â· ${active.laps.length} completed`:'Ready';
 const lapFresh=Date.now()/1000-(s.last_lap_at||0)<5;
 $('connection').textContent=`${lapFresh?'Receiving':'No fresh lap packets'} Â· ${s.receiver.received} packets Â· ${s.receiver.rejected} rejected${s.receiver.last_error?' Â· '+s.receiver.last_error:''}${s.blocked?' Â· '+s.blocked:''}`;
 $('start').disabled=!!active||!id||!lapFresh||!live.car.team||!fresh(live,4)||!!s.blocked;$('end').disabled=!active;$('employee').disabled=!!active;
 const hasSpeed=Number.isFinite(t.speed);$('speed').textContent=hasSpeed?t.speed:'â€”';$('gear').textContent=t.gear==null?'â€”':t.gear===-1?'R':t.gear===0?'N':t.gear;$('rpm').textContent=t.engine_rpm==null?'â€”':t.engine_rpm.toLocaleString();
 const fill=rpmFill(t,live,s.session);$('arc').style.transition=fill.shift?'none':'';$('arc').setAttribute('stroke-dasharray',`${fill.fill} 100`);
 $('gauge').setAttribute('aria-label',`Speed ${t.speed??'unavailable'} kilometres per hour, gear-relative RPM bar ${fill.fill.toFixed(0)} percent`);
 const drs=fresh(live,6)&&live.status.drs_open===true;$('speed-panel').classList.toggle('drs-active',drs);$('drs').textContent=!fresh(live,6)||live.status.drs_open==null?'DRS unavailable':drs?'DRS active':'DRS inactive';
 for(const pedal of ['throttle','brake']){const v=Number.isFinite(t[pedal])?Math.round(Math.max(0,Math.min(1,t[pedal]))*100):null;$(pedal).style.width=(v||0)+'%';$(pedal+'-value').textContent=v==null?'â€”':v+'%'}
 $('lap').textContent=lap.number||'â€”';$('lap-time').textContent=fmt(lap.time_ms);$('validity').textContent=!fresh(live,2)?'Lap data stale':lap.invalid?'Current lap invalid':'Current lap valid';
 const rank=s.standings.findIndex(r=>r.employee_id===id);$('position').textContent=rank<0?'Unranked':'P'+(rank+1);$('position-name').textContent=person?person.name+(s.standings[rank]?.provisional?' Â· provisional':''):'Select a driver';
 calculateBenchmarks(s);sectorValues(s,active,id);reference=chooseReference(s,id);$('reference').textContent=reference?`vs ${reference.name} Â· best lap ${fmt(reference.time_ms)}`:'No valid reference lap yet';drawMap(live);
 $('car-team').textContent=live.car.team?`${live.car.team} Â· ${live.car.driver||''}`:'Waiting for participant data';
 const display=(v,suffix='')=>Number.isFinite(v)?v.toFixed(0)+suffix:'â€”',tyres=live.tyres,status=live.status;
 $('conditions').replaceChildren();
 for(const [label,value]of [['Engine temp',display(status.engine_c,' Â°C')],['DRS',status.drs_open==null?'â€”':status.drs_open?'Open':'Closed'],['Front tyres',`${display(tyres.surface_c?.[2])} / ${display(tyres.surface_c?.[3])} Â°C`],['Rear tyres',`${display(tyres.surface_c?.[0])} / ${display(tyres.surface_c?.[1])} Â°C`],['Brake bias',display(status.brake_bias,'% front')],['Fuel',Number.isFinite(status.fuel_kg)?status.fuel_kg.toFixed(1)+' kg':'â€”']]){const cell=element('div');cell.append(element('small',label),element('strong',value));$('conditions').append(cell)}
 const scroll=$('ranks').closest('.scroll'),scrollTop=scroll.scrollTop,scrollLeft=scroll.scrollLeft;$('ranks').replaceChildren();
 s.standings.forEach((r,i)=>{const tr=tableRow($('ranks'),[i+1,r.name+(r.provisional?' (live)':''),r.team,fmt(r.best_ms),...sectorCells(r.best_sectors,r.employee_id)]);if(r.employee_id===id)tr.className='current'});
 $('attempts').replaceChildren();
 if(document.body.dataset.readOnly!=='true')for(const a of [...s.attempts].reverse()){const block=element('div');block.className='attempt';block.append(element('p',`${a.name} Â· ${a.team} Â· ${a.status}${a.reason?' Â· '+a.reason:''}`),reportActions(a,s));const table=element('table'),head=element('thead'),body=element('tbody');tableRow(head,['Lap','Time','S1','S2','S3','Status']);for(const l of a.laps)tableRow(body,[`${l.ordinal}${l.practice?' Â· excluded':''}`,fmt(l.time_ms),...sectorCells(l.sectors,a.employee_id,l.valid,l.practice),l.time_ms==null?'Pending':l.valid?'Valid':'Invalid']);table.append(head,body);const area=element('div');area.className='scroll';area.append(table);block.append(area);$('attempts').append(block)}
 applyColumns();scroll.scrollTop=scrollTop;scroll.scrollLeft=scrollLeft;
}
let fetching=false;
async function refresh(){if(fetching)return;fetching=true;try{const r=await fetch('/api/state');if(!r.ok)throw Error('Receiver unavailable');render(await r.json())}catch(e){$('connection').textContent=e.message;$('start').disabled=true;$('speed-panel').classList.remove('drs-active');$('drs').textContent='DRS unavailable'}finally{fetching=false}}
refresh();setInterval(refresh,250);
