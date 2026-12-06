/* Offline renderer for the physical 87-key keyboard. Coordinates are in key units.
 * 100% original procedural vector artwork and typography — no third-party logos or assets. */
'use strict';
class Keyboard87 {
  static capLip = .43;
  static deckZ = .195;
  static capCornerSteps = 8;
  static caseCornerSteps = 12;
  static grooveTopZ = -.497;
  static redPress = [244,87,135];
  static dishHalfDepth = .331;
  static coralRed = [[206,26,90], [248,111,83]];
  static wordmarkPresets = {
    starlight: { text:'STARLIGHT KEYS', italic:true, weight:800, tracking:.06, accent:'spark' },
    nocturne:  { text:'NOCTURNE 87',    italic:false, weight:800, tracking:.11, accent:'double' },
    playNight: { text:'PLAY THE NIGHT', italic:true, weight:850, tracking:.05, accent:'slash' },
    melody:    { text:'MELODY FLOW',    italic:false, weight:700, tracking:.14, accent:'dotline' },
    resonance: { text:'RESONANCE',      italic:false, weight:700, tracking:.18, accent:'thin' },
    stardust:  { text:'STARDUST',       italic:true, weight:800, tracking:.12, accent:'spark' },
  };
  static arrowNumbers = { ArrowUp:'8', ArrowLeft:'4', ArrowDown:'2', ArrowRight:'6' };
  static view = { pitch: 29, yaw: 0 };

  constructor(canvas, keys) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.keys = keys;
    this.hitAreas = [];
    this.progress = 0;
    this.paintedProgress = 0;
    this.meshes = new Map();
    const lowerShell = [
      [-.87,.249,.29],[-.86,.177,.33],[-.843,.126,.36],[-.806,.073,.395],
      [-.767,.032,.425],[-.737,.014,.441],[-.712,.008,.45],
    ];
    this.caseWallRow = lowerShell.length-1;
    this.caseMesh = this.mesh(19.28,7.45,[
      ...lowerShell,[.095,.008,.45],[.118,.027,.444],[.142,.059,.433],
      [.161,.102,.423],[.176,.148,.407],[.186,.192,.39],[.19,.23,.38],
    ],Keyboard87.caseCornerSteps);
    this.grooveMouth = this.roundGroove([
      [-1.89,-.678],[-1.69,-.651],[-1.47,-.514],[-1.32,Keyboard87.grooveTopZ],
      [2.88,Keyboard87.grooveTopZ],[3.02,-.547],[2.99,-.639],[2.85,-.678],
    ]);
  }

  look(settings) {
    this.lookState = settings;
    const style = getComputedStyle(document.body);
    const read = name => this.rgb(style.getPropertyValue(name).trim());
    this.palette = {
      case:read('--rimTop'), bottom:read('--caseBottom'), caseMark:read('--kb-top'),
      cap:read('--kc-top'),
      deck:read('--rimInner'),
      legend:read('--kc-ink'), special:read('--kb-top'),
      progress:read('--lamp'),
    };
    this.invalidate();
  }

  setProgress(progress, immediate = false) {
    this.progress = Math.min(1,Math.max(0,progress));
    // Avoid repainting a subpixel change during normal playback.
    if (immediate || Math.abs(this.progress-this.paintedProgress)*2.56*this.scale >= .5) this.invalidate();
  }

  setView(pitch, yaw) {
    this.pitch = pitch;
    this.yaw = yaw;
    this.invalidate();
  }

  invalidate() {
    if (this.pending) return;
    this.pending = requestAnimationFrame(() => {
      this.pending = 0;
      this.draw();
    });
  }

  rgb(hex) {
    const number = parseInt(hex.slice(1), 16);
    return [number >> 16 & 255, number >> 8 & 255, number & 255];
  }

  color(rgb, brightness = 1, alpha = 1) {
    return `rgba(${rgb.map(value => Math.min(255, Math.round(value * brightness))).join(',')},${alpha})`;
  }

  mix([left,right], amount) {
    const t = Math.max(0,Math.min(1,amount));
    return left.map((value,i) => value+(right[i]-value)*t);
  }

  prefersLightInk(rgb) {
    const [r,g,b] = rgb.map(value => value <= 10 ? value/3294.6 : ((value/255+.055)/1.055)**2.4);
    return .2126*r + .7152*g + .0722*b < .235;
  }

  ring(width, depth, radius, z, steps = Keyboard87.capCornerSteps) {
    const points = [];
    const x = width / 2 - radius;
    const y = depth / 2 - radius;
    const corners = [[x,y,0],[-x,y,90],[-x,-y,180],[x,-y,270]];
    for (const [cx, cy, start] of corners) {
      for (let step = 0; step <= steps; step++) {
        const angle = (start + 90 * step / steps) * Math.PI / 180;
        points.push([cx + radius * Math.cos(angle), cy + radius * Math.sin(angle), z]);
      }
    }
    return points;
  }

  mesh(width, depth, profile, steps) {
    return profile.map(([z, inset, radius]) => this.ring(width-2*inset,depth-2*inset,radius,z,steps));
  }

  roundGroove(points) {
    return points.flatMap(([y,z],i) => {
      const previous = points.at(i-1);
      const next = points[(i+1)%points.length];
      const trim = point => Math.min(.25,.043/Math.hypot(point[0]-y,point[1]-z));
      const a = trim(previous), b = trim(next);
      return [0,.25,.5,.75,1].map(t => [
        y + (1-t)**2*a*(previous[0]-y) + t*t*b*(next[0]-y),
        z + (1-t)**2*a*(previous[1]-z) + t*t*b*(next[1]-z),
      ]);
    });
  }

  recess(panel, x) {
    const ctx = this.ctx;
    const mouth = this.grooveMouth.map(([y,z]) => this.project(x,y,z,0));
    const insetX = x - Math.sign(x)*.09;
    const floor = this.grooveMouth.map(([y,z]) => this.project(insetX,.51+(y-.51)*.978,-.59+(z+.59)*.69,0));
    const opening = this.path(mouth);
    const frame = new Path2D(panel);
    frame.addPath(opening);
    ctx.fill(frame,'evenodd');

    ctx.save();
    ctx.clip(panel);
    ctx.clip(opening);
    ctx.fillStyle = this.color(this.palette.case,.78);
    ctx.fill(opening);
    for (let i=0; i<mouth.length; i++) {
      const next = (i+1)%mouth.length;
      const points = [mouth[i],mouth[next],floor[next],floor[i]];
      const [y,z] = this.grooveMouth[i];
      const [nextY,nextZ] = this.grooveMouth[next];
      const topFacing = (nextY-y)/Math.hypot(nextY-y,nextZ-z);
      ctx.fillStyle = this.color(this.palette.case,.798-.085*topFacing);
      ctx.fill(this.path(points));
    }
    ctx.fillStyle = this.color(this.palette.case,.84);
    ctx.fill(this.path(floor));
    ctx.restore();
  }

  project(x, y, z, deck = 1) {
    z += (.02 - y*.111)*deck;
    const pitchDepth = y*this.sinPitch + z*this.cosPitch;
    const depth = pitchDepth*this.cosYaw - x*this.sinYaw;
    const perspective = 58/(58-depth);
    return [this.width/2 + (x*this.cosYaw + pitchDepth*this.sinYaw)*this.scale*perspective,
      this.height/2 + (y*this.cosPitch - z*this.sinPitch)*this.scale*perspective, depth];
  }

  path(points) {
    const path = new Path2D();
    path.moveTo(points[0][0], points[0][1]);
    for (let i=1; i<points.length; i++) path.lineTo(points[i][0], points[i][1]);
    path.closePath();
    return path;
  }

  front(points) {
    const [a,b,c] = points;
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]) > 0;
  }

  solid(rings, x, y, z, baseColor, {glass=false, caseBody=false, dish=0, colorRamp=null, cream=false} = {}) {
    const ctx = this.ctx;
    const projected = rings.map(ring => ring.map(([dx,dy,dz]) => {
      const deck = caseBody ? Math.max(0,Math.min(1,(dz+.60)/.69)) : 1;
      return this.project(x+dx,y+dy,z+dz,deck);
    }));
    const top = projected.at(-1);
    const silhouette = this.hull(projected.flat());
    const hull = this.path(silhouette);
    const rampFill = (brightness, alpha) => {
      const radius = rings[0][0][0];
      const [a,b] = [-radius,radius].map(dx => this.project(x+dx,y,z+Keyboard87.capLip/2));
      const gradient = ctx.createLinearGradient(a[0],a[1],b[0],b[1]);
      colorRamp.forEach((color,i) => gradient.addColorStop(i,this.color(color,brightness,alpha)));
      return gradient;
    };
    if (!caseBody) {
      const lower = silhouette.reduce((a,b)=>a[1]>b[1] ? a : b);
      const upper = silhouette.reduce((a,b)=>a[1]<b[1] ? a : b);
      const left = silhouette.reduce((a,b)=>a[0]<b[0] ? a : b);
      const right = silhouette.reduce((a,b)=>a[0]>b[0] ? a : b);
      const tint = ctx.createLinearGradient(0,lower[1],0,upper[1]);
      if (glass) {
        const underglow = this.mix([baseColor,[183,118,247]],.26);
        tint.addColorStop(0,this.color(underglow,.88,.74));
        tint.addColorStop(.16,this.color(baseColor,.76,.62));
        tint.addColorStop(.42,this.color(baseColor,.89,.49));
        tint.addColorStop(.71,this.color(baseColor,.98,.34));
        tint.addColorStop(1,this.color(baseColor,1.035,.28));
      } else {
        tint.addColorStop(0,this.color(baseColor,cream ? .907 : .79));
        tint.addColorStop(.36,this.color(baseColor,cream ? .942 : .87));
        tint.addColorStop(.73,this.color(baseColor,.985));
        tint.addColorStop(1,this.color(baseColor,1.015));
      }
      ctx.fillStyle = colorRamp ? rampFill(.91,glass ? .48 : 1) : tint;
      ctx.fill(hull);
      if (colorRamp) {
        const wallLight = ctx.createLinearGradient(0,lower[1],0,upper[1]);
        wallLight.addColorStop(0,glass ? 'rgba(85,12,55,.25)' : 'rgba(85,12,55,.15)');
        wallLight.addColorStop(.72,'rgba(85,12,55,0)');
        wallLight.addColorStop(1,'rgba(255,255,255,.11)');
        ctx.fillStyle = wallLight;
        ctx.fill(hull);
      }
      if (glass) {
        const edge = ctx.createLinearGradient(left[0],0,right[0],0);
        edge.addColorStop(0,'rgba(17,13,26,.10)');
        edge.addColorStop(.25,'rgba(17,13,26,0)');
        edge.addColorStop(.74,'rgba(255,255,255,0)');
        edge.addColorStop(1,'rgba(255,255,255,.07)');
        ctx.fillStyle = edge;
        ctx.fill(hull);
        ctx.strokeStyle = 'rgba(245,231,255,.46)';
        ctx.lineWidth = .72;
        ctx.stroke(hull);
      }
    } else {
      ctx.save();
      ctx.clip(hull);
      ctx.fillStyle = this.color(baseColor,.94);
      ctx.fill(hull);
      const shades = [];
      for (let row=0; row<rings.length-1; row++) {
        const lower = rings[row], upper = rings[row+1];
        shades.push(lower.map((point,i) => {
          const next = lower[(i+1)%lower.length];
          const dx = next[0]-point[0], dy = next[1]-point[1];
          const distance = Math.hypot(dx,dy);
          const dz = upper[i][2]-point[2];
          const inset = ((point[0]-upper[i][0])*dy-(point[1]-upper[i][1])*dx)/distance;
          return .925 + .065*inset/Math.hypot(dz,inset);
        }));
      }
      const stride = Keyboard87.caseCornerSteps+1;
      ctx.lineWidth = .55;
      ctx.lineJoin = 'round';
      for (let row=0; row<shades.length; row++) {
        for (let i=0; i<shades[row].length; i++) {
          const end = (i+1)%shades[row].length;
          const points = [projected[row][i],projected[row][end],projected[row+1][end],projected[row+1][i]];
          if (!this.front(points)) continue;
          const tone = row<2 ? this.palette.bottom : baseColor;
          const light = shades[row][i];
          const low = (light+(shades[row-1]?.[i] ?? light))/2;
          const high = (light+(shades[row+1]?.[i] ?? 1))/2;
          const path = this.path(points);
          if (Math.abs(high-low) > .009) {
            const [a,b,c,d] = points;
            const lowX = (a[0]+b[0])/2, lowY = (a[1]+b[1])/2;
            const length = Math.hypot(b[0]-a[0],b[1]-a[1]);
            const nx = (b[1]-a[1])/length, ny = (a[0]-b[0])/length;
            const normalDistance = ((c[0]+d[0])/2-lowX)*nx+((c[1]+d[1])/2-lowY)*ny;
            const gradient = ctx.createLinearGradient(lowX,lowY,lowX+nx*normalDistance,lowY+ny*normalDistance);
            gradient.addColorStop(0,this.color(tone,low));
            gradient.addColorStop(1,this.color(tone,high));
            ctx.fillStyle = gradient;
          } else {
            ctx.fillStyle = this.color(tone,(low+high)/2);
          }
          ctx.strokeStyle = ctx.fillStyle;
          ctx.stroke(path);
          const sideWall = row === this.caseWallRow && (i === 2*stride-1 || i === 4*stride-1);
          if (sideWall) this.recess(path,rings[row][i][0]);
          else ctx.fill(path);
        }
      }
      ctx.restore();
    }
    const halfDepth = Keyboard87.dishHalfDepth;
    const rimZ = z+Keyboard87.capLip;
    const [from,to] = caseBody ? [top[0],top[14]] : [
      this.project(x,y-halfDepth,rimZ), this.project(x,y+halfDepth,rimZ),
    ];
    const gradient = ctx.createLinearGradient(from[0],from[1],to[0],to[1]);
    if (caseBody) {
      gradient.addColorStop(0,this.color(baseColor,.97));
      gradient.addColorStop(1,this.color(baseColor,1.015));
    } else if (glass) {
      gradient.addColorStop(0,this.color(baseColor,1.045,.56));
      gradient.addColorStop(.19,this.color(baseColor,.982,.56));
      gradient.addColorStop(.54,this.color(baseColor,.974-dish*1.42,.56));
      gradient.addColorStop(.85,this.color(baseColor,.962,.56));
      gradient.addColorStop(1,this.color(baseColor,1.013,.56));
    } else {
      gradient.addColorStop(0,this.color(baseColor,1.012));
      gradient.addColorStop(.44,this.color(baseColor,.997-dish*.55));
      gradient.addColorStop(.76,this.color(baseColor,.985));
      gradient.addColorStop(1,this.color(baseColor,1.003));
    }
    const topPath = this.path(top);
    ctx.fillStyle = colorRamp ? rampFill(1.015,glass ? .52 : 1) : gradient;
    ctx.fill(topPath);
    if (colorRamp) {
      const scoop = ctx.createLinearGradient(from[0],from[1],to[0],to[1]);
      scoop.addColorStop(0,'rgba(255,255,255,.055)');
      scoop.addColorStop(.54,'rgba(61,7,36,.035)');
      scoop.addColorStop(1,'rgba(255,255,255,.025)');
      ctx.fillStyle = scoop;
      ctx.fill(topPath);
    }
    if (glass) {
      ctx.strokeStyle = 'rgba(255,255,255,.42)';
      ctx.lineWidth = .55;
      ctx.stroke(topPath);
    }
    return hull;
  }

  hull(points) {
    const sorted = points.slice().sort((a,b) => a[0]-b[0] || a[1]-b[1]);
    const build = list => {
      const result = [];
      for (const point of list) {
        while (result.length >= 2 && !this.front([result.at(-2),result.at(-1),point])) result.pop();
        result.push(point);
      }
      result.pop();
      return result;
    };
    return [...build(sorted), ...build(sorted.reverse())];
  }

  plane(origin, horizontal, vertical, paint, deck = 1) {
    const [x,y,z] = origin;
    const o = this.project(x,y,z,deck);
    const right = this.project(x+horizontal[0],y+horizontal[1],z+horizontal[2],deck);
    const bottom = this.project(x+vertical[0],y+vertical[1],z+vertical[2],deck);
    if (!this.front([o,right,bottom])) return;
    this.ctx.save();
    this.ctx.transform(right[0]-o[0],right[1]-o[1],bottom[0]-o[0],bottom[1]-o[1],o[0],o[1]);
    paint(this.ctx);
    this.ctx.restore();
  }

  top(x,y,z,paint) {
    this.plane([x,y,z],[1,0,0],[0,1,0],paint);
  }

  accentRamp(darkSurface) {
    const scheme = this.lookState?.cap;
    const ramps = {
      coralRed: [[206,26,90], [248,111,83]],
      red: [[208,42,72], [248,118,74]],
      blue: [[26,96,214], [76,184,250]],
      cyan: [[10,136,162], [62,216,212]],
      pink: [[214,56,126], [250,140,174]],
      ink: darkSurface ? [[228,234,246], [136,188,255]] : [[26,28,34], [96,104,120]],
    };
    return ramps[scheme] || ramps.red;
  }

  drawFourStar(ctx, cx, cy, outerR, innerR) {
    ctx.beginPath();
    for (let i = 0; i < 8; i++) {
      const r = i % 2 === 0 ? outerR : innerR;
      const a = -Math.PI / 2 + i * Math.PI / 4;
      const px = cx + Math.cos(a) * r;
      const py = cy + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fill();
  }

  word(ctx, name, background, x, y, width, height, text = '', onAccentCap = false) {
    if (!name || name === 'none') return;
    const lightInk = this.prefersLightInk(background);
    const cx = x + width / 2;
    const cy = y + height / 2;
    ctx.save();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';

    if (name === 'custom') {
      const clean = (text || '').trim();
      if (!clean) { ctx.restore(); return; }
      ctx.fillStyle = lightInk ? '#fff7f2' : '#352230';
      ctx.font = `750 ${(height * .58).toFixed(4)}px "Segoe UI","Microsoft YaHei",sans-serif`;
      ctx.fillText(clean, cx, cy, width * .96);
      ctx.restore();
      return;
    }

    const preset = Keyboard87.wordmarkPresets[name] || Keyboard87.wordmarkPresets.starlight;
    const fontSize = height * .52;
    const style = preset.italic ? 'italic ' : '';
    ctx.font = `${style}${preset.weight} ${fontSize.toFixed(4)}px "Segoe UI","Bahnschrift","Trebuchet MS",sans-serif`;

    // Choose high-contrast ink or cap-matched gradient for light chassis surfaces.
    let fillStyle;
    if (onAccentCap) {
      fillStyle = lightInk ? 'rgba(255,250,245,.96)' : 'rgba(42,20,34,.92)';
    } else if (lightInk) {
      const grad = ctx.createLinearGradient(x, cy, x + width, cy);
      grad.addColorStop(0, '#f5f7ff');
      grad.addColorStop(1, '#c8dfff');
      fillStyle = grad;
    } else {
      const [leftRgb, rightRgb] = this.accentRamp(false);
      const grad = ctx.createLinearGradient(x, cy, x + width, cy);
      grad.addColorStop(0, this.color(leftRgb, .94));
      grad.addColorStop(1, this.color(rightRgb, .96));
      fillStyle = grad;
    }

    // Draw tracked text centered cleanly inside the allotted box.
    const label = preset.text;
    const chars = [...label];
    const spacing = fontSize * (preset.tracking || 0);
    const widths = chars.map(ch => ctx.measureText(ch).width);
    const naturalW = widths.reduce((a, b) => a + b, 0) + spacing * Math.max(0, chars.length - 1);
    const maxW = width * .92;
    const fitScale = naturalW > maxW && naturalW > 0 ? maxW / naturalW : 1;
    const drawW = naturalW * fitScale;
    const textY = cy - height * .08;

    ctx.save();
    ctx.translate(cx, textY);
    ctx.scale(fitScale, 1);
    ctx.fillStyle = fillStyle;
    let curX = -naturalW / 2;
    for (let i = 0; i < chars.length; i++) {
      ctx.fillText(chars[i], curX + widths[i] / 2, 0);
      curX += widths[i] + spacing;
    }
    ctx.restore();

    // Stylish underline accent bar beneath the English wordmark.
    const barY = cy + height * .28;
    const barW = Math.min(width * .86, Math.max(drawW * .94, width * .45));
    const barH = Math.max(.018, height * .07);
    ctx.fillStyle = fillStyle;
    if (preset.accent === 'spark') {
      ctx.globalAlpha = .82;
      ctx.beginPath();
      ctx.roundRect(cx - barW / 2, barY - barH / 2, barW - height * .28, barH, barH / 2);
      ctx.fill();
      ctx.globalAlpha = 1;
      this.drawFourStar(ctx, cx + barW / 2 - height * .06, barY, height * .16, height * .055);
    } else if (preset.accent === 'double') {
      ctx.globalAlpha = .85;
      ctx.beginPath();
      ctx.roundRect(cx - barW / 2, barY - barH * .65, barW * .72, barH * .75, barH / 2);
      ctx.fill();
      ctx.globalAlpha = .55;
      ctx.beginPath();
      ctx.roundRect(cx - barW / 2 + barW * .78, barY - barH * .65, barW * .22, barH * .75, barH / 2);
      ctx.fill();
    } else if (preset.accent === 'slash') {
      ctx.globalAlpha = .86;
      ctx.beginPath();
      ctx.moveTo(cx - barW / 2 + barH, barY - barH * .6);
      ctx.lineTo(cx + barW / 2, barY - barH * .6);
      ctx.lineTo(cx + barW / 2 - barH * 1.4, barY + barH * .6);
      ctx.lineTo(cx - barW / 2, barY + barH * .6);
      ctx.closePath();
      ctx.fill();
    } else if (preset.accent === 'dotline') {
      ctx.globalAlpha = .72;
      ctx.beginPath();
      ctx.roundRect(cx - barW * .42, barY - barH * .4, barW * .84, barH * .75, barH / 2);
      ctx.fill();
      ctx.globalAlpha = .95;
      for (const sx of [-barW * .48, barW * .48]) {
        ctx.beginPath();
        ctx.arc(cx + sx, barY, barH * .65, 0, Math.PI * 2);
        ctx.fill();
      }
    } else {
      ctx.globalAlpha = .68;
      ctx.beginPath();
      ctx.roundRect(cx - barW * .36, barY - barH * .38, barW * .72, barH * .75, barH / 2);
      ctx.fill();
    }
    ctx.restore();
  }

  sideBadge(sign, sideX, grooveZ) {
    const name = this.lookState.caseWord;
    if (!name || name === 'none') return;
    const x = sign * (sideX + .004);
    const centerY = .22;
    const z = grooveZ + .22;
    this.plane([x, centerY + sign * 1.18, z], [0, -sign, 0], [0, 0, -1], ctx => {
      this.word(ctx, name, this.palette.case, 0, 0, 2.36, .34, '', false);
    }, 0);
  }

  pianoMark(ctx, ink) {
    ctx.beginPath();
    ctx.roundRect(-.214,-.15,.428,.30,.037);
    ctx.lineWidth = .022;
    ctx.strokeStyle = ink;
    ctx.stroke();
    ctx.fillStyle = ink;
    for (const x of [-.111,0,.111]) ctx.fillRect(x-.009,-.146,.018,.286);
    for (const x of [-.111,.111]) ctx.fillRect(x-.026,-.146,.052,.163);
  }

  spaceIconMark(ctx, name, ink) {
    if (!name || name === 'none') return;
    ctx.save();
    ctx.fillStyle = ink;
    ctx.strokeStyle = ink;
    if (name === 'piano') {
      this.pianoMark(ctx, ink);
    } else if (name === 'star') {
      this.drawFourStar(ctx, -.04, .01, .17, .055);
      this.drawFourStar(ctx, .15, -.11, .075, .026);
      ctx.beginPath();
      ctx.arc(.17, .09, .026, 0, Math.PI * 2);
      ctx.fill();
    } else if (name === 'note') {
      // Crisp beamed eighth notes
      ctx.lineWidth = .034;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(-.07, .09); ctx.lineTo(-.07, -.13);
      ctx.lineTo(.14, -.17); ctx.lineTo(.14, .05);
      ctx.stroke();
      ctx.beginPath();
      ctx.ellipse(-.115, .10, .064, .048, -.35, 0, Math.PI * 2);
      ctx.ellipse(.095, .06, .064, .048, -.35, 0, Math.PI * 2);
      ctx.fill();
    } else if (name === 'moon') {
      // Crescent moon + companion star
      ctx.beginPath();
      ctx.arc(-.04, .01, .155, .45, Math.PI * 2 - .85, false);
      ctx.arc(.04, -.04, .125, Math.PI * 2 - .95, .55, true);
      ctx.closePath();
      ctx.fill();
      this.drawFourStar(ctx, .14, -.09, .065, .024);
    } else if (name === 'paw') {
      // Cute cartoon paw print
      ctx.beginPath();
      ctx.ellipse(0, .075, .105, .082, 0, 0, Math.PI * 2);
      ctx.fill();
      for (const [px, py, rot] of [[-.12, -.04, -.35], [-.045, -.115, -.1], [.045, -.115, .1], [.12, -.04, .35]]) {
        ctx.beginPath();
        ctx.ellipse(px, py, .038, .052, rot, 0, Math.PI * 2);
        ctx.fill();
      }
    } else if (name === 'sakura') {
      // 5-petal sakura flower
      for (let i = 0; i < 5; i++) {
        ctx.save();
        ctx.rotate(i * Math.PI * 2 / 5 - Math.PI / 2);
        ctx.beginPath();
        ctx.ellipse(0, -.095, .048, .085, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
      ctx.globalCompositeOperation = 'destination-out';
      ctx.beginPath();
      ctx.arc(0, 0, .036, 0, Math.PI * 2);
      ctx.fill();
    } else if (name === 'wave') {
      // Sleek 7-bar audio spectrum
      const heights = [.09, .18, .28, .19, .30, .16, .10];
      const w = .034, gap = .062;
      heights.forEach((h, idx) => {
        const bx = (idx - 3) * gap - w / 2;
        ctx.beginPath();
        ctx.roundRect(bx, -h / 2, w, h, w / 2);
        ctx.fill();
      });
    }
    ctx.restore();
  }

  metaMark(ctx, down, ink, cream, cap) {
    // Original Starlight sparkle emblem (copyright-free alternative to OS trademark logos).
    const darkCap = this.prefersLightInk(cap);
    if (down) {
      ctx.fillStyle = ink;
    } else {
      const [leftRgb, rightRgb] = this.accentRamp(darkCap);
      const lift = darkCap && this.lookState.cap !== 'ink' ? 1.18 : 1;
      const grad = ctx.createLinearGradient(-.19, -.16, .19, .16);
      grad.addColorStop(0, this.color(leftRgb, lift));
      grad.addColorStop(1, this.color(rightRgb, lift));
      ctx.fillStyle = grad;
    }
    this.drawFourStar(ctx, -.02, .01, .175, .056);
    this.drawFourStar(ctx, .135, -.115, .062, .022);
    ctx.beginPath();
    ctx.arc(-.145, .125, .024, 0, Math.PI * 2);
    ctx.fill();
  }

  chassis() {
    const ctx = this.ctx;
    const paint = this.palette;
    this.solid(this.caseMesh,0,0,0,paint.case,{caseBody:true});
    const plate = this.color(paint.deck,.91);
    for (const [x,y,w,h] of [[-9.27,-1.84,15.12,5.12],[-9.27,-3.26,1.12,1.12],
      [-7.26,-3.26,4.12,1.12],[-2.77,-3.26,4.12,1.12],[1.73,-3.26,4.12,1.12],
      [6.16,-3.26,3.12,1.12],[6.16,-1.84,3.12,2.12],[7.17,1.20,1.1,1.1],[6.16,2.19,3.12,1.09]]) {
      const border = this.ring(w,h,.15,.192).map(([dx,dy,z]) => this.project(x+w/2+dx,y+h/2+dy,z));
      ctx.fillStyle = plate;
      ctx.fill(this.path(border));
    }
    const line = this.color(paint.caseMark,1,.74);
    for (const [x,y,w,h] of [[-8.8,3.43,4.38,.032],[-2.33,3.43,6.80,.032],[-8.8,-3.48,2.68,.035],
      [1.11,-3.48,4.71,.035]]) {
      this.trim(x,y,w,h,.193,line);
    }
    this.top(7.72,-3.485,.193,context => {
      context.fillStyle = this.prefersLightInk(paint.case) ? '#111824' : '#665961';
      context.beginPath();
      context.roundRect(-1.34,-.109,2.68,.218,.106);
      context.fill();
      context.save();
      context.beginPath();
      context.roundRect(-1.27,-.067,2.54,.134,.066);
      context.clip();
      context.fillStyle = '#29252d';
      context.fillRect(-1.27,-.067,2.54,.134);
      const fill = context.createLinearGradient(0,-.067,0,.067);
      fill.addColorStop(0,this.color(paint.progress,1.17));
      fill.addColorStop(.5,this.color(paint.progress));
      fill.addColorStop(1,this.color(paint.progress,.94));
      context.fillStyle = fill;
      context.fillRect(-1.27,-.067,2.54*this.progress,.134);
      context.restore();
    });
    this.top(7.65,.66,.194,context => this.word(context,this.lookState.navWord,paint.case,
      -1.26,-.21,2.52,.42,this.lookState.navText,false));
    ctx.fillStyle = line;
    for (let i=0; i<5; i++) {
      const x = -4.1+i*.24;
      ctx.fill(this.path([[x,3.50],[x+.08,3.38],[x+.20,3.38],[x+.12,3.50]]
        .map(([px,py]) => this.project(px,py,.193))));
    }
    const frontPoint = (x,z) => this.project(x,3.716,z,0);
    for (const [a,b,fill] of [[-8.97,2.53,this.color(paint.bottom,.68,.7)],[-8.97,-6.62,this.color(paint.caseMark,.86)]]) {
      const stripe = [frontPoint(a,-.59),frontPoint(b,-.59),frontPoint(b,-.625),frontPoint(a,-.625)];
      if (!this.front(stripe)) continue;
      ctx.fillStyle = fill;
      ctx.fill(this.path(stripe));
    }
    const position = this.lookState.casePosition;
    if (position === 'front') {
      this.plane([4.18,3.72,-.28],[1,0,0],[0,0,-1],context =>
        this.word(context,this.lookState.caseWord,paint.case,0,0,2.65,.34,'',false),0);
    } else {
      const sideX = this.caseMesh[this.caseWallRow][0][0];
      this.sideBadge(position === 'left' ? -1 : 1,sideX,Keyboard87.grooveTopZ);
    }
  }

  trim(x,y,width,height,z,color) {
    this.ctx.fillStyle = color;
    this.ctx.fill(this.path([this.project(x,y,z),this.project(x+width,y,z),
      this.project(x+width,y+height,z),this.project(x,y+height,z)]));
  }

  dishDepth(width) {
    return width >= 6 ? .012 : .029;
  }

  capMesh(width) {
    if (!this.meshes.has(width)) {
      const rings = this.mesh(width-.092,.908,[
        [0,.015,.105],[.035,0,.115],[.105,.004,.12],[.23,.026,.127],
        [.343,.052,.134],[.405,.088,.14],[.421,.104,.14],
        [.428,.116,.141],[Keyboard87.capLip,.123,.141],
      ]);
      const dish = this.dishDepth(width);
      const dishWeights = [.35,.79,.955,1];
      for (let i=0; i<dishWeights.length; i++) {
        const index = rings.length-dishWeights.length+i;
        const weight = dishWeights[i];
        const ring = rings[index];
        rings[index] = ring.flatMap(([x,y,z],i) => {
          const next = ring[(i+1)%ring.length];
          const depth = point => {
            const along = Math.min(1,Math.abs(point[1])/Keyboard87.dishHalfDepth);
            point[2] -= dish*weight*(1-along*along);
            return point;
          };
          const samples = [depth([x,y,z])];
          if (i%(Keyboard87.capCornerSteps+1) === Keyboard87.capCornerSteps && y*next[1]<0) {
            for (const t of [.25,.5,.75]) samples.push(depth([
              x+(next[0]-x)*t,y+(next[1]-y)*t,z,
            ]));
          }
          return samples;
        });
      }
      this.meshes.set(width,rings);
    }
    return this.meshes.get(width);
  }

  visibleCap(width, baseZ) {
    const rings = this.capMesh(width);
    const cutZ = Keyboard87.deckZ-baseZ;
    if (cutZ <= 0) return rings;
    const index = rings.findIndex(ring => ring[0][2] >= cutZ);
    const lower = rings[index-1], upper = rings[index];
    const t = (cutZ-lower[0][2])/(upper[0][2]-lower[0][2]);
    const cut = lower.map(([x,y],i) => [x+(upper[i][0]-x)*t,y+(upper[i][1]-y)*t,cutZ]);
    return [cut,...rings.slice(index)];
  }

  keyColors(key) {
    const paint = this.palette;
    const scheme = this.lookState.cap;
    const special = key.accent || key.id === 'Space';
    const coralRed = scheme === 'coralRed';
    const accent = coralRed ? this.mix(Keyboard87.coralRed,(key.x+8.71)/17.43) : paint.special;
    const cap = key.down
      ? (scheme === 'red' || coralRed ? Keyboard87.redPress : special ? paint.cap : accent)
      : (special ? accent : paint.cap);
    const cream = cap === paint.cap;
    const ink = cream && !key.down ? this.color(paint.legend,.90)
      : this.prefersLightInk(cap) ? '#fff8f4' : '#321827';
    return {cap,ink,cream,special,ramp:key.id === 'Space' && coralRed && !key.down ? Keyboard87.coralRed : null};
  }

  drawKey(key) {
    const {x,y,width,id} = key;
    const state = this.lookState;
    const transparent = state.material === 'frost';
    const z = .212 - key.travel*.158;
    const space = id === 'Space';
    const {cap,ink,cream,special,ramp} = this.keyColors(key);
    this.top(x,y,Keyboard87.deckZ,ctx => {
      const glow = ctx.createLinearGradient(0,-.36,0,.47);
      glow.addColorStop(0,'rgba(136,91,241,.25)');
      glow.addColorStop(.76,'rgba(186,115,255,.66)');
      glow.addColorStop(1,'rgba(246,205,255,.97)');
      ctx.beginPath();
      ctx.roundRect(-(width-.015)/2,-.466,width-.015,.932,.142);
      ctx.fillStyle = key.down ? this.color(cap,1,.69) : glow;
      ctx.fill();
    });
    if (transparent && !key.down) {
      this.top(x,y,.237,ctx => {
        ctx.fillStyle = space || special ? '#a45eb2' : '#d4cbea';
        ctx.fillRect(-.215,-.215,.43,.43);
        ctx.fillStyle = '#9080b5';
        ctx.fillRect(-.13,-.046,.26,.092);
        ctx.fillRect(-.046,-.13,.092,.26);
      });
    }
    const dish = this.dishDepth(width);
    const printZ = z+Keyboard87.capLip-dish+.002;
    const surface = this.visibleCap(width,z);
    const path = this.solid(surface,x,y,z,cap,{glass:transparent&&!key.down,dish,colorRamp:ramp,cream});
    this.hitAreas.push({path,key});
    if (space) {
      this.top(x-width/2+.86,y,printZ,ctx => {
        const base = ramp ? ramp[0] : cap;
        const markInk = this.prefersLightInk(base) ? '#fff8f2' : '#321827';
        this.spaceIconMark(ctx, state.spaceLogo, markInk);
      });
      this.top(x+width/2-.30,y,printZ,ctx => {
        const base = ramp ? ramp[1] : cap;
        this.word(ctx, state.spaceWord, base, -2.25, -.20, 2.15, .40, '', true);
      });
      return;
    }
    if (id === 'Win') {
      this.top(x,y,printZ,ctx => this.metaMark(ctx,key.down,ink,cream,cap));
      return;
    }
    this.top(x,y,printZ,ctx => {
      ctx.fillStyle = ink;
      ctx.textBaseline = 'middle';
      const arrowNumber = state.arrowLegend === 'num' ? Keyboard87.arrowNumbers[id] : '';
      ctx.textAlign = 'center';
      ctx.font = `740 ${key.legend.length>3 ? '.22' : '.27'}px Segoe UI, Microsoft YaHei, sans-serif`;
      ctx.fillText(key.legend,0,arrowNumber ? -.066 : .005,width-.31);
      if (arrowNumber) {
        ctx.globalAlpha = .83;
        ctx.font = '650 .139px Segoe UI, sans-serif';
        ctx.fillText(arrowNumber,0,.15,width-.31);
      }
      if (id === 'F' || id === 'J') {
        ctx.globalAlpha = 1;
        ctx.beginPath();
        ctx.roundRect(-.067,.23,.134,.027,.013);
        ctx.fillStyle = this.color(cap,.81);
        ctx.fill();
      }
    });
  }

  draw() {
    if (!this.lookState || !this.ctx) return;
    const canvas = this.canvas;
    this.width = canvas.clientWidth;
    this.height = canvas.clientHeight;
    if (!this.width || !this.height) return;
    const ratio = Math.min(devicePixelRatio || 1,2);
    const pixelWidth = Math.round(this.width*ratio), pixelHeight = Math.round(this.height*ratio);
    if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
    if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
    const ctx = this.ctx;
    ctx.setTransform(ratio,0,0,ratio,0,0);
    ctx.clearRect(0,0,this.width,this.height);
    this.scale = Math.min((this.width-18)/20.75,(this.height-10)/8.5);
    if (this.scale <= 0) return;
    const pitch = this.pitch*Math.PI/180, yaw = this.yaw*Math.PI/180;
    this.sinPitch=Math.sin(pitch); this.cosPitch=Math.cos(pitch);
    this.sinYaw=Math.sin(yaw); this.cosYaw=Math.cos(yaw);
    this.hitAreas = [];
    this.chassis();
    this.paintedProgress = this.progress;
    const eyeY = 58*this.sinPitch*this.cosYaw;
    const eyeX = -58*this.sinYaw;
    const gap = (axis,center,radius) => Math.max(0,Math.abs(axis-center)-radius);
    const order = [...this.keys].sort((a,b) => a.y !== b.y
      ? gap(eyeY,b.y,.454)-gap(eyeY,a.y,.454)
      : gap(eyeX,b.x,(b.width-.092)/2)-gap(eyeX,a.x,(a.width-.092)/2));
    let moving = false;
    for (const key of order) {
      const target = key.down ? 1 : 0;
      key.travel += (target-key.travel)*.63;
      if (Math.abs(key.travel-target) > .012) moving = true;
      else key.travel = target;
      this.drawKey(key);
    }
    if (moving) this.invalidate();
  }

  keyAt(event) {
    const bounds = this.canvas.getBoundingClientRect();
    const ratioX = this.canvas.width/bounds.width, ratioY = this.canvas.height/bounds.height;
    const x = (event.clientX-bounds.left)*ratioX, y = (event.clientY-bounds.top)*ratioY;
    for (let i=this.hitAreas.length-1; i>=0; i--) {
      const {path,key} = this.hitAreas[i];
      if (this.ctx.isPointInPath(path,x,y)) return key;
    }
    return null;
  }
}
