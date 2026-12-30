"""Animated background drawn behind the whole window: GLSL scenes, or a looping muted video / GIF."""
import math
import os
import time

from PyQt6.QtCore import QEvent, QTimer, Qt, QUrl
from PyQt6.QtGui import QColor, QMovie, QPainter, QVector2D
from PyQt6.QtMultimedia import QMediaPlayer, QVideoSink
from PyQt6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile
from PyQt6.QtOpenGLWidgets import QOpenGLWidget

OFF, CUSTOM = "Off (solid)", "Custom video / GIF"

VERTEX = "#version 120\nattribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }"

COMMON = """#version 120
uniform float u_time; uniform vec2 u_res;
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1,311.7)))*43758.5453); }
float noise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x), mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float v=0.0, a=0.5; for(int i=0;i<5;i++){ v+=a*noise(p); p=p*2.03+17.1; a*=0.5; } return v; }
float stars(vec2 p, float density){ vec2 c=floor(p); float h=hash(c);
  vec2 o=vec2(hash(c+3.1),hash(c+7.7))*0.6+0.2;
  return step(density,h)*smoothstep(0.12,0.0,length(fract(p)-o))*(0.6+0.4*sin(u_time*2.0+h*90.0)); }
"""

SCENES = {
"Deep Space Galaxy": """
void main(){
  vec2 p=(gl_FragCoord.xy-0.5*u_res)/u_res.y; float t=u_time;
  vec2 q=vec2(p.x, p.y*1.5); float r=length(q), a=atan(q.y,q.x);
  float swirl=a*3.0-log(r+0.05)*7.0+t*0.35;
  float spin=log(r+0.05)*2.0-t*0.04;
  vec2 rq=mat2(cos(spin),-sin(spin),sin(spin),cos(spin))*q;
  float dust=fbm(rq*5.0);
  float arms=pow(0.5+0.5*cos(swirl+dust*2.5),3.0)*exp(-r*2.0);
  vec3 col=vec3(0.015,0.015,0.04);
  col+=mix(vec3(0.55,0.2,0.85),vec3(0.1,0.55,0.95),smoothstep(0.1,0.7,r))*arms*(0.5+dust);
  col+=vec3(1.0,0.82,0.65)*exp(-r*11.0);
  col+=vec3(0.12,0.05,0.2)*fbm(p*2.5+t*0.015)*0.8;
  for(int i=1;i<=3;i++){ float f=float(i);
    col+=vec3(0.8,0.88,1.0)*stars((p+vec2(t*0.004*f,t*0.0015*f))*(18.0*f),0.86)/sqrt(f); }
  gl_FragColor=vec4(col,1.0);
}""",
"Ocean Waves & Moonlight": """
void main(){
  vec2 uv=gl_FragCoord.xy/u_res; float t=u_time, asp=u_res.x/u_res.y; vec2 p=vec2(uv.x*asp,uv.y);
  vec2 moon=vec2(asp*0.74,0.8); float d=length(p-moon);
  vec3 col=mix(vec3(0.08,0.14,0.27),vec3(0.01,0.02,0.07),smoothstep(0.55,1.0,uv.y));
  col+=vec3(0.8,0.85,0.95)*stars(p*45.0,0.93)*step(0.6,uv.y);
  col+=vec3(0.55,0.65,0.85)*exp(-d*7.0)*0.6;
  col=mix(col,vec3(0.93,0.94,0.88)*(0.85+0.15*fbm(p*30.0)),smoothstep(0.062,0.058,d));
  for(int i=0;i<7;i++){ float f=float(i)/6.0;
    float x=p.x*mix(14.0,4.0,f), s=t*mix(0.5,1.3,f)*(mod(float(i),2.0)*2.0-1.0);
    float h=mix(0.55,0.08,f)+mix(0.006,0.035,f)*(sin(x+s)+0.5*sin(x*2.3-s*1.4+float(i)))
            +0.012*(noise(vec2(x*2.0+s,float(i)))-0.5);
    if(uv.y<h){ float depth=h-uv.y;
      col=mix(vec3(0.07,0.17,0.29),vec3(0.008,0.04,0.09),f)*(1.0-depth*1.5);
      float path=exp(-abs(p.x-moon.x)*mix(14.0,5.0,f));
      float glint=smoothstep(0.62,0.9,noise(vec2(p.x*60.0+s*3.0,uv.y*240.0-t*2.0)));
      col+=vec3(0.75,0.82,0.95)*path*(glint*0.9+0.08);
      float foam=smoothstep(0.008,0.0,depth)*smoothstep(0.35,0.75,noise(vec2(x*5.0+s*2.0,t*0.6)));
      col+=vec3(0.5,0.65,0.75)*foam*0.6; } }
  gl_FragColor=vec4(col,1.0);
}""",
"Wind-Swept Forest": """
void main(){
  vec2 uv=gl_FragCoord.xy/u_res; float t=u_time, asp=u_res.x/u_res.y; vec2 p=vec2(uv.x*asp,uv.y);
  vec3 col=mix(vec3(0.42,0.24,0.36),vec3(0.03,0.05,0.14),smoothstep(0.15,0.85,uv.y));
  col+=vec3(0.9)*stars(p*40.0,0.9)*smoothstep(0.4,0.8,uv.y);
  float gust=0.6+0.4*sin(t*0.37)*sin(t*0.91);
  for(int l=0;l<3;l++){ float fl=float(l);
    float n=13.0-fl*3.5, base=0.27-fl*0.11, tall=0.2+fl*0.09, x=p.x*n+fl*31.0, m=step(uv.y,base);
    for(int k=-1;k<=1;k++){ float c=floor(x)+float(k), h=hash(vec2(c,fl));
      float hh=tall*(0.6+0.7*h), y=(uv.y-base)/hh;
      if(y>0.0 && y<1.0){
        float sway=sin(t*1.6+c*0.7+fl)*0.22*gust*y*y;
        float w=(1.0-y)*(0.5+0.4*fract(-y*7.0))+0.02;
        m=max(m,step(abs(x-c-0.5-sway),w)); } }
    col=mix(col,mix(vec3(0.13,0.12,0.24),vec3(0.005,0.015,0.03),fl/2.0),m); }
  for(int i=0;i<35;i++){ float f=float(i); vec2 s=vec2(hash(vec2(f,1.0)),hash(vec2(f,2.0)));
    vec2 q=vec2(s.x*asp+0.05*sin(t*0.4+f)+0.02*sin(t*1.3+f*3.0), 0.04+s.y*0.4+0.03*sin(t*0.7+f*2.0));
    col+=vec3(0.95,0.85,0.35)*0.0022/(length(p-q)+0.002)*0.5*max(0.0,sin(t*1.5+f*5.0)); }
  gl_FragColor=vec4(col,1.0);
}""",
"Neon Grid & Aurora": """
void main(){
  vec2 uv=gl_FragCoord.xy/u_res; float t=u_time, asp=u_res.x/u_res.y; vec2 p=vec2(uv.x*asp,uv.y);
  float hz=0.34;
  vec3 col=mix(vec3(0.07,0.03,0.14),vec3(0.01,0.015,0.05),uv.y);
  col+=vec3(0.8,0.85,1.0)*stars(p*45.0,0.93)*step(hz,uv.y);
  for(int i=0;i<4;i++){ float f=float(i);
    float y0=0.55+0.08*f+0.07*sin(p.x*2.2+t*0.35+f*1.7)+0.16*(fbm(vec2(p.x*1.6-t*0.08,f))-0.5);
    float d=uv.y-y0, g=d>0.0?exp(-d*11.0):exp(-d*d*2500.0);
    float rays=0.45+0.55*noise(vec2(p.x*28.0+f*9.0+sin(t*0.3),t*0.4));
    col+=mix(vec3(0.1,0.95,0.55),vec3(0.55,0.25,0.95),f/3.0)*g*rays*0.38*step(hz,uv.y); }
  if(uv.y<hz){ float z=1.0/(hz-uv.y+0.02);
    vec2 g=vec2((p.x-asp*0.5)*z*3.0, z+t*1.2);
    vec2 w=min(fract(g),1.0-fract(g));
    float line=max(smoothstep(0.012*z,0.0,w.x),smoothstep(0.004*z*z,0.0,w.y));
    col=vec3(0.02,0.01,0.05)+vec3(0.1,0.8,1.0)*line*smoothstep(0.0,0.14,hz-uv.y); }
  col+=vec3(0.95,0.2,0.7)*exp(-abs(uv.y-hz)*90.0);
  gl_FragColor=vec4(col,1.0);
}""",
}
NAMES = list(SCENES) + [CUSTOM, OFF]


class LiveBackgroundWidget(QOpenGLWidget):
    def __init__(self, parent, on_error):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.on_error, self.errors = on_error, []
        self.name, self.path, self.paused = OFF, "", False
        self.programs, self.gl, self.image = {}, None, None
        self.clock, self.last, self.frames = 0.0, time.perf_counter(), 0
        self.player = self.movie = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        parent.installEventFilter(self)
        self.lower()
        self.hide()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return False

    # ---- source ----
    def set_source(self, name, path=""):
        self.release()
        self.name, self.path = name if name in NAMES else OFF, path
        if self.name == OFF:
            self.timer.stop()
            self.hide()
            return
        if self.name == CUSTOM:
            self.open_media(path)
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.lower()
        self.set_paused(self.paused)

    def open_media(self, path):
        if not os.path.isfile(path):
            self.on_error("Choose a wallpaper file in Settings.")
        elif path.lower().endswith(".gif"):
            self.movie = QMovie(path, parent=self)
            self.movie.frameChanged.connect(self.gif_frame)
            self.movie.finished.connect(self.movie.start)
            self.movie.start()
        else:  # no audio output is attached, so playback is silent
            self.player, self.sink = QMediaPlayer(self), QVideoSink(self)
            self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self.video_frame)
            self.player.errorOccurred.connect(lambda _, text: self.on_error(f"Wallpaper: {text}"))
            self.player.setLoops(-1)
            self.player.setSource(QUrl.fromLocalFile(path))
            self.player.play()

    def release(self):
        if self.player:
            self.sink.videoFrameChanged.disconnect()
            self.player.stop()
            self.player.deleteLater()
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
        self.player = self.movie = self.image = None

    def gif_frame(self, _):
        self.image = self.movie.currentImage()
        self.update()

    def video_frame(self, frame):
        if frame.isValid() and not self.paused:
            self.image = frame.toImage()
            self.update()

    # ---- pause ----
    def set_paused(self, paused):
        self.paused = paused
        if self.movie:
            self.movie.setPaused(paused)
        if self.player:
            self.player.pause() if paused else self.player.play()
        if paused or self.name not in SCENES:
            self.timer.stop()
        else:
            self.last = time.perf_counter()
            rate = self.screen().refreshRate() or 60
            self.timer.start(math.ceil(1000 / min(max(rate, 60), 180)))

    def tick(self):
        now = time.perf_counter()
        self.clock += min(now - self.last, 0.1)
        self.last = now
        self.update()

    # ---- drawing ----
    def initializeGL(self):
        profile = QOpenGLVersionProfile()
        profile.setVersion(2, 0)
        self.gl = QOpenGLVersionFunctionsFactory.get(profile, self.context())
        self.programs = {}

    def program(self):
        if self.name not in self.programs:
            prog = QOpenGLShaderProgram(self)
            kind = QOpenGLShader.ShaderTypeBit
            ok = (prog.addShaderFromSourceCode(kind.Vertex, VERTEX)
                  and prog.addShaderFromSourceCode(kind.Fragment, COMMON + SCENES[self.name]))
            prog.bindAttributeLocation("p", 0)
            if not (ok and prog.link()):
                self.errors.append(f"{self.name}: {prog.log()}")
                self.on_error("This background could not start on your graphics driver.")
                prog = None
            self.programs[self.name] = prog
        return self.programs[self.name]

    def paintGL(self):
        self.frames += 1
        prog = self.program() if self.name in SCENES and self.gl else None
        if prog:
            ratio = self.devicePixelRatioF()
            prog.bind()
            prog.setUniformValue("u_time", float(self.clock))
            prog.setUniformValue("u_res", QVector2D(self.width() * ratio, self.height() * ratio))
            prog.enableAttributeArray(0)
            prog.setAttributeArray(0, [QVector2D(-1, -1), QVector2D(1, -1), QVector2D(-1, 1), QVector2D(1, 1)])
            self.gl.glDrawArrays(0x0005, 0, 4)  # triangle strip
            prog.disableAttributeArray(0)
            prog.release()
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111318"))
        if self.image is not None and not self.image.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            painter.drawImage(self.rect().adjusted((self.width() - size.width()) // 2,
                                                   (self.height() - size.height()) // 2,
                                                   (size.width() - self.width()) // 2,
                                                   (size.height() - self.height()) // 2), self.image)
        painter.end()
