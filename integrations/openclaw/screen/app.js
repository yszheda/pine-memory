'use strict';
const $ = id => document.getElementById(id);
const english = () => state?.lang === 'en';
const t = (zh,en) => english() ? en : zh;
const separator = () => t('、',', ');
const staticLabels = Array.from(document.querySelectorAll('[data-en]'), el=>[el,el.textContent]);
const ticket = location.hash.slice(1) || sessionStorage.getItem('pine');
if (ticket) sessionStorage.setItem('pine', ticket);
history.replaceState(null, '', '/');
let state, entries = [], selected = 0, pending = false, imageURL, photoRequest, generation = 0;
let attemptedPhoto = -1, evidenceSignature = '', pollTimer, connected = true;
let imagePointCleanup, pairSignature = '', pairGeneration = 0;
const pairRequests = new Set(), pairURLs = new Set(), pairPointCleanups = new Set();
const checklistPresets=()=>({
  demo:t('耳机\n工牌\n充电宝','earbuds\nbadge\npower bank'),
  work:t('钥匙\n工牌\n雨伞\n耳机','keys\nbadge\numbrella\nearbuds')
});
const checklistStatuses=()=>({
  photo:t('有照片线索','Photo'),
  spoken:t('仅口述','Spoken note'),
  ambiguous:t('需区分','Which one?'),
  missing:t('无记录','No record'),
  failed:t('查询失败','Search failed'),
  unchecked:t('尚未查询','Not checked')
});
let checklistDraft;
const labels=()=>({
  ambiguous:t("你指哪一件？",'Which one do you mean?'),
  not_found:t('没有匹配记录','No matching record'),
  no_earlier:t('没有更早记录','No earlier record'),
  anchor_missing:t('原记录已不可用','The starting record is no longer available'),
  unavailable:t('记录暂不可读','Records unavailable'),
  offline:t('相机未连接','Camera disconnected'),
  invalid_request:t('请核对物品名','Check the item name')
});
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
  if (!response.ok) throw Error((await response.json()).error || t('本机会话已关闭，请从演示入口重新打开。','This session has closed. Reopen it from the demo menu.'));
  return path==='/photo' ? response.blob() : response.json();
}
const offline = () => state?.mode==='offline';
const live = () => state?.mode==='live';
const showingPair = () => state?.comparison?.status==='found' && !$('comparison').hidden;
function source(row) {
  const kind=row.kind==='photo'?row.evidence:row.source;
  const label=kind==='auto_view'?t('自动识别','Auto-detected'):
    kind==='confirmed_view'?t('本人确认','User-confirmed'):'';
  const citation=row.kind==='photo'
    ? (label?label+' · ':'')+t('照片 #','Photo #')+row.photo_id
    : label || t('口述','Spoken note');
  return citation+(row.corrected?t(' · 已更正',' · Corrected'):'');
}
const stamp = r => r.time.slice(0,19).replace('T',' ');
function status(text) { $('notice').textContent = text; }
function lock(value) {
  for (const lang of ['zh','en']) $(lang).disabled=value || noteWorking || !!state?.note?.attempted;
  document.querySelectorAll('#search button,#examples button,#add,#reset,#checklistEntry,#noteEntry,#next button').forEach(b=>b.disabled=value);
}
function switchLanguage(lang) {
  if (!state || state.busy || pending || noteWorking || state.note?.attempted || lang===state.lang) return;
  if (state.note?.pending && !confirm(t('切换语言会取消未保存的草稿，继续吗？',
    'Switching languages discards this unsaved draft. Continue?'))) return;
  $('autoPhoto').checked=false;
  return ask({lang});
}
$('zh').onclick=()=>switchLanguage('zh');
$('en').onclick=()=>switchLanguage('en');
async function ask(data) {
  if (pending || state.busy) return;
  pending=true; lock(true); clearImage(); clearComparison(); pairSignature=evidenceSignature='';
  syncPhoto(); status(data.lang?t('正在切换语言…','Switching language…'):t('正在提交问题…','Sending your question…'));
  try {
    const next=await api('/ask',data);
    $('q').value='';
    if ($('note').open) $('note').close();
    if ($('checklistDialog').open) $('checklistDialog').close();
    if ($('modelNoteDialog').open) $('modelNoteDialog').close();
    render(next);
    if (offline() && data.before && entries.length) choose(entries.length-1);
  } catch(e) {
    status(e.message+t(' 如有旧记录，仍显示上次结果。',' Any results still visible belong to the previous search.'));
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
  // Language belongs to the server session. Another tab may have switched it.
  // Drop all old image handles, drafts and inputs before rendering the new turn.
  clearImage();
  clearComparison();
  pairSignature=evidenceSignature='';
  for(const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  for(const form of document.forms) form.reset();
  for(const id of ['detail','source','hint','notePrior','modelNoteIntro','formError','modelNoteError','checklistError']) {
    $(id).replaceChildren();
  }
  document.documentElement.lang=t('zh-CN','en');
  document.title=t('松果记忆 · 找东西','Pine Memory · Find an item');
  for(const [el,zh] of staticLabels) el.textContent=t(zh,el.dataset.en);
  for(const lang of ['zh','en']) $(lang).setAttribute('aria-pressed',String(lang===(state.lang||'zh')));
  $('q').setAttribute('aria-label',t('查询物品','Find an item'));
  $('progress').setAttribute('aria-label',t('OpenClaw 调用进度','OpenClaw progress'));
  $('photoOption').title=t('仅本次投屏。对比中的原图需逐张打开。',
    'For this session only. Open each comparison photo separately.');
  $('place').placeholder=t('例如，玄关的红色背包里','For example, in the red backpack by the door');
  checklistDraft=checklistPresets().demo;
  $('checklistPreset').value='demo';
  $('posterImage').hidden=english();
  $('englishJournal').hidden=!english();
  status('');
  $('trace').open=!offline();
  $('mode').textContent=offline()?t('离线演练 · 合成记录','Offline · Sample records'):live()?t('OpenClaw · 相机记录','OpenClaw · Camera records'):
    state.note?.target_kind==='scratch'?t('OpenClaw · 板端合成隔离库','OpenClaw · Camera sandbox'):t('OpenClaw · 合成记录','OpenClaw · Sample records');
  const privacy=live()
    ? t('原图默认隐藏。单张可自动显示，对比中的原图需逐张点开。',
        'Camera photos stay hidden by default. In comparisons, open each photo individually.')
    : t('示意图由 AI 生成。','Images are AI illustrations.');
  $('boundary').textContent=offline()
    ? t('本机 SQLite 查询。样例图片由 AI 生成，未调用 OpenClaw 或云端。关闭演示服务后清除本次改动。',
        'Offline demo using SQLite and AI illustrations. No OpenClaw or cloud calls. Changes disappear when the demo server stops.')
    : t('官方 OpenClaw 选择工具，ModelBest 处理问题和匹配文字。',
        'OpenClaw chooses tools. ModelBest processes your question and matching text. ')+privacy;
  $('add').hidden=$('reset').hidden=!offline();
  $('photoOption').hidden=!live();
  $('autoPhoto').checked=false;
  $('q').placeholder=offline()
    ? t('输入物品名，多件用顿号分开，如耳机、工牌','Try earbuds, badge')
    : t('问松果，例如耳机最近两次分别在哪里？','Where did I leave my earbuds?');
  const earbuds=t('耳机','earbuds');
  const example=(label,local,question)=>button(label,()=>ask(offline()?local:{question}));
  $('examples').replaceChildren(
    example(t('比较耳机的两次位置','Compare two earbud locations'),{items:[earbuds],compare:true},
      t('比较耳机最近两次记录，分别在哪里？','Where did I leave my earbuds the last two times? Compare both records.')),
    example(t('出门找耳机、工牌和雨伞','Find my earbuds, badge and umbrella'),
      {items:[earbuds,t('工牌','badge'),t('雨伞','umbrella')]},
      t('我要出门，帮我查耳机、工牌和雨伞分别在哪里。','I’m heading out. Where did I leave my earbuds, badge and umbrella?')),
    example(t('刚才拍照记的那件在哪？','What did I just save?'),{items:[t('最近拍照记的物品','recent photo item')]},
      t('我刚才拍照记的那件东西放在哪了？请告诉我是哪件、时间和照片编号。',
        'Where did I leave the item in my most recent saved photo? Include its name, time and photo number.')));
  if (!live()) $('examples').append(
    example(t('钥匙在哪？','Where are my keys?'),{items:[t('钥匙','keys')]},
      t('钥匙在哪？如果有不同的钥匙，请让我选。','Where are my keys? If there are several kinds, ask me which ones.')));
  if (!offline()) status(t('输入问题或点上面的示例。查询结果会逐条出现。','Ask a question or try an example above. Records appear as they arrive.'));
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
  const toggle=button(t('隐藏估计指向','Hide pointer'),()=>{
    visible=!visible;
    toggle.textContent=visible?t('隐藏估计指向','Hide pointer'):t('显示估计指向','Show pointer');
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
  b.textContent=t('正在取图…','Loading photo…'); syncPhoto();
  try {
    const blob=await api('/photo',{id:row.photo_id,turn},controller.signal);
    if(generation!==current || state.turn!==turn || controller.signal.aborted) return;
    imageURL=URL.createObjectURL(blob);
    picture(row,imageURL);
  } catch(err) {
    if(generation===current && !controller.signal.aborted) {
      b.textContent=t('重试取图','Retry photo');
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
  b.setAttribute('aria-label',t('放大','Enlarge ')+source(row));
  let img;
  if(url) {img=node('img');img.src=url;img.alt=row.detail;b.append(img);}
  $('visual').replaceChildren(b,node('span',url?t('相机原图','Camera photo'):t('AI 场景示意','AI illustration'),'badge'),node('span',t('放大 ↗','Enlarge ↗'),'expand'));
  if(url) {
    $('visual').append(button(t('隐藏原图','Hide photo'),()=>choose(selected,false),'hide-photo'));
    imagePointCleanup=pointOverlay(b,img,row,$('visual'));
  }
}
function recordHint(entry) {
  if(entry.row) {
    if(entry.row.evidence==='confirmed_view')
      return t('这是拍照时确认的位置，物品可能已移动。','You confirmed this location when the photo was taken. The item may have moved.');
    if(entry.row.kind==='photo')
      return t('照片描述可能有误，请核对画面。','Check the photo. Its description may be inaccurate.');
    return t('这是当时记录的位置。','This was the location at the time of the note.');
  }
  if(entry.status==='ambiguous') return entry.moreChoices
    ? t('这里只列出部分候选，也可以输入更具体的名字。','Only some matches are listed. Try a more specific name.')
    : t('选一个名字再查，避免把不同物品的位置混在一起。','Choose a name to look up the right item.');
  if(entry.status==='not_found')
    return t('试试更短的物品名。没有匹配记录也可能是描述里没有提到。',
      'Try a shorter name. The description may not mention the item.');
  return '';
}
function choose(i, automatic=true) {
  clearImage(); selected=i;
  if(!automatic) attemptedPhoto=generation;
  const e=entries[i], r=e?.row;
  $('next').replaceChildren();
  Array.from($('timeline').children).forEach((b,j)=>b.setAttribute('aria-pressed',String(j===i)));
  if (!e || showingPair()) return;
  $('source').textContent=r?stamp(r)+'　'+source(r):e.item;
  $('detail').textContent=r?(r.detail || r.name || t('只有名称，缺少位置描述','Name only. No location recorded.')):e.message;
  $('hint').textContent=recordHint(e);
  if (e.generic) $('hint').textContent+=t(' 另有只写了「'+e.item+'」的记录，无法确认属于哪一件。',' Another record says “'+e.item+'” without identifying which one.');
  if (live()) {
    const photo=r?.kind==='photo';
    const placeholder=node('div',undefined,'photo-placeholder');
    placeholder.append(node('strong',photo?t('原图已隐藏','Photo hidden'):r?t('只有文字线索','Text only'):t('暂无原图','No photo available')));
    placeholder.append(node('span',r?source(r)+'　'+stamp(r):e.message,'fine'));
    if(photo) {
      const b=button(t('查看这张','Show photo'),()=>loadPhoto(r,b),'primary');
      b.id='loadPhoto';
      placeholder.append(b);
    }
    $('visual').append(placeholder);
  } else if (r?.kind==='photo' && [41,42].includes(r.photo_id)) picture(r);
  if (r && e.more) {
    const prior=entries.findIndex(x=>x.item===e.item && x.before===r.cursor);
    $('next').append(button(t('上一次在哪？','Where was it before?'),()=>prior>=0?choose(prior):ask(offline()?
      {items:[e.item],before:r.cursor}:{question:t('查「'+e.item+'」在记录 '+r.cursor+' 之前的上一次位置。用该记录作为 before。','Find the previous record for '+e.item+' using '+r.cursor+' as before.')})));
  } else if (r) $('next').append(node('span',t('没有更早的匹配记录','No earlier matching record'),'fine'));
  const samePair=state.comparison?.status==='found' && state.comparison.item===e.item && state.comparison.anchor.cursor===r?.cursor;
  if (r && !samePair) $('next').append(button(t('对比上一次','Compare with previous'),()=>ask({compare_with:{item:e.item,cursor:r.cursor}})));
  for (const name of e.choices || []) {
    $('next').append(button(t('查 ','Find ')+name,()=>ask(offline()?{items:[name]}:{question:t('只查'+name+'的最后记录','Find the latest record for '+name+' only.')})));
  }
  lock(state.busy || pending);
  syncPhoto();
}
function displayQuestion(q) {
  const previous=q.match(/^Find the previous record for (.+) (?:using (photo|placement):(\d+) as before\.|before (photo|placement):(\d+)\. Pass that cursor in before\.)$/);
  if(previous) {
    const [,name,a,id,b,otherId]=previous;
    return name+' · Before '+((a||b)==='photo'?'photo':'location note')+' #'+(id||otherId);
  }
  return q.replace(/^查「(.+)」在记录 (photo|placement):(\d+) 之前的上一次位置。用该记录作为 before。$/,
    (_,name,kind,id)=>name+' · '+(kind==='photo'?t('照片','Photo'):t('位置记录','Location note'))+' #'+id+t(' 之前',' · earlier'));
}
const phases=()=>({
  received:t('已收到问题','Question received'),
  processing:t('等待 OpenClaw 选择工具','OpenClaw is choosing a tool'),
  lookup:t('正在查找记录','Searching records'),
  returned:t('工具已返回证据','Records received'),
  answering:t('OpenClaw 正在整理回答','OpenClaw is preparing an answer'),
  done:t('本轮查询完成','Search complete'),
  note_pending:t('补记草稿待确认','Review the draft'),
  note_saved:t('补记已写入','Note saved'),
  note_cancelled:t('已停止补记','Note cancelled'),
  note_expired:t('本轮补记已过期','Draft expired'),
  note_uncertain:t('补记写入待核实','Check whether the note was saved'),
  no_tool:t('本轮未调用查找工具','No search tool was called'),
  failed:t('本轮未完成','Search incomplete'),
  timeout:t('本轮查询超时','Search timed out')
});
const answerStatuses=()=>({
  no_evidence:t('请查看证据卡中的查询结果。','Check the records below.'),
  unavailable:t('工具证据可继续查看，本轮回答暂未展示。','The answer is unavailable. You can still review the records.'),
  unsupported:t('有些说法无法从本轮记录核对，请以证据卡为准。','Some claims could not be verified. Please check the records.')
});
const evidenceNames={confirmed_view:'本人确认',auto_view:'自动识别',photo_mention:'照片提及',
  spoken:'口述',manual:'手动拍照'};
function displayAnswer(text) {
  // The English server already labels sources. Preserve ordinary words such as
  // "spoken note" and "manual" in the owner's evidence.
  const clean=text.replace(/\*\*([^*\n]+)\*\*/g,'$1').replace(/\n{2,}/g,'\n');
  if(english()) return clean;
  return clean.replace(/(?:照片|图片)(?:编号|号)\s*[:：]?\s*(?:照片\s*)?(?:photo\s*:\s*|[#＃]\s*)(\d+)/gi,'照片 #$1')
    .replace(/(?<![a-z0-9_])photo\s*:\s*(\d+)/gi,'照片 #$1')
    .replace(/(?<![a-z0-9_])(confirmed_view|auto_view|photo_mention|spoken|manual)(?![a-z0-9_])/g,
      name=>evidenceNames[name]);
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
  caption.append(node('h3',title),node('p',row?(row.detail||row.name||t('没有位置描述','No location recorded')):message));
  if(row) caption.append(node('p',stamp(row)+'　'+source(row),'fine'));
  card.append(frame,caption);
  if(row?.kind==='photo' && live()) {
    const hidden=node('div',undefined,'photo-placeholder');
    hidden.append(node('strong',t('原图已隐藏','Photo hidden')),node('span',source(row)+'　'+stamp(row),'fine'));
    const view=button(t('查看这张','Show photo'),async()=>{
      const current=pairGeneration, turn=state.turn, controller=new AbortController();
      pairRequests.add(controller);
      view.disabled=true; view.textContent=t('正在取图…','Loading photo…');
      try {
        const blob=await api('/photo',{id:row.photo_id,turn},controller.signal);
        if(current!==pairGeneration || turn!==state.turn || controller.signal.aborted) return;
        const url=URL.createObjectURL(blob);
        pairURLs.add(url);
        const display=node('div',undefined,'actual'), img=node('img');
        img.src=url; img.alt=row.detail; display.append(img);
        frame.replaceChildren(display);
        frame.append(node('span',t('相机原图','Camera photo'),'badge'));
        const clean=pointOverlay(display,img,row,frame);
        if(clean) pairPointCleanups.add(clean);
      } catch(err) {
        if(current===pairGeneration && !controller.signal.aborted) {
          status(err.message); view.disabled=false; view.textContent=t('重试取图','Retry photo');
        }
      } finally {pairRequests.delete(controller);}
    },'primary');
    view.disabled=state.busy;
    hidden.append(view); frame.append(hidden);
  } else if (row?.kind==='photo' && [41,42].includes(row.photo_id)) {
    frame.append(node('div',undefined,'scene'+(row.photo_id===42?' latest':'')),
      node('span',t('AI 场景示意','AI illustration'),'badge'));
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
  $('pairTitle').textContent=t('对比'+data.item+'的两次记录','Two records for '+data.item);
  const message=data.status==='searching'?t('正在用这条记录的游标往前查…','Looking back from this record…'):
    data.status==='no_earlier'?t('没有更早记录。','No earlier record.'):labels()[data.status]||t('本轮没有返回可对比的旧记录。','No earlier record was returned for comparison.');
  $('pairCards').append(pairCard(data.automatic?t('最近一次','Most recent'):t('所选记录','Selected record'),data.anchor,''),
    pairCard(data.automatic?t('再上一次','Previous'):t('更早一次','Earlier record'),data.earlier,message));
  if(showingPair()) {
    clearImage();
    $('next').replaceChildren();
    $('content').hidden=true;
  }
}
function renderTrace() {
  $('steps').replaceChildren();
  for(const {request,result,started,finished} of state.calls) {
    const names=Array.isArray(request.items)?request.items.join(separator()):'';
    const anchors=(request.before||[]).filter(x=>/^(photo|placement):\d+$/.test(x))
      .map(x=>x.replace('photo:',t('照片 #','Photo #')).replace('placement:',t('位置记录 #','Location note #')));
    const action=anchors.length?t('从 '+anchors.join(separator())+' 往前找','Look back from '+anchors.join(separator())):t('查最近记录','Find the latest record');
    const step=node('li',action+' · '+names);
    if(!offline()) {
      step.prepend('pine_recall　');
      const count=(result?.results||[]).reduce((n,item)=>n+(item.records?.length||0),0);
      const info=!result?(state.busy?t('等待工具返回','Waiting for the tool'):t('工具未返回','No tool result')):
        result.status==='ok'?t('返回 '+count+' 条记录',count+' record'+(count===1?'':'s')):labels()[result.status]||t('查询未完成','Search incomplete');
      step.append(node('span',' · '+info+(finished===undefined?'':' · '+(finished-started).toFixed(1)+t(' 秒',' s'))));
      step.append(node('code','items '+JSON.stringify(request.items||[])+'　before '+JSON.stringify(request.before||[])));
    }
    $('steps').append(step);
  }
  $('trace').hidden=!state.calls.length;
  $('traceTitle').textContent=(offline()?t('本机查询','Local searches'):t('OpenClaw 工具调用','OpenClaw tool calls'))+t(' '+state.calls.length+' 次',' · '+state.calls.length);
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
    item.append(name,node('span',checklistStatuses()[row.status]||checklistStatuses().unchecked,
      'check-status '+row.status));
    return item;
  }));
}
let noteWorking=false;
async function noteAction(path,data) {
  if(noteWorking) return false;
  noteWorking=true;
  lock(state.busy || pending);
  renderNote();
  try {
    const updated=await api(path,data);
    if(updated.revision<state.revision) return false;
    render(updated);
    return true;
  }
  catch(error) {status(error.message);return false;}
  finally {noteWorking=false; renderNote(); lock(state.busy || pending);}
}
function renderNote() {
  const note=state.note||{};
  $('noteEntry').hidden=!note.available;
  $('noteEntry').textContent=note.enabled?t('补记位置','Add a note'):note.target_kind==='live'?t('允许设备口述追加','Enable camera notes'):t('开启补记演练','Try adding a note');
  $('noteOff').hidden=!note.enabled;
  $('noteOff').disabled=noteWorking;
  $('noteProposal').hidden=!note.pending&&!note.notice&&!note.warning;
  $('noteDetails').replaceChildren();
  if(note.notice) $('noteDetails').append(node('p',note.notice));
  else if(note.warning) $('noteDetails').append(node('p',note.warning));
  if(note.receipt) {
    const receipt=note.receipt;
    const number=receipt.cursor.replace('placement:',t('位置记录 #','Location note #'));
    $('noteDetails').append(node('p',receipt.item+' · '+receipt.place+' · '+note.target+' · '+number+t(' · 口述',' · Spoken note'),'fine'),
      button(t('查回这条补记','Verify saved note'),()=>noteAction('/note-check',{token:receipt.token})));
  }
  if(note.pending) {
    const {item,place,prior,token}=note.pending;
    $('noteDetails').append(node('p',note.attempted?t('设备写入结果待核实','Camera write needs verification'):t('pine_note_memory · 仅生成草稿，尚未写入','pine_note_memory · Draft only. Nothing saved yet.'),'fine'),
      node('p',item+' · '+place),
      node('p',t('写入目标 · ','Save to · ')+note.target,'fine'),
      node('p',prior?t('追加为口述位置，旧记录保留 · ','Add a spoken correction and keep the original · ')+stamp(prior)+' · '+prior.detail:t('待确认的口述位置','Spoken location awaiting confirmation'),'fine'));
    const choices=node('div',undefined,'actions');
    const yes=button(note.attempted?t('用同一确认号重试','Retry with the same confirmation ID'):t('确认补记','Confirm and save'),()=>noteAction('/note-confirm',{token}),
      note.attempted?'':'primary');
    const no=button(note.attempted?t('停止重试','Stop retrying'):t('取消补记','Cancel note'),()=>noteAction('/note-cancel',{token}));
    yes.disabled=no.disabled=state.busy||noteWorking;
    choices.append(yes,no);
    if(note.attempted) {
      const check=button(t('先查这次写入','Check this write first'),()=>noteAction('/note-check',{token}),'primary');
      check.disabled=noteWorking;
      choices.prepend(check);
    }
    $('noteDetails').append(choices);
  }
}
function render(next) {
  // A second tab can switch away and back between polls. Reset photo consent
  // even when the final language looks unchanged.
  const languageChanged=!state || next.lang!==state.lang || next.language_epoch!==state.language_epoch;
  const newTurn=languageChanged || next.turn!==state.turn;
  const changed=newTurn || next.revision!==state.revision;
  state=next;
  if(languageChanged) setup();
  $('progress').hidden=offline() || !state.question;
  if(!offline() && state.question) {
    const phase=phases()[state.stage] || '';
    if($('phase').textContent!==phase) $('phase').textContent=phase;
    $('elapsed').textContent=state.seconds.toFixed(1)+t(' 秒',' s');
  }
  if(!changed) return;
  const paired=state.comparison?.status==='found' && state.answer_status==='unsupported';
  if(!state.busy && state.question) status(state.error || (paired?t('已列出两次记录，请按时间和来源核对。','Compare the times and sources of these two records.'):
    answerStatuses()[state.answer_status]) || '');
  else if(state.busy) status('');
  $('answer').hidden=offline() || !state.answer;
  $('answerText').textContent=displayAnswer(state.answer || '');
  const toolClarification=state.answer_status==='tool_clarification';
  $('answerTitle').textContent=toolClarification?t('工具澄清','Tool clarification'):t('OpenClaw 建议','OpenClaw answer');
  $('answerSource').textContent=toolClarification?t('来自 pine_recall 的查询结果。','From pine_recall search results.'):t('依据本轮历史线索整理，请核对证据卡。','Based on historical records. Check the evidence cards.');
  if(state.answer_status==='tool_summary') {
    $('answerTitle').textContent=t('工具记录','From pine_recall');
    $('answerSource').textContent=t('模型回答无法核对，已改为展示工具记录。',
      'Model wording could not be verified. Showing tool records.');
  }
  renderTrace();
  renderComparison();
  renderChecklist();
  renderNote();
  $('modelActivity').textContent=state.model_received?t('本轮已收到 ModelBest 的 MiniCPM5 响应。','ModelBest returned a MiniCPM5 response for this request.'):
    offline()?t('本轮使用本机演练数据。','This request used local sample data.'):t('本轮尚无模型响应记录。','No model response recorded for this request yet.');
  const completed=state.calls.filter(call=>call.result);
  const signature=JSON.stringify(completed);
  if(!newTurn && signature===evidenceSignature) {
    lock(state.busy || pending); syncPhoto(); return;
  }
  evidenceSignature=signature;
  const previous=newTurn?0:selected;
  entries=[];
  for(const {request,result} of completed) {
    const names=Array.isArray(request.items)?request.items.join(separator()):'';
    if(result.status!=='ok') entries.push({item:names,message:labels()[result.status]||t('查询未完成','Search incomplete')});
    (result.results||[]).forEach((item,j)=>{
      const base={item:item.item,more:item.more,before:request.before?.[j],status:item.status,choices:item.choices,moreChoices:item.more_choices,generic:item.generic_record_present};
      if (!item.records?.length) entries.push({...base,message:labels()[item.status]||t('需要确认物品','Item needs clarification')});
      for(const row of item.records||[]) entries.push({...base,row});
    });
  }
  $('content').hidden=!entries.length || showingPair();
  $('heading').textContent=state.checklist?.length?t('出门前找这 '+state.checklist.length+' 件东西','Packing list · '+state.checklist.length):
    displayQuestion(state.question) || t('查到的线索','Matching records');
  $('count').textContent=entries.length+t(' 项',' total');
  $('timeline').replaceChildren(...entries.map((e,i)=>{
    const b=button(undefined,()=>choose(i),'entry');
    b.append(node('small',e.item+'　'+(e.row?stamp(e.row)+'　'+source(e.row):t('查询结果','Search result'))),
      node('span',e.row?(e.row.detail||e.row.name||t('缺少描述','No description')):e.message));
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
  if (/^what did i just save\??$/i.test(q)) return ask({items:['recent photo item']});
  if (/^(我)?刚才(拍照)?记(下)?的(那件|那个)(东西|物品)?(放在|在)哪(里|儿)?(了|呢)?[？?]?$/.test(q))
    return ask({items:[t('最近拍照记的物品','recent photo item')]});
  const name=q.replace(/[？?。]+$/,'').replace(/^(帮我找一下|帮我找|我的)/,'').replace(/(放)?在哪(里|儿)?(了|呢)?$/,'');
  const compare=/(最近|上)两次$|^compare\s|\s(?:the )?last (?:two|2) times$/i.test(name);
  // Preserve spaces inside names such as Air Pods or work badge.
  const items=name.replace(/(最近|上)两次$|\s(?:the )?last (?:two|2) times$/i,'')
    .replace(/^(?:where (?:are|is|were|was|did i leave)|find|compare)\s+(?:my\s+)?/i,'')
    .split(/[、，,]+/).map(x=>x.trim()).filter(Boolean);
  ask({items,compare});
};
$('add').onclick=()=>{
  $('item').value=entries[selected]?.item || t('耳机','earbuds');$('place').value='';$('formError').textContent='';
  $('note').showModal();$('place').focus();
};
$('cancel').onclick=()=>$('note').close();
$('checklistEntry').onclick=()=>{
  $('checklistText').value=checklistDraft;
  $('checklistError').textContent='';
  $('checklistDialog').showModal();
};
$('checklistPreset').onchange=()=>{
  const text=checklistPresets()[$('checklistPreset').value];
  if(text!==undefined) $('checklistText').value=checklistDraft=text;
};
$('checklistText').oninput=()=>{
  $('checklistPreset').value='custom';
  checklistDraft=$('checklistText').value;
};
$('cancelChecklist').onclick=()=>$('checklistDialog').close();
$('noteEntry').onclick=async()=>{
  if(!state.note.enabled && !await noteAction('/note-mode',{enabled:true})) return;
  $('modelNoteIntro').textContent=t('OpenClaw 先准备草稿。只有你确认后才会向'+state.note.target+'追加口述位置。','OpenClaw drafts a note. Only your confirmation adds it to '+state.note.target+'.');
  $('notePriorLabel').hidden=!state.note.correction;
  $('notePrior').replaceChildren(new Option(t('仅追加新位置','Add a new location only'),''));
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
$('reset').onclick=()=>{if(confirm(t('清除本次演练新增的位置，恢复最初样例？','Remove locations added in this demo and restore the original samples?'))){$('q').value='';ask({reset:true});}};
$('close').onclick=()=>$('zoom').close();
$('showPoster').onclick=()=>{
  if(!english()) $('posterImage').src='/poster.jpg';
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
        if(recovered) {status(state.error || answerStatuses()[state.answer_status] || ''); syncPhoto(); renderComparison();}
      }
    }
  } catch(e) {
    if(connected) {
      connected=false;
      if(live()) {choose(selected); clearComparison(); pairSignature='';}
    }
    status(t('本机会话不可用，请检查演示终端。','Local session unavailable. Check the demo terminal.'));
  }
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,state?.busy?450:2200);
}
poll();
