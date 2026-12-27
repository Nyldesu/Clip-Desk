# draws the installer's side picture from the app icon; run from the repo's top folder
import cv2,numpy as np,struct
d=open('launcher/app.ico','rb').read();n=struct.unpack('<H',d[4:6])[0];best=max((struct.unpack('<BBBBHHII',d[6+16*i:22+16*i]) for i in range(n)),key=lambda e:e[6]);ic=cv2.imdecode(np.frombuffer(d[best[7]:best[7]+best[6]],np.uint8),-1)
im=np.full((628,328,3),(0x20,0x1e,0x1e),np.uint8);s=cv2.resize(ic,(150,150),interpolation=3);a=s[:,:,3:]/255
im[180:330,89:239]=(s[:,:,:3]*a+im[180:330,89:239]*(1-a)).astype(np.uint8)
cv2.imwrite('build/side.bmp',im)
