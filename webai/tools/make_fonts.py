# python make_fonts.py <folder with Prompt-Regular/Medium/SemiBold.ttf from github.com/google/fonts> <static/fonts>   needs: pip install fonttools brotli
# Prompt, subset for Thai and Latin, plus "Prompt Num": the same digits, all equally wide, so columns of numbers line up
import sys, pathlib
from fontTools.ttLib import TTFont
from fontTools import subset
src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
LATIN = [*range(0x20,0x7f), *range(0xa0,0x180), 0x2bb,0x2bc,0x2c6,0x2da,0x2dc, *range(0x2000,0x2070), 0x20ac,0x2122,0x2190,0x2191,0x2192,0x2193,0x2212,0x2215,0xfeff]
THAI = [*range(0xe01,0xe5c), 0x200c,0x200d,0x25cc, 0x20]
def save(f, codes, name, w):
    o = subset.Options(); o.flavor='woff2'; o.layout_features=['*']; o.hinting=False
    s = subset.Subsetter(o); s.populate(unicodes=codes); s.subset(f); f.flavor='woff2'
    p = out/f'{name}-{w}.woff2'; f.save(p); print(p.name, p.stat().st_size)
for style, w in (('Regular',400),('Medium',500),('SemiBold',600)):
    p = src/f'Prompt-{style}.ttf'
    save(TTFont(p), LATIN, 'prompt-latin', w); save(TTFont(p), THAI, 'prompt-thai', w)
    f = TTFont(p); cm = f.getBestCmap(); g = f['glyf']; h = f['hmtx']
    names = [cm[ord(c)] for c in '0123456789']
    W = 620
    for n in names:
        a, gl = h[n][0], g[n]
        k = min(1, W / a)                     # only 0 is wider than W, so it is narrowed a little
        gl.expand(g)
        gl.coordinates.scale((k, 1)); gl.coordinates.translate((round((W - a * k) / 2), 0)); gl.coordinates.toInt()
        gl.recalcBounds(g); h[n] = (W, gl.xMin)
    for c in '.,:':                           # with room on both sides, or 0.0 reads as 00
        n = cm[ord(c)]; g[n].expand(g); g[n].coordinates.translate((30, 0)); g[n].recalcBounds(g); h[n] = (h[n][0] + 60, g[n].xMin)
    for t in ('GPOS','GSUB','kern'):
        if t in f: del f[t]
    for r in f['name'].names:
        if r.nameID in (1,4,16): r.string = 'Prompt Num'
        if r.nameID == 6: r.string = 'PromptNum-'+style
    save(f, [ord(c) for c in '0123456789.,:'], 'prompt-num', w)
