# makes app/assets/emoji.zip from the Noto Color Emoji font (needs fonttools); run from the repo's top folder
from fontTools.ttLib import TTFont
import zipfile
f=TTFont('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf');print(f['name'].getDebugName(5),'|',f['name'].getDebugName(13))
seqs={}
for cp,g in f.getBestCmap().items(): seqs.setdefault(g,[]).append((cp,))
import itertools
for _ in range(3):
  for lk in f['GSUB'].table.LookupList.Lookup:
    for st in lk.SubTable:
      st=getattr(st,'ExtSubTable',st)
      if not hasattr(st,'ligatures'): continue
      for first,ligs in st.ligatures.items():
        for l in ligs:
          for c in itertools.product(*[seqs.get(x,[])[:3] for x in [first]+l.Component]):
            s=sum(c,())
            if s not in seqs.setdefault(l.LigGlyph,[]) and len(seqs[l.LigGlyph])<6: seqs[l.LigGlyph].append(s)
strike=f['CBDT'].strikeData[0]; out={}
for g,ss in seqs.items():
  d=strike.get(g)
  if d is None or not getattr(d,'imageData',None): continue
  for s in ss:
    s=tuple(c for c in s if c!=0xFE0F)
    if not s or (len(s)==1 and (s[0]<0x80 or s[0]>=0xE000 and s[0]<0x1F000 or s[0] in(0x200D,0x20E3,0xA9,0xAE,0x2122))): continue
    out['-'.join('%x'%c for c in s)]=d.imageData
with zipfile.ZipFile('app/assets/emoji.zip','w',zipfile.ZIP_STORED) as z:
  for k in sorted(out): z.writestr(zipfile.ZipInfo(k+'.png',(2024,1,1,0,0,0)),out[k])
print(len(out),max(k.count('-')+1 for k in out))
for t in ['😂','❤️','🔥','👨‍👩‍👧','🇸🇬','👍🏽','1️⃣','❤️‍🔥','🏴‍☠️','💯','⭐','🫠']: print(t,'-'.join('%x'%ord(c) for c in t if c!='\ufe0f') in out)
