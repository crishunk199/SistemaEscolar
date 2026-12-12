import math
CREMA="#f4e5c6"; BARRO="#b5452b"; BARRO_C="#cf5c3c"; BARRO_O="#7e2a1a"; CAFE="#4a2a1c"

def flor(cx, cy, r_centro, largo, n, ancho=3.2, color=CREMA, rot=0):
    """Flor de pétalos radiales al estilo esgrafiado."""
    out=[f'<circle cx="{cx}" cy="{cy}" r="{r_centro}" fill="{color}"/>',
         f'<circle cx="{cx}" cy="{cy}" r="{r_centro+3.2}" fill="none" stroke="{color}" stroke-width="1.4"/>']
    for i in range(n):
        a=math.radians(rot+i*360/n)
        r1=r_centro+6; r2=r1+largo
        x1,y1=cx+r1*math.cos(a),cy+r1*math.sin(a)
        x2,y2=cx+r2*math.cos(a),cy+r2*math.sin(a)
        mx,my=(x1+x2)/2,(y1+y2)/2
        px,py=-math.sin(a)*ancho,math.cos(a)*ancho
        out.append(f'<path d="M{x1:.1f},{y1:.1f} Q{mx+px:.1f},{my+py:.1f} {x2:.1f},{y2:.1f} Q{mx-px:.1f},{my-py:.1f} {x1:.1f},{y1:.1f}Z" fill="{color}"/>')
    return "".join(out)

def hoja(cx, cy, largo, ang, color=CREMA):
    a=math.radians(ang); dx,dy=math.cos(a)*largo/2,math.sin(a)*largo/2
    px,py=-math.sin(a)*largo*0.22,math.cos(a)*largo*0.22
    x1,y1,x2,y2=cx-dx,cy-dy,cx+dx,cy+dy
    venas="".join(f'<path d="M{cx-dx*t:.1f},{cy-dy*t:.1f} l{px*0.55+dx*0.18:.1f},{py*0.55+dy*0.18:.1f}" stroke="{BARRO}" stroke-width="1.1"/>' for t in (-0.45,-0.1,0.25,0.6))
    return (f'<path d="M{x1:.1f},{y1:.1f} Q{cx+px:.1f},{cy+py:.1f} {x2:.1f},{y2:.1f} Q{cx-px:.1f},{cy-py:.1f} {x1:.1f},{y1:.1f}Z" fill="{color}"/>'
            f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" stroke="{BARRO}" stroke-width="1.2"/>'+venas)

def espiral(cx, cy, r, vueltas=1.6, sentido=1, color=CREMA, grosor=1.6):
    pts=[]
    for i in range(40):
        t=i/39; a=sentido*t*vueltas*2*math.pi; rr=r*(1-t*0.85)
        pts.append(f"{cx+rr*math.cos(a):.1f},{cy+rr*math.sin(a):.1f}")
    return f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{grosor}" stroke-linecap="round"/>'

def ondas(x0, x1, y, r, color=CREMA):
    s=f"M{x0},{y}"; x=x0
    while x+2*r<=x1+0.1: s+=f" a{r},{r} 0 0 0 {2*r},0"; x+=2*r
    return f'<path d="{s}" fill="none" stroke="{color}" stroke-width="1.6"/>'

svg=[]
svg.append('''<svg viewBox="0 0 480 330" xmlns="http://www.w3.org/2000/svg" class="ilustracion-barro">
<defs>
  <clipPath id="ventana"><circle cx="240" cy="150" r="140"/></clipPath>
  <linearGradient id="cieloDia" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fbeedb"/><stop offset="1" stop-color="#f1d2a8"/></linearGradient>
  <linearGradient id="cieloNoche" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0a1430"/><stop offset="1" stop-color="#1c2f5e"/></linearGradient>
  <radialGradient id="barroLuz" cx="0.35" cy="0.3" r="0.8"><stop offset="0" stop-color="#d56a46"/><stop offset="0.55" stop-color="#b5452b"/><stop offset="1" stop-color="#7e2a1a"/></radialGradient>
  <radialGradient id="barroClaro" cx="0.35" cy="0.3" r="0.85"><stop offset="0" stop-color="#fbf3e4"/><stop offset="0.7" stop-color="#efe1c6"/><stop offset="1" stop-color="#cdb58c"/></radialGradient>
  <radialGradient id="halo"><stop offset="0" stop-color="#ffd27a" stop-opacity=".55"/><stop offset="1" stop-color="#ffd27a" stop-opacity="0"/></radialGradient>
  <pattern id="petate" width="12" height="12" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
    <rect width="12" height="12" fill="#d8b678"/><rect width="6" height="12" fill="#c9a362"/>
    <path d="M0,6 H12" stroke="#b48d4c" stroke-width="1"/>
  </pattern>
</defs>
<!-- ventana circular: cielo de día o de noche -->
<g clip-path="url(#ventana)">
  <rect class="dia" x="90" y="0" width="300" height="300" fill="url(#cieloDia)"/>
  <rect class="noche" x="90" y="0" width="300" height="300" fill="url(#cieloNoche)"/>
  <g class="noche" fill="#fff">
    <circle class="estrella" cx="150" cy="60" r="1.6"/><circle class="estrella" cx="200" cy="38" r="1.2"/><circle class="estrella" cx="245" cy="70" r="1"/>
    <circle class="estrella" cx="130" cy="110" r="1.2"/><circle class="estrella" cx="300" cy="125" r="1.3"/><circle class="estrella" cx="350" cy="150" r="1.1"/>
    <path d="M170,85 l26,-14" stroke="#fff" stroke-width="1.3" stroke-linecap="round" opacity=".7"/>
  </g>
  <circle cx="318" cy="72" r="46" fill="url(#halo)"/>
  <circle cx="318" cy="72" r="22" fill="#f2b441"/>
  <circle class="noche" cx="327" cy="65" r="19" fill="#132449"/>
  <!-- flor grande esgrafiada como marca de agua en el cielo -->
  <g opacity=".13" class="dia">''' + flor(150, 95, 9, 20, 14, color="#b5452b") + '''</g>
  <!-- cerros de la Huasteca -->
  <path d="M90,215 C140,170 190,178 230,200 C270,222 310,190 390,180 L390,300 L90,300Z" class="dia" fill="#8fb04a" opacity=".55"/>
  <path d="M90,215 C140,170 190,178 230,200 C270,222 310,190 390,180 L390,300 L90,300Z" class="noche" fill="#1f3a5a"/>
</g>
''')

# ---------- petate (suelo) ----------
svg.append('<rect x="40" y="268" width="400" height="26" rx="4" fill="url(#petate)"/>')
svg.append('<rect x="40" y="268" width="400" height="26" rx="4" fill="none" stroke="#a97f40" stroke-width="1.5"/>')
svg.append('<ellipse class="sombra" cx="200" cy="270" rx="64" ry="6" fill="#000" opacity=".18"/><ellipse cx="358" cy="270" rx="44" ry="5" fill="#000" opacity=".18"/><ellipse cx="88" cy="270" rx="26" ry="4" fill="#000" opacity=".15"/>')

# ---------- cántaro ----------
cant=[]
cant.append(f'<path d="M180,92 L220,92 L217,110 C268,118 300,158 298,196 C296,236 270,262 242,270 L158,270 C130,262 104,236 102,196 C100,158 132,118 183,110 Z" fill="url(#barroLuz)"/>')
cant.append(f'<ellipse cx="200" cy="92" rx="25" ry="7" fill="{BARRO_C}"/><ellipse cx="200" cy="92" rx="18" ry="4.5" fill="{BARRO_O}"/>')
cant.append(f'<path d="M181,100 Q200,104 219,100" stroke="{CREMA}" stroke-width="1.6" fill="none"/>')
# banda del hombro
cant.append(f'<path d="M140,134 Q200,120 260,134" stroke="{CREMA}" stroke-width="2.2" fill="none"/>')
cant.append(f'<path d="M128,146 Q200,130 272,146" stroke="{CREMA}" stroke-width="1.6" fill="none"/>')
cant.append(f'<g transform="translate(0,0)">'+"".join(espiral(150+i*25, 139-(6 if 1<=i<=3 else 2), 5, 1.3, 1 if i%2 else -1, grosor=1.3) for i in range(5))+'</g>')
# flor central
cant.append(flor(200, 196, 9, 20, 16, ancho=3.4))
# hojas y espirales a los lados
cant.append(hoja(146, 186, 34, -35)); cant.append(hoja(140, 218, 30, 20))
cant.append(hoja(254, 186, 34, 35+180)); cant.append(hoja(260, 218, 30, -20+180))
cant.append(espiral(122, 204, 7, 1.5, 1)); cant.append(espiral(278, 204, 7, 1.5, -1))
cant.append(f'<path d="M168,172 q-10,-8 -2,-16" stroke="{CREMA}" stroke-width="1.5" fill="none"/><path d="M232,172 q10,-8 2,-16" stroke="{CREMA}" stroke-width="1.5" fill="none"/>')
# banda inferior y ondas
cant.append(f'<path d="M118,244 Q200,262 282,244" stroke="{CREMA}" stroke-width="1.8" fill="none"/>')
cant.append(ondas(146, 254, 256, 6))
svg.append("<g class='cantaro' transform='translate(24 31) scale(.88)'>"+"".join(cant)+"</g>")

# ---------- xumo (gallo) ----------
x=[]
# asa
x.append(f'<path d="M327,206 C326,170 368,168 370,206" stroke="{BARRO}" stroke-width="10" fill="none" stroke-linecap="round"/>')
x.append(f'<path d="M327,206 C326,170 368,168 370,206" stroke="{CREMA}" stroke-width="1.3" fill="none" stroke-dasharray="3 4"/>')
# pico vertedor
x.append(f'<path d="M382,214 l14,-12 l6,6 l-12,14 Z" fill="{BARRO}"/><ellipse cx="399" cy="205" rx="4" ry="2.5" transform="rotate(-40 399 205)" fill="{BARRO_O}"/>')
# cuerpo
x.append(f'<ellipse cx="350" cy="236" rx="46" ry="36" fill="url(#barroLuz)"/>')
x.append(f'<path d="M305,236 Q350,250 395,236" stroke="{CREMA}" stroke-width="1.8" fill="none"/>')
x.append(f'<path d="M306,244 Q350,258 394,244" stroke="{CREMA}" stroke-width="1.3" fill="none"/>')
x.append(flor(352, 222, 5, 11, 12, ancho=2.2))
x.append(hoja(326, 222, 18, -20)); x.append(hoja(378, 222, 18, 200))
x.append(ondas(322, 380, 260, 4))
# cuello y cabeza del gallo
x.append(f'<path d="M314,226 C300,214 296,196 300,180 L314,182 C312,198 318,210 328,218 Z" fill="{BARRO}"/>')
x.append(f'<circle cx="305" cy="176" r="10" fill="{BARRO_C}"/>')
x.append(f'<path d="M296,174 l-11,4 l11,3 Z" fill="#e3a23a"/>')            # pico
x.append(f'<circle cx="303" cy="173" r="1.8" fill="{BARRO_O}"/><circle cx="303" cy="173" r="3.2" fill="none" stroke="{CREMA}" stroke-width="1"/>')
x.append(f'<path d="M297,182 q-3,8 3,10 q3,-4 1,-9 Z" fill="#c23a2a"/>')     # barbilla
# cresta con esgrafiado
x.append(f'<path d="M298,168 q-2,-12 6,-12 q1,-8 8,-5 q4,-6 9,0 q-2,9 -9,15 Z" fill="{BARRO}"/>')
x.append(f'<path d="M302,165 l1,-6 M307,163 l2,-7 M312,163 l3,-6" stroke="{CREMA}" stroke-width="1.2"/>')
x.append(f'<path d="M304,196 q4,6 2,14 M309,194 q4,7 3,15" stroke="{CREMA}" stroke-width="1.1" fill="none"/>')
svg.append("<g class='xumo' transform='translate(8 0)'>"+"".join(x)+"</g>")

# ---------- pajarito de barro claro ----------
p=[]
p.append(f'<path d="M66,268 C60,248 66,232 82,230 C88,222 92,212 92,200 C92,192 98,190 102,194 L112,197 L102,201 C104,214 102,226 108,234 C116,240 118,256 110,268 Z" fill="url(#barroClaro)"/>')
p.append(f'<path d="M72,236 q-6,-12 0,-20 q6,6 4,18" fill="#ead9b8"/>')                         # cola/asa
p.append(f'<circle cx="99" cy="198" r="2.4" fill="{CAFE}"/>')
p.append(flor(86, 252, 3.2, 7, 14, ancho=1.2, color=CAFE))
p.append("".join(f'<path d="M{94+i*0.5},{208+i*5} l8,-1" stroke="{CAFE}" stroke-width="1.3"/>' for i in range(4)))
svg.append("<g class='pajaro'>"+"".join(p)+"</g>")

svg.append('</svg>')
open("/tmp/chili/ilustracion.svg","w").write("\n".join(svg))
