"""Find a solid text ink hypothesis only with attributable native pixels."""
from collections import Counter


def spread(a,b):
    return max(abs(c-d) for c,d in zip(a,b))


def infer_ink(rendered,reference,under):
    if rendered.width*rendered.height > 300_000:
        return None,"Solid-ink calibration is limited to small local paint regions"
    if any(hi!=lo for lo,hi in under.getextrema()):
        return None,"Backdrop is not a single verified color"
    bg=under.getpixel((0,0))
    paint=list(rendered.getdata())
    source=list(reference.getdata())
    width,height=rendered.size
    occupied=[i for i,p in enumerate(paint) if spread(p,bg)>=24]
    if len(occupied)<20:
        return None,"Too little attributable ink"
    lo=min(i%width for i in occupied)
    hi=max(i%width for i in occupied)
    top=min(i//width for i in occupied)
    bottom=max(i//width for i in occupied)
    if lo==0 or top==0 or hi==width-1 or bottom==height-1:
        return None,"Text ink touches an uncontrolled region edge"
    # Foreground exclusions must not be used to 'correct' a wrong backdrop.
    border=[i for i in range(len(paint)) if i%width in (0,width-1) or i//width in (0,height-1)]
    if not border or any(source[i]!=bg for i in border):
        return None,"Reference border does not match the locked backdrop"
    peak=max(spread(paint[i],bg) for i in occupied)
    colors=Counter(paint[i] for i in occupied if spread(paint[i],bg)==peak)
    current,n=colors.most_common(1)[0]
    if n<12:
        return None,"No repeated fully covered ink in the assembled text"
    matches=[]
    for y in range(1,height-2):
        for x in range(1,width-2):
            start=y*width+x
            square=(start,start+1,start+width,start+width+1)
            if not all(paint[i]==current for i in square):
                continue
            c=source[start]
            if spread(c,bg)<20 or not all(source[i]==c for i in square):
                continue
            matches.append((c,x))
    if len(matches)<4:
        return None,"No repeated native solid-ink plateaus"
    counts=Counter(c for c,x in matches)
    ink,count=counts.most_common(1)[0]
    xs=[x for c,x in matches if c==ink]
    if count*4<len(matches)*3 or max(xs)-min(xs)<6:
        return None,"Native foreground is mixed or not spatially confirmed"
    if spread(ink,current)>32:
        return None,"Reliable color change lies outside the local ink range"
    if ink==current:
        return None,"Visible ink already agrees"
    return "#"+"".join(f"{n:02x}" for n in ink),"Repeated isolated core pixels agree"
