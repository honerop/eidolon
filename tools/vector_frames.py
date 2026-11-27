"""Generate numbered SVG frames from the Babel director's resolved timeline."""
import argparse
import html
import json
import os
from pathlib import Path
import shutil
import sys

PALETTE = dict(cyan='#48dff0', ice='#b9f9ff', white='#f1f7ff', muted='#8b9cb2', navy='#101c34', ink='#080d19', panel='#17253b', slate='#324059', blue='#6189ff', purple='#b592ff', rose='#ff8da9', red='#ff7088', orange='#ffbd75', yellow='#ffe18c', green='#7df1bc', black='#000000')
MARKER = '<defs><marker id="ain-arrow" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 Z" fill="#48dff0"/></marker></defs>'

def div(a, b):
    return (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)

def iv(s, key, default):
    return int(s.get(key, default))

def color(s, key, default):
    return PALETTE.get(s.get(key, default), PALETTE['cyan'])

def local(s, p):
    a, b = iv(s, 'start_percent', 0), iv(s, 'end_percent', 100)
    if b <= a:
        return 100 if p >= b else 0
    return max(0, min(100, div((p-a)*100, b-a)))

def attr(key, value):
    return f' {key}="{html.escape(str(value), quote=True)}"'

def shape(s, p):
    if not iv(s, 'visible_start_percent', 0) <= p <= iv(s, 'visible_end_percent', 100):
        return ''
    t = local(s, p)
    eased = div(t*t*(300-2*t), 10000) if s.get('ease') == 'smooth' else t
    def anim(key, default=0):
        base = iv(s, key, default)
        a, b = iv(s.get('from', {}), key, base), iv(s.get('to', {}), key, base)
        return a + div((b-a)*eased, 100)
    def coords(*keys):
        return ''.join(attr(k, anim(k)) for k in keys)
    opacity = anim('opacity', 100)
    alpha = attr('opacity', '1' if opacity >= 100 else f'0.{opacity:02d}')
    fill = attr('fill', color(s, 'fill', 'cyan'))
    stroke = attr('stroke', color(s, 'stroke', 'cyan')) + attr('stroke-width', iv(s, 'stroke_width', 3)) + ' stroke-linecap="round" stroke-linejoin="round"'
    kind = s.get('kind')
    if kind == 'rect':
        return '<rect'+coords('x','y')+attr('width', max(0,anim('width')))+attr('height',max(0,anim('height')))+attr('rx',iv(s,'radius',0))+fill+alpha+'/>'
    if kind == 'circle':
        return '<circle'+coords('cx','cy')+attr('r',max(0,anim('r')))+fill+alpha+'/>'
    if kind in ('line','arrow'):
        return '<line'+coords('x1','y1','x2','y2')+stroke+alpha+(' marker-end="url(#ain-arrow)"' if kind=='arrow' else '')+'/>'
    if kind == 'text':
        return '<text'+coords('x','y')+attr('font-size',iv(s,'font_size',42))+attr('font-weight','700' if s.get('weight')=='bold' else '500')+attr('fill',color(s,'fill','white'))+' font-family="DejaVu Sans, sans-serif"'+alpha+'>'+html.escape(str(s.get('value','')),quote=False)+'</text>'
    if kind == 'latex_image':
        return '<image'+coords('x','y')+attr('width',iv(s,'width',1))+attr('height',iv(s,'height',1))+attr('href',s.get('src',''))+alpha+'/>'
    if kind == 'polyline':
        points=s.get('points',[])
        n=div(len(points)*t,100) if s.get('reveal',False) else len(points)
        data=''.join(f'{iv(q,"x",0)},{iv(q,"y",0)} ' for q in points[:n])
        return '<polyline fill="none"'+attr('points',data)+stroke+alpha+'/>'
    # Match the director's integer-coordinate math functions.
    def cx(x):
        return iv(s,'x',0)+div(iv(s,'width',1)*(x-100*iv(s,'x_min',-5)),100*(iv(s,'x_max',5)-iv(s,'x_min',-5)))
    def cy(y):
        return iv(s,'y',0)+iv(s,'height',1)-div(iv(s,'height',1)*(y-100*iv(s,'y_min',-3)),100*(iv(s,'y_max',3)-iv(s,'y_min',-3)))
    if kind == 'axes':
        def line(x1,y1,x2,y2):
            return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color(s,"stroke","slate")}" stroke-width="2" opacity="0.7"/>'
        return line(cx(0),iv(s,'y',0),cx(0),iv(s,'y',0)+iv(s,'height',1))+line(iv(s,'x',0),cy(0),iv(s,'x',0)+iv(s,'width',1),cy(0))
    if kind == 'plot':
        def sin100(x):
            n=x%628
            sign=1 if n<=314 else -1
            if sign<0: n-=314
            return sign*div(1600*n*(314-n),5*314*314-4*n*(314-n))
        a,b,c=iv(s,'a',1),iv(s,'b',0),iv(s,'c',0)
        def y(x):
            f=s.get('function','quadratic')
            if f in ('sin','cos'): return a*sin100(x+b*100+(157 if f=='cos' else 0))+c*100
            if f=='linear': return a*x+c*100
            if f=='cubic': return div(a*div(x*x,100)*x,100)+b*x+c*100
            return div(a*x*x,100)+b*x+c*100
        xs=[100*iv(s,'x_min',-5)+div(100*(iv(s,'x_max',5)-iv(s,'x_min',-5))*i,180) for i in range(div(180*t,100)+1)]
        return '<polyline fill="none"'+attr('points',''.join(f'{cx(x)},{cy(y(x))} ' for x in xs))+stroke+alpha+'/>'
    return ''

def svg(scene, width, height, p):
    bg='' if 'media' in scene else f'<rect width="100%" height="100%" fill="{color(scene,"background","ink")}"/>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'+MARKER+bg+''.join(shape(s,p) for s in scene.get('elements',[]))+'</svg>'

def generate(timeline, work):
    work=Path(work)
    width,height=timeline['width'],timeline['height']
    total=unique=0
    for scene in timeline['scenes']:
        frames,start=scene['frames'],scene['start_frame']
        if frames<1 or start!=total: raise ValueError('Noncontiguous timeline')
        cache={}
        for i in range(frames):
            p=100 if frames==1 else i*100//(frames-1)
            path=work/f'frame-{start+i:06d}.svg'
            if p not in cache:
                path.write_text(svg(scene,width,height,p),encoding='utf-8')
                cache[p]=path
                unique+=1
            else:
                try: os.link(cache[p],path)
                except OSError: shutil.copyfile(cache[p],path)
        total+=frames
    print(f'eidolon: generated {total} SVG frames from {unique} scene percentages',flush=True)
    return total,unique

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('timeline',type=Path)
    parser.add_argument('work',type=Path)
    args=parser.parse_args()
    generate(json.loads(args.timeline.read_text(encoding='utf-8')),args.work)

if __name__=='__main__':
    main()
