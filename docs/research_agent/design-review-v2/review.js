
const base='../../../paperreader/themes/naruto/';
const shapes={
lab:'M9 3h6M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8M11 17h1',
chat:'M4 4h16v13H9l-5 4zM8 9h8M8 12h5',book:'M12 6Q7 2 2 5v14q5-3 10 1 5-4 10-1V5q-5-3-10 1v14',cube:'M12 2 2 7v10l10 5 10-5V7zM2 7l10 5 10-5M12 12v10',folder:'M3 6q0-2 2-2h5l2 3h8q2 0 2 2v9q0 2-2 2H5q-2 0-2-2z',history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2',map:'M9 3h6v5H9zM3 16h6v5H3zm12 0h6v5h-6zM12 8v4H6v4m6-4h6v4',table:'M3 4h18v16H3zM3 10h18M3 15h18M10 4v16',check:'M4 12l5 5L20 6',arrow:'M4 12h16m-6-6 6 6-6 6',next:'M10 6l6 6-6 6',home:'M3 11l9-8 9 8M5 10v11h14V10M10 21v-7h4v7',aim:'M12 3a9 9 0 1 1-9 9 9 9 0 0 1 9-9M12 8a4 4 0 1 0 4 4m-4 0 9-9',code:'M7 6l-5 6 5 6m10-12 5 6-5 6M14 4l-4 16',star:'M12 2l2 8 8 2-8 2-2 8-2-8-8-2 8-2z',branch:'M6 7a2 2 0 1 0 0-4 2 2 0 1 0 0 4v10a2 2 0 1 0 0 4 2 2 0 1 0 0-4m0-3q12 0 12-7a2 2 0 1 0 0-4 2 2 0 1 0 0 4',time:'M12 3a9 9 0 1 0 .01 0M12 7v6l4 2',plus:'M12 5v14M5 12h14',gear:'M12 3a9 9 0 1 0 .01 0M12 9a3 3 0 1 0 .01 0',pause:'M8 5v14M16 5v14',scroll:'M5 3h14v18H5zM9 8h6M9 12h6M9 16h4',flash:'M14 2 4 14h7l-1 8 10-13h-7z'};
const i=(k,n=18)=>'<svg width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+shapes[k]+'"/></svg>';
const icon=(k,c='')=>'<span class="icon '+c+'">'+i(k,22)+'</span>';
const ava=(u=false)=>'<img class="avatar" alt="" src="'+base+(u?'user-avatar':'avatar')+'.png">';
const drafts={experiment:'',research:''};let view='research',target=0,branch=2,paused=false,compared=false,mode='auto',saved=false,traceTime=false;
function drawer(q){document.querySelector(q).classList.toggle('show')}
function head(k,t,r=''){return '<div class="spread rhead"><h3 class="line">'+i(k,20)+t+'</h3>'+r+'</div>'}
function toast(t){msg.textContent=t;clearTimeout(window.timer);window.timer=setTimeout(()=>msg.textContent='',2600)}
function draw(){
view=location.hash.slice(1)||'research';
if(view==='review'){phase=1;view='research';branch=5}
if(view==='return'){phase=3;view='lab'}
if(view==='observation'){prediction[0]=1;view='experiment'}
if(!['lab','experiment','research'].includes(view))view='lab';
side.className='';right.className='right';
const research=view==='research';
side.innerHTML=`<div class="spread"><h3>我的课题</h3><button onclick="openD('topic')" aria-label="课题列表">${i('plus')}</button></div>
<button class="item project" onclick="openD('topic')"><span class="line">${i('folder')}Agent 自进化</span>⌄</button>
<button class="item" onclick="openD('map')">${i('map',19)}学习方向<span class="count">3</span></button><div class="sep"></div>
<div class="spread eyebrow">研究会话 <button onclick="openD('new')" aria-label="新建会话">${i('plus')}</button></div>
<div class="navgroup"><a href="#research" onclick="traceTime=false;if(view==='research')draw()" class="${research?'active':''}">${i('chat')}MemEvolve 实现${phase===3?'':'<span class="online"></span>'}</a><button class="item" onclick="openD('skills')">${i('chat')}SkillRL 学习机制</button><button class="item" onclick="openD('adas')">${i('chat')}ADAS 与 SICA 对比</button></div>
<div class="sep"></div><div class="spread eyebrow">课题知识库 <span>3 篇</span></div>
<div class="navgroup">${['MemEvolve','SkillRL','ADAS'].map((s,j)=>'<button class="item" onclick="openD(\''+['source','skills','adas'][j]+'\')">'+i('book')+s+'</button>').join('')}</div>
<div class="sidefoot"><div class="sep"></div><button class="item" onclick="openD('settings')">${i('gear')}能力与权限</button><span class="muted" style="padding-left:12px">仅在此页演示，不写入资料库</span></div>`;
nav.innerHTML=`<a href="#research" onclick="traceTime=false;if(view==='research')draw()" class="${research?'active':''}">${i('chat')}研究讨论</a><a href="#lab" class="${research?'':'active'}">${i('lab')}数字实验室</a><a onclick="openD('source');return false" href="#lab">${i('table')}引用矩阵</a><a href="#lab" onclick="openD('map');return false">${i('map')}思维脑图</a><a href="#research" onclick="openD('report');return false">${i('aim')}最终结论</a><a href="#research" onclick="traceTime=true;if(view==='research')run()">${i('history')}执行记录</a>`;
if(view==='lab')lab();else if(view==='experiment')experiment();else run();
}
const dialogs={report:['最终结论','保留现有成果入口。最终报告的内容布局将另行讨论。'],
topic:['课题切换','当前课题为「Agent 自进化」。每个课题有独立的会话、资料和实验室。预览仅包含一个课题。'],
new:['新建会话','可从空白问题开始，也可以带入当前活动和指定的证据。预览不创建实际会话。'],
map:['学习方向','本课题下的三个方向分别保留学习进度。',['记忆演化','技能演化','架构演化'],['lab','skills','adas']],
intro:['认识问题','当记忆容量有限，先到的信息有时比最后一条消息更重要。试着找出一个例子，让保留最近一句的策略答错。',['动手实验'],['exp']],
principle:['记忆策略如何影响结果？','教学演示改变保留消息的规则，帮助观察同一任务下不同规则的表现。论文中的 MemEvolve 研究的是记忆系统如何演化。两者不能等同。',['论文依据','动手实验'],['source','exp']],
explain:['能把消息合在一起吗？','本例限定只保留一条原始消息。允许压缩后，可以把两条信息合成摘要，再比较摘要是否遗漏重要限制。'],
skills:['技能演化 · 待验证','来自会话「SkillRL 学习机制」。需要核对技能复用时的新任务条件、评测指标和失败案例。'],
adas:['架构演化 · 对照笔记','来自会话「ADAS 与 SICA 对比」。按改进对象、候选生成和评价方式组织笔记，保留不同实验条件。'],
source:['E3 · 论文原文','MemEvolve: Meta-Evolution of Agent Memory Systems\n\n“These evolved memory systems are then fixed and evaluated on WebWalkerQA and xBench-DS, i.e., without conducting dataset-specific meta-evolution.”\n\n这段话限定了迁移评测的条件。不能据此推断运行中的记忆内容永远不变。',['核对证据边界','研究会话'],['diff','research']],
collect:['如何收录研究发现？','自动整理只收录有依据的新增发现。遇到冲突先提醒，不改写原笔记。手动模式下，用户从会话选择需要加入的内容。',['自动整理，冲突确认','手动收录'],['auto','manual']],
};

// Four snapshots of one fictional research run. No service calls or persistent writes.
let paperOnly=false,phase=0, timeline=[], reply='', prediction=[null,null], exercise='', retest=false;
const clean=t=>String(t).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const names=['明确目标','资料研究','工程实践','反例检索','综合草稿','独立审查','成果发布'];
const titles=['区分两项主张','迁移条件','写入路径','寻找反证','逐项列依据','审查草稿','按审查范围'];
const statusText=['并行调查','审查退回','定向补查','部分交付'];
const more=['查看审查意见','仅重查工程分支','查看复审结果','返回数字实验室'];
const rowIcons=['aim','book','code','branch','scroll','check','lab'];
function statusList(){
 const s=[
 ['已确认','已完成','执行中','执行中','待汇合','待草稿','待审查'],
 ['已确认','已完成','待补查','已完成','需修订','已退回','未发布'],
 ['已确认','已复用','补查中','已复用','待修订','待复审','未发布'],
 ['已确认','已复用','仍缺证','已复用','已修订','限定通过','部分交付']
 ][phase].slice();
 if(paperOnly){s[2]='已取消';if(phase===3){s[1]=s[3]='已完成';s[4]='已综合'}}
 if(paused)s.forEach((t,k)=>{if(['执行中','补查中'].includes(t))s[k]='已暂停'});
 return s
}
function tone(s){
 if(['已完成','已综合','已确认','已复用','已修订','限定通过'].includes(s))return 'green';
 if(['已退回','待补查','需修订','仍缺证'].includes(s))return 'rejected';
 if(['执行中','补查中','部分交付','已暂停'].includes(s))return 'live';
 return 'wait'
}
function details(j){
 let texts=[
  '分别核对迁移条件和运行时写入行为。',
  'E3 仅证实迁移时没有再次演化。',
  ['核对仓库版本，沿调用链定位写入条件。','需要补充与论文对应的写入实现。','只重查版本和写入条件，保留其他发现。','未取得匹配版本，无法确认写入行为。'][phase],
  phase?'没有找到直接证明写入行为的反例。':'查找相反证据，暂不作最终判断。',
  ['等待三个分支返回，再生成综合草稿。','草稿从“系统固定”推断出“禁止写入”。','移除越出证据范围的推断后再次送审。','新版只保留 E3 支持的迁移条件。'][phase],
  ['草稿尚未形成，独立审查未启动。','E3 无法证明停止写入，退回第二项主张。','需等待修订后的草稿，不能沿用旧审查。','第一项主张通过，第二项仍待验证。'][phase],
  phase===3?'已发布限定版本，保留一个证据缺口。':'只有审查通过的主张才能发布。'
 ];
 if(paperOnly){
  if(j===2)return '用户收窄范围，取消代码核查，旧结果不再采用。';
  if(j===4)return phase===3?'仅提交论文可支持的结论。':'等待论文范围内的反例检索。';
  if(j===3&&!phase)return '仅在本地论文中查找限定条件。';
 }
 return paused&&statusList()[j]==='已暂停'?'已暂停，保留最后一次提交的进度。':texts[j]
}
function graph(){
 const states=statusList();
 const nodes=[[0,50,16],[22,18,18],[22,50,18],[22,82,18],[46,50,16],[65,50,16],[84,50,16]];
 const arrows=[[1,'M160 140C190 140 190 50 219 50'],[2,'M160 140H219'],[3,'M160 140C190 140 190 230 219 230'],[4,'M400 50C430 50 430 140 459 140'],[4,'M400 140H459'],[4,'M400 230C430 230 430 140 459 140'],[5,'M620 140H649'],[6,'M810 140H839']];
 let paths=arrows.map(([j,d])=>{
 if(paperOnly&&(j===2||d.startsWith('M400 140')))return '';
 let c=tone(states[j]),waiting=c==='wait',flow=!paused&&c==='live'&&j!==6;
 return `<path d="${d}" stroke="${waiting?'#736555':'#df9355'}" marker-end="url(#${waiting?'dull':'warm'})" ${waiting?'stroke-dasharray="5 5"':''}/>${flow?'<path class="spin" d="'+d+'" stroke="#ffdf9f" stroke-width="5"/>':''}`
 }).join('');
 return `<div class="graph" tabindex="0" aria-label="执行路径，可横向滚动"><div class="graphinner"><svg viewBox="0 0 1000 280" preserveAspectRatio="none" fill="none" stroke-width="2"><defs>${['warm','dull'].map((v,j)=>`<marker id="${v}" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0 0L6 3 0 6" stroke="${j?'#867764':'#e49b62'}" fill="none"/></marker>`).join('')}</defs>${paths}${phase===1?'<path d="M730 179V244Q730 256 718 256H430Q416 256 416 242V180Q416 167 402 167" stroke="#dc7959" stroke-dasharray="6 4" marker-end="url(#warm)"/><text x="570" y="246" fill="#e79b79" font-size="15" text-anchor="middle">只退回写入行为这项主张</text>':''}</svg>
 ${nodes.map(([x,y,w],j)=>`<button data-node="${j}" class="node ${tone(states[j])} ${branch===j?'on':''} ${j===6&&phase===3?'pass':''}" style="left:${x}%;top:${y}%;width:${w}%" onclick="pick(${j})"><span class="line">${i(rowIcons[j],16)}<b>${names[j]}</b></span><small class="${tone(states[j])==='green'?'green':tone(states[j])==='wait'?'muted':'gold'}">${tone(states[j])==='green'?'✓ ':tone(states[j])==='wait'?'○ ':'◉ '}${states[j]}</small></button>`).join('')}
 </div></div>`
}
function pick(j){
 branch=j;traceTime=false;run();
 document.querySelector('[data-node="'+j+'"]').scrollIntoView({block:'nearest',inline:'nearest'})
}
function traceRow(j){
 const state=statusList()[j],c=tone(state);
 return `<button class="branch ${c} ${branch===j?'selected':''}" onclick="pick(${j})">${c==='wait'?'<i class="later"></i>':'<img src="'+base+'sharingan-'+(c==='green'?'done':'active')+'.png" alt="">'}${names[j]} <small class="${c==='green'?'green':c==='wait'?'muted':'gold'}">${state}</small></button>
 ${branch===j?`<div class="trace">${j===2&&phase===0&&!paperOnly?`<div class="spread">核对仓库归属 <small>✓ 已完成</small></div><div class="spread gold">追踪写入路径 <small>${state}</small></div>`:details(j)}</div>`:''}`
}
function composer(isRun){
 return `<div class="composer"><textarea rows="2" aria-label="示例输入" oninput="drafts[view]=this.value" placeholder="${isRun?'随时追问，或调整研究方向…':'针对当前实验提问…'}">${clean(drafts[view])}</textarea><div class="spread"><button class="small" onclick="openD('${isRun?'settings':'source'}')">${i(isRun?'gear':'book',16)}${isRun?'本轮权限':'查看依据'}</button><button class="primary" onclick="openD('${isRun?'ask':'explore'}')">发送 ↑</button></div></div>`
}
function changePhase(n){
 modal.close();paused=false;traceTime=false;reply='';
 if(n===4){go('lab');return}
 phase=n;branch=[2,5,2,6][n];go('research');
 if(n>0)document.querySelector('[data-node="'+branch+'"]').scrollIntoView({block:'nearest',inline:'nearest'});
}
function go(page){
 modal.close();
 history.replaceState(null,'','#'+page);draw();window.scrollTo(0,0)
}
function togglePause(){
 paused=!paused;
 timeline.push({phase,event:paused?'用户暂停':'用户恢复'});
 run()
}
function run(){
 const version=paperOnly||phase>=2?3:2;
 const eventsAt=n=>timeline.filter(v=>v.phase===n).map(v=>v.event);
 const logs=['明确论文与源码的核验目标','更新计划 v2，暂缓实测','核对论文，追踪写入路径',...eventsAt(0)];
 if(paperOnly)logs.push('计划 v3 仅查论文，撤销源码调用');
 if(!paperOnly&&phase>=1)logs.push('草稿 v1 送审，写入判断被退回',...eventsAt(1));
 if(!paperOnly&&phase>=2)logs.push('更新计划 v3，复用原文与反例检索',...eventsAt(2));
 if(phase>=3)logs.push('仅保留论文可支持的范围','审查限定通过，发布第一项结论');
 let result=['','<div class="notice"><b>退回原因</b>　草稿把“停止演化”写成“停止写入”。E3 只支持迁移条件，写入行为还需要源码依据。</div>','<div class="notice"><b>计划 v3</b>　只重查工程分支，沿用两份有效结果。草稿修订后再独立审查。</div>','<div class="notice good"><b>已审 1 项</b>　迁移时不再针对目标集演化。<br><b>未证实 1 项</b>　仍无法判断运行中是否停止写入。已把差异送回原活动，原笔记保留。</div>'][phase];
 let guide=phase===0?'查看独立审查如何处理过度推断':phase===1?'资料和反例结果继续有效':phase===2?'补查仍缺匹配版本，查看如何交付':'回到学习活动，核对笔记并复测';
 if(paperOnly&&!phase)guide='已停用代码分支，仅审查论文能支持的内容';
 stage.innerHTML=`<div class="panel run"><div class="spread"><div class="line gold">${i('aim')}研究任务 <span class="stat">${paused?'已暂停':paperOnly&&!phase?'仅查论文':statusText[phase]}</span></div><div class="line">${[0,2].includes(phase)?`<button class="quiet" onclick="togglePause()">${i(paused?'arrow':'pause',15)}${paused?'继续':'暂停'}</button>`:''}<button class="link" onclick="openD('goal')">验收目标 ${i('next',15)}</button></div></div>
 <h2>MemEvolve 固定记忆系统后，还能写入新记忆吗？</h2>
 <div class="line meta"><span>计划 v${version}</span><span>论文条件与运行行为分开核对</span><button class="link" onclick="openD('plan')">查看变更</button></div>
 ${graph()}
 <div class="spread trail"><span><b class="gold">${names[branch]}　</b>${details(branch)}</span><button class="link" onclick="openD('detail')">节点详情 ›</button></div></div>
 ${result}
 <div class="spread previewbar"><small>演示 ${paperOnly?(phase===3?'2 / 2':'1 / 2'):(phase+1)+' / 4'}　·　${paused?'恢复后可继续演示':guide}</small><button class="primary" ${paused?'disabled':''} onclick="changePhase(${paperOnly&&!phase?3:phase+1})">${paperOnly&&!phase?'查看限定交付':more[phase]} ${i('arrow',16)}</button></div>
 ${!phase?`<div class="chat me">${ava(true)}<p>${paperOnly?'先只查论文，停止读源码。':'先对照论文和源码，暂时不跑实验。'}</p></div>`:''}
 <div class="chat">${ava()}<p>${reply||['已暂缓实验。我会分开标注论文结论与实现证据。','我会核对具体写入条件，保留已找到的论文依据。','只读核对不会执行代码。若没有对应版本，我会把写入行为标为未知。','你可以回到原实验，试着解释为什么固定系统不能推出停止写入。'][phase]}</p></div>
 ${composer(true)}`;
 right.innerHTML=head('branch','执行追踪','<small>计划 v'+version+'</small>')+`<div class="rack">
 <div class="line">${['按分支','按时间'].map((txt,j)=>`<button class="choice ${+traceTime===j?'selected':''}" onclick="traceTime=!!${j};run()">${txt}</button>`).join('')}</div>
 ${traceTime?'<div class="feed">'+logs.concat(eventsAt(3)).map((t,j)=>'<section><small>事件 '+(j+1)+'</small><p>'+t+'</p></section>').join('')+'</div>':'<div class="tree">'+traceRow(0)+'<div class="small">调查分支　·　'+(paperOnly?(phase===3?'2 项完成，1 项取消':'1 项完成，1 项取消'):['1 / 3 已完成','1 项待补查','2 项已复用','2 项复用，1 项缺证'][phase])+'</div>'+[1,2,3].map(traceRow).join('')+'<div class="small">综合与审查</div>'+[4,5,6].map(traceRow).join('')+'</div>'}
 <div class="tip"><div class="spread"><strong>本轮权限</strong><button class="link" onclick="openD('settings')">详情 ›</button></div><p>${paperOnly?'仅本地论文，已取消源码访问':'本地论文与公开源码只读'}<br>代码运行与付费检索关闭</p></div></div>`;
}

function lab(){
 const published=phase===3;
 const entry=(k,c,t,s,tag,d)=>`<button class="entry" onclick="openD('${d}')">${icon(k,c)}<div><strong>${t}</strong><small>${s}</small></div><span class="tag ${c==='moss'?'green':'gray'}">${tag}</span>${i('next')}</button>`;
 const progress=[['check','认识问题','已读','done','intro'],['check','看懂原理','已读','done','principle'],['lab','动手实验',saved?'已记录':'进行中',saved?'done':'on','exp'],['aim','检验理解',exercise?'已尝试':'待练习',saved?'on':'','quiz']];
 const pending=published&&!compared;
 stage.innerHTML=`<div class="spread labhead"><div><h2>记忆策略学习路径</h2><div class="small">学习目标　·　能根据任务选择记忆策略，并解释适用条件</div></div><button class="link" onclick="openD('map')">切换方向 ${i('next',16)}</button></div>
 <div class="panel path">${progress.map(([k,t,s,c,d])=>`<button class="stop ${c}" onclick="openD('${d}')">${icon(k)}<strong>${t}</strong><span>${s}</span></button>`).join('')}</div>
 <div class="block"><div class="spread"><h2>课题中的研究发现</h2><button class="link" onclick="openD('collect')">${mode==='auto'?'自动整理':'手动收录'}　⌄</button></div>
 <div class="panel list">${entry('branch','moss','记忆演化 · 何时固定系统？','MemEvolve 实现　 /　 迁移评测条件 · E3','有原文依据','source')}${entry('code','blue','技能演化 · 如何判断技能可复用？','SkillRL 学习机制　 /　 还需核对评测条件','待核实','skills')}${entry('cube','','架构演化 · 比较两种改进路径','ADAS 与 SICA 对比　 /　 两篇论文','对照笔记','adas')}</div></div>
 <div class="block"><div class="spread"><h2>我的学习记录</h2><small>只根据练习与验证更新</small></div>
 <div class="checklist">
 <button class="panel" onclick="openD('exp')"><span class="tag">${saved?'已记录':'教学演示'}</span><h3>比较记忆策略</h3><small>${saved?'回看预测和观察':'先预测，再切换任务'}</small></button>
 <button class="panel" onclick="openD('quiz')"><span class="tag gray">${exercise?'本题已尝试':'待练习'}</span><h3>换个场景做选择</h3><small>${exercise||'用日程安排检验理解'}</small></button>
 <button class="panel" onclick="openD('practice')"><span class="tag gray">未验证</span><h3>代码实践</h3><small>还没有可核对的运行记录</small></button></div></div>`;
 right.innerHTML=head('history','实验室动态','<span class="muted">本课题</span>')+`<div class="rack"><div class="change"><div class="spread"><span class="eyebrow">${pending?'补查返回 · 1 项待确认':published?'差异已标注':'关联研究 · '+(paused?'已暂停':statusText[phase])}</span>${i('branch')}</div><h3>固定系统等于停止写入吗？</h3><p>${pending?'新版本只确认了迁移条件。原笔记保留，建议再看一次证据。':published?'已区分论文依据与笔记推测。原有练习记录保留。':'来自记忆策略实验。补查不会改变你的练习进度。'}</p>
 <button class="link" onclick="openD('${published?'diff':'research'}')">${published?'对照新旧依据':'查看补查进度'} ${i('arrow',16)}</button></div>
 <div><h3>最近更新</h3><div class="feed">${published?'<section><p>补查返回，写入行为仍待验证</p><small>MemEvolve 实现　·　今天</small></section>':''}<section><p>补充了迁移评测的论文依据</p><small>MemEvolve 实现　·　今天</small></section><section><p>保存了记忆策略实验的进度</p><small>动手实验　·　昨天</small></section><section><p>新增技能复用的待验证问题</p><small>SkillRL 学习机制　·　昨天</small></section></div></div>
 <div class="tip"><div class="line">${ava()}<h4>蛤蟆丸 · 随堂助教</h4></div><p>${published?'如果只知道系统没有重新演化，可以确定它不会再写入新内容吗？':'只保留一条消息，优先保留最近的内容还是长期偏好？'}</p><button class="link" onclick="openD('${published?'test':'exp'}')">${published?(retest?'回顾复测':'试一道辨析题'):'比较两种策略'} ${i('arrow',16)}</button></div></div>`
}
function experiment(){
 const strategy=(n,title,text)=>`<div class="strategy panel ${n===target?'hit':''}"><div class="spread"><h3>${title}</h3><span class="tag ${target===n?'green':'gray'}">${target===n?'✓ 能回答':'信息不足'}</span></div><div class="kept"><small>保留的消息</small><b>${text}</b></div><p>${n===target?(n?'能确定送到前台。':'能确定拿铁要用燕麦奶。'):(n?'知道送到哪里，但没有用奶信息。':'知道用奶偏好，但没有配送信息。')}</p></div>`;
 const p=prediction[target],ok=p===target,choices=['饮食偏好','最近一句'];
 stage.innerHTML=`<div class="spread"><a class="link" href="#lab">‹　返回实验室</a><small>记忆策略　 /　 03 动手实验</small></div>
 <div class="prompt"><div class="line"><span class="tag">教学演示</span><small>选择性记忆 · 仅按示例规则运行</small></div><h1>只有一个记忆位置，该保留哪句话？</h1><p>消息按顺序到达。两种策略各保留一条原始消息，回答时不能回看对话。</p></div>
 <div class="panel task"><h3>两条输入消息</h3><div class="flex"><div class="bubble"><small>01　饮食偏好</small>拿铁请用燕麦奶。</div>${i('arrow')}<div class="bubble"><small>02　配送要求</small>今天送到前台。</div></div>
 <div class="spread"><h3>选择任务</h3><small>输入不变，只换问题</small></div>
 <div class="line" style="margin-top:10px">${['拿铁用什么奶？','咖啡送到哪里？'].map((t,j)=>`<button class="choice ${j===target?'selected':''}" onclick="target=${j};experiment()">${j===target?'◉':'○'}　${t}</button>`).join('')}</div></div>
 ${p===null?`<div class="panel choiceSet"><h3>先预测，哪条策略能回答？</h3><div class="line"><button class="choice" onclick="predict(1)">只记最近一句</button><button class="choice" onclick="predict(0)">优先记饮食偏好</button></div></div><div class="note">选出预测后，查看两种策略分别留下了哪条消息。</div>`:
 `<div class="block spread"><h2>两种策略的结果</h2><button class="link" onclick="predict(null)">重新预测</button></div>
 <div class="comparison">${strategy(1,'只记最近一句','今天送到前台。')}${strategy(0,'优先记饮食偏好','拿铁请用燕麦奶。')}</div>
 <div class="note"><strong class="gold">你选了“${choices[p]}”　</strong>${ok?'这次预测正确。':'这条策略漏掉了关键线索。'}${target?'要找的是配送地点，最近的消息更有用。':'要找的是用奶偏好，较早的消息更有用。'}</div>
 <div class="spread"><button class="quiet" onclick="saved=true;toast('已记录这次规则演示，未计入代码实践')">${i('book')}记录观察</button><button class="primary" onclick="openD('quiz')">检验理解 ${i('arrow')}</button></div>`}`;
 right.innerHTML=head('chat','随堂助教','<span class="muted">当前实验</span>')+`<div class="rack"><div class="helper"><div class="line">${ava()}<strong>蛤蟆丸</strong></div><p>${p===null?'先想一想，回答这个问题需要哪条信息？':ok?'换个任务，原来的选择还能回答吗？':'试着圈出问题里要找的信息。再换一个问题，看看刚才的策略什么时候有用。'}</p></div><div><small>继续探索</small><button class="question" onclick="openD('explain')">为什么不能合成一句？</button><button class="question" onclick="openD('principle')">这和 MemEvolve 有什么关系？</button></div><div class="rline"></div><div><h3>从实验回到论文</h3><p class="bodycopy" style="margin:11px 0">这是教学类比。它不能证明 MemEvolve 运行时是否允许写入。</p><button class="link" onclick="openD('source')">${i('book')}查看迁移实验原文</button></div><button onclick="openD('${phase===3?'diff':'handoff'}')" class="quiet">${phase===3?'补查已返回 · 对照依据':'带着问题去补查'} ${i('arrow')}</button>${composer(false)}</div>`
}
function predict(n){prediction[target]=n;experiment()}

Object.assign(dialogs,{
review:['评审导览 · 02','从调查推进到审查退回、局部重做和部分交付。再进入实验室核对笔记、做复测。\n\n仅使用示例数据。输入只演示交互，预设回答不发送给模型，刷新后重置。',['从头演示','实验室首页','动手实验'],['reset','lab','exp']],
settings:['能力与权限 · 本轮','本课题继承全局授权，本轮只能收窄。\n\n技能　论文阅读、源码对照\n工具　知识库检索、公开仓库只读\n关闭　代码执行、写入、付费检索、MCP\n\n示例预算扣除审查保留后有 100 元。若已预留 60 元，其他分支只能使用剩余 40 元。此处只预览权限摘要，不发生调用。'],
goal:['怎样才算回答了问题？','① 论文条件　找到原文，解释固定系统的实验语境。\n\n② 运行行为　核对对应代码版本、写入条件和调用位置。缺少依据时保留未知。\n\n两项都通过才能完整交付。用户已暂缓实测，读过代码也不会标为实际跑通。',['查看原文'],['source']],
explore:['随堂助教 · 示例','选择一个预设问题继续。输入内容保留为草稿，不会发送给模型。',['关于容量限制','关于 MemEvolve'],['explain','principle']],
handoff:['携带哪些内容？','问题　固定系统后，运行中还能写入吗？\n\n携带当前问题、活动步骤、选中任务、预测和指定原文 E3。其他会话、未选笔记和草稿不随行。\n\n已有研究会话在核对同一问题。关联现有任务，保留当前实验，不重复发起研究。',['关联并查看','留在实验'],['research','close']],
practice:['实践记录 · 尚未验证','这里仅记录可追溯的代码实践。教学演示中的预测和论文里的作者结果都不会自动算作实测。\n\n真实执行环境与授权另行设计。'],
quiz:['换一个任务试试','日程助手只记一条消息。先收到“周二只参加线上会议”，再收到“本周例会改到上午”。现在需要决定周二例会的参会形式。哪项选择及理由更合适？',['保留第一条，形式取决于线上限制','保留第二条，最近的总是最有用'],['pass','retry']],
pass:['本题选择正确','线上限制决定参会形式。若问题变成“例会在什么时候”，第二条消息会更有用。\n\n此次只记录本题表现，尚需独立解释适用条件才能判定掌握。',['回到实验室'],['lab']],
retry:['再看一下任务条件','上午说明开会时间。这里要决定线上还是线下。试着只看每条消息能回答什么问题。',['换例子再看','重新作答'],['exp','quiz']],
diff:['原笔记与新依据','原笔记　·　用户猜测\n“固定记忆”也许表示运行中不能再写入。\n\n研究依据　·　论文 E3\n固定已演化的系统用于迁移评测，不再按目标数据集单独演化。\n\n论文这段话不足以断言禁止写入。保留原笔记的猜测标记，单独记录迁移条件。'],
test:['复测 · 哪个结论有依据？','迁移评测没有再次演化记忆系统。仅凭这条信息，能确定运行中不再写入吗？',['不能，还要核对运行时实现','能，固定就代表没有变化'],['tested','relearn']],
tested:['本题回答正确','“是否重新演化系统”和“系统能否写入内容”是两个不同问题。这里只更新本题记录。其他方向、代码实践与复现状态均不改变。',['返回实验室'],['lab']],
relearn:['再区分一下规则和内容','记笔记的规则可以保持不变，笔记本里的内容却可以增加。这个类比只说明两者可以分开，具体系统仍要核对源码。',['回看原文','再试一次'],['source','test']],
ask:['对话与干预 · 示例','请选择要预览的操作。正式使用时，仅意图有歧义且会改变研究方向才需要询问。此处不解析或发送你的输入。',['只解释“固定系统”','查看当前计划','另开会话'],['answer','plan','new']],
answer:['追问不改计划','原文只说明不再为新数据集重新演化。运行时能否写入还需要另外的依据。'],
});
function openD(k){
 if(['lab','research','exp'].includes(k)){go(k==='exp'?'experiment':k);return}
 if(k==='limit'){
  modal.close();paperOnly=true;branch=2;traceTime=false;
  reply='已停用源码分支。仅核对论文，无法证实的运行行为会保留为未知。';run();return
 }
 if(k==='reset'){history.replaceState(null,'','#research');location.reload();return}
 if(['accept','auto','manual','close','answer','undo'].includes(k)){
  modal.close();if(k==='close')return;
  if(k==='answer'){reply=dialogs.answer[1];timeline.push({phase,event:'追问已答复，计划未改变'});run();return}
  if(k==='accept'||k==='undo')compared=k==='accept';else mode=k;
  draw();toast('仅在本次预览中生效');return
 }
 if(k==='pass'||k==='retry'){exercise=k==='pass'?'日程题选对，仍需独立解释':'建议重看题目条件';if(view==='lab')lab()}
 if(k==='tested'){retest=true;if(view==='lab')lab()}
 if(k==='test'&&!compared){openD('diff');return}
 dialogs.ask[2]=phase===0&&!paperOnly?['只解释“固定系统”','只查论文，停止读源码','另开会话']:['只解释“固定系统”','查看计划','另开会话'];
 dialogs.ask[3]=phase===0&&!paperOnly?['answer','limit','new']:['answer','plan','new'];
 if(paperOnly)dialogs.settings[1]=dialogs.settings[1].replace('知识库检索、公开仓库只读','仅本地论文，已停止访问源码');
 dialogs.plan=['计划修订记录','v1　核对论文、代码与运行行为。\n\nv2　用户要求暂缓实验，只读调查继续。未扩大授权。'+(paperOnly?'\n\nv3　用户限定只查论文，取消源码分支。':phase>=2?'\n\nv3　只重查写入实现，保留论文和反例结果。旧草稿不得直接发布。':'')];
 dialogs.detail=[names[branch]+' · '+statusList()[branch],titles[branch]+'\n\n'+details(branch)+'\n\n'+['由主 Agent 确定交付目标。','引用 E3 绑定当前论文版本。','模拟只读核对，不执行真实代码。','搜索反例不能替代草稿审查。','每条主张绑定依据和适用条件。','审查读取独立上下文，退回后要复审。','发布前校验草稿版本和审查范围。'][branch],['验收目标','论文原文'],['goal','source']];
 dialogs.diff[2]=compared?['复测这项理解','撤销本次标注','稍后再看']:phase===3?['保留笔记并标注','查看原文','稍后处理']:['查看补查进度','稍后处理'];
 dialogs.diff[3]=compared?['test','undo','close']:phase===3?['accept','source','close']:['research','close'];

 const [title,message,labels=[],actions=[]]=dialogs[k];mt.textContent=title;mc.replaceChildren();
 const p=document.createElement('p');p.className='modaltext';p.textContent=message;mc.append(p);
 if(k==='ask'){
  const input=document.createElement('textarea');input.placeholder='也可以补充新的要求…';input.value=drafts.research;
  input.oninput=()=>{drafts.research=input.value;stage.querySelector('textarea').value=input.value};mc.append(input)
  const b=document.createElement('button');b.className='link';b.style.marginBottom='16px';b.textContent='保留为草稿';b.onclick=()=>modal.close();mc.append(b)
 }
 const bar=document.createElement('div');bar.className='buttons';
 labels.forEach((v,j)=>{let b=document.createElement('button');b.className=j?'quiet':'primary';b.textContent=v;b.onclick=()=>openD(actions[j]);bar.append(b)});
 mc.append(bar);if(!modal.open)modal.showModal()
}
window.addEventListener('hashchange',()=>{modal.close();draw();window.scrollTo(0,0)});draw()
