let zoom=1,ox=0,oy=0,tool='选择',anchor=null,drag=null,selected=new Set(),snap=true
const rad=Math.PI/180
function fit(){
 if(!row)return
 let [x,y,X,Y]=row.check.bounds
 if(design.overlay.length===4){let [u,v,w,h]=design.overlay;x=Math.min(x,u);y=Math.min(y,v);X=Math.max(X,u+w);Y=Math.max(Y,v+h)}
 zoom=Math.min(canvas.clientWidth/Math.max(X-x,1),canvas.clientHeight/Math.max(Y-y,1))*.84
 ox=(canvas.clientWidth-(x+X)*zoom)/2;oy=(canvas.clientHeight+(y+Y)*zoom)/2;paint()
}
function path(s){
 let [x,y,a,b,c]=s.v;ctx.beginPath()
 if(s.kind==='line'){ctx.moveTo(x,y);ctx.lineTo(a,b)}
 else if(s.kind==='text')ctx.rect(x,y,a*Math.max(1,s.text.length),a)
 else ctx.arc(x,y,a,(b||0)*rad,s.kind==='circle'?2*Math.PI:c*rad)
}
function paint(){
 let w=canvas.clientWidth,h=canvas.clientHeight,dpr=devicePixelRatio
 canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr)
 if(!design)return
 let grid=10**Math.ceil(Math.log10(23/zoom))*zoom
 ctx.strokeStyle='#172a3b';ctx.beginPath()
 for(let x=ox%grid;x<w;x+=grid){ctx.moveTo(x,0);ctx.lineTo(x,h)}
 for(let y=oy%grid;y<h;y+=grid){ctx.moveTo(0,y);ctx.lineTo(w,y)}
 ctx.stroke();ctx.translate(ox,oy);ctx.scale(zoom,-zoom)
 function bitmap(im,a){if(!im)return
 let [x,y,W,H]=design.overlay;ctx.save();ctx.globalAlpha=a;ctx.scale(1,-1);ctx.drawImage(im,x,-y-H,W,H);ctx.restore()}
 if(compare!=='线稿')bitmap(background,compare==='原图'?1:$('alpha').value/100)
 function draw(s,i){
 if(hidden.has(s.layer))return
 let color=selected.has(i)?'#ffb45c':({'拱轴':'#50e3bd','标注':'#91bde7','中心线':'#50bdbb','说明':'#ffc374','投影示意':'#859db2','图名':'#75dacf'}[s.layer]||'#e0ecfa')
 ctx.strokeStyle=ctx.fillStyle=color;ctx.lineWidth=(s.layer==='标注'?.8:1.5)/zoom
 if(s.kind==='text'){
 let [x,y,a]=s.v;ctx.save();ctx.translate(x,y);ctx.rotate((s.rotation||0)*rad);ctx.scale(1,-1);ctx.font=Math.max(a,10/zoom)+'px Microsoft YaHei';ctx.fillText(s.text,0,0);ctx.restore()
 }else{path(s);ctx.stroke()}
 }
 if(compare!=='原图'){design.items.forEach(draw);row.check.guides.forEach(s=>draw(s,-1))}
 if(compare==='差异')bitmap(difference,1)
 if(anchor){ctx.fillStyle='#efae52';ctx.fillRect(anchor[0]-3/zoom,anchor[1]-3/zoom,6/zoom,6/zoom)}
 if(drag?.box){ctx.strokeStyle='#77dcc4';ctx.lineWidth=1/zoom;ctx.strokeRect(...drag.box)}
}
new ResizeObserver(fit).observe(canvas)
function point(e){
 let x=(e.offsetX-ox)/zoom,y=(oy-e.offsetY)/zoom,best=9/zoom,out=[x,y]
 if(snap&&!drag&&tool!=='选择'&&compare!=='原图')for(let s of design.items){
 if(hidden.has(s.layer))continue
 let [a,b,r,u,v]=s.v,pts=[[a,b]]
 if(s.kind==='line')pts.push([r,u],[(a+r)/2,(b+u)/2])
 if(s.kind==='arc')for(let t of [u,v])pts.push([a+r*Math.cos(t*rad),b+r*Math.sin(t*rad)])
 for(let p of pts){let dist=Math.hypot(x-p[0],y-p[1]);if(dist<best){best=dist;out=p}}
 }
 return out
}
function mode(name){
 tool=name;anchor=drag=null;selected.clear()
 for(let b of $('tools').children)b.classList.toggle('active',b.textContent===tool)
 paint();say(name==='选择'?'单击或框选，拖动移动图元，Ctrl 多选':name+' · 请依次点击两点，Esc 取消')
}
for(let name of ['选择','直线','矩形','圆','测量','校准'])button('tools',name,()=>mode(name))
function edit(items){
 if(design.kind!=='general'&&!confirm('手工编辑将解除本版本参数关联，历史版本可恢复。继续？'))return say('已取消')
 return apply({mode:'edit',items})
}
async function transform(name,dx=0,dy=0){
 if(!selected.size)throw Error('请先选择图元')
 let items=structuredClone(design.items),[x,y,X,Y]=row.check.bounds
 if(name==='复制'){let value=prompt('水平偏移, 垂直偏移','20,0');if(!value)return say('已取消')
 let pair=value.split(/[,，]/).map(Number);if(pair.length!==2||!pair.every(Number.isFinite))throw Error('偏移无效');[dx,dy]=pair}
 for(let i of [...selected].sort((a,b)=>b-a)){
 if(name==='删除'){items.splice(i,1);continue}
 let item=items[i]
 if(name==='复制'){item=structuredClone(item);item.uid='';items.push(item)}
 let v=item.v
 for(let j=0;j<(v.length===4?4:2);j+=2){
 if(name==='旋转')[v[j],v[j+1]]=[(x+X)/2-(v[j+1]-(y+Y)/2),(y+Y)/2+v[j]-(x+X)/2]
 else{v[j]+=dx;v[j+1]+=dy}
 }
 if(name==='旋转'&&item.kind==='arc')for(let k of [3,4])v[k]=(v[k]+90)%360
 if(name==='旋转'&&item.kind==='text')item.rotation=(item.rotation+90)%360
 }
 await edit(items)
}
for(let name of ['复制','旋转','删除'])button('tools',name,execute(()=>transform(name)))
button('tools','捕捉',e=>{snap=!snap;e.target.classList.toggle('active',snap)}).className='active'
button('tools','适合窗口',fit)
canvas.onwheel=e=>{
 e.preventDefault();let x=e.offsetX,y=e.offsetY,k=Math.min(1e6,Math.max(1e-6,zoom*(e.deltaY>0?.82:1/.82)))/zoom
 ox=x+(ox-x)*k;oy=y+(oy-y)*k;zoom*=k;paint()
}
canvas.onpointerdown=e=>{
 if(!design||busy)return
 let [x,y]=point(e)
 if(e.button===1||e.button===2){canvas.setPointerCapture(e.pointerId);drag={pan:true,x:e.offsetX,y:e.offsetY};return}
 if(tool==='选择'){
 if(compare==='原图')return
 let ix=-1
 ctx.save();ctx.resetTransform();ctx.lineWidth=12/zoom
 for(let i=design.items.length-1;i>=0;i--){
 let s=design.items[i];if(hidden.has(s.layer))continue
 path(s);if(ctx.isPointInStroke(x,y)||(s.kind==='text'&&ctx.isPointInPath(x,y))){ix=i;break}
 }
 ctx.restore()
 if(!e.ctrlKey&&!selected.has(ix))selected.clear()
 if(ix>=0){if(e.ctrlKey&&selected.has(ix))selected.delete(ix);else selected.add(ix)}
 drag={x,y,move:ix>=0};canvas.setPointerCapture(e.pointerId);paint();say('已选 '+selected.size+' 个图元');return
 }
 if(!anchor){anchor=[x,y];paint();return}
 let [a,b]=anchor;anchor=null;paint()
 let length=Math.hypot(x-a,y-b);if(!length)return
 if(tool==='测量')return say('距离 '+length.toFixed(3)+'   ΔX '+(x-a).toFixed(3)+'   ΔY '+(y-b).toFixed(3))
 if(tool==='校准'){
 let real=Number(prompt('请输入两点的实际距离（毫米）'))
 if(real>0)execute(()=>apply({mode:'scale',ratio:real/length}))()
 return
 }
 let items=design.items.slice()
 function add(kind,v){items.push({kind,v,layer:'草绘'})}
 if(tool==='直线')add('line',[a,b,x,y])
 if(tool==='圆')add('circle',[a,b,length])
 if(tool==='矩形')for(let line of [[a,b,x,b],[x,b,x,y],[x,y,a,y],[a,y,a,b]])add('line',line)
 execute(()=>edit(items))()
}
canvas.oncontextmenu=e=>e.preventDefault()
canvas.onpointermove=e=>{
 if(!design)return
 let [x,y]=point(e)
 $('coords').textContent='X  '+x.toFixed(2)+'    Y  '+y.toFixed(2)
 if(!drag)return
 if(drag.pan){ox+=e.offsetX-drag.x;oy+=e.offsetY-drag.y;drag.x=e.offsetX;drag.y=e.offsetY}
 else if(!drag.move)drag.box=[drag.x,drag.y,x-drag.x,y-drag.y]
 paint()
}
canvas.onpointercancel=()=>{drag=null;paint()}
canvas.onpointerup=e=>{
 if(!drag)return
 let d=drag,[x,y]=point(e);drag=null
 if(d.pan)return
 if(d.box)design.items.forEach((s,i)=>{
 let [a,b,u,v]=s.v
 let inside=(m,n)=>(m-x)*(m-d.x)<=0&&(n-y)*(n-d.y)<=0
 if(!hidden.has(s.layer)&&inside(a,b)&&(s.kind!=='line'||inside(u,v)))selected.add(i)
 })
 if(d.move&&Math.hypot(x-d.x,y-d.y)*zoom>4)execute(()=>transform('移动',x-d.x,y-d.y))()
 else say('已选 '+selected.size+' 个图元')
 paint()
}
window.onkeydown=e=>{
 if(busy||e.target.matches('input,textarea,select'))return
 if(e.key==='Escape')mode('选择')
 if(e.key==='Delete')execute(()=>transform('删除'))()
 if(e.ctrlKey&&e.key==='z')$('undo').click()
 if(e.ctrlKey&&e.key==='y')$('redo').click()
}
execute(async()=>{
 token=(await (await fetch('/session',{headers:{'X-Cad-Client':'web'}})).json()).token
 session=(await call('/api/v2/sessions',{client:'web',document:crypto.randomUUID()})).session
 let caps=await call('capabilities')
 if(caps.tokenplus_ready)models.selectedIndex=1
 models.onchange()
 if((await projects()).length)await openProject()
 else await create('我的第一张图')
})()
