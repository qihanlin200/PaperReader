const outline=document.querySelector('nav details');
if(outline){
  const wide=matchMedia('(min-width:861px)');
  outline.open=wide.matches;
  wide.addEventListener('change',event=>outline.open=event.matches);
}
function revealSource(){
  const source=document.getElementById(location.hash.slice(1));
  if(source?.classList.contains('pr-original')){
    const panel=source.closest('.pr-item[hidden]');
    if(panel){
      const tabs=panel.closest('.pr-tabs');
      const index=[...tabs.querySelectorAll(':scope > .pr-item')].indexOf(panel);
      tabs.querySelectorAll(':scope > .pr-switch button')[index]?.click();
    }
    source.scrollIntoView({block:'start'});
  }
  if(source instanceof HTMLDetailsElement){
    source.open=true;
    source.scrollIntoView({block:'start'});
  }
}
window.addEventListener('hashchange',revealSource);
document.addEventListener('click',event=>{
  const cite=event.target.closest('a.cite,.pr-visual a');
  if(cite && cite.hash===location.hash) history.replaceState(null,'',location.pathname+location.search);
});
let collapsed=[];
window.addEventListener('beforeprint',()=>{
  collapsed=[...document.querySelectorAll('details:not([open])')];
  collapsed.forEach(d=>d.open=true);
});
window.addEventListener('afterprint',()=>collapsed.forEach(d=>d.open=false));
document.addEventListener('click',event=>{
  const svg=event.target.closest('.figure svg,.ve-chart svg,.bars svg');
  if(!svg)return;
  const popup=document.createElement('dialog'),close=document.createElement('button');
  close.textContent='关闭';
  close.onclick=()=>popup.close();
  popup.onclose=()=>popup.remove();
  popup.append(close,svg.cloneNode(true));
  document.body.append(popup);
  popup.showModal();
});
async function draw(){
  const diagrams=document.querySelectorAll('.figure');
  if(!diagrams.length)return;
  const style=getComputedStyle(document.documentElement);
  const color=k=>style.getPropertyValue('--'+k).trim();
  const ink=color('ink'),accent=color('accent'),panel=color('panel'),tint=color('tint');
  lumileafMermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'base',htmlLabels:false,
    maxTextSize:16000,maxEdges:150,flowchart:{htmlLabels:false,rankSpacing:28},
    sequence:{mirrorActors:false,actorMargin:40,width:125},
    themeVariables:{fontFamily:'system-ui, sans-serif',background:panel,primaryColor:tint,primaryBorderColor:accent,
      primaryTextColor:ink,actorBkg:panel,actorBorder:accent,actorTextColor:ink,actorLineColor:accent,
      signalColor:ink,signalTextColor:ink,lineColor:accent,labelBoxBkgColor:tint,labelBoxBorderColor:accent,
      labelTextColor:ink,loopTextColor:ink,noteBkgColor:panel,noteTextColor:ink,edgeLabelBackground:panel}});
  let i=0;
  for(const el of diagrams){
    try{
      const out=await lumileafMermaid.render('chart'+(++i),el.textContent);
      el.innerHTML=out.svg;
      el.title='点击图示放大查看';
    }catch{
      const extra=el.closest('.pr-diagram');
      if(extra) extra.remove();
      else el.setAttribute('aria-label','图形源文');
    }
  }
}
// Progressive enhancement: all source blocks are visible without JS and on paper.
function setupTabs(){
  for(const tabs of document.querySelectorAll('.pr-tabs')){
    const items=[...tabs.querySelectorAll(':scope > .pr-item')];
    if(items.length<2) continue;
    const buttons=document.createElement('div');
    buttons.className='pr-switch';
    function select(index){
      items.forEach((panel,i)=>{
        panel.hidden=i!==index;
        buttons.children[i].setAttribute('aria-pressed',String(i===index));
      });
    }
    items.forEach((panel,i)=>{
      const button=document.createElement('button');
      const label=panel.querySelector('[data-label]')?.dataset.label||
        panel.querySelector('strong,p')?.textContent||panel.textContent.trim();
      button.textContent=(i+1)+' · '+label.slice(0,16)+(label.length>16?'…':'');
      button.onclick=()=>select(i);
      buttons.append(button);
    });
    tabs.prepend(buttons);
    select(0);
  }
}
// Let readers compare the illustrations with the unabridged text in place.
function setupReadingMode(){
  if(!document.querySelector('section:not(#sources) figure'))return;
  const toggle=document.createElement('button');
  toggle.type='button';
  toggle.className='pr-reading';
  toggle.textContent='只看原文';
  toggle.setAttribute('aria-pressed','false');
  toggle.onclick=()=>{
    const plain=document.body.classList.toggle('pr-text-only');
    toggle.setAttribute('aria-pressed',String(plain));
    toggle.textContent=plain?'恢复图文':'只看原文';
  };
  document.querySelector('header').prepend(toggle);
}
draw().finally(async()=>{
  // Qt keeps the web view hidden until lumileafReady. Flush the new SVG
  // layout here so font readiness does not depend on a visible paint frame.
  void document.body.offsetHeight;
  await document.fonts.ready;
  setupTabs();
  setupReadingMode();
  revealSource();
  window.lumileafReady=true;
});
