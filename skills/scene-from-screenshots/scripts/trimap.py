"""Refine only the uncertain band around a coarse native contour."""
from itertools import product

from PIL import ImageChops, ImageFilter


def refine(source, setting, contour, guard, width):
    """Project mixed samples onto locally seeded foreground and inferred background."""
    size = 2*width+1
    core = ImageChops.subtract(contour.filter(ImageFilter.MinFilter(size)),guard)
    outer_support = contour.filter(ImageFilter.MaxFilter(size))
    support = ImageChops.subtract(outer_support,guard)
    fringe = ImageChops.subtract(support,core)
    accepted = attempted = 0
    if not core.getbbox():
        return None,{"decision":"abstain","reason":"No protected opaque core","accepted":0,"samples":0}
    out = ImageChops.subtract(contour.filter(ImageFilter.GaussianBlur(.65)),guard)
    out.paste(255,mask=core)
    out = ImageChops.multiply(out,support)
    r = 2*width+2
    offsets = sorted((dx*dx+dy*dy, dx, dy) for dx,dy in product(range(-r,r+1),repeat=2)
                     if dx*dx+dy*dy <= r*r)
    fg = core.load()
    rgb = source.load()
    bg = setting.load()
    target = out.load()
    band = fringe.load()
    x0,y0,x1,y1 = fringe.getbbox() or (0,0,0,0)
    w,h = source.size
    for y in range(y0,y1):
        for x in range(x0,x1):
            if not band[x,y]:
                continue
            attempted += 1
            near = next(((x+dx,y+dy) for _,dx,dy in offsets
                         if 0<=x+dx<w and 0<=y+dy<h and fg[x+dx,y+dy]),None)
            if near is None:
                continue
            f,b,p = rgb[near],bg[x,y],rgb[x,y]
            delta = [u-v for u,v in zip(f,b)]
            variance = sum(v*v for v in delta)
            if variance < 24*24:
                continue
            a = max(0,min(1,sum((u-v)*d for u,v,d in zip(p,b,delta))/variance))
            error = max(abs(u-v-a*d) for u,v,d in zip(p,b,delta))
            if error>14:
                continue
            target[x,y] = 0 if a<.035 else 255 if a>.975 else round(a*255)
            accepted += 1
    receipt = {"accepted":accepted,"samples":attempted,"opaque_core_pixels":core.histogram()[255]}
    if not attempted or accepted*2<attempted:
        return None,{"decision":"abstain","reason":"Too little consistent edge color evidence",**receipt}
    rim = ImageChops.subtract(outer_support,outer_support.filter(ImageFilter.MinFilter(3)))
    if ImageChops.multiply(rim,out).point(lambda a: 255 if a>6 else 0).getbbox():
        return None,{"decision":"abstain","reason":"Foreground reaches the outer trimap rim",**receipt}
    x,y,r,b = outer_support.getbbox()
    if min(x,y,w-r,h-b)<1:
        return None,{"decision":"abstain","reason":"No observed outside rim at the canvas edge",**receipt}
    return out,{"decision":"refined","reason":"Uncertain samples keep the conservative contour",**receipt}
