"""Find the unique Nikon 640x424 preview, retaining its exact JPEG bytes."""
import struct


def dimensions(data,start):
    # Walk marker lengths, skipping APP/EXIF sections (which may contain JPEGs).
    i=start+2
    while i+8<len(data) and data[i]==255:
        code=data[i+1]
        if code==255:
            i+=1
            continue
        if code in (0xc0,0xc1,0xc2):
            h,w=struct.unpack_from(">HH",data,i+5)
            return w,h
        size=int.from_bytes(data[i+2:i+4],"big")
        if size<2 or code in (0xda,0xd9):
            break
        i+=size+2
    return None


def extract(data):
    pos=-1
    streams=[]
    while True:
        pos=data.find(b"\xff\xd8\xff",pos+1)
        if pos==-1:
            break
        wh=dimensions(data,pos)
        if wh:
            streams.append(dict(offset=pos,width=wh[0],height=wh[1]))
    matches=[s for s in streams if (s["width"],s["height"])==(640,424)]
    if len(matches)!=1:
        raise ValueError("640×424 图像不存在或不唯一")
    jpg=data
    row=matches[0]
    start=row["offset"]
    # The standalone preview may itself have APP segments with nested thumbnails.
    # Walk segment lengths, then scan entropy data with FF00 escaping and RST markers.
    pos=start+2
    while pos<len(jpg):
        if jpg[pos]!=255:
            raise ValueError("JPEG marker expected")
        while pos<len(jpg) and jpg[pos]==255:
            pos+=1
        marker=jpg[pos]
        pos+=1
        if marker==217:
            break
        if marker in (0,216):
            raise ValueError("unexpected marker")
        size=int.from_bytes(jpg[pos:pos+2],"big")
        if size<2:
            raise ValueError("invalid JPEG segment")
        pos+=size
        if marker==218:
            while True:
                pos=jpg.find(b"\xff",pos)
                if pos<0 or pos+1>=len(jpg):
                    raise ValueError("truncated JPEG")
                if jpg[pos+1] not in (0,*range(208,216)):
                    break
                pos+=2
    else:
        raise ValueError("missing EOI")
    return streams,jpg[start:pos]
