"""Shared vector drawing commands for the handbook and offline HTML."""
from html import escape
from math import atan2,sin,cos
from functools import lru_cache

N,T,O,B,G,L,W="132E45 007B77 D95524 EEF6F6 496477 A3C2C7 FFFFFF".split()
@lru_cache
def plates():
    pages=[]
    def begin(title,sub):
        nonlocal ops
        ops=[]
        pages.append((title,sub,ops))
    ops=[]
    def txt(x,y,s,size=10,color=N,b=0):
        ops.append(('text',x,y,str(s),size,color,b))
    def rect(x,y,w,h,c):
        ops.append(('rect',x,y,w,h,c))
    def path(x,y,u,v,c=L,w=1,head=False):
        ops.append(('line',x,y,u,v,c,w))
        if head:
            a=atan2(y-v,x-u)
            for d in (-.5,.5):path(u,v,u+5*cos(a+d),v+5*sin(a+d),c,w)
    def circ(x,y,r,c=T):
        ops.append(('circle',x,y,r,c))
    def tile(x,y,n,sz,kernel=False,spot=False):
        rect(x,y,sz,sz,L)
        d=(sz-1)/n
        for r in range(n):
            for j in range(n):
                color=(T if (j+r*2)%4 else N) if kernel else W
                if spot and r==j==n//2:color=O
                rect(x+1+j*d,y+1+r*d,d-.8,d-.8,color)
    def deck(x,y,count):
        for j in reversed(range(min(count,4))):
            tile(x+j*4,y-j*3,4,34,False,j==0)
    def banner(y,s):
        rect(40,y,515,26,N)
        txt(297,y+17,s,10,W,1)
    begin("光流网络分层总图","从上向下读。尺寸按通道 × 高 × 宽排列，图中仅画出部分通道和神经元。")
    banner(140,"网络层                      层内结构                       输出形状                    单样本输出值")
    rows=[
        ("双帧输入","前帧与后帧各占一个通道","2 × 32 × 32","2 048"),
        ("Conv1","8 个核，每核 2 张切片","8 × 32 × 32","8 192"),
        ("Conv2","16 个核，每核 8 张切片","16 × 16 × 16","4 096"),
        ("Conv3","16 个核，每核 16 张切片","16 × 16 × 16","4 096"),
        ("Conv4","32 个核，每核 16 张切片","32 × 8 × 8","2 048"),
        ("GAP","每通道 64 个值取平均","32 × 1 × 1","32"),
        ("展平","保持顺序，移除空间轴","32","32"),
        ("FC1","16 个神经元，各连 32 项","16","16"),
        ("FC2","两个线性神经元","2","Δx，Δy")]
    for i,(name,desc,shape,num) in enumerate(rows):
        y=198+60*i
        if i%2==0:rect(40,y-28,515,56,B)
        txt(83,y+1,name,11,N,1)
        if i in (1,2,3,4,7):txt(83,y+15,"+ ReLU",9,T)
        if i<5:deck(131,y-12,2 if not i else 4)
        else:
            for j in range(2 if i==8 else 5):circ(135+j*(30 if i==8 else 9),y,4,O if i==8 else T)
        txt(265,y+4,desc,9.7)
        txt(405,y+4,shape,10,T,1)
        txt(510,y+4,num,10,N,1)
    for i in range(8):path(83,217+i*60,83,232+i*60,T,1.2,True)
    txt(297,736,"小方格代表一个空间位置，叠放的网格代表多个通道，圆点代表标量。",11,G)
    txt(297,764,"每个卷积核覆盖全部输入通道，生成一个输出通道。全网共 8 842 个可训练参数。",10,T,1)
    for pair in range(2):
        begin(["Conv1 与 Conv2 的通道连接","Conv3 与 Conv4 的通道连接"][pair],
              "每行画一个输入通道及其核切片。各行的乘积和合并后只加一次偏置，再经过 ReLU。")
        for part in range(2):
            k=pair*2+part
            ci,co,h,l,s=[(2,8,32,32,1),(8,16,32,16,2),(16,16,16,16,1),(16,32,16,8,2)][k]
            top=140+part*322
            banner(top,f"Conv{k+1} + ReLU     /     输入 {ci} × {h} × {h}       →       步长 {s}，补零 1       →       输出 {co} × {l} × {l}")
            for x,t in [(85,'输入通道'),(177,'核 0 的切片'),(265,'局部乘加'),(379,'输出神经元'),(508,'输出通道')]:
                txt(x,top+48,t,10,T,1)
            cy=top+137
            for j in (0,1):
                y=cy-40+80*j
                tile(64,y-21,5,42)
                for a in range(3):
                    for b in range(3):rect(73.2+8.2*a,y-11.8+8.2*b,7.4,7.4,"FFBF91")
                txt(85,y+34,f"X[{j}]",9)
                txt(130,y+4,"×",15,G)
                tile(160,y-17,3,34,True)
                txt(177,y+34,f"W[0,{j}]",9)
                path(202,y,238,y,T,1.3,True)
                rect(240,y-12,50,24,B)
                txt(265,y+4,"9 项求和",9,T)
                path(290,y,334,cy,T,1.2,True)
            if ci>2:
                txt(180,cy+4,f"另有 {ci-2} 路同样计算",9,G)
                path(241,cy,331,cy,L,1,True)
            circ(349,cy,16,N)
            txt(349,cy+5,"Σ",13,W,1)
            txt(349,cy-46,"偏置 b[0]",9,G)
            path(349,cy-38,349,cy-18,G,1,True)
            path(365,cy,381,cy,T,1,True)
            rect(383,cy-13,42,26,T)
            txt(404,cy+4,"ReLU",10,W,1)
            path(426,cy,442,cy,T,1,True)
            circ(450,cy,6,O)
            path(457,cy,481,cy,O,1.2,True)
            tile(484,cy-24,5,48,False,True)
            txt(508,cy+39,"A[0]",10,N,1)
            txt(421,cy+66,f"橙点对应通道 0 的一个位置",9,O)
            rect(40,top+227,515,70,B)
            txt(297,top+246,f"一个完整卷积核含 {ci} 张 3×3 切片，共 {9*ci} 个权重。每个输出通道另有 1 个偏置。",10)
            txt(297,top+267,f"同一核滑动 {l*l:,} 次，生成 {l}×{l} 个神经元输出。换用 {co} 组独立参数，得到 {co} 张特征图。",10)
            txt(297,top+287,f"整层参数  {co} × ({9*ci} + 1) = {co*(9*ci+1):,}       /       输出神经元  {co} × {l} × {l} = {co*l*l:,}",10,T,1)
    begin("从通道到位移神经元","GAP 在各通道内部求平均，展平保留顺序。全连接层随后学习跨通道的组合。")
    banner(140,"GAP + 展平     /     32 × 8 × 8     →     32 × 1 × 1     →     长度 32 的向量")
    for x,t in [(93,"Conv4 通道"),(214,"固定平均"),(327,"通道均值"),(464,"展平后")]:txt(x,190,t,10,T,1)
    for i,j in enumerate((0,1,31)):
        y=224+61*i
        tile(72,y-21,8,42)
        txt(56,y+4,j,9,G)
        path(120,y,165,y,T,1,True)
        rect(167,y-13,94,26,B)
        txt(214,y+4,"64 项之和 / 64",10)
        path(264,y,306,y,T,1,True)
        circ(327,y,14,T)
        txt(327,y+3,f"g{j}",9,W,1)
        path(344,y,420,y,G,1,True)
        rect(422,y-12,84,24,B)
        txt(464,y+4,f"向量第 {j} 项",10)
    txt(298,389,"省略通道 2 至 30。每条路径独立计算，没有卷积核、可训练权重或偏置。",10,G)
    banner(410,"FC1 + ReLU     /     32 → 16                         FC2 线性读出     /     16 → 2")
    for x,t in [(96,"32 个输入"),(290,"16 个隐藏神经元"),(493,"2 个输出")]:txt(x,463,t,10,T,1)
    for i in range(5):
        for j in range(4):path(96,494+i*40,290,503+j*47,L,.7)
    for i in range(4):
        for j in range(2):path(290,503+i*47,493,535+77*j,L,.8)
    for i in range(5):path(96,494+i*40,290,550,T,1.5)
    for j in range(2):path(290,550,493,535+77*j,O,1.5)
    for i,j in enumerate((0,1,2,3,31)):
        circ(96,494+i*40,14,T)
        txt(96,498+i*40,f"g{j}",9,W,1)
    for i,j in enumerate((0,1,2,15)):
        circ(290,503+i*47,17,T if i==1 else N)
        txt(290,507+i*47,f"h{j}",10,W,1)
    for j in range(2):
        circ(493,535+77*j,20,O)
        txt(493,540+77*j,["Δx","Δy"][j],13,W,1)
    txt(297,700,"以 h1 为例，实际接收全部 32 个输入。图中只展开部分节点，连线颜色用于追踪路径。",10,G)
    txt(297,728,"FC1    每个隐藏神经元有 32 个权重和 1 个偏置，经过 ReLU。共 528 个参数。",10,N,1)
    txt(297,753,"FC2    每个输出神经元有 16 个权重和 1 个偏置，保留正负位移。共 34 个参数。",10,N,1)
    return pages

def html_atlas():
    parts=['<section class="panel" id="layer-atlas"><h2>网络结构图集 · 从通道到神经元</h2><p>图中只展开部分神经元。窄屏可左右滑动，点击图下按钮查看对应层的实际数值。</p>']
    for k,(title,sub,ops) in enumerate(plates()):
        parts.append(f'<h3>0{k+1}　{title}</h3><p>{sub}</p><div style="overflow:auto"><svg viewBox="34 132 527 648" style="min-width:590px;max-width:850px;width:100%;display:block;margin:auto" role="img" aria-label="{title}">')
        for kind,x,y,*q in ops:
            if kind=='text':
                s,size,c,b=q
                tag=f'<text x="{x}" y="{y}" text-anchor="middle" fill="#{c}" font-size="{size}" font-weight="{700 if b else 400}">{escape(s)}</text>'
            elif kind=='rect':
                w,h,c=q
                tag=f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#{c}"/>'
            elif kind=='line':
                u,v,c,w=q
                tag=f'<line x1="{x}" y1="{y}" x2="{u}" y2="{v}" stroke="#{c}" stroke-width="{w}"/>'
            else:
                r,c=q
                tag=f'<circle cx="{x}" cy="{y}" r="{r}" fill="#{c}"/>'
            parts.append(tag)
        parts.append('</svg></div><div class="bar">')
        for i in [[0],[1,2],[3,4],[5,6,7]][k]:
            name=['双帧输入','Conv1','Conv2','Conv3','Conv4','GAP','FC1','FC2'][i]
            parts.append(f"""<button onclick="go({i});$('title').scrollIntoView()">查看 {name} ↑</button>""")
        parts.append('</div>')
    return ''.join(parts)+'</section>'
