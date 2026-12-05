'use strict';
const $ = id => document.getElementById(id);
const ticket = location.hash.slice(1) || sessionStorage.getItem('pine');
if (ticket) sessionStorage.setItem('pine', ticket);
history.replaceState(null, '', '/');
let state, entries = [], selected = 0, pending = false, imageURL, photoRequest, generation = 0;
let attemptedPhoto = -1, evidenceSignature = '', pollTimer, connected = true;
let imagePointCleanup, pairSignature = '', pairGeneration = 0;
const pairRequests = new Set(), pairURLs = new Set(), pairPointCleanups = new Set();
const checklistPresets={demo:'耳机\n工牌\n充电宝',work:'钥匙\n工牌\n雨伞\n耳机'};
const checklistStatuses={photo:'有照片线索',spoken:'仅口述',ambiguous:'需区分',missing:'无记录',
  failed:'查询失败',unchecked:'尚未查询'};
let checklistDraft=checklistPresets.demo;
const labels = {ambiguous:"你指哪一件？",not_found:'没有匹配记录', no_earlier:'没有更早记录', anchor_missing:'原记录已不可用',
  unavailable:'记录暂不可读', offline:'相机未连接', invalid_request:'请核对物品名'};
const node = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
function button(text, action, cls) {
  const b = node('button',text,cls);
  b.type = 'button';
  b.onclick = action;
  return b;
}
async function api(path, data, signal) {
  const response = await fetch(path, {method:data ? 'POST':'GET', headers:{'X-Pine':ticket},
    body:data ? JSON.stringify(data):undefined, cache:'no-store', signal});
  if (!response.ok) throw Error((await response.json()).error || '本机会话已关闭，请从演示入口重新打开。');
  return path==='/photo' ? response.blob() : response.json();
}
const offline = () => state?.mode==='offline';
const live = () => state?.mode==='live';
const showingPair = () => state?.comparison?.status==='found' && !$('comparison').hidden;
const source = r => (r.kind==='photo' ? (r.evidence==='auto_view'?'自动识别 · 照片 #':r.evidence==='confirmed_view'?'本人确认 · 照片 #':'照片 #')+r.photo_id : r.source==='auto_view' ? '自动识别' : r.source==='confirmed_view' ? '本人确认' : '口述')+(r.corrected?' · 已更正':'');
const stamp = r => r.time.slice(0,19).replace('T',' ');
function status(text) { $('notice').textContent = text; }
function lock(value) {
  document.querySelectorAll('#search button,#examples button,#add,#reset,#checklistEntry,#noteEntry,#next button').forEach(b=>b.disabled=value);
}
async function ask(data) {
  if (pending || state.busy) return;
  pending=true; lock(true); clearImage(); clearComparison(); pairSignature=evidenceSignature='';
  syncPhoto(); status('正在提交问题…');
  try {
    const next=await api('/ask',data);
    $('q').value='';
    if ($('note').open) $('note').close();
    if ($('checklistDialog').open) $('checklistDialog').close();
    if ($('modelNoteDialog').open) $('modelNoteDialog').close();
    render(next);
    if (offline() && data.before && entries.length) choose(entries.length-1);
  } catch(e) {
    status(e.message+' 如有旧记录，仍显示上次结果。');
    if ($('note').open) $('formError').textContent=e.message;
    if ($('checklistDialog').open) $('checklistError').textContent=e.message;
    if ($('modelNoteDialog').open) $('modelNoteError').textContent=e.message;
    choose(selected);
    renderComparison();
  } finally {
    pending=false; lock(state.busy); syncPhoto();
    clearTimeout(pollTimer);
    pollTimer=setTimeout(poll,450);
  }
}
function setup() {
  $('trace').open=!offline();
  $('mode').textContent=offline()?'离线演练 · 合成记录':live()?'OpenClaw · 相机记录':
    state.note?.target==='板端合成隔离库'?'OpenClaw · 板端合成隔离库':'OpenClaw · 合成记录';
  $('boundary').textContent=offline()?'本机 SQLite 查询。样例图片由 AI 生成，未调用 OpenClaw 或云端。关闭演示服务后清除本次改动。':
    '官方 OpenClaw 选择工具，ModelBest 处理问题和匹配文字。'+
    (live()?'原图默认隐藏。单张可自动显示，对比中的原图需逐张点开。':'示意图由 AI 生成。');
  $('add').hidden=$('reset').hidden=!offline();
  $('photoOption').hidden=!live();
  $('autoPhoto').checked=false;
  $('q').placeholder=offline()?'输入物品名，多件用顿号分开，如耳机、工牌':'问松果，例如耳机最近两次分别在哪里？';
  $('examples').replaceChildren(
    button('比较耳机的两次位置',()=>ask(offline()?{items:['耳机'],compare:true}:{question:'比较耳机最近两次记录，分别在哪里？'})),
    button('出门找耳机、工牌和雨伞',()=>ask(offline()?{items:['耳机','工牌','雨伞']}:{question:'我要出门，帮我查耳机、工牌和雨伞分别在哪里。'})));
  $('examples').append(button('刚才拍照记的那件在哪？',()=>ask(offline()?{items:['最近拍照记的物品']}:{question:'我刚才拍照记的那件东西放在哪了？请告诉我是哪件、时间和照片编号。'})));
  if (!live()) $('examples').append(button('钥匙在哪？',()=>ask(offline()?{items:['钥匙']}:{question:'钥匙在哪？如果有不同的钥匙，请让我选。'})));
  if (!offline()) status('输入问题或点上面的示例。查询结果会逐条出现。');
}
function clearImage() {
  generation++;
  photoRequest?.abort();
  photoRequest=null;
  if (imageURL) URL.revokeObjectURL(imageURL);
  imageURL=null;
  imagePointCleanup?.(); imagePointCleanup=null;
  if ($('zoom').open) $('zoom').close();
  $('visual').replaceChildren(); $('large').replaceChildren();
}
function pointOverlay(frame, img, row, controls) {
  const p=row.point;
  if(!p || ![p.x,p.y,p.width,p.height].every(Number.isFinite) ||
      p.width<=0 || p.height<=0 || p.x<0 || p.y<0 || p.x>=p.width || p.y>=p.height) return;
  const mark=node('span',undefined,'point-mark');
  mark.hidden=true;
  let visible=true;
  function align() {
    const w=img.clientWidth, h=img.clientHeight, iw=img.naturalWidth, ih=img.naturalHeight;
    if(!w || !h || !iw || !ih) return;
    const scale=Math.min(w/iw,h/ih);
    const fittedW=iw*scale, fittedH=ih*scale;
    mark.style.left=(w-fittedW)/2+(p.x/p.width)*fittedW+'px';
    mark.style.top=(h-fittedH)/2+(p.y/p.height)*fittedH+'px';
    mark.hidden=!visible;
  }
  const toggle=button('隐藏估计指向',()=>{
    visible=!visible;
    toggle.textContent=visible?'隐藏估计指向':'显示估计指向';
    align();
  },'point-toggle');
  frame.append(mark);
  controls.append(toggle);
  const observer=new ResizeObserver(align);
  observer.observe(img);
  img.addEventListener('load',align);
  align();
  return ()=>{
    observer.disconnect();
    img.removeEventListener('load',align);
  };
}
function syncPhoto() {
  const b=$('loadPhoto');
  if(!b) return;
  b.disabled=!connected || state.busy || pending || !!photoRequest;
  if(!b.disabled && $('autoPhoto').checked && generation!==attemptedPhoto) b.click();
}
async function loadPhoto(row, b) {
  if(!connected || state.busy || pending || photoRequest) return;
  const current=generation, turn=state.turn, controller=new AbortController();
  attemptedPhoto=current;
  photoRequest=controller;
  b.textContent='正在取图…'; syncPhoto();
  try {
    const blob=await api('/photo',{id:row.photo_id,turn},controller.signal);
    if(generation!==current || state.turn!==turn || controller.signal.aborted) return;
    imageURL=URL.createObjectURL(blob);
    picture(row,imageURL);
  } catch(err) {
    if(generation===current && !controller.signal.aborted) {
      b.textContent='重试取图';
      status(err.message);
    }
  } finally {
    if(photoRequest===controller) {photoRequest=null; syncPhoto();}
  }
}
function picture(row, url) {
  const cls=url?'actual':'scene'+(row.photo_id===42?' latest':'');
  const b=button('',()=>{
    const big=url?node('img'):node('div',undefined,cls);
    if (url) {big.src=url;big.alt=row.detail;}
    $('large').replaceChildren(big); $('zoom').showModal();
  },cls);
  b.setAttribute('aria-label','放大'+source(row));
  let img;
  if(url) {img=node('img');img.src=url;img.alt=row.detail;b.append(img);}
  $('visual').replaceChildren(b,node('span',url?'相机原图':'AI 场景示意','badge'),node('span','放大 ↗','expand'));
  if(url) {
    $('visual').append(button('隐藏原图',()=>choose(selected,false),'hide-photo'));
    imagePointCleanup=pointOverlay(b,img,row,$('visual'));
  }
}
function choose(i, automatic=true) {
  clearImage(); selected=i;
  if(!automatic) attemptedPhoto=generation;
  const e=entries[i], r=e?.row;
  $('next').replaceChildren();
  Array.from($('timeline').children).forEach((b,j)=>b.setAttribute('aria-pressed',String(j===i)));
  if (!e || showingPair()) return;
  $('source').textContent=r?stamp(r)+'　'+source(r):e.item;
  $('detail').textContent=r?(r.detail || r.name || '只有名称，缺少位置描述'):e.message;
  $('hint').textContent=r?(r.evidence==='confirmed_view'?'这是拍照时确认的位置，物品可能已移动。':r.kind==='photo'?'照片描述可能有误，请核对画面。':'这是当时记录的位置。'):
    e.status==='ambiguous'?(e.moreChoices?'这里只列出部分候选，也可以输入更具体的名字。':'选一个名字再查，避免把不同物品的位置混在一起。'):
    e.status==='not_found'?'试试更短的物品名。没有匹配记录也可能是描述里没有提到。':'';
  if (e.generic) $('hint').textContent+=' 另有只写了「'+e.item+'」的记录，无法确认属于哪一件。';
  if (live()) {
    const photo=r?.kind==='photo';
    const placeholder=node('div',undefined,'photo-placeholder');
    placeholder.append(node('strong',photo?'原图已隐藏':r?'只有文字线索':'暂无原图'));
    placeholder.append(node('span',r?source(r)+'　'+stamp(r):e.message,'fine'));
    if(photo) {
      const b=button('查看这张',()=>loadPhoto(r,b),'primary');
      b.id='loadPhoto';
      placeholder.append(b);
    }
    $('visual').append(placeholder);
  } else if (r?.kind==='photo' && [41,42].includes(r.photo_id)) picture(r);
  if (r && e.more) {
    const prior=entries.findIndex(x=>x.item===e.item && x.before===r.cursor);
    $('next').append(button('上一次在哪？',()=>prior>=0?choose(prior):ask(offline()?
      {items:[e.item],before:r.cursor}:{question:'查「'+e.item+'」在记录 '+r.cursor+' 之前的上一次位置。用该记录作为 before。'})));
  } else if (r) $('next').append(node('span','没有更早的匹配记录','fine'));
  const samePair=state.comparison?.status==='found' && state.comparison.item===e.item && state.comparison.anchor.cursor===r?.cursor;
  if (r && !samePair) $('next').append(button('对比上一次',()=>ask({compare_with:{item:e.item,cursor:r.cursor}})));
  for (const name of e.choices || []) {
    $('next').append(button('查 '+name,()=>ask(offline()?{items:[name]}:{question:'只查'+name+'的最后记录'})));
  }
  lock(state.busy || pending);
  syncPhoto();
}
function displayQuestion(q) {
  return q.replace(/^查「(.+)」在记录 (photo|placement):(\d+) 之前的上一次位置。用该记录作为 before。$/,
    (_,name,kind,id)=>name+' · '+(kind==='photo'?'照片':'位置记录')+' #'+id+' 之前');
}
const phases={received:'已收到问题',processing:'等待 OpenClaw 选择工具',lookup:'正在查找记录',
  returned:'工具已返回证据',answering:'OpenClaw 正在整理回答',done:'本轮查询完成',
  note_pending:'补记草稿待确认',note_saved:'补记已写入',note_cancelled:'已停止补记',note_expired:'本轮补记已过期',
  note_uncertain:'补记写入待核实',
  no_tool:'本轮未调用查找工具',failed:'本轮未完成',timeout:'本轮查询超时'};
const answerStatuses={no_evidence:'请查看证据卡中的查询结果。',
  unavailable:'工具证据可继续查看，本轮回答暂未展示。',
  unsupported:'有些说法无法从本轮记录核对，请以证据卡为准。'};
const evidenceNames={confirmed_view:'本人确认',auto_view:'自动识别',photo_mention:'照片提及',
  spoken:'口述',manual:'手动拍照'};
function displayAnswer(text) {
  return text.replace(/\*\*([^*\n]+)\*\*/g,'$1')
    .replace(/(?:照片|图片)(?:编号|号)\s*[:：]?\s*(?:照片\s*)?(?:photo\s*:\s*|[#＃]\s*)(\d+)/gi,'照片 #$1')
    .replace(/(?<![a-z0-9_])photo\s*:\s*(\d+)/gi,'照片 #$1')
    .replace(/(?<![a-z0-9_])(confirmed_view|auto_view|photo_mention|spoken|manual)(?![a-z0-9_])/g,
      name=>evidenceNames[name])
    .replace(/\n{2,}/g,'\n');
}
function clearComparison() {
  pairGeneration++;
  pairRequests.forEach(request=>request.abort());
  pairRequests.clear();
  pairURLs.forEach(url=>URL.revokeObjectURL(url));
  pairURLs.clear();
  pairPointCleanups.forEach(clean=>clean());
  pairPointCleanups.clear();
  $('pairCards').replaceChildren();
  $('comparison').hidden=true;
  $('reopenPair').hidden=true;
}
function pairCard(title, row, message) {
  const card=node('article',undefined,'pair-card');
  const frame=node('div',undefined,'pair-photo');
  const caption=node('div',undefined,'caption');
  caption.append(node('h3',title),node('p',row?(row.detail||row.name||'没有位置描述'):message));
  if(row) caption.append(node('p',stamp(row)+'　'+source(row),'fine'));
  card.append(frame,caption);
  if(row?.kind==='photo' && live()) {
    const hidden=node('div',undefined,'photo-placeholder');
    hidden.append(node('strong','原图已隐藏'),node('span',source(row)+'　'+stamp(row),'fine'));
    const view=button('查看这张',async()=>{
      const current=pairGeneration, turn=state.turn, controller=new AbortController();
      pairRequests.add(controller);
      view.disabled=true; view.textContent='正在取图…';
      try {
        const blob=await api('/photo',{id:row.photo_id,turn},controller.signal);
        if(current!==pairGeneration || turn!==state.turn || controller.signal.aborted) return;
        const url=URL.createObjectURL(blob);
        pairURLs.add(url);
        const display=node('div',undefined,'actual'), img=node('img');
        img.src=url; img.alt=row.detail; display.append(img);
        frame.replaceChildren(display);
        frame.append(node('span','相机原图','badge'));
        const clean=pointOverlay(display,img,row,frame);
        if(clean) pairPointCleanups.add(clean);
      } catch(err) {
        if(current===pairGeneration && !controller.signal.aborted) {
          status(err.message); view.disabled=false; view.textContent='重试取图';
        }
      } finally {pairRequests.delete(controller);}
    },'primary');
    view.disabled=state.busy;
    hidden.append(view); frame.append(hidden);
  } else if (row?.kind==='photo' && [41,42].includes(row.photo_id)) {
    frame.append(node('div',undefined,'scene'+(row.photo_id===42?' latest':'')),
      node('span','AI 场景示意','badge'));
  }
  return card;
}
function renderComparison() {
  const data=state.comparison;
  const signature=JSON.stringify([state.turn,state.busy,data]);
  if(signature===pairSignature) return;
  clearComparison(); pairSignature=signature;
  if(!data) return;
  $('comparison').hidden=false;
  $('pairTitle').textContent='对比'+data.item+'的两次记录';
  const message=data.status==='searching'?'正在用这条记录的游标往前查…':
    data.status==='no_earlier'?'没有更早记录。':labels[data.status]||'本轮没有返回可对比的旧记录。';
  $('pairCards').append(pairCard(data.automatic?'最近一次':'所选记录',data.anchor,''),
    pairCard(data.automatic?'再上一次':'更早一次',data.earlier,message));
  if(showingPair()) {
    clearImage();
    $('next').replaceChildren();
    $('content').hidden=true;
  }
}
function renderTrace() {
  $('steps').replaceChildren();
  for(const {request,result,started,finished} of state.calls) {
    const names=Array.isArray(request.items)?request.items.join('、'):'';
    const anchors=(request.before||[]).filter(x=>/^(photo|placement):\d+$/.test(x))
      .map(x=>x.replace('photo:','照片 #').replace('placement:','位置记录 #'));
    const action=anchors.length?'从 '+anchors.join('、')+' 往前找':'查最近记录';
    const step=node('li',action+' · '+names);
    if(!offline()) {
      step.prepend('pine_recall　');
      const count=(result?.results||[]).reduce((n,item)=>n+(item.records?.length||0),0);
      const info=!result?(state.busy?'等待工具返回':'工具未返回'):
        result.status==='ok'?'返回 '+count+' 条记录':labels[result.status]||'查询未完成';
      step.append(node('span',' · '+info+(finished===undefined?'':' · '+(finished-started).toFixed(1)+' 秒')));
      step.append(node('code','items '+JSON.stringify(request.items||[])+'　before '+JSON.stringify(request.before||[])));
    }
    $('steps').append(step);
  }
  $('trace').hidden=!state.calls.length;
  $('traceTitle').textContent=(offline()?'本机查询':'OpenClaw 工具调用')+' '+state.calls.length+' 次';
}
function renderChecklist() {
  const rows=state.checklist||[];
  $('checklistResult').hidden=!rows.length;
  $('checklistItems').replaceChildren(...rows.map(row=>{
    const item=node('li');
    let name=node('span',row.item);
    if(row.evidence_item) name=button(row.item,()=>{
      const index=entries.findIndex(entry=>entry.item===row.evidence_item && entry.row);
      if(index>=0) {choose(index);$('content').scrollIntoView({block:'start'});}
    },'check-jump');
    item.append(name,node('span',checklistStatuses[row.status]||checklistStatuses.unchecked,
      'check-status '+row.status));
    return item;
  }));
}
let noteWorking=false;
async function noteAction(path,data) {
  if(noteWorking) return false;
  noteWorking=true;
  renderNote();
  try {
    const updated=await api(path,data);
    if(updated.revision>=state.revision) render(updated);
    return true;
  }
  catch(error) {status(error.message);return false;}
  finally {noteWorking=false; renderNote();}
}
function renderNote() {
  const note=state.note||{};
  $('noteEntry').hidden=!note.available;
  $('noteEntry').textContent=note.enabled?'补记位置':note.target==='相机设备记忆库'?'允许设备口述追加':'开启补记演练';
  $('noteOff').hidden=!note.enabled;
  $('noteOff').disabled=noteWorking;
  $('noteProposal').hidden=!note.pending&&!note.notice&&!note.warning;
  $('noteDetails').replaceChildren();
  if(note.notice) $('noteDetails').append(node('p',note.notice));
  else if(note.warning) $('noteDetails').append(node('p',note.warning));
  if(note.receipt) {
    const receipt=note.receipt;
    const number=receipt.cursor.replace('placement:','位置记录 #');
    $('noteDetails').append(node('p',receipt.item+' · '+receipt.place+' · '+note.target+' · '+number+' · 口述','fine'),
      button('查回这条补记',()=>noteAction('/note-check',{token:receipt.token})));
  }
  if(note.pending) {
    const {item,place,prior,token}=note.pending;
    $('noteDetails').append(node('p',note.attempted?'设备写入结果待核实':'pine_note_memory · 仅生成草稿，尚未写入','fine'),
      node('p',item+' · '+place),
      node('p','写入目标 · '+note.target,'fine'),
      node('p',prior?'追加为口述位置，旧记录保留 · '+stamp(prior)+' · '+prior.detail:'待确认的口述位置','fine'));
    const choices=node('div',undefined,'actions');
    const yes=button(note.attempted?'用同一确认号重试':'确认补记',()=>noteAction('/note-confirm',{token}),
      note.attempted?'':'primary');
    const no=button(note.attempted?'停止重试':'取消补记',()=>noteAction('/note-cancel',{token}));
    yes.disabled=no.disabled=state.busy||noteWorking;
    choices.append(yes,no);
    if(note.attempted) {
      const check=button('先查这次写入',()=>noteAction('/note-check',{token}),'primary');
      check.disabled=noteWorking;
      choices.prepend(check);
    }
    $('noteDetails').append(choices);
  }
}
function render(next) {
  const first=!state, newTurn=first || next.turn!==state.turn;
  const changed=newTurn || next.revision!==state.revision;
  state=next;
  if(first) setup();
  $('progress').hidden=offline() || !state.question;
  if(!offline() && state.question) {
    const phase=phases[state.stage] || '';
    if($('phase').textContent!==phase) $('phase').textContent=phase;
    $('elapsed').textContent=state.seconds.toFixed(1)+' 秒';
  }
  if(!changed) return;
  const paired=state.comparison?.status==='found' && state.answer_status==='unsupported';
  if(!state.busy && state.question) status(state.error || (paired?'已列出两次记录，请按时间和来源核对。':
    answerStatuses[state.answer_status]) || '');
  else if(state.busy) status('');
  $('answer').hidden=offline() || !state.answer;
  $('answerText').textContent=displayAnswer(state.answer || '');
  const toolClarification=state.answer_status==='tool_clarification';
  $('answerTitle').textContent=toolClarification?'工具澄清':'OpenClaw 建议';
  $('answerSource').textContent=toolClarification?'来自 pine_recall 的查询结果。':'依据本轮历史线索整理，请核对证据卡。';
  renderTrace();
  renderComparison();
  renderChecklist();
  renderNote();
  $('modelActivity').textContent=state.model_received?'本轮已收到 ModelBest 的 MiniCPM5 响应。':
    offline()?'本轮使用本机演练数据。':'本轮尚无模型响应记录。';
  const completed=state.calls.filter(call=>call.result);
  const signature=JSON.stringify(completed);
  if(!newTurn && signature===evidenceSignature) {
    lock(state.busy || pending); syncPhoto(); return;
  }
  evidenceSignature=signature;
  const previous=newTurn?0:selected;
  entries=[];
  for(const {request,result} of completed) {
    const names=Array.isArray(request.items)?request.items.join('、'):'';
    if(result.status!=='ok') entries.push({item:names,message:labels[result.status]||'查询未完成'});
    (result.results||[]).forEach((item,j)=>{
      const base={item:item.item,more:item.more,before:request.before?.[j],status:item.status,choices:item.choices,moreChoices:item.more_choices,generic:item.generic_record_present};
      if (!item.records?.length) entries.push({...base,message:labels[item.status]||'需要确认物品'});
      for(const row of item.records||[]) entries.push({...base,row});
    });
  }
  $('content').hidden=!entries.length || showingPair();
  $('heading').textContent=state.checklist?.length?'出门前找这 '+state.checklist.length+' 件东西':
    displayQuestion(state.question) || '查到的线索';
  $('count').textContent=entries.length+' 项';
  $('timeline').replaceChildren(...entries.map((e,i)=>{
    const b=button(undefined,()=>choose(i),'entry');
    b.append(node('small',e.item+'　'+(e.row?stamp(e.row)+'　'+source(e.row):'查询结果')),
      node('span',e.row?(e.row.detail||e.row.name||'缺少描述'):e.message));
    return b;
  }));
  choose(entries[previous]?previous:0);
  lock(state.busy || pending);
}
$('search').onsubmit=e=>{
  e.preventDefault();
  const q=$('q').value.trim();
  if (!q || !state) return;
  if (!offline()) return ask({question:q});
  if (/^(我)?刚才(拍照)?记(下)?的(那件|那个)(东西|物品)?(放在|在)哪(里|儿)?(了|呢)?[？?]?$/.test(q))
    return ask({items:['最近拍照记的物品']});
  const name=q.replace(/[？?。]+$/,'').replace(/^(帮我找一下|帮我找|我的)/,'').replace(/(放)?在哪(里|儿)?(了|呢)?$/,'');
  const compare=/(最近|上)两次$/.test(name);
  // Preserve spaces inside names such as Air Pods or work badge.
  const items=name.replace(/(最近|上)两次$/,'').split(/[、，,]+/).map(x=>x.trim()).filter(Boolean);
  ask({items,compare});
};
$('add').onclick=()=>{
  $('item').value=entries[selected]?.item || '耳机';$('place').value='';$('formError').textContent='';
  $('note').showModal();$('place').focus();
};
$('cancel').onclick=()=>$('note').close();
$('checklistEntry').onclick=()=>{
  $('checklistText').value=checklistDraft;
  $('checklistError').textContent='';
  $('checklistDialog').showModal();
};
$('checklistPreset').onchange=()=>{
  const text=checklistPresets[$('checklistPreset').value];
  if(text!==undefined) $('checklistText').value=checklistDraft=text;
};
$('checklistText').oninput=()=>{
  $('checklistPreset').value='custom';
  checklistDraft=$('checklistText').value;
};
$('cancelChecklist').onclick=()=>$('checklistDialog').close();
$('noteEntry').onclick=async()=>{
  if(!state.note.enabled && !await noteAction('/note-mode',{enabled:true})) return;
  $('modelNoteIntro').textContent='OpenClaw 先准备草稿。只有你确认后才会向'+state.note.target+'追加口述位置。';
  $('notePriorLabel').hidden=!state.note.correction;
  $('notePrior').replaceChildren(new Option('仅追加新位置',''));
  if(state.note.correction) entries.forEach(e=>{
    if(e.row) $('notePrior').append(new Option(e.item+' · '+stamp(e.row)+' · '+source(e.row),e.row.cursor));
  });
  $('noteItem').value=entries[selected]?.item||'';
  $('notePlace').value='';
  $('modelNoteError').textContent='';
  $('modelNoteDialog').showModal();
};
$('noteOff').onclick=()=>noteAction('/note-mode',{enabled:false});
$('closeModelNote').onclick=()=>$('modelNoteDialog').close();
$('modelNoteForm').onsubmit=e=>{
  e.preventDefault();
  ask({request_note:{item:$('noteItem').value.trim(),place:$('notePlace').value.trim(),prior:$('notePrior').value}});
};
$('checklistForm').onsubmit=e=>{
  e.preventDefault();
  checklistDraft=$('checklistText').value;
  const items=checklistDraft.split(/[\n、，,]+/).map(x=>x.trim()).filter(Boolean);
  ask({checklist:items});
};
$('save').onsubmit=e=>{e.preventDefault();ask({items:[$('item').value.trim()],place:$('place').value.trim(),compare:true});};
$('reset').onclick=()=>{if(confirm('清除本次演练新增的位置，恢复最初样例？')){$('q').value='';ask({reset:true});}};
$('close').onclick=()=>$('zoom').close();
$('showPoster').onclick=()=>{
  $('posterImage').src='/poster.jpg';
  $('posterDialog').showModal();
};
$('closePoster').onclick=()=>$('posterDialog').close();
$('posterDialog').onclose=()=>$('posterImage').removeAttribute('src');
$('closePair').onclick=()=>{
  clearComparison();
  $('reopenPair').hidden=!state.comparison;
  $('content').hidden=!entries.length;
  choose(selected,false);
  if(!$('reopenPair').hidden) $('reopenPair').focus({preventScroll:true});
};
$('reopenPair').onclick=()=>{pairSignature=''; renderComparison(); $('closePair').focus({preventScroll:true});};
$('zoom').onclose=()=>$('large').replaceChildren();
$('autoPhoto').onchange=()=>{
  choose(selected);
  if(!$('autoPhoto').checked && !$('comparison').hidden) {
    pairSignature='';
    renderComparison();
  }
};
window.addEventListener('pagehide',()=>{
  $('autoPhoto').checked=false;
  clearImage();
  clearComparison();
});
window.addEventListener('pageshow',event=>{if(event.persisted && state) {choose(selected); pairSignature=''; renderComparison();}});
async function poll(){
  try {
    if(!pending){
      const next=await api('/state');
      if(!pending && (!state || next.revision>=state.revision)) {
        const recovered=!connected;
        connected=true; render(next);
        if(recovered) {status(state.error || answerStatuses[state.answer_status] || ''); syncPhoto(); renderComparison();}
      }
    }
  } catch(e) {
    if(connected) {
      connected=false;
      if(live()) {choose(selected); clearComparison(); pairSignature='';}
    }
    status('本机会话不可用，请检查演示终端。');
  }
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,state?.busy?450:2200);
}
poll();
