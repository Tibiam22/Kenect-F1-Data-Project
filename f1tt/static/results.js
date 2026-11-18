const $=id=>document.getElementById(id);
let lastVersion='',loading=false;
const reviewDialog=$('review-dialog');
const fmt=ms=>!(ms>0)?'—':`${Math.floor(ms/60000)}:${(ms%60000/1000).toFixed(3).padStart(6,'0')}`;
let data={employees:[],sessions:[]};
function el(tag,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;return e}
function render(){
 const sessions=data.sessions.filter(s=>!$('driver-filter').value||s.employee_id===$('driver-filter').value),previous=$('attempt-filter').value;
 $('attempt-filter').replaceChildren();for(const s of sessions){const option=el('option',`${s.name} · ${s.team} · ${s.attempt_number==null?'Unnumbered':'Attempt '+s.attempt_number} · ${s.admin_practice?'Admin practice · ':''}${s.status}`);option.value=s.id;$('attempt-filter').append(option)}
 if(sessions.some(s=>s.id===previous))$('attempt-filter').value=previous;
 const s=sessions.find(s=>s.id===$('attempt-filter').value);$('results').replaceChildren();$('report').hidden=!s||readOnly;
 $('open-review').hidden=!s||readOnly;
 if(!s){$('status').textContent='No attempts for this driver';return}
 $('status').textContent=`${s.name} · ${s.team} · ${s.attempt_number==null?'Unnumbered':'Attempt '+s.attempt_number} · ${s.mode==='timed8'?'8-minute attempt':'Historical three-lap attempt'} · ${s.admin_practice?'Admin practice · ':''}${s.status}${s.provisional?' (provisional)':''}${s.reason?' · '+s.reason:''}`;
 $('report').href='/api/attempts/'+encodeURIComponent(s.id)+'/report';$('report').download='kenect-'+s.id+'.html';
 const summary=el('section');summary.className='card summary';
 for(const[label,value]of [['Best scored lap',fmt(s.best_ms)],['Valid / invalid',`${s.analysis.valid_laps} / ${s.analysis.invalid_laps}`],['Consistency spread',s.analysis.spread_ms==null?'—':(s.analysis.spread_ms/1000).toFixed(3)+'s'],['Theoretical best',fmt(s.analysis.theoretical_best_ms)]]){const card=el('div');card.append(el('small',label),el('strong',value));summary.append(card)}
 const history=el('section');history.className='card';history.append(el('h2','Lap history'));const scroll=el('div');scroll.className='scroll';const table=el('table'),head=el('thead'),body=el('tbody'),heading=el('tr');
 ['Lap','Lap time','Sector 1','Sector 2','Sector 3','Status'].forEach(label=>heading.append(el('th',label)));head.append(heading);
 for(const lap of s.laps){const tr=el('tr');[`${lap.ordinal}${lap.practice?' · excluded outlap':''}`,fmt(lap.time_ms),...(lap.sectors||[null,null,null]).map(fmt),lap.practice?'Excluded outlap':!lap.eligible?'Beyond scoring limit':lap.time_ms==null?'Pending game history':lap.valid?'Valid':'Invalid'].forEach(value=>tr.append(el('td',value)));body.append(tr)}
 table.append(head,body);scroll.append(table);history.append(scroll);$('results').append(summary,history);if(reviewDialog.open)renderReview(s);
}
async function refresh(force=false){
 if(loading)return;
 const editing=reviewDialog.open;
 if(!force&&editing)return;
 loading=true;
 try{
  const response=await fetch('/api/results');
  if(!response.ok)throw Error('Results unavailable');
  const next=await response.json();
  if(!force&&reviewDialog.open)return;
  // Ignore the wall-clock countdown when refreshing historical review controls.
  const version=JSON.stringify(next,(key,value)=>key==='remaining_seconds'?undefined:value);
  if(!force&&version===lastVersion)return;
  lastVersion=version;data=next;
  const previous=$('driver-filter').value;
  $('driver-filter').replaceChildren(new Option('All drivers',''));
  for(const person of data.employees)$('driver-filter').add(new Option(person.name,person.id));
  $('driver-filter').value=previous;
  render();
 }catch(error){$('status').textContent=error.message;lastVersion=''}
 finally{loading=false}
}
$('driver-filter').onchange=()=>{$('attempt-filter').value='';render()};
$('attempt-filter').onchange=render;
setInterval(refresh,3000);

const readOnly=document.body.dataset.readOnly==='true';
$('host-exports').hidden=readOnly;

async function sendReview(endpoint,payload){
 const response=await fetch('/api/'+endpoint,{
  method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)
 });
 const body=await response.json();
 if(!response.ok)throw Error(body.error);
}

$('export').onclick=async()=>{
 try{
  const response=await fetch('/api/standings.csv');
  if(!response.ok)throw Error((await response.json()).error);
  const url=URL.createObjectURL(await response.blob());
  const link=el('a');link.href=url;link.download='kenect-standings.csv';link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
  $('review-message').textContent='Reviewed standings downloaded.';
 }catch(error){$('review-message').textContent=error.message}
};

function field(form,label,type,value='',required=true){
 const wrapper=el('label',label),input=el('input');
 input.type=type;input.value=value;input.required=required;
 if(type==='number'){input.step='1';input.min='1'}
 if(type==='text')input.maxLength=500;
 wrapper.append(input);form.append(wrapper);return input;
}

$('open-review').onclick=()=>{
 const attempt=data.sessions.find(session=>session.id===$('attempt-filter').value);
 if(!attempt)return;
 $('review-feedback').textContent='';
 renderReview(attempt);
 reviewDialog.showModal();
};

function renderReview(attempt){
 $('review-title').textContent=attempt.attempt_number==null?`Review ${attempt.name}'s attempt`:
  `Review Attempt ${attempt.attempt_number} · ${attempt.name}`;
 const panel=$('review-content');
 panel.replaceChildren(el('p',attempt.reviewed?'Reviewed':
  attempt.status==='completed'?'Awaiting host review':'Review is available after completion'));
 if(attempt.status==='completed'&&!attempt.reviewed){
  const form=el('form');form.className='review-controls';
  const operator=field(form,'Reviewer name','text');
  form.append(el('button','Mark attempt reviewed'));
  form.onsubmit=async event=>{
   event.preventDefault();
   try{
    await sendReview('review',{attempt_id:attempt.id,operator:operator.value});
    $('review-feedback').textContent='Attempt marked reviewed.';
    await refresh(true);
   }catch(error){$('review-feedback').textContent=error.message}
  };
  panel.append(form);
 }
 if(!attempt.provisional&&attempt.laps.length){
  const details=el('details');details.append(el('summary','Correct a recorded lap'));
  const form=el('form');form.className='review-controls';
  const select=el('select');select.setAttribute('aria-label','Recorded lap');
  attempt.laps.forEach((lap,index)=>{
   select.add(new Option('Game lap '+lap.lap+' · car '+lap.car,index));
  });
  const label=el('label','Recorded lap');label.append(select);form.append(label);
  const time=field(form,'Lap time (ms)','number');
  const sectors=[1,2,3].map(n=>field(form,'Sector '+n+' (ms)','number'));
  const valid=field(form,'Valid lap','checkbox','',false);
  const operator=field(form,'Operator name','text'),reason=field(form,'Reason','text');
  form.append(el('button','Save and log correction'));
  const fill=()=>{
   const lap=attempt.laps[Number(select.value)];
   time.value=lap.time_ms??'';
   sectors.forEach((input,i)=>input.value=lap.sectors?.[i]??'');
   valid.checked=Boolean(lap.valid);
  };
  select.onchange=fill;fill();
  form.onsubmit=async event=>{
   event.preventDefault();
   const lap=attempt.laps[Number(select.value)];
   try{
    await sendReview('correct',{
     attempt_id:attempt.id,car:lap.car,lap:lap.lap,time_ms:time.valueAsNumber,
     sectors:sectors.map(input=>input.valueAsNumber),valid:valid.checked,
     operator:operator.value,reason:reason.value
    });
    $('review-feedback').textContent='Correction saved. Review the updated attempt before export.';
    await refresh(true);
   }catch(error){$('review-feedback').textContent=error.message}
  };
  details.append(form);panel.append(details);
 }
 const audit=el('details');audit.append(el('summary','Attempt log'));
 for(const entry of [...(attempt.log||[])].reverse()){
  const labels={configuration:'Car setup and assists',history:'Game history',
   history_conflict:'Game history differs from retained correction',
   correction:'Host correction',review:'Host review'};
  const item=el('div');
  item.append(el('h3',labels[entry.kind]||entry.kind),
   el('p',new Date(entry.at*1000).toLocaleString()));
  const values=el('pre',JSON.stringify(entry.details,null,2));values.className='audit-entry';
  item.append(values);audit.append(item);
 }
 panel.append(audit);
}

refresh();
