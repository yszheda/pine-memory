// Optional end-to-end regression. Run with Node, Playwright and Chrome on a Mac.
// Uses disposable SQLite and scripted responses. No model or camera is used.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const path = require('node:path');

function start(args) {
  return spawn('python3', args, {
    cwd: __dirname, env: {...process.env, BROWSER:'/usr/bin/true'},
    stdio:['ignore', 'pipe', 'inherit']
  });
}
function address(server) {
  return new Promise((resolve,reject)=>{
    let output='';
    server.stdout.on('data',chunk=>{
      output+=chunk;
      const match=output.match(/http:\/\/127\.0\.0\.1:\d+\/#[\w-]+/);
      if(match) resolve(match[0]);
    });
    server.once('error',reject);
    server.once('exit',()=>reject(Error('Demo stopped before opening')));
  });
}
async function stop(server) {
  if(server.exitCode===null && server.pid) {
    const stopped=once(server,'exit');
    server.kill('SIGINT');
    await stopped;
  }
}
async function check() {
  const server = start(['showcase.py']);
  let browser;
  try {
    const url = await address(server);
    browser=await chromium.launch({channel:'chrome',headless:true});
    const page=await browser.newPage({viewport:{width:1366,height:768}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(url);
    const click=text=>page.getByText(text,{exact:true}).click();
    const shows=text=>page.locator('#detail').filter({hasText:text}).waitFor();
    const search=async text=>{
      await page.fill('#q',text);
      await page.locator('#search button').click();
    };
    await shows('黄色杯子');
    await click('比较耳机的两次位置');
    await page.locator('#pairCards').filter({hasText:'蓝色笔记本'}).waitFor();
    assert(await page.locator('#content').isHidden());
    await click('收起对比');
    await shows('黄色杯子');
    await click('刚才拍照记的那件在哪？');
    await page.locator('#source').filter({hasText:'本人确认 · 照片 #42'}).waitFor();
    await page.getByRole('button',{name:'对比上一次'}).click();
    await page.locator('#pairCards').filter({hasText:'蓝色笔记本'}).waitFor();
    await click('收起对比');
    await shows('蓝色笔记本');
    await page.locator('#visual button').click();
    await page.locator('#close').click();
    await click('出门找耳机、工牌和雨伞');
    await page.locator('.entry').filter({hasText:'雨伞'}).click();
    await shows('没有匹配');
    await click('钥匙在哪？');
    await click('查 车钥匙');
    await shows('外套右口袋');
    await page.locator('#add').click();
    await page.fill('#place','红色背包');
    await click('记住并查找');
    await shows('红色背包');
    await click('上一次在哪？');
    await shows('外套右口袋');
    page.on('dialog',d=>d.accept());
    await click('重置样例');
    await shows('黄色杯子');
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await search('work badge');
    await shows('通勤包外袋');
    await search('我的 Air Pods 在哪里？');
    await shows('黄色杯子');
    await click('上一次在哪？');
    await shows('蓝色笔记本');
    await page.getByRole('button',{name:'出门清单'}).click();
    await page.selectOption('#checklistPreset','work');
    await page.fill('#checklistText','钥匙\n工牌\n工作证\n雨伞\n耳机');
    await click('查清单');
    await page.locator('#checklistResult').waitFor();
    assert.equal(await page.locator('#checklistItems li').count(),4);
    for(const status of ['有照片线索','仅口述','需区分','无记录'])
      assert.match(await page.locator('#checklistItems').innerText(),new RegExp(status));
    await page.locator('#checklistItems').getByRole('button',{name:'工牌'}).click();
    await shows('通勤包外袋');
    assert.match(await page.locator('#heading').innerText(),/出门前找这 4 件东西/);
    await page.getByRole('button',{name:'出门清单'}).click();
    await page.fill('#checklistText','一样\n两样\n三样\n四样\n五样\n六样\n七样');
    await click('查清单');
    await page.locator('#checklistError').filter({hasText:'最多查六件'}).waitFor();
    await page.locator('#cancelChecklist').click();
    await page.locator('#challenge summary').click();
    await page.getByRole('button',{name:'看回忆手账样例'}).click();
    await page.waitForFunction(()=>document.querySelector('#posterImage').naturalWidth>0);
    if(process.env.PINE_SCREEN_ARTIFACTS) await page.screenshot({
      path:path.join(process.env.PINE_SCREEN_ARTIFACTS,'stage-e-poster-sample.png'),fullPage:true
    });
    await page.getByRole('button',{name:'关闭手账'}).click();
    await page.locator('#modelGuide summary').click();
    assert.match(await page.locator('#modelActivity').innerText(),/本机演练数据/);
    assert.deepEqual(errors,[]);
    console.log('Offline projection passed');
    await verifyProjection(browser);
  } finally {
    if(browser) await browser.close();
    await stop(server);
  }
}

async function verifyProjection(browser) {
  const server=start(['-c', String.raw`
from pathlib import Path
import json, subprocess, tempfile, time
from types import SimpleNamespace
import run
from showcase import Showcase, serve

with tempfile.TemporaryDirectory() as folder:
    db = Path(folder) / "fixture.sqlite"
    run.fixture(db)
    def ask(question, turn):
        screen.model_started(turn)
        time.sleep(.8)
        if question == "跳过工具":
            return SimpleNamespace(returncode=0, stdout=b"{}")
        items = ["雨伞"] if question == "未匹配" else ["耳机"]
        mixed = question in ("我要出门，帮我查耳机、工牌和雨伞分别在哪里。", "混合提醒", "混合错误引用",
                             "混合时间来源", "混合普通照片", "混合错误时间")
        if mixed:
            items = ["耳机", "工牌", "雨伞"]
        request = {"items": items}
        if question == "混合普通照片":
            request["before"] = ["photo:42", "", ""]
        anchor_query = "在记录 photo:42 之前" in question
        if anchor_query:
            request["before"] = ["photo:42"]
        first = screen.start_lookup(turn, request)
        time.sleep(.7)
        answer = run.lookup(request, db, None)
        screen.complete_lookup(turn, first, answer)
        if question == "超时":
            raise subprocess.TimeoutExpired("demo", 1)
        if question == "比较耳机":
            before = answer["results"][0]["records"][0]["cursor"]
            request = {"items": items, "before": [before]}
            second = screen.start_lookup(turn, request)
            time.sleep(.7)
            screen.complete_lookup(turn, second, run.lookup(request, db, None))
        screen.model_started(turn)
        time.sleep(.7)
        text = "请看照片 #99。" if question == "错误引用" else "**最后记录**在黄色杯子旁（photo:42，confirmed_view）。"
        if anchor_query:
            text = "上一次记录在蓝色笔记本上（photo:41）。"
        if mixed:
            text = "耳机：照片 #42 在黄色杯子旁。工牌：口述在通勤包外袋。雨伞：没有查到雨伞的记录。"
            if question == "混合提醒":
                text = "耳机在照片 #42 黄色杯子旁，工牌口述在通勤包外袋。没有查到雨伞的记录，出门前记得看一眼雨伞。"
            if question == "混合错误引用":
                text += "雨伞也在照片 #42 里。"
            if question in ("混合时间来源", "混合错误时间"):
                text = ("耳机（2026-12-04 09:21:52，照片 #42，本人确认）：黄色杯子旁。"
                        "工牌（2026-12-04 09:18:00，口述）：通勤包外袋。雨伞：没有查到雨伞的记录。"
                        "以上均为历史记录，物品可能已移动。")
                if question == "混合错误时间":
                    text = text.replace("09:21:52", "09:18:00")
            if question == "混合普通照片":
                text = ("耳机（2026-12-04 09:21:10，照片 #41，照片描述）：蓝色笔记本上。"
                        "工牌：口述在通勤包外袋。雨伞：暂无记录。")
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            "meta": {"finalAssistantVisibleText": text, "finalAssistantRawText": "SECRET_LOG",
                     "terminalReply": {"disposition": "visible", "text": text},
                     "completion": {"finishReason": "stop"}, "replayInvalid": True}
        }).encode())
    def photo(_):
        time.sleep(.8)
        return Path("../../examples/pointing/item.jpg").read_bytes()
    screen = Showcase("live", ask=ask, photo=photo)
    serve(screen)
`]);
  let page;
  try {
    const url=await address(server);
    page=await browser.newPage({viewport:{width:1366,height:768}});
    page.setDefaultTimeout(12000);
    const errors=[], photos=[], asks=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{
      if(r.url().endsWith('/photo')) photos.push(r.postDataJSON());
      if(r.url().endsWith('/ask')) asks.push(r.postDataJSON());
    });
    await page.goto(url);
    const is=(selector,text)=>page.locator(selector).filter({hasText:text});
    const search=async text=>{
      await page.fill('#q',text);
      await page.locator('#search button').click();
    };
    await page.locator('#mode').filter({hasText:'相机记录'}).waitFor();
    assert.equal(await page.locator('#autoPhoto').isChecked(),false);
    assert(await page.locator('#answer').isHidden());
    await search('比较耳机');
    await is('#phase','OpenClaw 选择工具').waitFor();
    await is('#steps li','等待工具返回').first().waitFor();
    await is('#traceTitle','2 次').waitFor();
    await is('#phase','正在整理回答').waitFor();
    await is('#answerText','照片 #42').waitFor();
    assert.match(await page.locator('#answerText').innerText(), /本人确认/);
    assert(!await page.locator('#answerText').innerText().then(t=>t.includes('**')));
    const pair=page.locator('#pairCards');
    await is('#pairCards','蓝色笔记本').waitFor();
    assert.equal(await pair.locator('.photo-placeholder').count(),2);
    assert.deepEqual(await pair.locator('h3').allTextContents(),['最近一次','再上一次']);
    assert.match(await pair.locator('.pair-card').first().innerText(),/照片 #42.*黄色杯子/s);
    assert.match(await pair.locator('.pair-card').nth(1).innerText(),/照片 #41.*蓝色笔记本/s);
    const [left,right]=await Promise.all([pair.locator('.pair-card').first().boundingBox(),pair.locator('.pair-card').nth(1).boundingBox()]);
    assert(left.x<right.x && left.y===right.y);
    assert(Math.max(left.y+left.height,right.y+right.height)<=768);
    assert(await page.locator('#content').isHidden());
    assert.equal(await page.getByRole('button',{name:'对比上一次',exact:true}).count(),0);
    assert.equal(await page.locator('#steps li').count(),2);
    assert.match(await page.locator('#steps li').nth(1).innerText(), /before \["photo:42"\]/);
    assert.equal(photos.length,0);
    assert.equal(asks.length,1);
    assert(!await page.getByText('SECRET_LOG').count());
    if(process.env.PINE_SCREEN_ARTIFACTS) await page.screenshot({
      path:path.join(process.env.PINE_SCREEN_ARTIFACTS,'b1-same-turn-default-1366x768.png')
    });
    await page.getByRole('button',{name:'收起对比'}).click();
    await is('#visual','原图已隐藏').waitFor();
    assert.equal(await page.locator('.entry').count(),2);
    assert.equal(await page.getByRole('button',{name:'对比上一次',exact:true}).count(),0);
    await page.getByRole('button',{name:'重新打开对比'}).click();
    assert.equal(await pair.locator('.photo-placeholder').count(),2);
    assert.equal(asks.length,1);
    assert.equal(photos.length,0);
    await search('单件耳机');
    await is('#visual','原图已隐藏').waitFor();
    assert(await page.locator('#comparison').isHidden());
    assert(await page.locator('#reopenPair').isHidden());
    assert.equal(await page.locator('.entry').count(),1);
    assert.equal(photos.length,0);
    if(process.env.PINE_SCREEN_ARTIFACTS) await page.screenshot({
      path:path.join(process.env.PINE_SCREEN_ARTIFACTS,'menu-8-privacy-fixture.png'),fullPage:true
    });
    await page.getByRole('button',{name:'查看这张'}).click();
    await page.locator('#visual img').waitFor();
    assert.equal(photos[0].id,42);
    await page.locator('#visual .point-mark').waitFor();
    await page.getByRole('button',{name:'隐藏估计指向'}).click();
    await page.locator('#visual .point-mark').waitFor({state:'hidden'});
    await page.getByRole('button',{name:'隐藏原图'}).click();
    await is('#visual','原图已隐藏').waitFor();
    await page.locator('#autoPhoto').check();
    await page.locator('#visual img').waitFor();
    await page.locator('#autoPhoto').uncheck();
    await is('#visual','原图已隐藏').waitFor();
    await page.locator('#autoPhoto').check();
    await page.locator('#autoPhoto').uncheck();
    await page.getByRole('button',{name:'查看这张'}).click();
    await search('未匹配');
    assert.equal(await page.locator('#visual img').count(),0);
    await is('#answerTitle','工具澄清').waitFor();
    await is('#answerText','没有查到雨伞的记录').waitFor();
    await is('#visual','暂无原图').waitFor();
    assert.equal(await page.locator('#visual img').count(),0);
    await page.getByRole('button',{name:'出门找耳机、工牌和雨伞'}).click();
    await is('#answerTitle','OpenClaw 建议').waitFor();
    await is('#answerText','口述在通勤包外袋').waitFor();
    assert.match(await page.locator('#answerText').innerText(),/照片 #42.*没有查到雨伞的记录/s);
    await search('混合提醒');
    await is('#answerText','出门前记得看一眼雨伞').waitFor();
    assert.match(await page.locator('#answerText').innerText(),/照片 #42.*通勤包外袋.*没有查到雨伞的记录/s);
    const photoCount=photos.length;
    await search('混合时间来源');
    await is('#answerText','物品可能已移动').waitFor();
    assert.match(await page.locator('#answerText').innerText(),/09:21:52.*#42.*本人确认.*09:18:00.*口述.*雨伞/s);
    await search('混合普通照片');
    await is('#answerText','蓝色笔记本上').waitFor();
    assert.match(await page.locator('#answerText').innerText(),/#41.*照片描述.*口述.*暂无记录/s);
    await search('混合错误时间');
    await is('#notice','以证据卡为准').waitFor();
    assert(await page.locator('#answer').isHidden());
    assert.equal(await page.locator('.entry').count(),3);
    assert.equal(photos.length,photoCount);
    await search('混合错误引用');
    await is('#notice','以证据卡为准').waitFor();
    assert(await page.locator('#answer').isHidden());
    assert.equal(await page.locator('.entry').count(),3);
    for(const [name,detail] of [['耳机','黄色杯子'],['工牌','通勤包外袋'],['雨伞','没有匹配']]) {
      await is('.entry',name).click();
      await is('#detail',detail).waitFor();
    }
    await search('错误引用');
    await is('#notice','以证据卡为准').waitFor();
    assert(await page.locator('#answer').isHidden());
    await search('超时');
    await is('#phase','查询超时').waitFor();
    await is('#detail','黄色杯子').waitFor();
    await search('跳过工具');
    await is('#notice','没有调用').waitFor();
    assert(await page.locator('#content').isHidden());
    await search('再试一次');
    await is('#answerText','照片 #42').waitFor();
    await page.getByRole('button',{name:'对比上一次'}).click();
    await is('#pairCards','蓝色笔记本').waitFor();
    await is('#steps li','before ["photo:42"]').waitFor();
    assert.equal(await pair.locator('.photo-placeholder').count(),2);
    assert.deepEqual(await pair.locator('h3').allTextContents(),['所选记录','更早一次']);
    const requestCount=photos.length;
    await pair.getByRole('button',{name:'查看这张'}).first().click();
    await pair.locator('img').first().waitFor();
    await pair.getByRole('button',{name:'查看这张'}).click();
    await pair.locator('img').nth(1).waitFor();
    assert.deepEqual(photos.slice(requestCount).map(p=>p.id),[42,41]);
    const coordinates=await pair.locator('.point-mark').evaluate(mark=>{
      const image=mark.previousElementSibling;
      const x=parseFloat(mark.style.left), y=parseFloat(mark.style.top);
      const k=Math.min(image.clientWidth/image.naturalWidth,image.clientHeight/image.naturalHeight);
      return [x-(image.clientWidth-image.naturalWidth*k)/2,y-(image.clientHeight-image.naturalHeight*k)/2,
        160/640*image.naturalWidth*k,244/480*image.naturalHeight*k];
    });
    assert(Math.abs(coordinates[0]-coordinates[2])<1 && Math.abs(coordinates[1]-coordinates[3])<1);
    assert.equal(await pair.locator('.point-mark').count(),1);
    if(process.env.PINE_SCREEN_ARTIFACTS) await page.screenshot({
      path:path.join(process.env.PINE_SCREEN_ARTIFACTS,'menu-8-pair-fixture.png'),fullPage:true
    });
    await page.setViewportSize({width:390,height:844});
    const [top,bottom]=await pair.locator('.pair-card').all();
    assert((await bottom.boundingBox()).y>(await top.boundingBox()).y);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.setViewportSize({width:1366,height:900});
    await page.locator('#autoPhoto').check();
    await page.locator('#autoPhoto').uncheck();
    assert.equal(await pair.locator('img').count(),0);
    await page.getByRole('button',{name:'收起对比'}).click();
    assert.equal(await pair.locator('img').count(),0);
    await page.getByRole('button',{name:'重新打开对比'}).click();
    assert.equal(await pair.locator('.photo-placeholder').count(),2);
    await page.getByRole('button',{name:'收起对比'}).click();
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.locator('#autoPhoto').check();
    await page.locator('#visual img').waitFor();
    await page.reload();
    await is('#pairCards','蓝色笔记本').waitFor();
    assert.equal(await pair.locator('.photo-placeholder').count(),2);
    await page.getByRole('button',{name:'收起对比'}).click();
    await is('#visual','原图已隐藏').waitFor();
    assert.equal(await page.locator('#autoPhoto').isChecked(),false);
    assert.deepEqual(errors,[]);
    console.log('Online projection fixture passed');
  } finally {
    if(page) await page.close();
    await stop(server);
  }
}
check().catch(e=>{console.error(e);process.exitCode=1});
