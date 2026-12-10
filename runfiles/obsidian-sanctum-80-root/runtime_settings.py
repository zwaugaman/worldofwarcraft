"""Preserve the normal real-time idle allowance in this accelerated realm."""
import re


def scaled_transport(text, speed):
    pattern=r'(?m)^SocketTimeOutTimeActive\s*=\s*(\d+)\s*$'
    found=re.findall(pattern,text)
    if len(found)!=1:raise RuntimeError('Owned active-session timeout setting is ambiguous')
    current=int(found[0]);desired=round(60000*speed)
    # Preserve an explicit custom value. The launcher-generated1x default is
    # the only setting this task needs to scale; zero also remains disabled.
    if current!=60000 or current==desired:return text,None
    return re.sub(pattern,'SocketTimeOutTimeActive = '+str(desired),text),{'original':current,'applied':desired,'speed':speed}
