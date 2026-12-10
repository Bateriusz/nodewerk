"""Strict read-only AMD64 PE resource inspection shared by exporter and delivery."""
import struct

import nwp_package

RT_RCDATA = 10
PACKAGE_ID = 100
IMAGE_MAX = nwp_package.MAX_PACKAGE_BYTES + 32*1024*1024


def embedded_package(image):
    """Read exactly one RT_RCDATA/100 from a PE32+ image, never execute it."""
    return embedded_resource(image,RT_RCDATA,PACKAGE_ID,nwp_package.MAX_PACKAGE_BYTES)


def embedded_resource(image,resource_type,resource_id,maximum):
    """Read an exact singleton type/id/language, preserving the RCDATA contract."""
    def take(fmt,at,end):
        size=struct.calcsize(fmt)
        if not 0<=at<=end-size:
            raise ValueError("truncated PE resource directory")
        return struct.unpack_from(fmt,image,at)
    end=len(image)
    if image[:2]!=b"MZ":raise ValueError("not a Windows executable")
    pe,=take("<I",0x3c,end)
    if image[pe:pe+4]!=b"PE\0\0":raise ValueError("invalid PE signature")
    machine,count=take("<HH",pe+4,end)
    optional_size,=take("<H",pe+20,end)
    optional=pe+24
    headers=optional+optional_size
    magic,=take("<H",optional,end)
    if machine!=0x8664 or magic!=0x20b or not 1<=count<=96 or not optional_size>=136:
        raise ValueError("expected bounded AMD64 PE32+ headers")
    number,=take("<I",optional+108,end)
    if number<3:raise ValueError("missing PE resource directory")
    rva,length=take("<II",optional+128,end)
    if not length or length>IMAGE_MAX:raise ValueError("missing PE resource directory")
    layout=[]
    for i in range(count):
        virtual,size,raw=take("<III",headers+i*40+12,end)
        if size and not 0<raw<=end-size:raise ValueError("invalid PE section extent")
        layout.append((virtual,size,raw))
    def offset(address,size):
        hits=[raw+address-virtual for virtual,bound,raw in layout
              if 0<=address-virtual<=bound-size]
        if len(hits)!=1:raise ValueError("invalid or overlapping PE resource mapping")
        return hits[0]
    root=offset(rva,length)
    limit=root+length
    def entries(relative):
        at=root+relative
        names,ids=take("<HH",at+12,limit)
        count=names+ids
        if not 1<=count<=4096:raise ValueError("invalid PE resource table length")
        result=[take("<II",at+16+8*i,limit) for i in range(count)]
        if len({key for key,_ in result})!=count:raise ValueError("duplicate PE resource identity")
        return dict(result)
    def child(entry):
        if entry is None or not entry&0x80000000:raise ValueError("missing PE resource table")
        return entries(entry&0x7fffffff)
    resources=child(entries(0).get(resource_type))
    if set(resources)!={resource_id}:raise ValueError("expected only the whole-film RCDATA resource")
    languages=child(resources[resource_id])
    if len(languages)!=1:raise ValueError("duplicate PE package languages")
    language,entry=next(iter(languages.items()))
    if language>0xffff or entry&0x80000000:raise ValueError("invalid PE resource leaf")
    address,size=take("<II",root+entry,limit)
    if not 0<size<=maximum:raise ValueError("invalid embedded package size")
    found=offset(address,size)
    if not root<=found<=limit-size:raise ValueError("PE package outside its resource extent")
    return image[found:found+size]
