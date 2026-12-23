"""python vibration_demo.py [windows.csv]   Requires NumPy.
CSV columns: run,split,label,x0,...,x255. One window per row, units g.
Run without arguments to generate synthetic data. Outputs go in a new folder.
"""
import csv
import sys
import tempfile
from pathlib import Path
import numpy as np

N = 256
FIELDS = ["run","split","label"] + [f"x{i}" for i in range(N)]

def simulate(path):
    rng = np.random.default_rng(42)
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        for run in range(30):
            split = "train" if run < 18 else "val" if run < 24 else "test"
            t = np.arange(20*N)/2048
            freq = rng.uniform(45,75)
            x = rng.uniform(.15,.36)*np.sin(2*np.pi*freq*t)
            x += rng.normal(0,.05,len(t))
            for a in x.reshape(-1,N):
                if run%2:
                    a[rng.integers(0,N,4)] += rng.uniform(.15,.75,4)
                writer.writerow([run,split,run%2,*a.astype("f")])

def read(path):
    runs = {}
    sets = {s:[] for s in ("train","val","test")}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f)
        if next(rows) != FIELDS:
            raise ValueError("Incorrect CSV header")
        for run,s,y,*values in rows:
            if not run or runs.setdefault(run,s) != s or y not in ("0","1") or len(values)!=N:
                raise ValueError("Check run split, label and window length")
            sets[s].append((values,int(y)))
    for s,rows in sets.items():
        if {y for _,y in rows}!={0,1}:
            raise ValueError(f"{s} needs both classes")
        x,y = zip(*rows)
        x = np.array(x,dtype="f")
        if not np.isfinite(x).all():
            raise ValueError("Invalid sensor value")
        yield x,np.array(y)

def features(x):
    z = x-x.mean(1,keepdims=True)
    return np.stack([np.sqrt((z*z).mean(1)),abs(z).max(1),
                     abs(np.diff(z)).mean(1)],axis=1)

def predict(x,w,b,v,c):
    h = np.maximum(0,x@w+b)
    return h,1/(1+np.exp(-np.clip(h@v+c,-40,40)))

def train(data,history=None):
    (x,y),(a,t),_ = data
    rng = np.random.default_rng(7)
    w,b,v,c = rng.normal(0,.5,(3,8)),np.zeros(8),rng.normal(0,.5,8),np.zeros(1)
    best = float("inf")
    for epoch in range(1,401):
        h,p = predict(x,w,b,v,c)
        d = (p-y)/len(y)
        g = d[:,None]*v*(h>0)
        w -= .1*x.T@g
        b -= .1*g.sum(0)
        v -= .1*h.T@d
        c -= .1*d.sum()
        _,p = predict(a,w,b,v,c)
        loss = -np.mean(t*np.log(p+1e-12)+(1-t)*np.log(1-p+1e-12))
        if history is not None:
            u = predict(x,w,b,v,c)[1]
            train_loss = -np.mean(y*np.log(u+1e-12)+(1-y)*np.log(1-u+1e-12))
            history.append((epoch,float(train_loss),float(loss)))
        if loss < best:
            best = loss
            params = [u.astype("f") for u in (w,b,v,c)]
            step = epoch
    scores = predict(a,*params)[1]
    def f1(q):
        hit = scores>=q
        return 2*t[hit].sum()/(hit.sum()+t.sum())
    threshold = max(np.arange(1,20)/20,key=f1)
    print("epoch",step,"val BCE",round(best,5),"threshold",threshold)
    return params,np.float32(threshold)

def array(name,x):
    vals = ",".join(f"{u:.9e}f" for u in np.ravel(x))
    return f"static const float {name}[]={{"+vals+"};\n"

def export(folder,mu,sd,params,q,raw,scores):
    with (folder/"vibration.h").open("w") as f:
        f.write("#ifndef VIBRATION_H\n#define VIBRATION_H\n#include <math.h>\n")
        for name,x in zip(("vm_mu","vm_sd","vm_w","vm_b","vm_v","vm_c"),(mu,sd,*params)):
            f.write(array(name,x))
        f.write(f"#define VM_THRESHOLD {q:.9e}f\n")
        f.write("""static inline float vm_score(const float x[256]){
    float mean=0, sum=0, peak=0, diff=0;
    for(int i=0;i<256;i++) mean+=x[i]/256;
    for(int i=0;i<256;i++){
        float z=x[i]-mean;
        sum+=z*z;
        peak=fmaxf(peak,fabsf(z));
        if(i) diff+=fabsf(x[i]-x[i-1]);
    }
    float a[]={sqrtf(sum/256),peak,diff/255};
    for(int i=0;i<3;i++) a[i]=(a[i]-vm_mu[i])/vm_sd[i];
    float s=vm_c[0];
    for(int j=0;j<8;j++){
        float h=vm_b[j];
        for(int i=0;i<3;i++) h+=a[i]*vm_w[8*i+j];
        s+=vm_v[j]*fmaxf(h,0);
    }
    return 1/(1+expf(-s));
}
#endif
""")
    with (folder/"check.c").open("w") as f:
        f.write('#include "vibration.h"\n#include <stdio.h>\n')
        f.write(array("samples",raw)+array("ref",scores))
        f.write("""int main(void){
    float worst=0;
    for(unsigned i=0;i<sizeof(ref)/sizeof(float);i++){
        float p=vm_score(samples+i*256);
        if(!isfinite(p) || (p>=VM_THRESHOLD)!=(ref[i]>=VM_THRESHOLD)) return 1;
        worst=fmaxf(worst,fabsf(p-ref[i]));
    }
    printf("max error %.8g\\n",worst);
    return worst>1e-5f;
}
""")

def main():
    folder=Path(tempfile.mkdtemp(prefix="vibration_",dir="."))
    print(folder.resolve())
    if len(sys.argv)==1:
        path=folder/"windows.csv"
        simulate(path)
    else:
        path=Path(sys.argv[1])
    raw=list(read(path))
    x=features(raw[0][0])
    mu,sd=x.mean(0),x.std(0).clip(min=1e-6)
    data=[((features(a)-mu)/sd,y) for a,y in raw]
    history=[]
    params,q=train(data,history)
    np.savetxt(folder/"history.csv",history,delimiter=",",header="epoch,train_bce,val_bce",comments="")
    valid,truth=data[1]
    scores=predict(valid,*params)[1]
    with (folder/"thresholds.csv").open("w",newline="") as f:
        rows=csv.writer(f)
        rows.writerow(["threshold","TP","FP","FN","F1"])
        for th in np.arange(1,20)/20:
            hit=scores>=th
            tp=int(truth[hit].sum())
            rows.writerow([th,tp,int(hit.sum())-tp,int(truth.sum())-tp,2*tp/(hit.sum()+truth.sum())])
    x,y=data[2]
    p=predict(x,*params)[1]
    print("test rows=true cols=predicted")
    print(np.bincount(2*y+(p>=q),minlength=4).reshape(2,2))
    np.savetxt(folder/"predictions.csv",np.column_stack([y,p,p>=q]),delimiter=",",
               header="label,score,prediction",comments="")
    export(folder,mu,sd,params,q,raw[2][0],p)

if __name__=="__main__":
    main()
