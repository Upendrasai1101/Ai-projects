"""Conservative pixel evidence for uncomplicated solid-color graphics."""
from collections import Counter
import colorsys


def _color_name(rgb):
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    if v < .12:
        name = "black"
    elif s < .10:
        name = "white" if v > .9 else "gray"
    else:
        hue = h * 360
        name = next(label for limit, label in (
            (15,"red"),(45,"orange"),(70,"yellow"),(165,"green"),
            (195,"cyan"),(255,"blue"),(290,"purple"),(345,"pink"),(361,"red")
        ) if hue < limit)
    return f"{name} (#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X})"


def _primitive(component, width, box):
    left, top, right, bottom = box
    w, h = right-left+1, bottom-top+1
    if min(w,h) < 8 or len(component) < 64:
        return None
    near_square = abs(w-h) <= max(2, .03 * max(w,h))
    if len(component) / (w*h) >= .995:
        return "square" if near_square else "rectangle"
    # Compare the actual component pixels with a mathematical filled ellipse.
    cx, cy = (left+right)/2, (top+bottom)/2
    rx, ry = w/2, h/2
    def in_ellipse(x,y):
        return ((x-cx)/rx)**2 + ((y-cy)/ry)**2 <= 1
    expected = sum(in_ellipse(x,y) for y in range(top,bottom+1) for x in range(left,right+1))
    intersection = sum(in_ellipse(i%width,i//width) for i in component)
    union = len(component)+expected-intersection
    if union and intersection/union >= .97:
        return "circle" if near_square else "ellipse"
    return None


def flat_graphic_evidence(path):
    """Return deterministic evidence only for isolated, fully visible flat primitives.

    If the image includes gradients, text, transparency, clipped or overlapping
    shapes, a heterogeneous border, or uncertain geometry, defer to vision.
    Component counts describe visible connected regions, not hidden objects.
    """
    try:
        from PIL import Image
        with Image.open(path) as source:
            if source.mode not in ("RGB", "L", "P") or "transparency" in source.info or getattr(source,"n_frames",1)!=1:
                return None
            width,height=source.size
            if min(width,height)<16 or width*height>1_000_000:
                return None
            im=source.convert("RGB")
            if im.getcolors(maxcolors=8) is None:
                return None
            pixels=list(im.get_flattened_data() if hasattr(im,"get_flattened_data") else im.getdata())
        counts=Counter(pixels)
        bg=pixels[0]
        if len(counts)<2 or counts[bg] / len(pixels)<.25:
            return None
        if any(pixels[x]!=bg or pixels[(height-1)*width+x]!=bg for x in range(width)):
            return None
        if any(pixels[y*width]!=bg or pixels[y*width+width-1]!=bg for y in range(height)):
            return None
        seen=bytearray(len(pixels))
        components=[]
        for i,color in enumerate(pixels):
            if color==bg or seen[i]:
                continue
            if len(components)>=32:
                return None
            queue=[i]; seen[i]=1; comp=[]
            left=right=i%width; top=bottom=i//width
            while queue:
                j=queue.pop(); comp.append(j); x,y=j%width,j//width
                left=min(left,x);right=max(right,x);top=min(top,y);bottom=max(bottom,y)
                neighbors=[]
                if x>0: neighbors.append(j-1)
                if x<width-1: neighbors.append(j+1)
                if y>0: neighbors.append(j-width)
                if y<height-1: neighbors.append(j+width)
                for k in neighbors:
                    if not seen[k] and pixels[k]==color:
                        seen[k]=1;queue.append(k)
            box=(left,top,right,bottom)
            kind=_primitive(comp,width,box)
            if not kind:
                return None
            # Strictly separated objects: touching or overlapping bounding boxes
            # are ambiguous for this detector and go through the vision provider.
            if any(not (right<other[0][0] or left>other[0][2] or bottom<other[0][1] or top>other[0][3])
                   for other in components):
                return None
            components.append((box,kind,color))
        if not components:
            return None
        components.sort(key=lambda item:(item[0][1],item[0][0]))
        lines=[f"Image size: {width} x {height} pixels.",
               f"Uniform background: {_color_name(bg)}.",
               f"Visible filled components: {len(components)}. Pixel-validated shape evidence:"]
        for number, (box,kind,color) in enumerate(components,1):
            l,t,r,b=box
            posx=("left","center","right")[min(2,int(3*(l+r)/2/width))]
            posy=("top","middle","bottom")[min(2,int(3*(t+b)/2/height))]
            lines.append(f"{number}. {kind}, {_color_name(color)}, {posy}-{posx}; pixel bounding box ({l}, {t}) to ({r}, {b}).")
        lines.append("Each listed component is a separate visible region. Text semantics were not assessed by this pixel detector.")
        return "\n".join(lines)
    except Exception:
        return None
