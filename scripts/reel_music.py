"""Reel 的原創喜劇配樂（程式合成、無取樣，沒有版權問題）。一次合成一段 8 秒，交給 `daily_post.py compile --music`。

用法：python scripts/reel_music.py out.wav hit chaos_end sting [transpose]
  hit        重擊秒數（踩下去、伸手、撞上的那一刻）；之前是偷偷摸摸的踮腳撥弦
  chaos_end  慌亂快板結束、換成對看停頓的秒數
  sting      尷尬收尾音的秒數
  transpose  移調半音（兩段片段用不同值才不會一模一樣）

秒數要 0 < hit < chaos_end < sting <= 7.5。兩段片段的 Reel 要合成兩個檔、`--music a.wav b.wav`；
只給一個檔，compile 會用靜音補滿後半段。
"""
import sys, numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter
SR=48000; D=8.0; rng=np.random.default_rng(7)
out,hit,chaos_end,sting=sys.argv[1],*map(float,sys.argv[2:5]); tr=int(sys.argv[5]) if len(sys.argv)>5 else 0
if not 0<hit<chaos_end<sting<=7.5: sys.exit("秒數要 0 < hit < chaos_end < sting <= 7.5")
mix=np.zeros((int(SR*(D+1)),2)); f=lambda m:440*2**((m+tr-69)/12)
def put(x,t,g=1,pan=0):
    i=int(t*SR); x=x[:len(mix)-i]
    mix[i:i+len(x),0]+=x*g*np.sqrt((1-pan)/2); mix[i:i+len(x),1]+=x*g*np.sqrt((1+pan)/2)
def pluck(m,d=.5):
    n=int(SR*d); p=int(SR/f(m)); b=np.convolve(rng.uniform(-1,1,p),np.ones(4)/4,'same')
    x=np.zeros(n); x[:p]=b[:n]
    a=np.zeros(p+2); a[0]=1; a[p]=a[p+1]=-.494
    y=lfilter([1],a,x); return y/np.abs(y).max()*np.minimum(1,np.linspace(1,0,n)*4)
def marimba(m,d=.4):
    t=np.arange(int(SR*d))/SR; w=2*np.pi*f(m)*t
    return (np.sin(w)*np.exp(-9*t)+.35*np.sin(3.93*w)*np.exp(-28*t))*np.minimum(1,t*400)
def tuba(m,d=.22):
    t=np.arange(int(SR*d))/SR; w=2*np.pi*f(m)*t
    return sum(np.sin(k*w)/k**1.4 for k in range(1,7))*np.minimum(1,t*60)*np.minimum(1,(d-t)*30)*.6
def wah(m,d,bend=0):
    t=np.arange(int(SR*d))/SR; fr=f(m)*2**(bend*(t/d)**2/12)*(1+.012*np.sin(2*np.pi*6*t)*(t>.15))
    ph=2*np.pi*np.cumsum(fr)/SR; op=.25+.75*np.sin(np.pi*np.minimum(1,t/d*1.1))**2
    x=sum(np.sin(k*ph)*op**(k*.55)/k**.8 for k in range(1,11)); return x*np.minimum(1,t*40)*np.minimum(1,(d-t)*12)*.45
def shaker():
    t=np.arange(int(SR*.06))/SR; b,a=butter(2,6000/(SR/2),'high'); return lfilter(b,a,rng.normal(size=len(t)))*np.exp(-60*t)*.4
def boom():
    t=np.arange(int(SR*.6))/SR; return np.sin(2*np.pi*(55*t+30*(1-np.exp(-18*t))/3))*np.exp(-6*t)
# 1 偷偷摸摸：小調踮腳撥弦
line=[45,None,52,51,48,None,51,None,45,48,52,57,56,None,52,None]; t=0;i=0
while t<hit-.12:
    m=line[i%16]
    if m: put(pluck(m,.4),t,.8,-.2); put(marimba(m+24,.25),t,.28,.3)
    if i%2: put(shaker(),t,.35,.4)
    t+=.25;i+=1
# 2 踩下去：重擊
put(boom(),hit,1.1)
for m in (45,51,57,63,69): put(pluck(m,.8),hit,.5); put(marimba(m+12,.6),hit,.3)
# 3 慌亂快板
run=[69,72,71,74,72,75,74,77,76,79,77,80,79,82,81,84]; t=hit+.25;i=0
while t<chaos_end-.05:
    put(marimba(run[i%16],.2),t,.5,.35 if i%2 else -.35)
    if i%2==0: put(tuba(45 if i%4==0 else 52,.16),t,.6)
    put(shaker(),t,.45,.2); t+=.125;i+=1
# 4 抓包對看：停頓、低音
put(tuba(40,.35),chaos_end,.8); t=chaos_end+.5;i=0
while t<sting-.15:
    put(pluck([45,46][i%2],.4),t,.75); put(marimba([69,70][i%2],.3),t,.25,.3); t+=.5;i+=1
# 5 尷尬收尾
r=max(.24,(7.75-sting)/3.4)
put(wah(60,r*.85),sting,.6,-.1); put(wah(59,r*.85),sting+r,.6,.1); put(wah(57,r*1.35,-3),sting+2*r,.65); put(tuba(45,.3),sting+2*r,.6)
x=mix.copy()
for d,g in ((.031,.18),(.053,.13),(.089,.08)): k=int(d*SR); x[k:]+=mix[:-k,::-1]*g
x=x[:int(SR*D)]; x[-int(.12*SR):]*=np.linspace(1,0,int(.12*SR))[:,None]
x=np.tanh(x/np.abs(x).max()*1.6)*.8
wavfile.write(out,SR,(x*32767).astype(np.int16))
