/* The core: a particle sphere (WebGL) inside instrument rings (2D canvas). Every movement follows a real state. */
"use strict";
const MAC = () => typeof S !== "undefined" && S.platform === "Darwin";
(() => {
  const VERT = `#version 300 es
  precision highp float;
  in vec4 a; uniform vec2 res, pos; uniform float t, R, power, level, energy, turb, dpr, spin, mode, shA, shB, morph; uniform vec3 c1, c2;
  uniform sampler2D land; float G=-1., AL=1.;
  out vec4 col;
  float h(vec3 p){ p=fract(p*.3183+.1); p*=17.; return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }
  float n3(vec3 x){ vec3 i=floor(x), f=fract(x); f=f*f*(3.-2.*f);
    return mix(mix(mix(h(i),h(i+vec3(1,0,0)),f.x),mix(h(i+vec3(0,1,0)),h(i+vec3(1,1,0)),f.x),f.y),
               mix(mix(h(i+vec3(0,0,1)),h(i+vec3(1,0,1)),f.x),mix(h(i+vec3(0,1,1)),h(i+vec3(1,1,1)),f.x),f.y),f.z); }
  mat3 ry(float a){ float c=cos(a), s=sin(a); return mat3(c,0,s,0,1,0,-s,0,c); }
  mat3 rx(float a){ float c=cos(a), s=sin(a); return mat3(1,0,0,0,c,-s,0,s,c); }
  /* six bodies made of the same points, so one can flow into another */
  vec3 body(float id, vec3 d, float s, float n, float lift){
    float an=atan(d.z,d.x);
    if(id<.5) return ry(spin)*(d*(.86+lift));
    if(id<1.5){ float k=floor(s*4.), R0=.34+.215*k, tb=.035+.016*k, m=8.+k*4., x=an/6.2832*m, th=(floor(x)+fract(x)*.8)/m*6.2832+spin*(mod(k,2.)<1.?1.:-1.)*(1.5-.25*k), ph=d.y*3.1416*2.;
      float r=R0+tb*cos(ph)+lift*.05; return ry(sin(t*.33)*.42)*rx(cos(t*.27)*.3)*vec3(cos(th)*r, sin(th)*r, tb*sin(ph)*2.+(k-1.5)*.1); }
    if(id<2.5){ float r=.1+1.22*pow(s,.62), arm=floor((d.y*.5+.5)*3.)*2.0944, spread=d.x*abs(d.x)*(.85-r*.35), A=arm+r*3.7+spread+spin*(1.9-r*.7); return rx(-.72)*vec3(cos(A)*r, d.z*.09*(1.35-r)+lift*.07, sin(A)*r); }
    if(id<3.5){ float l=abs(d.x)+abs(d.y)+abs(d.z); vec3 q=d/l*vec3(.98,1.3,.98); float edge=smoothstep(.0,.09,min(min(abs(q.x),abs(q.y)),abs(q.z))); return ry(spin*1.2)*(q*(1.+lift*.35-.05*edge)); }
    if(id<4.5){ vec3 c=normalize(floor(d*2.4+.5)+vec3(.013,.007,.011))*.95; if(s>.72){ float u=fract(s*41.+t*.22); return ry(spin*.8)*(c*(1.-u)*(1.+.12*sin(u*9.+an*3.))); } return ry(spin*.8)*(c+(d*.95-c)*(.2+lift*.6)); }
    float h2=d.y, r=.13+.82*pow(abs(h2),1.5)+lift*.5, A=an+h2*4.6+t*1.1+spin*(2.-abs(h2)); return vec3(cos(A)*r, h2*1.12, sin(A)*r);
  }
  /* a face of light, drawn in level lines: depth of the surface at x, y (AETHRON's own, no real person) */
  float g2(float x,float w){ x/=w; return exp(-x*x); }
  float headW(float y){ return y>.15?.74*sqrt(max(0.,1.-pow((y-.15)/.9,2.))):mix(.74,.27,pow(clamp((.15-y)/1.15,0.,1.),1.8))*sqrt(max(0.,1.-pow(clamp((-.86-y)/.16,0.,1.),2.))); }
  float relief(float x,float y){ float X=abs(x), k=clamp((.3-y)/.42,0.,1.);
    return .21*(.25+.95*k)*g2(x,.06+.055*k)*smoothstep(-.23,-.13,y)*smoothstep(.42,.26,y) - .13*g2(X-.3,.17)*g2(y-.18,.1) + .07*g2(X-.27,.24)*g2(y-.36,.07) + .07*g2(X-.42,.17)*g2(y+.1,.15)
      + .075*g2(x,.21)*g2(y+.4,.045) + .085*g2(x,.17)*g2(y+.5,.05) - .05*g2(x,.24)*g2(y+.6,.05) + .1*g2(x,.17)*g2(y+.83,.11); }
  float depth(float x,float y){ float w=max(.02,headW(y)); return .74*(.62+.38*w/.74)*sqrt(max(0.,1.-pow(min(1.,abs(x)/w),2.2)))+relief(x,y); }
  vec3 turnHead(vec3 p){ return rx(.28+sin(t*.31)*.05)*ry(sin(t*.43)*.3+sin(t*.17)*.12)*p; }
  float blink(){ return 1.-.96*exp(-pow((fract(t*.19)-.5)/.022,2.)); }
  float talk(){ return clamp(level*1.5,0.,1.)*(.55+.45*sin(t*19.)); }
  vec3 cube4(float s,vec3 d){ float e=floor(s*32.), k=floor(e/8.), b=mod(e,8.), u=(d.y+d.x*.03)*1.02; vec3 q=vec3(mod(b,2.),mod(floor(b/2.),2.),floor(b/4.))*2.-1.; u=clamp(u,-1.,1.);
    vec4 v=k<.5?vec4(u,q):k<1.5?vec4(q.x,u,q.yz):k<2.5?vec4(q.xy,u,q.z):vec4(q,u); float c=cos(spin*.9), S=sin(spin*.9), c2=cos(t*.21), s2=sin(t*.21);
    v=vec4(v.x*c-v.w*S,v.y,v.z,v.x*S+v.w*c); v=vec4(v.x,v.y*c2-v.z*s2,v.y*s2+v.z*c2,v.w); return ry(spin*.5+.5)*(v.xyz*1.02/(2.35-v.w)); }
  bool isLand(vec3 d){ return texture(land,vec2(atan(d.x,-d.z)/6.28318+.5,.5-asin(clamp(d.y,-1.,1.))/3.14159)).r>.5; }
  vec3 more(float id, vec3 d, float s, float n, float lift){
    float an=atan(d.z,d.x);
    if(id<6.5){ float y=(floor(d.y*37.)+.5)/37.; y=y>0.?y*1.05:y*1.02; float A=s<.86?-abs(an):an, w=headW(y), x=cos(A)*w, zf=depth(x,y);
      if(sin(A)>0.){ AL=.1; G=.1; return turnHead(vec3(x,y,.8*w*sin(A)+.05)); }
      vec3 N=normalize(vec3(-(depth(x+.02,y)-depth(x-.02,y))/.04,-(depth(x,y+.02)-depth(x,y-.02))/.04,1.)); float L=max(0.,dot(N,normalize(vec3(-.55,.5,.72))));
      float L2=max(0.,dot(N,normalize(vec3(.8,.15,.55)))); G=clamp(.05+pow(L,2.2)*.72+pow(L2,3.)*.42+.25*pow(1.-N.z,3.),0.,1.); AL=.34+1.05*G; y-=talk()*.13*smoothstep(-.43,-.49,y); return turnHead(vec3(x,y,-zf)); }
    if(id<7.5){ vec2 g=floor(vec2(fract(s*91.71),fract(s*417.33))*13.)-6.; if(length(g)>6.4) g=floor(g*.62); float hh=fract(sin(dot(g,vec2(12.98,78.23)))*43758.5), top=(.10+.95*pow(hh,2.6))*(1.25-length(g)*.13)*(1.+level*.35*sin(t*7.+hh*40.)), e=floor(fract(s*37.7)*9.), u=d.y*.5+.5, w=.052;
      vec3 p; if(e<4.){ vec2 k=vec2(mod(e,2.),floor(e/2.))*2.-1.; p=vec3(k.x*w,u*top,k.y*w); G=.28+.5*u; } else if(e<8.){ float a=u*2.-1.; p=e<5.?vec3(a*w,top,w):e<6.?vec3(a*w,top,-w):e<7.?vec3(w,top,a*w):vec3(-w,top,a*w); G=.75; }
      else { float f=floor(u*11.)/11.; p=vec3((fract(s*777.)*2.-1.)*w,f*top,sign(d.x)*w); G=step(.45,fract(sin(f*57.+hh*91.+floor(t*.4+hh*9.))*917.))*1.; AL=.2+G; }
      if(e<8.) AL=1.05; p+=vec3(g.x*.158,-.5,g.y*.158); return rx(-.2)*ry(spin*.55)*p; }
    if(id<8.5){ float y=d.y*1.22, sd=s<.31||s>.62?1.:-1., off=.0; vec3 p; if(s<.62){ float th=y*3.7+spin*2.2+(sd>0.?0.:3.1416), tb=.05+lift*.05; p=vec3(cos(th)*.5+cos(an)*tb,y+sin(an)*tb,sin(th)*.5+sin(an)*tb*.5); G=.5+.45*sin(y*9.-t*3.); AL=1.1; }
      else { y=(floor(d.y*13.)+.5)/13.*1.22; float th=y*3.7+spin*2.2, u=cos(an); p=vec3(cos(th)*.5*u,y,sin(th)*.5*u); G=u>0.?.25:.85; AL=.85; } float c=.88,S=.42; return vec3(p.x*c-p.y*S,p.x*S+p.y*c,p.z); }
    if(id<9.5){ vec3 q=d; float r=.97; bool L=isLand(q); for(int i=0;i<3&&!L&&s<.88;i++){ float f=float(i)+1.; float y=2.*fract(s*(71.3*f)+d.y*3.1*f)-1., a=6.28318*fract(s*(191.7*f)+an*f); y*=.97; q=vec3(cos(a)*sqrt(1.-y*y),y,sin(a)*sqrt(1.-y*y)); L=isLand(q); }
      if(!L){ q=d; } G=L?.5+.45*n:.0; vec3 P=ry(-spin*.9+2.)*(q*(L?r+.015:r-.02)); float fr=smoothstep(.25,-.15,P.z); AL=(L?1.7:.32)*mix(.07,1.,fr); return P; }
    if(id<10.5){ G=.35+.6*pow(.5+.5*sin(d.y*7.+s*40.-t*4.),6.); AL=1.1; return cube4(s,d)+d*lift*.05; }
    float u=(floor(pow(s,.62)*26.)+.6)/26., r=.1+1.2*u, w=sin(r*8.5-t*3.2)*(.1+level*.32)*(1.15-u*.6)+(n-.5)*(.34+turb*.4); G=clamp(.35+w*2.8,0.,1.); AL=1.1; return rx(-.2)*vec3(cos(an)*r,w-.1,sin(an)*r);
  }
  vec3 nucleus(float id, vec3 d, float s){                      /* eyes and lips of the face, traffic of the city, and so on */
    float f=fract(s*997.3), sd=d.x<0.?-1.:1., q=fract(s*3571.7)-.5; AL=1.5; G=.85;
    if(id<6.5){ float x,y; if(s<.3){ float u=f*6.28318; x=.3+.155*cos(u); y=.19+.058*sin(u)*(sin(u)>0.?1.15*blink():.7)+q*.008; G=sin(u)>0.?.9:.6; }
      else if(s<.5){ float r=sqrt(fract(s*431.1)); r=f<.6?.047:.047*r; x=.3+r*cos(q*6.28318)+sd*sin(t*.37)*.03; y=.19+r*sin(q*6.28318); y=min(y,.19+.062*blink()); G=1.; }
      else if(s<.64){ x=.12+.38*f; y=.345+.075*sin(f*2.4)+q*.03*(1.-f); G=.55; }
      else if(s<.94){ float o=talk()*.13, X=f; x=.23*X; float c=1.-X*X; if(s<.74) y=-.445+(.05*c+.012*sin(X*6.))+q*.01; else if(s<.84){ y=-.452+q*.006; G=.7; } else if(s<.89) y=-.458-o*c+q*.006; else y=-.46-.078*pow(c,.8)-o*c+q*.008; }
      else { x=.06+.05*sin(f*3.1416); y=-.15-.035*cos(f*3.1416); G=.55; AL=.8; }
      x*=sd; return turnHead(vec3(x,y,-depth(x,y)-.015)); }
    if(id<7.5){ float k=floor(s*24.), lane=(mod(k,12.)-5.5)*.158, a=(fract(t*(.05+.05*fract(k*.37))*sd+f)*2.-1.)*sqrt(max(0.,1.05-lane*lane)); G=1.; AL=.35+1.1*step(.72,fract(f*9.+k*.3)); vec3 p=k<12.?vec3(lane,-.49,a):vec3(a,-.49,lane); return rx(-.2)*ry(spin*.55)*p; }
    if(id<8.5){ float y=fract(s*7.+t*.13*sd+f*.12)*2.44-1.22, th=y*3.7+spin*2.2+(sd>0.?0.:3.1416); G=1.; AL=1.; vec3 p=vec3(cos(th)*.5,y,sin(th)*.5)+d*.07; return vec3(p.x*.88-p.y*.42,p.x*.42+p.y*.88,p.z); }
    if(id<9.5){ float k=floor(s*13.), a0=k*2.4, a1=k*4.1+1.7, y0=.75*sin(k*3.3), y1=.6*sin(k*5.7+1.); vec3 A=vec3(cos(a0)*sqrt(1.-y0*y0),y0,sin(a0)*sqrt(1.-y0*y0)), B=vec3(cos(a1)*sqrt(1.-y1*y1),y1,sin(a1)*sqrt(1.-y1*y1)); float hd=fract(t*.24+k*.37); G=.4+.6*exp(-pow((f-hd)*7.,2.)); AL=k<7.?.1+G:0.; return ry(-spin*.9+2.)*(normalize(mix(A,B,f)+vec3(.001))*(1.+.34*sin(f*3.1416))); }
    if(id<10.5){ G=.9; AL=1.; return ry(-spin*2.)*(d*(.08+.07*s+level*.12)); }
    float y=pow(f,1.5)*(.75+level*.6); G=1.-f*.6; AL=1.2-f; return rx(-.2)*vec3(cos(q*6.28)*.05*(1.+f),y-.1,sin(q*6.28)*.05*(1.+f));
  }
  vec3 orbitOf(float id, vec3 d, float s, vec3 p0){
    float f=fract(s*997.3), sd=d.x<0.?-1.:1.; if(id<5.5||id>9.5) return p0; if(id>8.5){ AL=.25; return p0; } if(id>7.5) return p0*.96;
    if(id>6.5){ float A=f*6.28318, k=floor(fract(s*37.)*3.), w=fract(t*.18+k/3.); G=.9-w*.6; AL=1.1-w; return rx(-.2)*vec3(cos(A)*(1.06+w*.22),-.5,sin(A)*(1.06+w*.22)); }
    float k=floor(fract(s*61.)*7.); G=.35; AL=.75-k*.08; if(s<.42){ float A=f*6.28318, y=-.86-k*.07; AL*=sin(A)>0.?.25:1.; return turnHead(vec3(cos(A)*(.33+k*.012),y,-sin(A)*-.3-.05)); }
    float x=.3+.78*f; return rx(.28)*vec3(sd*x,-1.3-.2*pow(f,1.7)-k*.045,-.12+.2*f-k*.02);
  }
  vec3 shape(float id, vec3 d, float s, float n, float lift){ G=-1.; AL=1.; return id>5.5?more(id,d,s,n,lift):body(id,d,s,n,lift); }
  void main(){
    float seed=a.w, kind=floor(seed); seed=fract(seed);
    vec3 d=a.xyz, p; float glow=0.;
    if(kind<.5){                                    /* shell */
      float n=n3(d*2.3+vec3(0,t*.35,t*.2)), m=n3(d*6.+vec3(t*.9));
      float lift=(n-.5)*(.16+turb*.5)+level*(m-.25)*.62;
      p=morph<1.?shape(shA,d,seed,n,lift):p; { vec3 q=shape(shB,d,seed,n,lift); p=morph<1.?mix(p,q,morph):q; } glow=clamp(lift*2.6+.25+(shB>.5&&shB<2.5?.3:shB>.5?.12:0.),0.,1.); if(G>=0.) glow=G; if(morph>.0&&morph<1.) p+=d*sin(morph*3.1416)*.5*(seed-.3);
    } else if(kind<1.5){                            /* inner nucleus */
      float n=n3(d*3.+t*.8); p=ry(-spin*2.2)*(d*(.18+.24*pow(seed,.6)+.1*n+level*.12)*(shB>.5&&shB<2.5?mix(1.,.5,morph):1.)); glow=.75; { vec3 b0=p; if(morph<1.&&shA>5.5) p=nucleus(shA,d,seed); G=-1.; AL=1.; if(shB>5.5) b0=nucleus(shB,d,seed); p=mix(p,b0,morph); if(G>=0.) glow=G; }
    } else if(kind<2.5){                           /* three orbits that carry data */
      float k=floor(seed*3.), u=fract(seed*3.), ang=u*6.2832+t*(.16+energy*.9)*(k==1.?-1.:1.);
      p=vec3(cos(ang),0.,sin(ang))*(1.12+.07*k+.012*sin(ang*9.+t));
      p=rx(.5+k*1.05)*ry(k*1.3)*p; glow=.35+.65*smoothstep(.86,1.,sin(ang*2.-t*(1.+energy*4.))); { vec3 b0=p; if(morph<1.) p=orbitOf(shA,d,seed,b0); G=-1.; AL=1.; p=mix(p,orbitOf(shB,d,seed,b0),morph); if(G>=0.) glow=G; }
    }
    else if(kind<3.5){                              /* geodesic cage */
      float n=n3(d*1.7+vec3(t*.3)); p=ry(-spin*.55)*rx(t*.06)*(d*(1.02+(n-.5)*(.05+turb*.2)+level*.16)); glow=.25+.6*smoothstep(.62,.8,n);
      if(shB>2.5&&shB<3.5){ p=body(3.,d,0.,n,level*.4)*1.03; glow=.55; } else if(shB>3.5&&shB<4.5) glow=min(1.,glow+.3);
    } else {                                        /* dust that gives the room depth */
      p=ry(t*.012)*(d*(2.2+seed*3.4)); glow=.15; }
    float e=clamp(power*1.55-seed*.55,0.,1.); e=1.-pow(1.-e,3.);
    vec3 far=normalize(d+vec3(.001))*(3.5+seed*7.); far=ry((1.-e)*3.4)*far; p=mix(far,p,e);
    p=rx(-.28)*p;
    float z=1./(1.+p.z*.22);
    vec2 px=pos+p.xy*vec2(1.,-1.)*R*z;
    gl_Position=vec4(px/res*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
    float front=smoothstep(1.25,-1.1,p.z);
    gl_PointSize=max(1.,(kind>1.5?1.9:1.55+glow*1.7+(1.-e)*1.6)*z*dpr*clamp(R/190.,.55,1.5));
    vec3 c=mix(c1,c2,glow); c=mix(c,vec3(1.),smoothstep(.75,1.,glow)*.5);
    float al=kind>3.5?.34*front+.08:kind>2.5?(.05+.3*front)*(.4+glow):(kind<.5?.26+.62*front:kind<1.5?.62:.8)*(.45+.65*glow+.3*energy);
    al*=AL; al*=mix(1.25,1.,e)*smoothstep(0.,.06,power); col=vec4(c*al,al);
  }`;
  const FRAG = `#version 300 es
  precision mediump float; in vec4 col; out vec4 o; uniform float mode;
  void main(){ if(mode>.5){ o=col; return; } float d=length(gl_PointCoord-.5); o=col*smoothstep(.5,.12,d); }`;

  const LOOK = {   // colour pair, energy, turbulence
    idle:      { a: [.05, .36, 1], b: [.32, .9, 1], energy: .34, turb: .13 },
    listening: { a: [0, .62, .85], b: [.45, 1, .97], energy: .3, turb: .16 },
    thinking:  { a: [.16, .3, 1], b: [.5, .78, 1], energy: 1, turb: .55 },
    speaking:  { a: [.04, .44, 1], b: [.55, .96, 1], energy: .4, turb: .14 },
    executing: { a: [0, .5, 1], b: [.3, 1, .86], energy: .75, turb: .3 },
    error:     { a: [1, .22, .12], b: [1, .62, .25], energy: .5, turb: .7 },
    offline:   { a: [.16, .24, .36], b: [.34, .46, .6], energy: .03, turb: .04 }
  };
  function tint([r, g, b], hue, sat) {
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn || 1e-6, l = (mx + mn) / 2, h = 60 * (mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4);
    const s = Math.min(1, d / (1 - Math.abs(2 * l - 1) || 1e-6)) * sat, H = (hue + (h - 205) * .35 + 360) % 360, c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(H / 60 % 2 - 1)), m = l - c / 2, t = H / 60 | 0;
    return [[c, x, 0], [x, c, 0], [0, c, x], [0, x, c], [x, 0, c], [c, 0, x]][t].map(v => v + m);
  }
  window.tint = tint;
  function geodesic(level) {
    const p = (1 + Math.sqrt(5)) / 2, V = [[-1, p, 0], [1, p, 0], [-1, -p, 0], [1, -p, 0], [0, -1, p], [0, 1, p], [0, -1, -p], [0, 1, -p], [p, 0, -1], [p, 0, 1], [-p, 0, -1], [-p, 0, 1]].map(v => { const l = Math.hypot(...v); return v.map(x => x / l); });
    let F = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]].map(f => f.map(i => V[i]));
    const mid = (a, b) => { const m = a.map((x, i) => x + b[i]), l = Math.hypot(...m); return m.map(x => x / l); };
    for (let i = 0; i < level; i++) F = F.flatMap(([a, b, c]) => { const x = mid(a, b), y = mid(b, c), z = mid(c, a); return [[a, x, z], [b, y, x], [c, z, y], [x, y, z]]; });
    const seen = new Set(), out = [], key = v => v.map(x => x.toFixed(4)).join();
    for (const f of F) for (let i = 0; i < 3; i++) { const a = f[i], b = f[(i + 1) % 3], k = [key(a), key(b)].sort().join("|"); if (!seen.has(k)) { seen.add(k); out.push(...a, 3.3, ...b, 3.3); } }
    return out;
  }
  /* land and sea, reduced from global-land-mask (MIT, Todd Karin; GLOBE data) */
  const LAND = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHwAP+AAAAAAAAAAAAAAAAAAAAAAAAf/////+AAAAAAAABAAAAAAAAAAAAAAf+P///wAA+AAAAAAwAAAAAAAAAAAQAj4f///wAAIAAAAAAGAAAAAAAAAAAEAPwAf//wAAAAADAAP/4AGAAAAAAAD4i38AP//gAAAAAEBB///cDAAAABAAAfw3/gH//gAAAAAEDf///+/9gAAP/7//5ZjwD/+AAAH/AA/f////////8P//////h+H/gAAAf/z//f////////Mf/////9F4D8AeAA++P///////////AP/////wAYB4AAAD5////////////+Af/////gHgA4AAAH5///////////HwAHgH///gH0AAAAAH4/////////+AIAAAAB///4D+AAAAGCx/////////4A4AAAAA////n/AAAAKCD/////////wA4AAAAAf///n/wAAAbH//////////+AwAAAAAP/////wAAADf//////////9AAAAAAAH////4YAAAB///////////9AAAAAAAD////8AAAAB///////////4AAAAAAAD////+AAAAB/f4f///////wAAAAAAAD////gAAAAPxnwP///////hAAAAAAAD////AAAAAPgT3v//////+CAAAAAAAD///+AAAAAfADf//////+MCAAAAAAAB///8AAAAAOCAP///////mEAAAAAAAA///8AAAAAH+AA///////E4AAAAAAAAf//wAAAAAP/AA///////BAAAAAAAAAP//gAAAAAf/7////////gAAAAAAAAAD/AwAAAAAf////f/////gAAAAAAAAAF+AQAAAAB///+/n/////AAAAAAAAAAC+AAAAAAB///+fwH///+AAAAAAAAAAAeAAAAAAD////f/D///8AAAAAAAAAAAeEEAAAAD////v+B/z/AAAAAAAAAAAAPMAgAAAD////n+A/B+AAAAAAAAAAAAD8AAAAAD////34AeB/AgAAAAAAAAAAAPAAAAAD////3gAcAfAgAAAAAAAAAAADAAAAAD////+AAcAXgAAAAAAAAAAAABBwAAAD////8gAMADAAAAAAAAAAAAAAj/AAAB/////gAIAQAIAAAAAAAAAAAAH/gAAA/////gACAIAIAAAAAAAAAAAAH/8AAAIH///AAAAsGAAAAAAAAAAAAAH/+AAAAB//+AAAAUOAAAAAAAAAAAAAP/+AAAAB//8AAAAceAAAAAAAAAAAAAP//gAAAB//4AAAAMeAgAAAAAAAAAAAP//8AAAB//wAAAAGMg+AAAAAAAAAAAf///AAAA//wAAAACAAHgAAAAAAAAAAP///gAAA//wAAAABwAHwAAAAAAAAAAH///AAAAf/wAAAAAAAAQAAAAAAAAAAH///AAAAf/wAAAAAAAAAAAAAAAAAAAD//+AAAA//wgAAAAABxAAAAAAAAAAAD//+AAAA//wgAAAAAHxAAAAAAAAAAAA//8AAAA//jgAAAAAf7gAAAAAAAAAAAf/8AAAA//DgAAAAAf/gAAAAAAAAAAAf/8AAAAf/DAAAAAD//4AAAAAAAAAAAf/wAAAAf/DAAAAAH//4AAAAAAAAAAAf/AAAAAf+CAAAAAH//8AAAAAAAAAAAf/AAAAAP8AAAAAAH//+AAAAAAAAAAA/+AAAAAP8AAAAAAH//+AAAAAAAAAAA/8AAAAAH4AAAAAAD//8AAAAAAAAAAA/8AAAAAHwAAAAAADwf8AAAAAAAAAAA/wAAAAAAAAAAAAACAH4AAAAAAAAAAB/gAAAAAAAAAAAAAAAD4AAAAAAAAAAB+AAAAAAAAAAAAAAAAAAAGAAAAAAAAB8AAAAAAAAAAAAAAAAAAAIAAAAAAAAB8AAAAAAAAAAAAAAAAAQAYAAAAAAAAB4AAAAAAAAAAAAAAAAAAAwAAAAAAAAB4AAAAAAAAAAAAAAAAAAAAAAAAAAAADwAAAAAAAAAAAAAAAAAAAAAAAAAAAABwAAAAAAAAAAAAAAAAAAAAAAAAAAAABwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAeAAf/8f/AAAAAAAAAAAAsAAAAAAAAP/+H//////AAAAAAAAAAA+AAAAIf////8////////AAAAAAADMI/AAAB///////////////AAAAH/+H//+AAAH//////////////8AAAD/////+AAAP///////////////8AAAf/////4ABwf///////////////4AAAH//////AAD////////////////4AAA///////+f//////////////////A/z////////////////////////////////////////////////////////////////////////////////////////";
  const lerp = (a, b, k) => a + (b - a) * k, TAU = Math.PI * 2;

  class Core {
    constructor(glCanvas, hudCanvas) {
      this.gc = glCanvas; this.hc = hudCanvas; this.ctx = hudCanvas.getContext("2d");
      this.state = "offline"; this.power = 0; this.level = 0; this.target = 0; this.bands = new Array(16).fill(0); this.bandT = this.bands.slice();
      this.wave = new Array(96).fill(0); this.agents = []; this.running = {}; this.finished = {}; this.stats = {}; this.gauge = { cpu: 0, ram: 0 }; this.mx = this.my = this.px = this.py = 0; this.shapeA = this.shapeB = 0; this.morph = 1; this.ring = "classic"; this.shock = -1; this.intro = null; this.cast = []; this.quality = "high"; this.calm = false;
      this.now = { x: innerWidth / 2, y: innerHeight / 2, r: 180, hud: 0 }; this.want = { ...this.now };
      this.look = JSON.parse(JSON.stringify(LOOK.offline)); this.t = 0; this.spin = 0; this.last = 0; this.next = 0;
      this.startGL(); this.resize(); addEventListener("resize", () => this.resize());
      addEventListener("pointermove", e => { this.mx = e.clientX / innerWidth - .5; this.my = e.clientY / innerHeight - .5; });
      requestAnimationFrame(n => this.frame(n));
    }
    /* a graphics driver that refuses the particle sphere must not stop the interface: drawPlain takes over */
    startGL() { try { this.setupGL(); } catch (e) { console.warn("Particle sphere not available:", e.message); this.gl = null; } }
    setupGL() {
      const gl = this.gl = this.gc.getContext("webgl2", { alpha: true, antialias: false, premultipliedAlpha: true, powerPreference: "low-power" });
      if (!gl) return;
      this.gc.addEventListener("webglcontextlost", e => { e.preventDefault(); this.lost = true; });
      this.gc.addEventListener("webglcontextrestored", () => { this.lost = false; this.startGL(); });
      const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s)); return s; };
      const p = this.prog = gl.createProgram();
      gl.attachShader(p, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FRAG)); gl.linkProgram(p); gl.useProgram(p);
      this.u = {}; for (const n of ["res", "pos", "t", "R", "power", "level", "energy", "turb", "dpr", "spin", "c1", "c2", "mode", "shA", "shB", "morph"]) this.u[n] = gl.getUniformLocation(p, n);
      const bits = atob(LAND), map = new Uint8Array(180 * 90); for (let i = 0; i < map.length; i++) map[i] = bits.charCodeAt(i >> 3) >> 7 - (i & 7) & 1 ? 255 : 0;   // where there is land, two degrees a step
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, 180, 90, 0, gl.RED, gl.UNSIGNED_BYTE, map); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); this.fill();
    }
    fill() {
      const gl = this.gl; if (!gl) return;
      const N = { high: 10500, balanced: 6000, low: 2600 }[this.quality], inner = N * .16 | 0, orbit = N * .13 | 0, data = new Float32Array(N * 4);
      let rnd = 7; const rand = () => (rnd = (rnd * 16807) % 2147483647) / 2147483647;
      for (let i = 0; i < N; i++) {
        const y = 1 - 2 * (i + .5) / N, r = Math.sqrt(1 - y * y), a = i * 2.399963, s = Math.min(.999, rand());
        const kind = i % 100 < 16 ? 1 : i % 100 < 29 ? 2 : i % 100 < 34 ? 4 : 0;
        data.set([Math.cos(a) * r, y, Math.sin(a) * r, kind + s], i * 4);
      }
      this.N = N; this.points = this.vao(data);
      const cage = geodesic(this.quality === "high" ? 2 : 1); this.L = cage.length / 4; this.cage = this.vao(new Float32Array(cage));
    }
    vao(data) {
      const gl = this.gl, v = gl.createVertexArray(); gl.bindVertexArray(v); const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
      const loc = gl.getAttribLocation(this.prog, "a"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 0, 0); return v;
    }
    /* a look is a body and a set of rings; the points flow from the old body into the new one */
    setLook(shape, ring) { if (shape !== this.shapeB) { this.shapeA = this.shapeB; this.shapeB = shape; this.morph = this.calm ? 1 : 0; } this.ring = ring; this.ticks = null; }
    /* themes turn every colour of the core towards one hue; warnings and the offline grey stay as they are */
    setTheme(hue, sat = 1) { this.hue = hue; this.sat = sat; this.ticks = null; }
    paint(name) { const L = LOOK[name]; return this.hue === undefined || this.hue === null || name === "error" || name === "offline" ? L : { ...L, a: tint(L.a, this.hue, this.sat), b: tint(L.b, this.hue, this.sat) }; }
    setQuality(q, calm) { this.calm = calm; if (q !== this.quality) { this.quality = q; this.fill(); this.resize(); } }
    resize() {
      const d = this.dpr = Math.min(devicePixelRatio || 1, this.quality === "high" ? 1.5 : 1);
      for (const c of [this.gc, this.hc]) { c.width = innerWidth * d; c.height = innerHeight * d; }
      if (this.gl) this.gl.viewport(0, 0, this.gc.width, this.gc.height);
      this.ticks = null;
    }
    place(x, y, r, hud = 1, instant = false) { this.want = { x, y, r, hud }; if (instant) this.now = { ...this.want }; }
    set(state) { this.state = LOOK[state] ? state : "idle"; }
    voice(level, bands) { this.target = level; if (bands && bands.length) this.bandT = bands; else if (!level) this.bandT = this.bandT.map(() => 0); }
    ignite() { this.shock = 0; this.quake = 1; }

    frame(ms) {
      requestAnimationFrame(n => this.frame(n));
      const calm = this.state === "idle" || this.state === "offline";
      const moving = Math.abs(this.want.x - this.now.x) + Math.abs(this.want.r - this.now.r) > 1 || this.power < 1 || this.shock >= 0 || this.morph < 1 || this.intro !== null;
      const fps = this.calm ? 12 : this.now.r < 60 && !moving ? 14 : moving ? { high: 60, balanced: 45, low: 30 }[this.quality] : { high: calm ? 30 : 45, balanced: calm ? 20 : 30, low: 15 }[this.quality];
      if (document.hidden || ms < this.next - 2) return;
      this.next = Math.max(ms, this.next + 1000 / fps);
      const dt = Math.min(.1, (ms - this.last) / 1000); this.last = ms;
      const t0 = performance.now(); this.step(dt);
      const k = this.quake = Math.max(0, (this.quake || 0) - dt * 1.7), q = k * k * this.now.r * .16, keep = [this.now.x, this.now.y];
      if (k > 0 && !this.calm) { this.now.x += Math.sin(ms * .071) * q; this.now.y += Math.cos(ms * .093) * q; }
      if (!this.paused) { this.drawGL(); this.drawHUD(); } [this.now.x, this.now.y] = keep;
      // slow computers get fewer particles by themselves
      this.cost = lerp(this.cost ?? 8, Math.max(performance.now() - t0, moving ? (this.gap = lerp(this.gap ?? 16, dt * 1000, .1)) - 14 : 0), moving ? .09 : .04);
      if (this.cost > 24 && this.quality !== "low") { this.setQuality(this.quality === "high" && this.cost < 60 ? "balanced" : "low", this.calm); this.cost = this.gap = undefined; this.onSlow?.(this.quality); }
    }
    step(dt) {
      const k = 1 - Math.exp(-dt * 3.4), L = this.paint(this.state), q = 1 - Math.exp(-dt * 16), m = 1 - Math.exp(-dt * 4.6);
      for (let i = 0; i < 3; i++) { this.look.a[i] = lerp(this.look.a[i], L.a[i], k); this.look.b[i] = lerp(this.look.b[i], L.b[i], k); }
      this.look.energy = lerp(this.look.energy, L.energy, k); this.look.turb = lerp(this.look.turb, L.turb, k);
      this.level = lerp(this.level, this.target, q); this.bands = this.bands.map((b, i) => lerp(b, this.bandT[i] || 0, q));
      for (const f of ["x", "y", "r", "hud"]) this.now[f] = lerp(this.now[f], this.want[f], this.calm ? 1 : m);
      this.px = lerp(this.px, this.calm ? 0 : this.mx, k * .7); this.py = lerp(this.py, this.calm ? 0 : this.my, k * .7);
      for (const g of ["cpu", "ram"]) this.gauge[g] = lerp(this.gauge[g], this.stats[g] || 0, k * .5);
      if (this.morph < 1) this.morph = Math.min(1, this.morph + dt / 1.6);
      const slow = this.calm ? .15 : 1;
      this.t += dt * slow * (.6 + this.look.energy); this.spin += dt * slow * (.09 + this.look.energy * .55);
      if (this.shock >= 0) { this.shock += dt / 1.5; if (this.shock > 1) this.shock = -1; }
      if (this.state === "listening") { this.wave.unshift(this.level); this.wave.length = 96; }
    }
    drawGL() {
      const gl = this.gl; if (!gl || this.lost) return;
      const d = this.dpr, n = this.now, u = this.u, breathe = 1 + Math.sin(this.t * 1.5) * .018;
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform2f(u.res, this.gc.width, this.gc.height); gl.uniform2f(u.pos, n.x * d, n.y * d); gl.uniform1f(u.t, this.t);
      gl.uniform1f(u.R, n.r * d * breathe); gl.uniform1f(u.power, this.power); gl.uniform1f(u.level, this.level); gl.uniform1f(u.energy, this.look.energy);
      gl.uniform1f(u.turb, this.look.turb); gl.uniform1f(u.dpr, d); gl.uniform1f(u.spin, this.spin); gl.uniform3fv(u.c1, this.look.a); gl.uniform3fv(u.c2, this.look.b);
      gl.uniform1f(u.shA, this.shapeA); gl.uniform1f(u.shB, this.shapeB); gl.uniform1f(u.morph, this.morph); gl.uniform1f(u.mode, 0); gl.bindVertexArray(this.points); gl.drawArrays(gl.POINTS, 0, this.N);
      if (n.r > 60 && [0, 3, 4].includes(this.shapeB)) { gl.uniform1f(u.mode, 1); gl.bindVertexArray(this.cage); gl.drawArrays(gl.LINES, 0, this.L); }
    }
    css(alpha, mix = .5, c) { const L = this.look, v = i => Math.round(255 * (c ? c[i] : lerp(L.a[i], L.b[i], mix))); return `rgba(${v(0)},${v(1)},${v(2)},${alpha})`; }

    drawHUD() {
      const c = this.ctx, d = this.dpr, n = this.now, R = n.r, p = Math.max(0, this.power * 1.6 - .6), hud = n.hud * p, t = this.t, S = this.state;
      c.setTransform(d, 0, 0, d, 0, 0); c.clearRect(0, 0, innerWidth, innerHeight);
      if (hud > .02) this.drawFloor(c, n, R, hud);
      // nucleus light
      const g = c.createRadialGradient(n.x, n.y, 0, n.x, n.y, R * 1.7), glow = (.16 + this.level * .3 + this.look.energy * .1) * this.power * ([6, 7, 9].includes(this.shapeB) ? .3 : 1) * (this.soft ? .32 : 1);
      g.addColorStop(0, this.css(Math.min(1, glow * 3.4), 1)); g.addColorStop(.07, this.css(glow * 2, .95)); g.addColorStop(.25, this.css(glow * .85, .5)); g.addColorStop(1, this.css(0, 0));
      c.fillStyle = g; c.fillRect(n.x - R * 1.7, n.y - R * 1.7, R * 3.4, R * 3.4);
      if (this.power < .85 && !this.calm) this.drawWarp(c, n, R);
      if (this.intro !== null) this.drawIntro(c, n, R);
      if (!this.gl || this.lost) this.drawPlain(c, n, R);
      if (![6, 7, 9].includes(this.shapeB)) this.drawArcs(c, n, R);
      if (this.shock >= 0) {
        const s = this.shock, e = 1 - Math.pow(1 - s, 3);
        c.lineWidth = 2 + 26 * (1 - s) * (1 - s); c.strokeStyle = this.css(.5 * (1 - s), .9); c.beginPath(); c.arc(n.x, n.y, R * (1 + e * 5), 0, TAU); c.stroke();
        for (let i = 0; i < 70 && !this.calm; i++) { const h = Math.abs(Math.sin(i * 57.3) * 4375) % 1, a = i * 2.39996, r = R * (.9 + e * (2 + h * 5)), l = R * .5 * h * (1 - s); c.strokeStyle = this.css((1 - s) * (.35 + h * .6), .6 + h * .4); c.lineWidth = 1 + h * 1.6; c.beginPath(); c.moveTo(n.x + Math.cos(a) * r, n.y + Math.sin(a) * r); c.lineTo(n.x + Math.cos(a) * (r + l), n.y + Math.sin(a) * (r + l)); c.stroke(); }
        c.lineWidth = 1; c.strokeStyle = this.css(.8 * (1 - s), 1); c.beginPath(); c.arc(n.x, n.y, R * (1 + e * 3.4), 0, TAU); c.stroke();
      }
      if (p <= 0) return;
      c.save(); c.translate(n.x, n.y); c.lineCap = "butt";
      const arc = (r, a, b) => { c.beginPath(); c.arc(0, 0, r, a, b); c.stroke(); };
      // radial waveform around the sphere: voice bands when speaking, history of your voice when listening
      const live = S === "speaking" || S === "listening", bars = 96, base = R * 1.3;
      c.lineWidth = Math.max(1, R / 95); c.strokeStyle = this.css(live ? .95 : .45, .8); c.beginPath();
      for (let i = 0; i < bars; i++) {
        const a = -Math.PI / 2 + i / bars * TAU, half = i < bars / 2 ? i : bars - i;
        let v = .05 + .035 * Math.sin(i * .55 + t * 2) ** 2;
        if (S === "speaking") { const f = half / (bars / 2) * 15, j = f | 0; v += lerp(this.bands[j], this.bands[Math.min(15, j + 1)], f - j) * .85; }
        else if (S === "listening") v += (this.wave[half * 1.6 | 0] || 0) * .9;
        else if (S === "thinking") v += .2 * Math.max(0, Math.sin(i / bars * TAU * 3 - t * 3)) ** 6;
        const l = R * .3 * v * p; c.moveTo(Math.cos(a) * base, Math.sin(a) * base); c.lineTo(Math.cos(a) * (base + l), Math.sin(a) * (base + l));
      }
      c.stroke();
      // working ring: what it shows depends on the state
      const w = R * 1.2; c.lineWidth = Math.max(1.5, R / 48);
      if (S === "thinking") for (let i = 0; i < 3; i++) { c.strokeStyle = this.css(.85 - i * .2, .7); const a = t * (1.7 - i * .5) + i * 2.1; arc(w - i * R * .035, a, a + .55 + .35 * Math.sin(t + i)); }
      else if (S === "executing") for (let i = 0; i < 24; i++) { const on = ((i - t * 9) % 24 + 24) % 24; c.strokeStyle = this.css(on < 9 ? .95 - on * .09 : .1, .9); const a = i / 24 * TAU; arc(w, a + .03, a + TAU / 24 - .03); }
      else if (S === "error") for (let i = 0; i < 4; i++) { c.strokeStyle = this.css(.5 + .4 * Math.sin(t * 6), .5); const a = i * Math.PI / 2 + .25; arc(w, a, a + 1.05); }
      else { c.lineWidth = 1; c.strokeStyle = this.css(S === "offline" ? .2 : .28, .5); if (S === "offline") c.setLineDash([3, 9]); arc(w, 0, TAU * p); c.setLineDash([]); }
      if (hud > .02) {
        c.globalAlpha = hud; const o = R * 1.72;
        // tick bezel, drawn once and turned
        if (!this.ticks || Math.abs(this.ticks.r - this.want.r) > 1) this.ticks = this.makeTicks(this.want.r);
        if (!["poly", "swirl", "scan", "skyline", "frame", "eq"].includes(this.ring)) { c.save(); c.rotate(this.spin * .12); const T = this.ticks, k = R / T.r; c.drawImage(T.c, -T.s / 2 * k, -T.s / 2 * k, T.s * k, T.s * k); c.restore(); }
        this.drawFrame(c, R); this.drawStage3D(c, R);
        if (this.ring === "classic") { c.lineWidth = R * .035; c.strokeStyle = this.css(.3, .4); }
        if (this.ring === "classic") for (const [a, l] of [[.1, .9], [1.25, .3], [2.2, 1.3], [4.1, .5], [5, .8]]) arc(R * 1.6, a - this.spin * .3, a + l - this.spin * .3);
        c.globalAlpha = 1;
      }
      c.restore();
    }
    /* the hologram stands on a projector: a floor in perspective, a cone of light, and the agents circling in space */
    drawFloor(c, n, R, al) {
      const W = innerWidth, H = innerHeight, y0 = n.y + R * .92, key = [W, H, y0 | 0, n.x | 0, this.hue, this.sat].join();
      if (!this.floor || this.floor.key !== key) {
        const f = document.createElement("canvas"); f.width = W; f.height = Math.max(2, H - y0 | 0); const g = f.getContext("2d"), h = f.height, x0 = n.x, L = this.paint("idle"), col = (a, m) => `rgba(${[0, 1, 2].map(i => 255 * lerp(L.a[i], L.b[i], m) | 0)},${a})`;
        const glow = g.createRadialGradient(x0, 0, 0, x0, 0, W * .62); glow.addColorStop(0, col(.36, .5)); glow.addColorStop(.35, col(.12, .3)); glow.addColorStop(1, col(0, 0)); g.fillStyle = glow; g.fillRect(0, 0, W, h);
        g.lineWidth = 1; for (let i = -34; i <= 34; i++) { const k = g.createLinearGradient(0, 0, 0, h); k.addColorStop(0, col(0, .6)); k.addColorStop(.3, col(.2, .6)); k.addColorStop(1, col(.05, .4)); g.strokeStyle = k; g.beginPath(); g.moveTo(x0 + i * W * .018, 0); g.lineTo(x0 + i * W * .16, h); g.stroke(); }
        for (let i = 0; i < 13; i++) { const y = Math.pow(i / 13, 2.1) * h; g.strokeStyle = col(.05 + .16 * (i / 13), .6); g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }
        const edge = g.createLinearGradient(0, 0, W, 0); edge.addColorStop(0, "#000"); edge.addColorStop(.3, "#0000"); edge.addColorStop(.7, "#0000"); edge.addColorStop(1, "#000"); g.globalCompositeOperation = "destination-out"; g.fillStyle = edge; g.fillRect(0, 0, W, h);
        this.floor = { c: f, key };
      }
      c.globalAlpha = al; c.drawImage(this.floor.c, 0, y0); const hz = c.createLinearGradient(n.x - R * 3.4, 0, n.x + R * 3.4, 0); hz.addColorStop(0, this.css(0, 1)); hz.addColorStop(.5, this.css(.75, 1)); hz.addColorStop(1, this.css(0, 1)); c.fillStyle = hz; c.fillRect(n.x - R * 3.4, y0, R * 6.8, 1.4); c.globalAlpha = 1;
    }
    drawStage3D(c, R) {
      const hud = this.now.hud, t = this.t, e = this.look.energy, y = R * 1.36, X = R * 1.5, Y = R * .29, talk = this.level, el = (k, a = 0, b = TAU) => { c.beginPath(); c.ellipse(0, y, X * k, Y * k, 0, a, b); c.stroke(); };
      // cone of light from the projector to the hologram
      const cone = c.createLinearGradient(0, y, 0, -R * .5); cone.addColorStop(0, this.css(.42 + talk * .3, .8)); cone.addColorStop(.45, this.css(.1 + talk * .12, .6)); cone.addColorStop(1, this.css(0, .5));
      c.fillStyle = cone; for (let i = 0; i < 6; i++) { const w = 1 - i * .15; c.globalAlpha = hud * .3; c.beginPath(); c.moveTo(-X * .42 * w, y); c.lineTo(-R * 1.2 * w, -R * .5); c.lineTo(R * 1.2 * w, -R * .5); c.lineTo(X * .42 * w, y); c.ellipse(0, y, X * .42 * w, Y * .42 * w, 0, 0, Math.PI); c.fill(); } c.globalAlpha = hud;
      // machined platform: solid discs, then lit edges
      for (const [k, dy, al] of [[1.02, .1, .9], [.82, .05, .9], [.6, 0, .95]]) { c.save(); c.translate(0, dy * R); const g = c.createLinearGradient(-X * k, 0, X * k, 0); g.addColorStop(0, "#030a18"); g.addColorStop(.5, "#0b2348"); g.addColorStop(1, "#030a18"); c.globalAlpha = hud * al * .82; c.fillStyle = g; c.beginPath(); c.ellipse(0, y, X * k, Y * k, 0, 0, TAU); c.fill(); c.globalAlpha = hud; c.lineWidth = 1.6; c.strokeStyle = this.css(.5, .7); el(k); c.restore(); }
      const pool = c.createRadialGradient(0, 0, 0, 0, 0, X * .5); pool.addColorStop(0, "rgba(255,255,255," + (.75 + talk * .25) + ")"); pool.addColorStop(.18, this.css(.85, 1)); pool.addColorStop(1, this.css(0, .6)); c.save(); c.translate(0, y); c.scale(1, Y / X); c.fillStyle = pool; c.beginPath(); c.arc(0, 0, X * .5, 0, TAU); c.fill(); c.restore();
      c.lineWidth = 3; for (let i = 0; i < 40; i++) { const a = i / 40 * TAU + this.spin * .4, on = ((i - t * (3 + e * 16)) % 40 + 40) % 40, d = .5 + .5 * Math.sin(a); c.strokeStyle = this.css((on < 9 ? .95 - on * .09 : .2) * (.35 + .65 * d), .85); el(.71, a, a + .1); }
      for (let i = 0; i < 3; i++) { const u = (t * .22 + i / 3) % 1; c.lineWidth = 1.6; c.strokeStyle = this.css(.55 * (1 - u) * (1 + talk), .9); c.save(); c.translate(0, .1 * R); el(1.02 + u * .75); c.restore(); }
      // sparks rising in the cone
      for (let i = 0; i < 34 && !this.calm; i++) { const h = Math.abs(Math.sin(i * 78.2) * 4375) % 1, u = (t * (.09 + h * .12) + h * 7) % 1, w = lerp(X * .34, R * .95, u), x = Math.sin(i * 2.4 + t * .4 * (h - .5)) * w; c.fillStyle = this.css(.9 * Math.sin(u * Math.PI), 1); const q = 1 + h * 1.8; c.fillRect(x, y - u * R * 1.7, q, q); }
      this.drawOrbit(c, R, y + .1 * R, X * 1.36, Y * 1.42);
    }
    drawOrbit(c, R, y, X, Y) {
      const list = this.agents; if (!list.length) return; const hud = this.now.hud, now = performance.now();
      c.lineWidth = 1; c.strokeStyle = this.css(.3, .7); c.setLineDash([2, 7]); c.beginPath(); c.ellipse(0, y, X, Y, 0, 0, TAU); c.stroke(); c.setLineDash([]);
      const seat = list.map((ag, i) => { const a = i / list.length * TAU + this.t * .07; return { ag, d: Math.sin(a), x: Math.cos(a) * X, y: y + Math.sin(a) * Y, job: this.running[ag.id] }; }).sort((a, b) => a.d - b.d);
      for (const s of seat) {
        const { ag, job } = s, k = .62 + .38 * (s.d + 1) / 2, done = now - (this.finished[ag.id] || -1e9), r = Math.max(9, R * .088) * k * (job ? 1.25 : 1), lift = r * 1.5 + (job ? R * .16 + Math.sin(this.t * 2 + s.x) * 3 : 0), x = s.x, yy = s.y - lift, al = hud * (job ? 1 : .42 + .58 * (s.d + 1) / 2);
        if (job) { const ex = 0, ey = R * .35, bx = x * .55, by = Math.min(yy, ey) - R * .35, g = c.createLinearGradient(x, yy, ex, ey); g.addColorStop(0, ag.color + "ee"); g.addColorStop(1, ag.color + "00"); for (const [w, q] of [[7, .18], [1.8, 1]]) { c.globalAlpha = hud * q; c.lineWidth = w; c.strokeStyle = g; c.beginPath(); c.moveTo(x, yy); c.quadraticCurveTo(bx, by, ex, ey); c.stroke(); }
          for (let j = 0; j < 5; j++) { const u = (this.t * .4 + j / 5) % 1, px = (1 - u) ** 2 * x + 2 * u * (1 - u) * bx + u * u * ex, py = (1 - u) ** 2 * yy + 2 * u * (1 - u) * by + u * u * ey; c.globalAlpha = hud * Math.sin(u * Math.PI); c.fillStyle = "#fff"; c.beginPath(); c.arc(px, py, 2.2, 0, TAU); c.fill(); } }
        c.globalAlpha = al * .55; const sh = c.createRadialGradient(x, s.y, 0, x, s.y, r * 2); sh.addColorStop(0, ag.color); sh.addColorStop(1, ag.color + "00"); c.save(); c.translate(0, s.y * .72); c.scale(1, .28); c.fillStyle = sh; c.fillRect(x - r * 2, s.y - r * 2, r * 4, r * 4); c.restore();
        c.globalAlpha = al; const b = c.createRadialGradient(x - r * .35, yy - r * .4, r * .1, x, yy, r); b.addColorStop(0, "#fff"); b.addColorStop(.28, ag.color); b.addColorStop(1, ag.color + "22"); c.fillStyle = "#040b18"; c.beginPath(); c.arc(x, yy, r, 0, TAU); c.fill(); c.fillStyle = b; c.beginPath(); c.arc(x, yy, r, 0, TAU); c.fill();
        c.lineWidth = 1.4; c.strokeStyle = ag.color; c.beginPath(); c.arc(x, yy, r, 0, TAU); c.stroke(); if (job) { c.lineWidth = 2; const q = this.t * 2.4; for (const z of [0, Math.PI]) { c.beginPath(); c.arc(x, yy, r + 5, q + z, q + z + 1.7); c.stroke(); } }
        if (done < 1400) { const u = done / 1400; c.globalAlpha = hud * (1 - u); c.lineWidth = 3; c.beginPath(); c.arc(x, yy, r + 44 * u, 0, TAU); c.stroke(); }
        if (job || s.d > .35 && R > 130) { c.globalAlpha = al; c.textAlign = "center"; c.textBaseline = "alphabetic"; c.fillStyle = "#fff"; c.font = `600 ${job ? 14 : 12.5}px Saira`; c.fillText(ag.name, x, yy - r - (job ? 24 : 7)); if (job) { c.fillStyle = ag.color; c.font = "500 12.5px Saira"; c.fillText(job.detail.slice(0, 24), x, yy - r - 9); } }
      }
      c.globalAlpha = hud;
    }
    /* computers without WebGL still get a sphere, drawn with fewer points */
    drawPlain(c, n, R) {
      const N = 700, e = 1 - Math.pow(1 - Math.min(1, this.power * 1.2), 3), cs = Math.cos(this.spin), sn = Math.sin(this.spin);
      for (let i = 0; i < N; i++) {
        const inner = i % 4 === 0, y = 1 - 2 * (i + .5) / N, r = Math.sqrt(1 - y * y), a = i * 2.399963, x0 = Math.cos(a) * r, z0 = Math.sin(a) * r;
        const x = x0 * cs - z0 * sn, z = x0 * sn + z0 * cs, k = (inner ? .36 : .86 + .07 * Math.sin(a * 3 + this.t * 2) * (1 + this.look.turb * 2) + this.level * .16) * (1 + (1 - e) * 5);
        c.fillStyle = this.css((inner ? .6 : .2 + .5 * (1 - z) / 2) * Math.min(1, this.power * 3), inner ? .9 : .4 + .3 * y); const q = inner ? 2.2 : 1.8; c.fillRect(n.x + x * k * R, n.y + y * k * R, q, q);
      }
    }
    /* light rushing into the core while it assembles */
    drawWarp(c, n, R) {
      const pw = this.power, far = Math.hypot(innerWidth, innerHeight) * .62, fade = Math.min(1, pw * 6) * Math.min(1, (.85 - pw) * 5);
      c.lineCap = "round";
      for (let i = 0; i < 130; i++) {
        const a = i * 2.39996, s = Math.abs(Math.sin(i * 127.1 + 3.7) * 43758.5453) % 1, u = (s + this.t * (.16 + pw * .5)) % 1, v = 1 - u, r = R * .5 + (far - R * .5) * v * v, l = (18 + 150 * pw) * v * (.4 + s);
        const x = Math.cos(a), y = Math.sin(a); c.lineWidth = .8 + 1.6 * v; c.strokeStyle = this.css(fade * (.12 + .6 * Math.sin(u * Math.PI)), .35 + s * .65);
        c.beginPath(); c.moveTo(n.x + x * r, n.y + y * r); c.lineTo(n.x + x * (r + l), n.y + y * (r + l)); c.stroke();
      }
    }
    /* energy threads from the nucleus to the shell: more of them the harder it works */
    drawArcs(c, n, R) {
      const hot = { idle: 1.3, listening: 2, thinking: 7, executing: 6, speaking: 3 + this.level * 9, error: 4, offline: 0 }[this.state] * (this.power > .25 ? this.power : 0);
      this.arcs = (this.arcs || []).filter(a => this.t - a.t < a.life);
      if (!this.calm && this.arcs.length < hot && Math.random() < .12 + hot * .05) {
        const a = Math.random() * TAU, b = a + (Math.random() - .5) * 1.3, pts = [], k = 9;
        for (let i = 0; i <= k; i++) { const u = i / k, r = .16 + u * .74, an = lerp(a, b, u) + (i && i < k ? (Math.random() - .5) * .22 : 0); pts.push([Math.cos(an) * r, Math.sin(an) * r]); }
        this.arcs.push({ t: this.t, life: .35 + Math.random() * .5, pts });
      }
      c.lineJoin = "round";
      for (const a of this.arcs) {
        const u = (this.t - a.t) / a.life, al = Math.sin(u * Math.PI) * (hot > 1 ? .75 : .4), m = Math.min(a.pts.length, 2 + Math.ceil(u * 2.2 * a.pts.length));
        c.beginPath(); for (let i = 0; i < m; i++) c[i ? "lineTo" : "moveTo"](n.x + a.pts[i][0] * R, n.y + a.pts[i][1] * R);
        c.strokeStyle = this.css(al * .28, .6); c.lineWidth = 6; c.stroke(); c.strokeStyle = this.css(al, 1); c.lineWidth = 1.1; c.stroke();
      }
    }
    makeTicks(r) {
      const s = Math.ceil(r * 3.8), cv = document.createElement("canvas"), d = this.dpr; cv.width = cv.height = s * d; const c = cv.getContext("2d"); c.scale(d, d); c.translate(s / 2, s / 2);
      for (let i = 0; i < 180; i++) { const a = i / 180 * TAU, big = i % 15 === 0; c.strokeStyle = `rgba(90,190,255,${big ? .7 : .24})`; c.lineWidth = big ? 1.5 : 1; c.beginPath();
        c.moveTo(Math.cos(a) * r * 1.68, Math.sin(a) * r * 1.68); c.lineTo(Math.cos(a) * r * (big ? 1.75 : 1.705), Math.sin(a) * r * (big ? 1.75 : 1.705)); c.stroke(); }
      return { c: cv, s, r };
    }
    /* the opening film: a spark, plates that fly in and lock, the team docking, then the charge before ignition */
    drawIntro(c, n, R) {
      const u = this.intro, W = innerWidth, cl = x => Math.max(0, Math.min(1, x)), seg = (a, b) => cl((u - a) / (b - a)), out = x => 1 - Math.pow(1 - x, 4), h = i => Math.abs(Math.sin(i * 91.7) * 9341) % 1;
      c.save(); c.translate(n.x, n.y); c.globalCompositeOperation = "lighter"; c.lineCap = "butt";
      this.drawStage(c, R, u, seg, out, h);
      // spark and lens streak
      const s = seg(0, .07), fade = 1 - seg(.16, .42) * .8, charge = seg(.86, 1), len = W * (.04 + .62 * out(seg(.02, .16))) * (1 - .55 * seg(.2, .5) + charge * .6), k = s * fade * (.8 + .2 * Math.sin(this.t * 23)) + charge * .5;
      let g = c.createLinearGradient(-len, 0, len, 0); g.addColorStop(0, this.css(0, 0)); g.addColorStop(.5, this.css(cl(k), 1)); g.addColorStop(1, this.css(0, 0)); c.fillStyle = g; c.fillRect(-len, -1.5, len * 2, 3); c.globalAlpha = .25; c.fillRect(-len * .7, -7, len * 1.4, 14); c.globalAlpha = 1;
      const q = R * (.25 + .5 * s + .5 * charge); g = c.createRadialGradient(0, 0, 0, 0, 0, q); g.addColorStop(0, `rgba(255,255,255,${cl(k)})`); g.addColorStop(.18, this.css(cl(k * .7), 1)); g.addColorStop(1, this.css(0, 0)); c.fillStyle = g; c.fillRect(-q, -q, q * 2, q * 2);
      // three collars; every plate comes from far out, turning, and flares when it locks
      [[1.3, .13, 18, .18, 1], [1.52, .05, 36, .32, -1], [1.68, .16, 12, .46, 1]].forEach(([r0, th, N, at, dir], ring) => {
        for (let i = 0; i < N; i++) {
          const a0 = at + h(i + ring * 40) * .16, x = seg(a0, a0 + .15); if (!x) continue;
          const e = out(x), r = R * (r0 + (1 - e) * (3.2 + h(i + 9) * 2)), a = i / N * TAU + dir * (this.spin * .5 + (1 - e) * 1.7), w = TAU / N * .8, lock = x < 1 ? 0 : Math.max(0, 1 - (u - a0 - .15) * 13);
          c.lineWidth = R * th * (1 + (1 - e) * .8); c.strokeStyle = this.css(.1 * e + .85 * lock + charge * .3, .6 + lock * .4); c.beginPath(); c.arc(0, 0, r, a, a + w); c.stroke();
          c.lineWidth = 1.2; c.strokeStyle = this.css(.75 * e, .85); for (const o of [-th / 2, th / 2]) { c.beginPath(); c.arc(0, 0, r + R * o, a, a + w); c.stroke(); }
        }
        if (u > at + .3 && u < at + .33 && !this.locks?.[ring]) { (this.locks = this.locks || {})[ring] = 1; this.quake = .5 + ring * .1; }
        const done = seg(at + .3, at + .36); if (done > 0 && done < 1) { c.lineWidth = 3 * (1 - done); c.strokeStyle = this.css(.9 * (1 - done), 1); c.beginPath(); c.arc(0, 0, R * (r0 + done * .9), 0, TAU); c.stroke(); }
      });
      // the team: each agent shoots in on its own beam and takes its place
      const M = Math.min(12, this.cast.length); c.textAlign = "center"; c.textBaseline = "middle";
      for (let i = 0; i < M; i++) {
        const A = this.cast[i], x = seg(.52 + i * .034, .6 + i * .034); if (!x) continue;
        const e = out(x), a = -Math.PI / 2 + (i + .5) / M * TAU, r = R * (1.98 + (1 - e) * 3), X = Math.cos(a) * r, Y = Math.sin(a) * r * .97, hit = Math.max(0, 1 - (u - .6 - i * .034) * 14) * (x >= 1);
        c.strokeStyle = A.color; c.globalAlpha = .2 + hit * .8; c.lineWidth = 1 + hit * 2; c.beginPath(); c.moveTo(Math.cos(a) * R * .3, Math.sin(a) * R * .3); c.lineTo(X, Y); c.stroke(); c.globalAlpha = 1;
        c.globalCompositeOperation = "source-over"; c.fillStyle = "#040b18"; c.lineWidth = 2; c.beginPath(); c.arc(X, Y, 17 + hit * 8, 0, TAU); c.fill(); c.stroke(); c.globalCompositeOperation = "lighter";
        c.fillStyle = "#fff"; c.font = "600 13px Saira, sans-serif"; c.fillText(A.name.slice(0, 2), X, Y + 1); c.globalAlpha = e; c.font = "500 14px Saira, sans-serif"; c.fillText(A.name, X, Y + (Y > 0 ? 34 : -33)); c.globalAlpha = 1;
      }
      // everything is pulled in just before ignition
      if (charge) for (let i = 0; i < 46; i++) { const f = (h(i) + charge * 2.2) % 1, a = i * 2.39996, r = R * (3.2 * (1 - f) + .2); c.strokeStyle = this.css(f * charge, 1); c.lineWidth = 1.4; c.beginPath(); c.moveTo(Math.cos(a) * r, Math.sin(a) * r); c.lineTo(Math.cos(a) * (r + R * .35 * (1 - f)), Math.sin(a) * (r + R * .35 * (1 - f))); c.stroke(); }
      c.restore();
    }
    /* the space the film plays in: a corridor of light, a floor and a ceiling to the horizon, dials and scanning beams */
    drawStage(c, R, u, seg, out, h) {
      const W = innerWidth, H = innerHeight, far = Math.hypot(W, H) * .6, t = this.t, lite = this.quality === "low"; if (u < .02) this.locks = {};
      // floor and ceiling
      const g = seg(.03, .2) * (1 - seg(.8, .92)); if (g > 0) for (const s of [1, -1]) {
        c.lineWidth = 1; for (let i = 0; i < 14; i++) { const z = (i + 1 - (t * 1.3) % 1) / 14, y = s * (H * .1 + H * .5 * Math.pow(1 - z, 2.6)); c.strokeStyle = this.css(g * .5 * Math.pow(1 - z, 1.4), .3); c.beginPath(); c.moveTo(-W, y); c.lineTo(W, y); c.stroke(); }
        for (let i = -12; i <= 12; i++) { const l = c.createLinearGradient(0, s * H * .1, 0, s * H * .6); l.addColorStop(0, this.css(0, .3)); l.addColorStop(1, this.css(g * .42, .4)); c.strokeStyle = l; c.beginPath(); c.moveTo(i * W * .018, s * H * .1); c.lineTo(i * W * .13, s * H * .6); c.stroke(); }
      }
      // hexagon gates rush past
      const k = seg(.05, .13) * (1 - seg(.5, .66)); if (k > 0) for (let i = 0; i < (lite ? 7 : 13); i++) {
        const z = 1 - (i / 13 + t * .3) % 1, r = R * .35 / (z * z + .035), a = Math.min(1, (1 - z) * 3) * Math.min(1, z * 5) * k; if (r > far * 1.5) continue;
        c.lineWidth = 1 + 7 * Math.pow(1 - z, 3); c.strokeStyle = this.css(a * .55, .35 + .5 * h(i)); c.beginPath(); for (let j = 0; j <= 6; j++) { const b = j / 6 * TAU + z * 1.6 + i * .2; c[j ? "lineTo" : "moveTo"](Math.cos(b) * r, Math.sin(b) * r); } c.stroke();
        for (let j = 0; j < 6; j += 2) { const b = j / 6 * TAU + z * 1.6 + i * .2; c.strokeStyle = this.css(a, 1); c.beginPath(); c.moveTo(Math.cos(b) * r, Math.sin(b) * r); c.lineTo(Math.cos(b) * r * 1.09, Math.sin(b) * r * 1.09); c.stroke(); }
      }
      // wide dials open around everything
      [[2.5, .3, 60, 1], [3.05, .38, 28, -1], [3.7, .46, 90, 1]].forEach(([r0, at, N, dir], n) => {
        const e = out(seg(at, at + .16)), f = e * (1 - seg(.9, 1)); if (f <= 0) return; const r = R * r0 * (1.5 - .5 * e), turn = dir * (t * .22 + (1 - e) * 2.4);
        c.lineWidth = n === 1 ? R * .05 : 1; c.strokeStyle = this.css(f * (n === 1 ? .16 : .3), .5); for (let i = 0; i < 3; i++) { c.beginPath(); c.arc(0, 0, r, turn + i * TAU / 3, turn + i * TAU / 3 + 1.55 * e); c.stroke(); }
        c.lineWidth = 1; for (let i = 0; i < N * e; i++) { const a = turn * .6 + i / N * TAU, big = i % 5 === 0; c.strokeStyle = this.css(f * (big ? .75 : .28), .8); c.beginPath(); c.moveTo(Math.cos(a) * r * 1.02, Math.sin(a) * r * 1.02); c.lineTo(Math.cos(a) * r * (big ? 1.055 : 1.035), Math.sin(a) * r * (big ? 1.055 : 1.035)); c.stroke(); }
      });
      // two scanning beams
      for (const [at, side] of [[.4, 1], [.72, -1]]) { const x = seg(at, at + .11); if (x > 0 && x < 1) { const X = side * (x * 2 - 1) * R * 3.4, a = Math.sin(x * Math.PI), l = c.createLinearGradient(X - side * R * .9, 0, X, 0); l.addColorStop(0, this.css(0, .5)); l.addColorStop(1, this.css(a * .22, .8)); c.fillStyle = l; c.fillRect(Math.min(X, X - side * R * .9), -H * .5, R * .9, H); c.fillStyle = this.css(a * .9, 1); c.fillRect(X - 1, -H * .5, 2, H); } }
      // rays break out of the core while it charges
      const q = seg(.84, 1); if (q > 0) for (let i = 0; i < 26; i++) { const a = i * 2.39996 + t * .25 * (i % 2 ? 1 : -1), w = .012 + .05 * h(i), l = far * (.35 + .65 * h(i + 7)) * q, p = .16 * q * (.5 + .5 * Math.sin(t * 9 + i * 3)), ray = c.createRadialGradient(0, 0, R * .2, 0, 0, l); ray.addColorStop(0, this.css(p * 1.6, 1)); ray.addColorStop(1, this.css(0, .6)); c.fillStyle = ray; c.beginPath(); c.moveTo(0, 0); c.lineTo(Math.cos(a - w) * l, Math.sin(a - w) * l); c.lineTo(Math.cos(a + w) * l, Math.sin(a + w) * l); c.fill(); }
    }
    drawFrame(c, R) {
      const S = this.spin, e = this.look.energy, poly = (r, n, rot) => { c.beginPath(); for (let i = 0; i <= n; i++) { const a = rot + i / n * TAU; c[i ? "lineTo" : "moveTo"](Math.cos(a) * r, Math.sin(a) * r); } };
      if (this.ring === "classic") { this.drawSweep(c, R); this.drawGyro(c, R); }
      else if (this.ring === "blades") {            // machined blades, counter-turning collars
        const n = 28; for (let i = 0; i < n; i++) { const a = i / n * TAU + S * .35, w = TAU / n * .62, on = ((i - this.t * (2 + e * 14)) % n + n) % n; c.fillStyle = this.css(.1 + (on < 7 ? .5 * (1 - on / 7) : 0), .6); c.strokeStyle = this.css(.42, .7); c.lineWidth = 1; c.beginPath(); c.arc(0, 0, R * 1.58, a, a + w); c.arc(0, 0, R * 1.36, a + w * 1.25, a + w * .25, true); c.closePath(); c.fill(); c.stroke(); }
        c.lineWidth = R * .05; c.strokeStyle = this.css(.5, .6); for (let i = 0; i < 6; i++) { const a = -S * .6 + i * TAU / 6; c.beginPath(); c.arc(0, 0, R * 1.13, a, a + .72); c.stroke(); }
        c.lineWidth = 1.5; c.strokeStyle = this.css(.6, .8); for (const r of [1.3, 1.63]) { c.beginPath(); c.arc(0, 0, R * r, 0, TAU); c.stroke(); }
      } else if (this.ring === "thin") {            // almost nothing: wide orbits and their moons
        for (let k = 0; k < 4; k++) { const r = R * (1.34 + k * .11), m = this.t * (.5 - k * .09) + k * 1.9; c.lineWidth = .8; c.strokeStyle = this.css(.28 - k * .04, .7); c.beginPath(); c.ellipse(0, 0, r, r * (.34 + k * .05), -.32 + this.px * .4, 0, TAU); c.stroke(); const x = Math.cos(m) * r, y = Math.sin(m) * r * (.34 + k * .05), q = -.32 + this.px * .4; c.fillStyle = this.css(.95, 1); c.beginPath(); c.arc(x * Math.cos(q) - y * Math.sin(q), x * Math.sin(q) + y * Math.cos(q), 2 + k * .7, 0, TAU); c.fill(); }
      } else if (this.ring === "poly") {            // facets
        for (const [r, n, v, w, al] of [[1.36, 6, .3, 2, .55], [1.36, 6, -.3, 1, .3], [1.6, 6, .12, 1, .35], [1.66, 12, -.08, 1, .22]]) { c.lineWidth = w; c.strokeStyle = this.css(al, .8); poly(R * r, n, S * v); c.stroke(); }
        for (let i = 0; i < 6; i++) { const a = S * .12 + i * TAU / 6, x = Math.cos(a) * R * 1.6, y = Math.sin(a) * R * 1.6; c.fillStyle = this.css(.9, 1); c.save(); c.translate(x, y); c.rotate(a + Math.PI / 4); c.fillRect(-4, -4, 8, 8); c.restore(); c.strokeStyle = this.css(.2, .6); c.beginPath(); c.moveTo(x, y); c.lineTo(Math.cos(S * .3 + i * TAU / 6) * R * 1.36, Math.sin(S * .3 + i * TAU / 6) * R * 1.36); c.stroke(); }
      } else if (this.ring === "circuit") {         // traces that carry signals outwards
        for (let i = 0; i < 40; i++) { const a = i / 40 * TAU + S * .05, h = Math.abs(Math.sin(i * 91.7) * 1000) % 1, r1 = R * 1.24, r2 = R * (1.34 + h * .14), r3 = R * 1.6, b = a + (h - .5) * .12, q = r => [Math.cos(r[1]) * r[0], Math.sin(r[1]) * r[0]], P = [[r1, a], [r2, a], [r2 + R * .05, b], [r3, b]].map(q); c.lineWidth = 1; c.strokeStyle = this.css(.3, .6); c.beginPath(); P.forEach((x, j) => c[j ? "lineTo" : "moveTo"](...x)); c.stroke(); c.fillStyle = this.css(.75, .9); c.beginPath(); c.arc(...P[3], h > .6 ? 2.6 : 1.5, 0, TAU); c.fill();
          const u = (this.t * (.25 + e * .8) + h * 3) % 1, k = Math.min(2, u * 3 | 0), f = u * 3 - k; c.fillStyle = "#fff"; c.globalAlpha = this.now.hud * Math.sin(u * Math.PI); c.fillRect(lerp(P[k][0], P[k + 1][0], f) - 1.5, lerp(P[k][1], P[k + 1][1], f) - 1.5, 3, 3); c.globalAlpha = this.now.hud; }
        c.lineWidth = 1.2; c.strokeStyle = this.css(.45, .7); c.beginPath(); c.arc(0, 0, R * 1.24, 0, TAU); c.stroke();
      } else if (this.ring === "swirl") {           // arms that wind into the core
        for (let i = 0; i < 9; i++) { const a0 = i / 9 * TAU + S * .9; c.beginPath(); for (let j = 0; j <= 26; j++) { const u = j / 26, r = R * (1.12 + u * .54), a = a0 + u * u * 1.5; c[j ? "lineTo" : "moveTo"](Math.cos(a) * r, Math.sin(a) * r); } const g = c.createRadialGradient(0, 0, R * 1.1, 0, 0, R * 1.68); g.addColorStop(0, this.css(.85, .9)); g.addColorStop(1, this.css(0, .5)); c.strokeStyle = g; c.lineWidth = i % 3 ? 1.4 : R * .03; c.stroke(); }
      }
      else if (this.ring === "scan") {              // a scanner that reads the face
        const q = R * 1.12, y = Math.sin(this.t * .9) * q * .95; c.lineWidth = 2.5; c.strokeStyle = this.css(.8, .8); for (const [x, z] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { c.beginPath(); c.moveTo(x * q, z * (q - R * .26)); c.lineTo(x * q, z * (q - R * .06)); c.lineTo(x * (q - R * .06), z * q); c.lineTo(x * (q - R * .26), z * q); c.stroke(); }
        const g = c.createLinearGradient(-q, 0, q, 0); g.addColorStop(0, this.css(0, 1)); g.addColorStop(.5, this.css(.55, 1)); g.addColorStop(1, this.css(0, 1)); c.fillStyle = g; c.fillRect(-q, y, q * 2, 1.5); c.globalAlpha *= .16; c.fillRect(-q, y - R * .1, q * 2, R * .1); c.globalAlpha = this.now.hud;
        for (const s of [-1, 1]) for (let i = 0; i < 34; i++) { const Y = (i / 33 - .5) * R * 1.9, v = .5 + .5 * Math.sin(i * .9 + this.t * (2 + e * 5) * s), l = R * (.03 + .12 * v * (this.level * 2 + .5)); c.fillStyle = this.css(.18 + .5 * v, .7); c.fillRect(s > 0 ? R * 1.24 : -R * 1.24 - l, Y, l, 2); }
        c.lineWidth = 1.2; c.strokeStyle = this.css(.4, .7); for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + Math.PI / 4 - .3; c.beginPath(); c.arc(0, 0, R * 1.62, a, a + .6); c.stroke(); }
      } else if (this.ring === "skyline") {         // a compass with a skyline of its own and a search light
        const N = 90; for (let i = 0; i < N; i++) { const a = i / N * TAU + S * .12, h = Math.abs(Math.sin(i * 57.31) * 4375) % 1, l = R * (.03 + .15 * h * h + (this.bands[i % 16] || 0) * .12); c.lineWidth = R * .03; c.strokeStyle = this.css(.16 + .4 * h, .6 + h * .3); const x = Math.cos(a), y = Math.sin(a); c.beginPath(); c.moveTo(x * R * 1.4, y * R * 1.4); c.lineTo(x * (R * 1.4 + l), y * (R * 1.4 + l)); c.stroke(); }
        c.lineWidth = 1.4; c.strokeStyle = this.css(.6, .8); for (const r of [1.36, 1.62]) { c.beginPath(); c.arc(0, 0, R * r, 0, TAU); c.stroke(); }
        for (const k of [0, 1]) { const a = this.t * .5 + k * Math.PI, g = c.createRadialGradient(0, 0, 0, 0, 0, R * 1.62); g.addColorStop(0, this.css(.2, 1)); g.addColorStop(1, this.css(0, 1)); c.fillStyle = g; c.beginPath(); c.moveTo(0, R * .2); c.arc(0, 0, R * 1.62, a, a + .2); c.closePath(); c.fill(); }
      } else if (this.ring === "ladder") {          // sequence read-outs climbing on both sides
        c.font = `600 ${Math.max(9, R * .062)}px Saira, sans-serif`; c.textAlign = "center"; c.textBaseline = "middle"; for (const s of [-1, 1]) for (let i = 0; i < 17; i++) { const u = (i / 17 + this.t * (.03 + e * .06) * s % 1 + 1) % 1, a = (u - .5) * 1.75, x = Math.cos(a) * R * 1.46 * s, y = Math.sin(a) * R * 1.46, f = Math.sin(u * Math.PI); c.globalAlpha = this.now.hud * f; c.fillStyle = this.css(i % 4 ? .55 : 1, i % 4 ? .6 : 1); c.fillText("ATGC"[(i * 7 + (s > 0 ? 2 : 0)) % 4], x, y); c.fillStyle = this.css(.4, .6); c.fillRect(x + s * R * .07, y - 1, s * R * .11 * (i % 3 + 1) / 2, 2); } c.globalAlpha = this.now.hud;
        c.lineWidth = 1.2; c.strokeStyle = this.css(.45, .7); for (const a of [-.95, Math.PI - .95]) { c.beginPath(); c.arc(0, 0, R * 1.36, a, a + 1.9); c.stroke(); }
      } else if (this.ring === "sat") {             // satellites on their tracks
        for (let k = 0; k < 3; k++) { const r = R * (1.3 + k * .14), q = [.42, -.5, 1.35][k], f = [.3, .24, .4][k], at = m => [Math.cos(m) * r, Math.sin(m) * r * f]; c.save(); c.rotate(q); c.lineWidth = 1; c.strokeStyle = this.css(.3, .7); c.beginPath(); c.ellipse(0, 0, r, r * f, 0, 0, TAU); c.stroke(); const m = this.t * (.55 - k * .1) + k * 2; for (let j = 0; j < 18; j++) { const [x, y] = at(m - j * .045); c.fillStyle = this.css(.8 * (1 - j / 18), 1); c.fillRect(x - 1.5, y - 1.5, 3, 3); } const [x, y] = at(m); c.translate(x, y); c.fillStyle = "#fff"; c.fillRect(-3, -3, 6, 6); c.fillStyle = this.css(.8, .7); c.fillRect(-13, -2.5, 8, 5); c.fillRect(5, -2.5, 8, 5); c.restore(); }
        c.lineWidth = 3; c.strokeStyle = this.css(.5, .5); c.beginPath(); c.arc(0, 0, R * 1.08, -2.5, -.9); c.stroke();
      } else if (this.ring === "frame") {           // square frames that turn against each other
        for (const [r, v, w, al] of [[1.42, .22, 2.5, .7], [1.5, -.16, 1, .4], [1.6, .1, 1, .28]]) { c.save(); c.rotate(S * v + Math.PI / 4); const q = R * r * .8, l = q * .42; c.lineWidth = w; c.strokeStyle = this.css(al, .8); for (let i = 0; i < 4; i++) { c.rotate(Math.PI / 2); c.beginPath(); c.moveTo(q - l, -q); c.lineTo(q, -q); c.lineTo(q, l - q); c.stroke(); c.fillStyle = this.css(al, 1); c.fillRect(q - 3, -q - 3, 6, 6); } c.restore(); }
      } else if (this.ring === "eq") {              // an equaliser wrapped round the core
        const N = 84; for (let i = 0; i < N; i++) { const a = i / N * TAU - Math.PI / 2, m = Math.abs(i / N * 2 - 1) * 15, j = m | 0, v = Math.max(.1 + .09 * Math.sin(i * .7 + this.t * 3) + .08 * Math.sin(i * .23 - this.t * 2), lerp(this.bands[j], this.bands[Math.min(15, j + 1)], m - j)), k = Math.ceil(v * 9); c.lineWidth = R * .03; for (let s = 0; s < 9; s++) { c.strokeStyle = this.css(s < k ? .9 - s * .05 : .07, .5 + s * .06); c.beginPath(); c.arc(0, 0, R * (1.32 + s * .038), a, a + TAU / N * .62); c.stroke(); } }
      }
    }
    /* a radar beam that circles the bezel; faster while there is work */
    drawSweep(c, R) {
      if (!c.createConicGradient) return; const a = this.spin * 1.1, g = c.createConicGradient(a, 0, 0);
      g.addColorStop(0, this.css(0, .7)); g.addColorStop(.86, this.css(0, .7)); g.addColorStop(1, this.css(.2 + this.look.energy * .16, .8));
      c.fillStyle = g; c.beginPath(); c.arc(0, 0, R * 1.68, 0, TAU); c.arc(0, 0, R * 1.24, 0, TAU, true); c.fill();
    }
    /* three rings turning in space, leaning towards the pointer */
    drawGyro(c, R) {
      const tiltX = .9 + this.py * .9, tiltY = this.px * .9;
      for (let k = 0; k < 3; k++) {
        const a = this.spin * (.5 - k * .28) + k * 1.05, r = R * (1.42 + k * .05), inc = tiltX + k * .55 + Math.sin(this.t * .2 + k) * .18;
        c.save(); c.rotate(a + tiltY); c.scale(1, Math.abs(Math.cos(inc)) + .04);
        c.lineWidth = k === 1 ? 1.6 : 1; c.strokeStyle = this.css(.34 - k * .07, .6); c.setLineDash(k === 1 ? [R * .3, R * .07, 3, R * .07] : k === 2 ? [2, 7] : []); c.beginPath(); c.arc(0, 0, r, 0, TAU); c.stroke(); c.setLineDash([]);
        const m = this.t * (.7 + k * .3) * (k === 1 ? -1 : 1); c.fillStyle = this.css(.95, 1); c.beginPath(); c.arc(Math.cos(m) * r, Math.sin(m) * r, 2.6, 0, TAU); c.fill(); c.restore();
      }
    }
    /* processor on the left, memory on the right: live readings of this computer */
    drawGauges(c, R) {
      const r = R * 1.95, span = .62, n = 34; if (R < 100) return;
      for (const [side, key, label] of [[-1, "cpu", "Processor"], [1, "ram", "Memory"]]) {
        const v = this.gauge[key], hot = v > 88, mid = side < 0 ? Math.PI : 0;
        for (let i = 0; i < n; i++) {
          const f = i / (n - 1), y = side < 0 ? mid + (f - .5) * span : mid - (f - .5) * span, on = f * 100 <= v;
          c.strokeStyle = on ? (hot ? "rgba(255,181,71,.95)" : this.css(.45 + .5 * f, .8)) : this.css(.13, .5); c.lineWidth = 2.4; const l = on ? 13 : 8;
          c.beginPath(); c.moveTo(Math.cos(y) * r, Math.sin(y) * r); c.lineTo(Math.cos(y) * (r + l), Math.sin(y) * (r + l)); c.stroke();
        }
        c.textAlign = side < 0 ? "right" : "left"; c.textBaseline = "middle"; const x = side * (r + 22);
        c.fillStyle = "#fff"; c.font = "300 24px Saira"; c.fillText(Math.round(v) + "%", x, -8); c.fillStyle = "rgba(170,205,235,.85)"; c.font = "400 12.5px Saira"; c.fillText(label, x, 13);
      }
    }
    drawAgents(c, o) {
      const list = this.agents, R = this.now.r, small = R < 110, hud = this.now.hud, now = performance.now(); if (!list.length) return;
      list.forEach((ag, i) => {
        // spread over the top and bottom, keeping the sides free for the gauges
        const top = i % 2 === 0, k = (i >> 1), m = Math.ceil(list.length / 2), span = Math.min(1.75, .5 * m), f = m > 1 ? k / (m - 1) - .5 : 0;
        const a = (top ? -Math.PI / 2 : Math.PI / 2) + f * span * (top ? 1 : -1), x = Math.cos(a) * o + this.px * 14, y = Math.sin(a) * o + this.py * 10, job = this.running[ag.id], done = now - (this.finished[ag.id] || -1e9), s = small ? 8 : 13;
        const glow = (r, al) => { const g = c.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, ag.color + al); g.addColorStop(1, ag.color + "00"); c.fillStyle = g; c.fillRect(x - r, y - r, r * 2, r * 2); };
        if (job) {
          // a live channel between the core and the agent, with packets in both directions
          const bx = Math.cos(a + .28) * o * .62, by = Math.sin(a + .28) * o * .62, ex = Math.cos(a) * R * .5, ey = Math.sin(a) * R * .5, at = u => [(1 - u) ** 2 * x + 2 * u * (1 - u) * bx + u * u * ex, (1 - u) ** 2 * y + 2 * u * (1 - u) * by + u * u * ey];
          const g = c.createLinearGradient(x, y, ex, ey); g.addColorStop(0, ag.color + "ee"); g.addColorStop(1, ag.color + "10");
          for (const [w, al] of [[6, .16], [1.6, .95]]) { c.strokeStyle = g; c.globalAlpha = hud * al; c.lineWidth = w; c.beginPath(); c.moveTo(x, y); c.quadraticCurveTo(bx, by, ex, ey); c.stroke(); }
          for (let j = 0; j < 5; j++) { let u = (this.t * .42 + j / 5) % 1; if (j % 2) u = 1 - u; const [qx, qy] = at(u); c.globalAlpha = hud * Math.sin(u * Math.PI); c.fillStyle = j % 2 ? "#fff" : ag.color; c.fillRect(qx - 2, qy - 2, 4, 4); }
          c.globalAlpha = hud; glow(s * 3.4, "88"); c.strokeStyle = ag.color; c.lineWidth = 2; const q = this.t * 2.2; for (const [r, d] of [[s + 5, 1], [s + 9, -1.4]]) for (let z = 0; z < 2; z++) { c.beginPath(); c.arc(x, y, r, q * d + z * Math.PI, q * d + z * Math.PI + (d > 0 ? 1.9 : .9)); c.stroke(); }
        } else glow(s * 1.9, "30");
        if (done < 1400) { const u = done / 1400; c.globalAlpha = hud * (1 - u); c.strokeStyle = ag.color; c.lineWidth = 3 * (1 - u) + .5; c.beginPath(); c.arc(x, y, s + 46 * u, 0, TAU); c.stroke(); c.globalAlpha = hud; }
        c.fillStyle = "#030915"; c.strokeStyle = ag.color; c.globalAlpha = hud * (job ? 1 : .8); c.lineWidth = 1.5; c.beginPath(); c.arc(x, y, s, 0, TAU); c.fill(); c.stroke();
        c.fillStyle = job ? "#fff" : ag.color; c.textAlign = "center"; c.textBaseline = "middle"; if (!small) { c.font = "600 11px Saira"; c.fillText(ag.name.slice(0, 2), x, y + .5); }
        if (!small) {
          const dir = top ? -1 : 1; c.globalAlpha = hud; c.fillStyle = job ? "#fff" : "rgba(185,215,240,.9)"; c.font = (job ? "600" : "500") + " 13px Saira";
          if (job) { c.fillText(ag.name, x, y + dir * (top ? 45 : 31)); c.fillStyle = ag.color; c.font = "500 12px Saira"; c.fillText(job.detail.slice(0, 26) + "  " + Math.max(0, Date.now() / 1000 - job.started | 0) + "s", x, y + dir * (top ? 30 : 47)); }
          else c.fillText(done < 4000 ? ag.name + ": done" : ag.name, x, y + dir * 27);
        }
      });
      c.globalAlpha = hud;
    }
  }
  window.Core = Core;
})();
