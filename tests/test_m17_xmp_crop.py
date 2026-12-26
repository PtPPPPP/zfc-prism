"""Run the shared CRD hook and the ROM format/append routines on a DX writer."""
import xml.etree.ElementTree as ET

import pytest

from test_m17_precapture import Machine, BASE, R
from zfc_prism.loader.photo_fx import CRD_SITE
from zfc_prism.loader.xmp_crop import CRS, SIZES, crop_xml

CLOSE = b"</rdf:Description>"


def emit(mask, grain, room=900, overflow=0, area=0):
    m=Machine(True)
    m.services[0x1045d964]=area
    fx=BASE+m.info["fx"]["fx_state"]
    m.put(fx+20,1,4,grain)
    m.put(BASE+m.info["view"]["state"]+64,mask)
    m.put(R,R+4096,room,overflow)
    m.run(CRD_SITE,end=CRD_SITE+12,regs={4:R+128,7:R})
    size=m.get(R)-R-4096
    assert m.get(R+8)==overflow and size<=room
    return bytes(m.u.mem_read(R+4096,size))


@pytest.mark.parametrize("grain",[0,1])
@pytest.mark.parametrize("mask",range(5))
def test_crd_chain(mask,grain):
    data=emit(mask,grain)
    root=ET.fromstring(b'<rdf:RDF xmlns:rdf="urn:rdf" xmlns:crd="urn:crd"><rdf:Description>'+
                       data+b'</rdf:RDF>')
    assert len(root)==1+bool(mask)
    assert [int(x.text) for x in root[0]]==([40,40,65] if grain else [])
    if mask:
        block={x.tag.removeprefix("{"+CRS+"}"):x.text for x in root[1]}
        assert block["HasCrop"]=="True"
        w,h=SIZES[mask-1]
        for key,extent,source,sign in (("Top",h,3712,-1),("Bottom",h,3712,1),
                                       ("Left",w,5568,-1),("Right",w,5568,1)):
            assert block["Crop"+key]==f"{(source+sign*extent)/(2*source):.6f}"


def test_low_space_and_native_area():
    assert emit(1,1,80)==CLOSE
    assert emit(1,1,overflow=1)==CLOSE
    assert emit(1,0,area=2)==emit(1,0,area=4)==CLOSE
    stock=emit(0,1)
    n=len(stock)+len(crop_xml(SIZES[0]))
    assert emit(1,1,n)==stock
    assert emit(1,1,n+1)==emit(1,1)
