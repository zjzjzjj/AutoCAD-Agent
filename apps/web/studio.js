'use strict'
const $=id=>document.getElementById(id), canvas=document.querySelector('canvas'),ctx=canvas.getContext('2d')
const api='/api/v1/', models=$('engine'), say=msg=>$('status').textContent=msg
let token='',row,design,session,task,busy=false,previous=[],future=[],source='',background,difference,compare='叠加',hidden=new Set()
const button=(box,label,fn)=>{let b=document.createElement('button');b.textContent=label;b.onclick=fn;$(box).append(b);return b}
async function call(path,data,blob=false){
 const form=data instanceof FormData
 let res=await fetch(path.startsWith('/')?path:api+path,{method:data?'POST':'GET',headers:{Authorization:'Bearer '+token,...(data&&!form?{'Content-Type':'application/json'}:{})},body:form?data:JSON.stringify(data)})
 if(!res.ok){let msg=(await res.json().catch(()=>({}))).detail;throw Error(typeof msg=='string'?msg:JSON.stringify(msg||res.status))}
 return blob?res.blob():res.json()
}
function execute(fn){
 return async e=>{
 if(busy)return
 busy=true
 document.querySelectorAll('header,aside button:not(#pause,#cancel),aside select,nav').forEach(n=>n.inert=true)
 $('controls').inert=false
 say('正在处理…')
 try{await fn(e)}catch(err){say(err.message)}
 finally{busy=false;task=null;$('controls').hidden=true;document.querySelectorAll('[inert]').forEach(n=>n.inert=false)}
 }
}
const bind=(id,fn)=>$(id).onclick=execute(fn)
function body(extra={}){return {project:row.project,revision:row.revision,...extra}}
async function projects(){
 let rows=await call('projects')
 $('projects').replaceChildren(...rows.map(x=>new Option(x.name+' · R'+x.revision,x.project)))
 if(row)$('projects').value=row.project
 return rows
}
async function update(r,record=true){
 if(record && row?.project===r.project){previous.push(row.revision);future=[]}
 if(record===false){previous=[];future=[]}
 row=r; design=r.design
 selected.clear();hidden.clear();anchor=null;drag=null;source='';background=difference=null;compare='叠加'
 $('empty').hidden=!!design.items.length
 $('overlay').hidden=true
 $('layers').replaceChildren()
 for(let l of new Set([...design.items,...r.check.guides].map(i=>i.layer))){
 let line=document.createElement('label'),cb=document.createElement('input')
 cb.type='checkbox';cb.checked=true;cb.onchange=()=>{cb.checked?hidden.delete(l):hidden.add(l);selected.clear();paint()}
 line.append(cb,l);$('layers').append(line)
 }
 $('info').textContent='R'+r.revision+' · '+r.check.entities+' 个图元'+(design.reference?' · 参考图':' · mm')
 $('stats').textContent=Object.entries(r.check.stats).map(([k,v])=>k+'   '+v).join('\n')
 if(design.usage.calls)$('stats').textContent+='\n'+design.source+' · 请求 '+design.usage.calls+' 次，输出 '+design.usage.output_tokens+' token'
 $('issues').textContent=r.check.issues.join('\n')
 $('params').replaceChildren();$('options').replaceChildren()
 for(let [k,v] of Object.entries(design.params)){
 let label=document.createElement('label'),input=document.createElement('input')
 input.type='number';input.step='any';input.value=v;input.name=k
 label.append((design.program.labels?.[k]||k)+(design.origins[k]=='设计假设'?' · 假设':''),input);$('params').append(label)
 }
 $('rebuild').hidden=!Object.keys(design.params).length&&!design.reference
 $('alternatives').hidden=!design.params.hole_diameter
 fit()
 await projects()
 $('history').replaceChildren()
 for(let h of await call('projects/'+row.project+'/history')){
 let b=button('history','R'+h.revision+'  '+h.description,execute(()=>apply({mode:'restore',restore:h.revision})))
 b.classList.toggle('active',h.revision===row.revision)
 }
 let id=design.source.split('|')[1]?.trim()
 if(id && design.overlay.length===4){
 let [file,page]=id.split('/')
 source=file;$('page').value=page
 background=await createImageBitmap(await call('image/'+id+(design.source.startsWith('原样复刻')?'?trace=true':''),null,true))
 $('overlay').hidden=false;paint()
 }
 say('R'+r.revision+' 已保存  ·  滚轮缩放，中键平移，Ctrl 多选')
}
async function openProject(){await update(await call('projects/'+$('projects').value),false)}
async function create(name){await update(await call('projects',{name}),false)}
bind('refresh',openProject)
$('projects').onchange=execute(openProject)
bind('create',async()=>{let name=prompt('项目名称','新图纸');if(name?.trim())await create(name);else say('已取消')})
const apply=async args=>update(await call('drawings/apply',body(args)))
async function travel(a,b){
 if(!a.length)return say('没有更多记录')
 let old=row.revision,r=await call('drawings/apply',body({mode:'restore',restore:a.at(-1)}))
 a.pop();b.push(old);await update(r,null)
}
bind('undo',()=>travel(previous,future))
bind('redo',()=>travel(future,previous))
async function action(action){
 if(!task)return
 return call('/api/v2/tasks/'+task.id+'/actions',{session,action,preview:task.preview||''})
}
$('cancel').onclick=()=>action('cancel').catch(e=>say(e.message))
$('pause').onclick=()=>action(task?.state==='paused'?'resume':'pause').catch(e=>say(e.message))
async function submit(args){
 let op=crypto.randomUUID().replaceAll('-','')
 let result=await call('/api/v2/tasks',body({session,operation:op,budget:$('budget').value,...args}))
 $('controls').hidden=false
 while(true){
 task=await call('/api/v2/tasks/'+result.id)
 say(task.message)
 $('pause').textContent=task.state==='paused'?'继续':'暂停'
 if(task.state==='preview')break
 if(!['planning','queued','paused'].includes(task.state))throw Error(task.message)
 await new Promise(resolve=>setTimeout(resolve,350))
 }
 $('controls').hidden=true
 if(args.conversion==='engineering'||args.mode==='cloud'||args.mode==='vision'){
 let saved=row
 row=task;design=row.design;hidden.clear();selected.clear();background=difference=null;$('empty').hidden=true;fit()
 await new Promise(resolve=>setTimeout(resolve,180))
 let ok=confirm(task.message+'\n'+task.design.source.split('|')[0]+'\n'+task.check.issues.join('\n')+'\n保存此预览为新版本？')
 row=saved;design=row.design
 if(!ok){await action('cancel');await update(saved,null);return false}
 }
 await action('confirm')
 await update(await call('projects/'+row.project))
 return true
}
models.onchange=()=>{$('remote').hidden=!models.value}
const generate=execute(async()=>{
 let text=$('prompt').value.trim(),model=models.value,vision=!!model&&$('vision').checked
 if(!text&&!vision)throw Error('请输入绘图需求')
 let args={text,mode:model?(vision?'vision':'cloud'):'text'}
 if(model){
 let caps=await call('capabilities'),host=caps.provider
 if(model.startsWith('deepseek/'))host='api.tokenplus.cn'
 if(model.startsWith('mimo-'))host='api.xiaomimimo.com'
 if(!host)throw Error('请在模型设置中配置接口')
 if(model!=='custom')args.mimo=model
 if(vision){
 if(!source)throw Error('请先导入图纸')
 Object.assign(args,{source,page:Number($('page').value),conversion:design.source.startsWith('原样复刻')?'faithful':'engineering'})
 }
 if(!confirm('向 '+host+' 发送设计参数、绘图步骤'+(vision?'、导入页预览':'')+'和本轮请求？\n'+text))return say('已取消')
 await call('projects/'+row.project+'/consent',{consent:true})
 }
 try{if(await submit(args))$('prompt').value=''}finally{if(model)await call('projects/'+row.project+'/consent',{consent:false})}
})
$('generate').onclick=generate
$('prompt').onkeydown=e=>{if(e.ctrlKey&&e.key==='Enter')generate()}
for(let [title,value] of [['拱桥','帮我生成一个长20m、宽5m的拱桥'],['提高拱顶','把拱顶提高1m，桥面宽度保持不变'],['阵列','画一个外径120的正六边形，分度圆直径80，6个直径8的孔']])button('examples',title,()=>{$('prompt').value=value;$('prompt').focus()})
const importFile=execute(async file=>{
 if(!file)return
 let form=new FormData();form.append('file',file)
 let src=await call('imports?project='+row.project,form)
 await submit({mode:'import',source:src.source,page:Number($('page').value),conversion:$('conversion').value})
})
$('upload').onclick=()=>$('file').click()
$('file').onchange=e=>{importFile(e.target.files[0]);e.target.value=''}
window.ondragover=e=>e.preventDefault()
window.ondrop=e=>{e.preventDefault();importFile(e.dataTransfer.files[0])}
for(let name of ['原图','线稿','叠加','差异'])button('compare',name,execute(async()=>{
 if(name==='差异'&&!difference)difference=await createImageBitmap(await call('comparison/'+row.project+'/'+row.revision,null,true))
 compare=name;paint();say(name==='差异'?'红色表示底图未覆盖边缘，蓝色表示新增线条':name)
}))
$('alpha').oninput=()=>{compare='叠加';paint()}
function params(){return Object.fromEntries([...$('params').querySelectorAll('input')].map(n=>[n.name,n.valueAsNumber]))}
bind('rebuild',()=>{if(design.kind!=='general'||confirm('已校准比例并核对尺寸？'))return apply({mode:'parameters',params:params()})})
bind('alternatives',async()=>{
 let r=await call('designs/alternatives',body());$('options').replaceChildren()
 for(let o of r.options)button('options',o.label,execute(()=>apply({mode:'parameters',params:{[r.parameter]:o.value}})))
 say('点击方案保存新版本')
})
bind('verify',async()=>{let r=await call('drawings/verify',body());say(r.entities+' 个实体 · '+(r.issues.join('，')||'几何检查通过'))})
bind('export',async()=>{
 let format=$('format').value.toLowerCase()
 let r=await call('drawings/export',body({format}))
 let blob=await call('download/'+r.operation,null,true)
 let a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='CAD-R'+r.revision+'.'+format;a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),30000);say('已生成 '+a.download)
})
bind('settings',async()=>{
 let c=await call('capabilities')
 $('providers').textContent='TokenPlus '+(c.tokenplus_ready?'已配置':'待配置')+' · MiMo '+(c.mimo_ready?'已配置':'待配置')+' · 自定义 '+(c.provider||'待配置')
 $('config').showModal();say('模型设置')
})
$('close').onclick=()=>$('config').close()
$('account').onsubmit=e=>{e.preventDefault();execute(async()=>{let f=e.target;await call('settings',Object.fromEntries(new FormData(f)));f.reset();$('config').close();models.value='custom';models.onchange();say('已加密保存')})()}
