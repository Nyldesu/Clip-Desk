# draws app.ico; run inside launcher/
import cv2,numpy as np,struct
S=1024;im=np.zeros((S,S,4),np.uint8)
def rr(x0,y0,x1,y1,r,c):
    m=np.zeros((S,S),np.uint8);cv2.rectangle(m,(x0+r,y0),(x1-r,y1),255,-1);cv2.rectangle(m,(x0,y0+r),(x1,y1-r),255,-1)
    for p in((x0+r,y0+r),(x1-r,y0+r),(x0+r,y1-r),(x1-r,y1-r)):cv2.circle(m,p,r,255,-1)
    im[m>0]=c
rr(32,32,991,991,200,(74,72,72,255));rr(330,170,694,854,70,(247,245,245,255))
cv2.fillConvexPoly(im,np.array([[455,410],[455,614],[625,512]]),(74,72,72,255))
d=[]
for n in(16,20,24,32,48,64,128,256):d.append((n,cv2.imencode('.png',cv2.resize(im,(n,n),interpolation=cv2.INTER_AREA))[1].tobytes()))
o=struct.pack('<HHH',0,1,len(d));p=6+16*len(d)
for n,b in d:o+=struct.pack('<BBBBHHII',n%256,n%256,0,0,1,32,len(b),p);p+=len(b)
open('app.ico','wb').write(o+b''.join(b for _,b in d))
