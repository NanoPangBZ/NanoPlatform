"""Two-frame displacement CNN. NumPy only. Run to check derivatives, not to train."""
import numpy as np

def conv(x,w,b,s):
    pad=np.pad(x,((0,0),(0,0),(1,1),(1,1)))
    patches=np.lib.stride_tricks.sliding_window_view(pad,(3,3),axis=(2,3))[:,:,::s,::s]
    return np.einsum('ncyxij,ocij->noyx',patches,w)+b[None,:,None,None],patches

def conv_backward(dz,x,w,patches,s):
    dw=np.einsum('noyx,ncyxij->ocij',dz,patches)
    db=dz.sum((0,2,3))
    n,c,h,l=x.shape
    dx=np.zeros((n,c,h+2,l+2))
    for i in range(3):
        for j in range(3):
            dx[:,:,i:i+h:s,j:j+l:s]+=np.einsum('noyx,oc->ncyx',dz,w[:,:,i,j])
    return dx[:,:,1:-1,1:-1],dw,db

def run(x,target,p,backward=True):
    a=[x]
    z=[]
    patches=[]
    steps=[1,2,1,2]
    for k,s in enumerate(steps):
        y,r=conv(a[-1],p[2*k],p[2*k+1],s)
        z.append(y)
        patches.append(r)
        a.append(np.maximum(y,0))
    g=a[-1].mean((2,3))
    u,b,v,c=p[8:]
    h=np.maximum(g@u.T+b,0)
    out=h@v.T+c
    err=out-target
    loss=np.mean(err**2)
    if not backward:
        return loss
    dy=err/len(x)
    dh=dy@v
    dr=dh*(h>0)
    dg=dr@u
    grads=[None]*8+[dr.T@g,dr.sum(0),dy.T@h,dy.sum(0)]
    da=np.broadcast_to(dg[:,:,None,None]/64,a[-1].shape)
    traces=[]
    for k in reversed(range(4)):
        dz=da*(z[k]>0)
        dx,dw,db=conv_backward(dz,a[k],p[2*k],patches[k],steps[k])
        grads[2*k:2*k+2]=[dw,db]
        traces.insert(0,(z[k],da,dz,dx,dw,db))
        da=dx
    return loss,grads,da,traces,g,h,out,dy,dh,dr,dg

def example():
    rng=np.random.default_rng(23)
    frame=rng.integers(0,256,(2,34,34))/255.
    x=np.stack([frame[:,:32,:32],frame[:,1:33,:32]],axis=1)
    target=np.array([[0.,-1.],[0.,-1.]])
    p=[]
    for shape in [(8,2,3,3),(16,8,3,3),(16,16,3,3),(32,16,3,3),(16,32),(2,16)]:
        p.extend([rng.normal(size=shape)*np.sqrt(2/np.prod(shape[1:])),np.zeros(shape[0])])
    result=run(x,target,p)
    loss,grads,dx=result[:3]
    checks=[]
    for name,tensor,grad in zip(['X']+[f'{k}{j}' for j in range(1,7) for k in 'Wb'],[x]+p,[dx]+grads):
        idx=np.unravel_index(abs(grad).argmax(),grad.shape)
        prev=tensor[idx]
        eps=1e-6
        tensor[idx]=prev+eps
        hi=run(x,target,p,False)
        tensor[idx]=prev-eps
        lo=run(x,target,p,False)
        tensor[idx]=prev
        numeric=(hi-lo)/(2*eps)
        checks.append((name,float(grad[idx]),float(numeric),float(abs(grad[idx]-numeric))))
    return x,target,p,result,checks

if __name__=='__main__':
    x,target,p,result,checks=example()
    print('Parameters',sum(a.size for a in p),'MSE',result[0])
    print('tensor analytic numeric abs_error')
    for row in checks:
        print(*row)
    assert max(row[3] for row in checks)<1e-6
