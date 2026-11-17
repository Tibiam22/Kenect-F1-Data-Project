const $=id=>document.getElementById(id);
const fmt=ms=>ms==null?'â€”':`${Math.floor(ms/60000)}:${(ms%60000/1000).toFixed(3).padStart(6,'0')}`;
let data={employees:[],sessions:[]};
function el(tag,text){const e=document.createElement(tag);if(text!=null)e.textContent=text;return e}
function render(){
 const sessions=data.sessions.filter(s=>!$('driver-filter').value||s.employee_id===$('driver-filter').value),previous=$('attempt-filter').value;
 $('attempt-filter').replaceChildren();for(const s of sessions){const option=el('option',`${s.name} Â· ${s.team} Â· ${s.id.slice(0,8)} Â· ${s.status}`);option.value=s.id;$('attempt-filter').append(option)}
 if(sessions.some(s=>s.id===previous))$('attempt-filter').value=previous;
 const s=sessions.find(s=>s.id===$('attempt-filter').value);$('results').replaceChildren();$('report').hidden=!s||document.body.dataset.readOnly==='true';
 if(!s){$('status').textContent='No attempts for this driver';return}
 $('status').textContent=`${s.name} Â· ${s.team} Â· ${s.mode==='timed8'?'8-minute attempt':'Historical three-lap attempt'} Â· ${s.status}${s.provisional?' (provisional)':''}${s.reason?' Â· '+s.reason:''}`;
 $('report').href='/api/attempts/'+encodeURIComponent(s.id)+'/report';$('report').download='kenect-'+s.id+'.html';
 const summary=el('section');summary.className='card summary';
 for(const[label,value]of [['Best valid full lap',fmt(s.analysis.best_lap_ms)],['Valid / invalid',`${s.analysis.valid_laps} / ${s.analysis.invalid_laps}`],['Consistency spread',s.analysis.spread_ms==null?'â€”':(s.analysis.spread_ms/1000).toFixed(3)+'s'],['Theoretical best',fmt(s.analysis.theoretical_best_ms)]]){const card=el('div');card.append(el('small',label),el('strong',value));summary.append(card)}
 const analysis=el('section');analysis.className='card';analysis.append(el('h2','Where to investigate next'));
 if(s.reference)analysis.append(el('p',`Reference: ${s.reference.name} Â· ${s.reference.team} Â· ${fmt(s.reference.time_ms)}. Car and assist settings can affect comparisons.`));
 if(s.analysis.sector_deltas_ms){const p=el('p');s.analysis.sector_deltas_ms.forEach((v,i)=>{const span=el('span',`S${i+1}: ${v>=0?'+':''}${(v/1000).toFixed(3)}s   `);span.className=v>0?'loss':'gain';p.append(span)});analysis.append(p)}
 const list=el('ul');s.analysis.notes.forEach(note=>list.append(el('li',note)));analysis.append(list);
 const history=el('section');history.className='card';history.append(el('h2','Lap history'));const scroll=el('div');scroll.className='scroll';const table=el('table'),head=el('thead'),body=el('tbody'),heading=el('tr');
 ['Lap','Lap time','Sector 1','Sector 2','Sector 3','Status'].forEach(label=>heading.append(el('th',label)));head.append(heading);
 for(const lap of s.laps){const tr=el('tr');[`${lap.ordinal}${lap.practice?' Â· excluded outlap':''}`,fmt(lap.time_ms),...(lap.sectors||[null,null,null]).map(fmt),lap.time_ms==null?'Pending':lap.valid?'Valid':'Invalid'].forEach(value=>tr.append(el('td',value)));body.append(tr)}
 table.append(head,body);scroll.append(table);history.append(scroll);$('results').append(summary,analysis,history);
}
async function refresh(){try{const r=await fetch('/api/results');if(!r.ok)throw Error('Results unavailable');data=await r.json();const previous=$('driver-filter').value;$('driver-filter').replaceChildren();const all=el('option','All drivers');all.value='';$('driver-filter').append(all);for(const person of data.employees){const option=el('option',person.name);option.value=person.id;$('driver-filter').append(option)}$('driver-filter').value=previous;render()}catch(e){$('status').textContent=e.message}}
$('driver-filter').onchange=()=>{$('attempt-filter').value='';render()};$('attempt-filter').onchange=render;refresh();setInterval(refresh,3000);
