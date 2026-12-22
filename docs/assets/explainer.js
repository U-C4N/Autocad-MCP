// The explainer: one flange-coupling sheet, played back call by call.
//
// The linework, the call order and every number come from explainer.json, which
// scripts/render_readme_explainer.py writes after drawing the sheet with the
// server's own tools and measuring it. The part is built here from the same
// dimensions, and it moves the way first-angle projection works: it stands on
// its end view, half of it rolls over, and the cut face prints the section.
//
// Every frame is a function of time alone. `seek(t)` draws any moment in any
// order, which is how the same script films the README's animation.

import * as THREE from "three";

const TAU = Math.PI * 2;
const RIGHT = Math.PI / 2;

const PROMPT =
  "Draw a flange coupling: Ø40\u00a0H7 bore, four Ø13.5 holes on a 110\u00a0mm pitch circle. " +
  "Section it and check it.";

// Seconds. The film starts on the finished sheet, so a still first frame
// already tells the story, and ends where it starts.
const AT = {
  clear: 1.6,
  ask: [2.2, 3.5],
  titleblock: [3.5, 4.4],
  solid: [4.4, 5.9],
  cut: [6.0, 6.7],
  sink: [6.6, 7.4],
  roll: [6.9, 8.3],
  print: [8.3, 9.0],
  rest: [9.0, 12.1],
  verify: [12.3, 13.9],
  critique: 14.2,
  finalize: 14.5,
  rise: [14.9, 16.2],
  end: 16.4,
};

// time, azimuth, elevation, distance, target x, y, z (degrees, millimetres)
const CAMERA = [
  [0, -118, 34, 862, 206, 146, 38],
  [1.6, -118, 34, 862, 206, 146, 38],
  [3.4, -116, 38, 850, 206, 152, 6],
  [4.4, -122, 34, 720, 172, 164, 20],
  [5.9, -132, 30, 600, 148, 178, 32],
  [6.9, -136, 29, 580, 156, 182, 32],
  [8.3, -124, 38, 630, 192, 180, 18],
  [9.2, -114, 50, 690, 205, 165, 0],
  [11.6, -90, 90, 800, 210, 148.5, 0],
  [14.9, -90, 90, 800, 210, 148.5, 0],
  [16.2, -118, 34, 862, 206, 146, 38],
  [16.4, -118, 34, 862, 206, 146, 38],
];

const COLOR = {
  ground: "#12171c",
  grid: "#232c35",
  sheet: "#212830", // AutoCAD's own model space
  text: "#e8edf2",
  sky: "#38bdf8", // the agent: the pen, the cutting plane, the projection
  amber: "#fbbf24", // what is dimensioned, cut or measured
};

// Colour, opacity and how much heavier than its ISO 128 width a line is drawn
// here: the ratios between the weights stay, and the thin ones stay visible.
const LAYER = {
  GEOMETRY: ["#f6f9fb", 1, 2.4],
  HIDDEN: ["#4fd07c", 0.95, 2.7],
  CENTER: ["#ff6259", 0.9, 2.7],
  DIM: ["#fbbf24", 0.95, 2.7],
  TEXT: ["#dce4eb", 0.95, 2.7],
  HATCH: ["#a5b3c0", 0.75, 2.7],
  TITLEBLOCK: ["#aebac5", 0.8, 1.6],
};
const LETTER_WEIGHT = 1.45;

const clamp = (x, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, x));
const mix = (a, b, k) => a + (b - a) * k;
const linear = (t, a, b) => clamp((t - a) / (b - a));
const smooth = (t, a, b) => {
  const k = linear(t, a, b);
  return k * k * (3 - 2 * k);
};
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);

// ── Lines ───────────────────────────────────────────────────────────────────
// One instanced quad per segment, as wide as its pen on the sheet but never
// thinner than a pixel, and drawn on between its own two times. A quad is
// widened on the screen, so its corners leave the plane the line lies in: ink
// takes its depth from the sheet again (`uSheet`), an edge in the open steps a
// little towards the eye.

const LINE_VERTEX = /* glsl */ `
  uniform vec2 uHalfView;
  uniform float uTime, uThin;
  uniform vec4 uSheet; // depth on the sheet = dot(xyz, (x, y, 1)); w: use it
  attribute vec3 a, b, tint;
  attribute vec4 pen; // width, opacity, from, to
  varying vec3 vPlace, vTint;
  varying vec3 vEdge; // distance across, half width, opacity
  void main() {
    float drawn = clamp((uTime - pen.z) / max(pen.w - pen.z, 1e-4), 0.0, 1.0);
    vec3 tip = mix(a, b, drawn);
    vec4 from = projectionMatrix * modelViewMatrix * vec4(a, 1.0);
    vec4 to = projectionMatrix * modelViewMatrix * vec4(tip, 1.0);
    vec2 run = (to.xy / to.w - from.xy / from.w) * uHalfView;
    float reach = length(run);
    vec2 along = reach > 1e-3 ? run / reach : vec2(1.0, 0.0);
    vec4 at = mix(from, to, position.x);
    float wide = pen.x * projectionMatrix[1][1] * uHalfView.y / at.w;
    float halfWidth = max(wide, uThin) * 0.5;
    float across = position.y * (halfWidth + 1.0);
    vec2 offset = vec2(-along.y, along.x) * across
      + along * (position.x * 2.0 - 1.0) * halfWidth * 0.6;
    at.xy += offset / uHalfView * at.w;
    at.z = uSheet.w > 0.5 ? dot(uSheet.xyz, vec3(at.xy / at.w, 1.0)) * at.w : at.z - 1.5e-4 * at.w;
    vPlace = mix(a, tip, position.x);
    vTint = tint;
    vEdge = vec3(across, halfWidth, pen.y * mix(0.45, 1.0, clamp(wide / uThin, 0.0, 1.0)));
    gl_Position = drawn > 0.0 ? at : vec4(2.0, 2.0, 2.0, 1.0);
  }`;

// Ink fades into the paper's own colour, not into transparency: where two
// segments of one circle overlap, transparency would leave a row of dots.
const LINE_FRAGMENT = /* glsl */ `
  uniform float uOpacity;
  uniform vec4 uPaper; // colour; w: this is ink on the sheet
  varying vec3 vPlace, vTint, vEdge;
  CLIP_DECLARE
  void main() {
    CLIP
    float ink = clamp(vEdge.y + 0.5 - abs(vEdge.x), 0.0, 1.0);
    float body = uPaper.w > 0.5 ? step(0.004, uOpacity) : uOpacity * vEdge.z;
    vec3 color = uPaper.w > 0.5 ? mix(uPaper.rgb, vTint, uOpacity * vEdge.z) : vTint;
    gl_FragColor = vec4(color, ink * body);
  }`;

const shared = { uHalfView: { value: new THREE.Vector2(1, 1) }, uThin: { value: 1 } };
const inTheOpen = { value: new THREE.Vector4(0, 0, 0, 0) };
const onTheSheet = { value: new THREE.Vector4(0, 0, 0, 1) };

/** The sheet's plane, a hair above the paper, as depth over screen position. */
function levelInk(camera) {
  const [p, q, r] = [[0, 0], [400, 0], [0, 300]].map(([x, y]) => new THREE.Vector3(x, y, 0.08).project(camera));
  const rows = new THREE.Matrix3(p.x, p.y, 1, q.x, q.y, 1, r.x, r.y, 1).invert();
  const depth = new THREE.Vector3(p.z, q.z, r.z).applyMatrix3(rows);
  onTheSheet.value.set(depth.x, depth.y, depth.z, 1);
}

// The part is drawn once and shown in pieces: half of it (`uSide`), or as much
// as has been turned out of its profile so far (`uSweep`, in turns).
const CLIP_DECLARE = "uniform float uSide, uSweep, uStart;";
const CLIP = `
  if (uSide * vPlace.x < -0.002) discard;
  if (uSweep < 1.0 && fract((atan(vPlace.y, vPlace.x) - uStart) / ${TAU}) > uSweep) discard;`;

/** `strokes`: `{points: [[x, y, z], ...], color, width, opacity, from, to}`. */
function lines(strokes, { clip = null, sheet = false } = {}) {
  const count = strokes.reduce((n, s) => n + s.points.length - 1, 0);
  const a = new Float32Array(count * 3);
  const b = new Float32Array(count * 3);
  const tint = new Float32Array(count * 3);
  const pen = new Float32Array(count * 4);
  let i = 0;
  for (const { points, color, width, opacity = 1, from = -1, to = 0 } of strokes) {
    const reach = [0];
    for (let k = 1; k < points.length; k++)
      reach.push(reach[k - 1] + Math.hypot(...points[k].map((v, n) => v - points[k - 1][n])));
    const whole = reach.at(-1) || 1;
    for (let k = 1; k < points.length; k++, i++) {
      a.set(points[k - 1], i * 3);
      b.set(points[k], i * 3);
      tint.set(color, i * 3);
      const start = mix(from, to, reach[k - 1] / whole);
      pen.set([width, opacity, start, mix(from, to, reach[k] / whole)], i * 4);
    }
  }
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3),
  );
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  for (const [name, array, size] of [["a", a, 3], ["b", b, 3], ["tint", tint, 3], ["pen", pen, 4]])
    geometry.setAttribute(name, new THREE.InstancedBufferAttribute(array, size));
  const mesh = new THREE.Mesh(
    geometry,
    new THREE.ShaderMaterial({
      uniforms: {
        ...shared,
        ...clip,
        uSheet: sheet ? onTheSheet : inTheOpen,
        uPaper: { value: new THREE.Vector4(...rgb(COLOR.sheet), sheet ? 1 : 0) },
        uTime: { value: 0 },
        uOpacity: { value: 1 },
      },
      vertexShader: LINE_VERTEX,
      fragmentShader: LINE_FRAGMENT.replace("CLIP_DECLARE", clip ? CLIP_DECLARE : "").replace(
        "CLIP",
        clip ? CLIP : "",
      ),
      transparent: true,
      depthWrite: false,
    }),
  );
  mesh.frustumCulled = false;
  return mesh;
}

const circle = (x, y, z, r, count = 180) =>
  Array.from({ length: count + 1 }, (_, i) => {
    const angle = (i / count) * TAU;
    return [x + r * Math.cos(angle), y + r * Math.sin(angle), z];
  });

// ── The sheet ───────────────────────────────────────────────────────────────

/** When each call draws: the first ones carry the story, the rest run on. */
function schedule(data) {
  const work = data.calls.map(() => 0);
  for (const [call, , , , ...xy] of data.strokes) {
    let length = 0;
    for (let i = 2; i < xy.length; i += 2)
      length += Math.hypot(xy[i] - xy[i - 2], xy[i + 1] - xy[i - 1]);
    work[call] += length / 100;
  }
  const spans = [AT.titleblock, [mix(...AT.titleblock, 0.7), AT.titleblock[1]], AT.solid, AT.print];
  const weight = work.map((w, i) => (i < spans.length ? 0 : 40 + Math.sqrt(w) * 6));
  const total = weight.reduce((x, y) => x + y);
  let done = 0;
  return work.map((_, i) => {
    if (i < spans.length) return spans[i];
    const from = mix(...AT.rest, done / total);
    done += weight[i];
    return [from, mix(...AT.rest, done / total)];
  });
}

function drawSheet(data, spans) {
  const group = new THREE.Group();
  const [width, height] = data.sheet;
  const paper = new THREE.Mesh(
    new THREE.BoxGeometry(width, height, 2),
    new THREE.MeshBasicMaterial({ color: COLOR.sheet, toneMapped: false }),
  );
  paper.position.set(width / 2, height / 2, -1);
  const shade = new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.ShadowMaterial({ opacity: 0.62, depthWrite: false }),
  );
  shade.position.set(width / 2, height / 2, 0.03);
  shade.receiveShadow = true;
  group.add(paper, shade);

  // Inside a call the strokes follow each other and overlap a little.
  const ink = (call, share) => {
    const [from, to] = spans[call];
    const start = mix(from, to, share * 0.8);
    return { from: start, to: start + (to - from) * 0.2 };
  };
  const perCall = data.calls.map((_, i) => data.strokes.filter((s) => s[0] === i));
  const strokes = perCall.flatMap((list, call) =>
    list.map(([, layer, lettering, pen, ...xy], i) => {
      const [color, opacity, heavier] = LAYER[data.layers[layer]];
      return {
        points: pairs(xy, 0.08),
        color: rgb(color),
        opacity,
        width: (pen / 100) * (lettering ? LETTER_WEIGHT : heavier),
        ...ink(call, i / list.length),
      };
    }),
  );
  const linework = lines(strokes, { sheet: true });

  const shape = [];
  const tint = [];
  const born = [];
  for (const [call, layer, ...xy] of data.fills) {
    const at = pairs(xy, 0.08);
    for (let i = 2; i < at.length; i++) {
      shape.push(...at[0], ...at[i - 1], ...at[i]);
      for (let k = 0; k < 3; k++) {
        tint.push(...rgb(LAYER[data.layers[layer]][0]));
        born.push(spans[call][1]);
      }
    }
  }
  const arrows = new THREE.Mesh(
    new THREE.BufferGeometry()
      .setAttribute("position", new THREE.Float32BufferAttribute(shape, 3))
      .setAttribute("tint", new THREE.Float32BufferAttribute(tint, 3))
      .setAttribute("born", new THREE.Float32BufferAttribute(born, 1)),
    new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uOpacity: { value: 1 } },
      vertexShader: `uniform float uTime; attribute vec3 tint; attribute float born; varying vec3 vTint;
        void main() {
          vTint = tint;
          gl_Position = uTime < born ? vec4(2.0, 2.0, 2.0, 1.0)
            : projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: `uniform float uOpacity; varying vec3 vTint;
        void main() { gl_FragColor = vec4(vTint, uOpacity); }`,
      transparent: true,
      depthWrite: false,
      side: THREE.DoubleSide,
    }),
  );
  arrows.frustumCulled = false;
  group.add(linework, arrows);

  const show = (t, opacity) => {
    for (const { material } of [linework, arrows]) {
      material.uniforms.uTime.value = t;
      material.uniforms.uOpacity.value = opacity;
    }
  };
  // Where the pen is: the middle of a short window, so it glides, not jumps.
  const pen = (t) => {
    const at = strokes.filter((s) => s.from < t + 0.12 && s.to > t - 0.12);
    if (!at.length) return null;
    const middle = [0, 1].map(
      (n) => at.reduce((sum, s) => sum + s.points[s.points.length >> 1][n], 0) / at.length,
    );
    return middle;
  };
  return { group, show, pen };
}

const pairs = (xy, z) => {
  const out = [];
  for (let i = 0; i < xy.length; i += 2) out.push([xy[i] / 100, xy[i + 1] / 100, z]);
  return out;
};

// ── The part ────────────────────────────────────────────────────────────────

/** The hub, boss down, its axis on z: the solid that the sheet describes. */
function buildPart(hub) {
  const { bore, fillet } = hub;
  const [bossR, step] = hub.boss;
  const [rimR, rimL] = hub.flange;
  const [holeR, pitchR, holeStart] = hub.holes;
  const top = step + rimL;
  const corner = Array.from({ length: 13 }, (_, i) => {
    const angle = Math.PI - (i / 12) * RIGHT;
    const [c, s] = [Math.cos(angle), Math.sin(angle)];
    return [bossR + fillet + fillet * c, step - fillet + fillet * s, -c, -s];
  });
  const holes = [0, 1, 2, 3].map((i) => {
    const angle = (holeStart / 360) * TAU + i * RIGHT;
    return [pitchR * Math.cos(angle), pitchR * Math.sin(angle)];
  });

  // Surfaces of revolution: [r, z, normal r, normal z] along the profile.
  const position = [];
  const normal = [];
  const uv = [];
  const index = [];
  const finishes = []; // index ranges: turned outside, bored inside
  const turn = (profile, [x, y] = [0, 0], count = 240) => {
    const base = position.length / 3;
    for (const [i, [r, z, nr, nz]] of profile.entries())
      for (let j = 0; j <= count; j++) {
        const angle = (j / count) * TAU;
        const [c, s] = [Math.cos(angle), Math.sin(angle)];
        position.push(x + r * c, y + r * s, z);
        normal.push(nr * c, nr * s, nz);
        uv.push((j / count) * 8, i / (profile.length - 1));
      }
    // Wound so that the front of a triangle is the side its normal is on.
    const [[r0, z0, nr, nz], [r1, z1]] = profile;
    const first = index.length;
    const outward = (z1 - z0) * nr - (r1 - r0) * nz > 0;
    for (let i = 0; i < profile.length - 1; i++)
      for (let j = 0; j < count; j++) {
        const [p, q] = [base + i * (count + 1) + j, base + (i + 1) * (count + 1) + j];
        index.push(...(outward ? [p, p + 1, q, p + 1, q + 1, q] : [p, q, p + 1, p + 1, q, q + 1]));
      }
    finishes.push([first, index.length - first, nr < 0 ? 1 : 0]);
  };
  const ring = (r0, r1, z, nz, count = 10) =>
    turn(Array.from({ length: count + 1 }, (_, i) => [mix(r0, r1, i / count), z, 0, nz]));
  ring(bore, bossR, 0, -1);
  turn([[bossR, 0, 1, 0], [bossR, step - fillet, 1, 0]]);
  turn(corner);
  ring(bossR + fillet, rimR, step, -1);
  turn([[rimR, step, 1, 0], [rimR, top, 1, 0]]);
  ring(bore, rimR, top, 1);
  turn([[bore, 0, -1, 0], [bore, top, -1, 0]]);
  for (const centre of holes) turn([[holeR, step, -1, 0], [holeR, top, -1, 0]], centre, 64);
  const solid = new THREE.BufferGeometry()
    .setAttribute("position", new THREE.Float32BufferAttribute(position, 3))
    .setAttribute("normal", new THREE.Float32BufferAttribute(normal, 3))
    .setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2))
    .setIndex(index);
  for (const range of finishes) solid.addGroup(...range);

  const outline = [[bore, 0], [bossR, 0], ...corner.map(([r, z]) => [r, z]), [rimR, step], [rimR, top], [bore, top]];
  const face = new THREE.ShapeGeometry(
    new THREE.Shape(outline.map(([r, z]) => new THREE.Vector2(r, z))),
  );

  const sweep = { uSweep: { value: 1 }, uStart: { value: 0 }, uDrilled: { value: 1 } };
  const drill = holes.map(([x, y]) => `distance(vPlace.xy, vec2(${x.toFixed(4)}, ${y.toFixed(4)}))`);
  const patch = (material, side, drilled = true) => {
    material.side = THREE.DoubleSide;
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, sweep, { uSide: { value: side } });
      shader.vertexShader = `varying vec3 vPlace;\n${shader.vertexShader}`.replace(
        "#include <begin_vertex>",
        "#include <begin_vertex>\nvPlace = position;",
      );
      shader.fragmentShader =
        `varying vec3 vPlace; uniform float uDrilled; ${CLIP_DECLARE}\n${shader.fragmentShader}`.replace(
          "#include <clipping_planes_fragment>",
          `#include <clipping_planes_fragment>
          float hole = min(min(${drill[0]}, ${drill[1]}), min(${drill[2]}, ${drill[3]})) - ${holeR.toFixed(3)};
          bool inFlange = vPlace.z > ${step + 0.01} && vPlace.z < ${top - 0.01};
          if (${drilled} && (uDrilled > 0.5 ? hole < -0.01 : hole < 0.05 && inFlange)) discard;
          ${CLIP}`,
        );
    };
    material.customProgramCacheKey = () => `part ${side} ${drilled}`;
    return material;
  };

  // The cut face carries the section's own hatch: same pitch, same place.
  const cutFace = (sign) => {
    const mesh = new THREE.Mesh(
      face,
      new THREE.ShaderMaterial({
        uniforms: { uOpacity: { value: 1 }, uSign: { value: sign }, uHatch: { value: new THREE.Vector2(6, 0) } },
        vertexShader: `varying vec2 vPlace; void main() {
          vPlace = position.xy;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        fragmentShader: `varying vec2 vPlace; uniform float uOpacity, uSign; uniform vec2 uHatch;
          void main() {
            float across = (uSign * vPlace.x - vPlace.y - uHatch.y) / uHatch.x;
            float off = abs(fract(across + 0.5) - 0.5);
            float line = 1.0 - smoothstep(0.075, 0.075 + 1.2 * fwidth(across), off);
            vec3 color = mix(vec3(0.965, 0.69, 0.13), vec3(0.42, 0.24, 0.02), line * 0.85);
            gl_FragColor = vec4(color, uOpacity); }`,
        side: THREE.DoubleSide,
        transparent: true,
      }),
    );
    // Shape space is (r, z); stand it up in the plane of the axis.
    mesh.rotation.x = RIGHT;
    const holder = new THREE.Group();
    holder.add(mesh);
    holder.userData.face = mesh.material.uniforms;
    return holder;
  };

  const steel = { color: "#b4bfca", metalness: 1, envMapIntensity: 1.15 };
  const turned = () => new THREE.MeshPhysicalMaterial({ ...steel, roughness: 0.36, anisotropy: 0.55 });
  const bored = () => new THREE.MeshStandardMaterial({ ...steel, roughness: 0.5 });
  const edge = { color: rgb("#eef3f7"), width: 0.55, opacity: 0.9 };
  const loops = [[bore, 0], [bossR, 0], [rimR, step], [rimR, top], [bore, top]];
  const half = (side) => {
    const group = new THREE.Group();
    const body = new THREE.Mesh(solid, [patch(turned(), side), patch(bored(), side)]);
    body.castShadow = body.receiveShadow = true;
    // The bolt holes let no light through: soft shadows turn them into specks.
    body.customDepthMaterial = patch(new THREE.MeshDepthMaterial(), side, false);
    const clip = { uSide: { value: side }, uSweep: sweep.uSweep, uStart: sweep.uStart };
    const edges = lines(loops.map(([r, z]) => ({ ...edge, points: circle(0, 0, z, r) })), { clip });
    const rims = lines(
      holes.flatMap(([x, y]) => [step, top].map((z) => ({ ...edge, points: circle(x, y, z, holeR, 48) }))),
      { clip },
    );
    const cut = new THREE.Group();
    for (const sign of [1, -1]) {
      const cap = cutFace(sign);
      cap.rotation.z = sign * RIGHT;
      cut.add(cap);
      const ends = outline.concat([outline[0]]).map(([r, z]) => [0, sign * r, z]);
      cut.add(lines([{ ...edge, points: ends }]));
    }
    group.add(body, edges, rims, cut);
    return { group, cut, rims };
  };
  const [left, right] = [half(-1), half(1)];
  const turning = [cutFace(-1), cutFace(1)];
  const group = new THREE.Group();
  group.add(left.group, right.group, ...turning);
  return { group, left, right, turning, sweep, top, holes, outline };
}

// ── Helpers in the scene: the pen, the cutting plane, the projection ────────

function crosshair() {
  const color = rgb(COLOR.sky);
  const box = 2.6;
  const reach = 34;
  const stroke = (points) => ({ points, color, width: 0.5, opacity: 0.9 });
  return lines([
    stroke([[-reach, 0, 0], [-box, 0, 0]]),
    stroke([[box, 0, 0], [reach, 0, 0]]),
    stroke([[0, -reach, 0], [0, -box, 0]]),
    stroke([[0, box, 0], [0, reach, 0]]),
    stroke([[-box, -box, 0], [box, -box, 0], [box, box, 0], [-box, box, 0], [-box, -box, 0]]),
  ], { sheet: true });
}

function cuttingPlane(reach, height) {
  const group = new THREE.Group();
  const pane = new THREE.Mesh(
    new THREE.PlaneGeometry(reach * 2, height),
    new THREE.MeshBasicMaterial({
      color: COLOR.sky,
      transparent: true,
      opacity: 0.16,
      side: THREE.DoubleSide,
      depthWrite: false,
      toneMapped: false,
    }),
  );
  pane.rotation.set(RIGHT, RIGHT, 0);
  const [y, z] = [reach, height / 2];
  const frame = lines([
    {
      points: [[0, -y, -z], [0, y, -z], [0, y, z], [0, -y, z], [0, -y, -z]],
      color: rgb(COLOR.sky),
      width: 0.7,
    },
  ]);
  group.add(pane, frame);
  return { group, pane, frame };
}

function ground() {
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(6000, 6000),
    new THREE.ShaderMaterial({
      uniforms: {
        uGround: { value: new THREE.Vector3(...rgb(COLOR.ground)) },
        uGrid: { value: new THREE.Vector3(...rgb(COLOR.grid)) },
      },
      vertexShader: `varying vec2 vPlace; void main() {
        vPlace = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
      fragmentShader: `varying vec2 vPlace; uniform vec3 uGround, uGrid;
        float grid(float pitch, float width) {
          vec2 at = vPlace / pitch, wide = fwidth(at) * width;
          vec2 line = 1.0 - smoothstep(vec2(0.0), wide, abs(fract(at + 0.5) - 0.5));
          return max(line.x, line.y) * (1.0 - clamp(max(wide.x, wide.y) * 2.0, 0.0, 1.0));
        }
        void main() {
          float far = 1.0 - smoothstep(260.0, 900.0, length(vPlace));
          float ink = max(grid(10.0, 1.0) * 0.45, grid(50.0, 1.4)) * far;
          gl_FragColor = vec4(mix(uGround, uGrid, ink), 1.0); }`,
    }),
  );
  return mesh;
}

/** Softboxes in a dark room: what the steel reflects. */
function studio(renderer) {
  const room = new THREE.Scene();
  room.add(
    new THREE.Mesh(
      new THREE.BoxGeometry(20, 20, 20),
      new THREE.MeshBasicMaterial({ color: "#1a2129", side: THREE.BackSide }),
    ),
  );
  const lamp = (color, power, [w, h], at) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(power), side: THREE.DoubleSide }),
    );
    mesh.position.set(...at);
    mesh.lookAt(0, 0, 0);
    room.add(mesh);
  };
  lamp("#ffffff", 9, [7, 5], [-3, 2, 9]);
  lamp("#e6eef6", 5, [3, 9], [-9, -3, 3]);
  lamp("#fff3e2", 4, [4, 7], [8, -5, 3]);
  lamp("#c3d9ea", 3, [9, 2], [2, 9, 4]);
  lamp("#f2f6fa", 3.2, [5, 3.4], [-4.5, -8, 0.4]);
  lamp("#ffffff", 1.6, [3, 5], [3.5, -9, 1]);
  const maker = new THREE.PMREMGenerator(renderer);
  const { texture } = maker.fromScene(room, 0.025);
  maker.dispose();
  return texture;
}

/** Fritsch-Carlson: through every key, never past one. */
function track(keys, column) {
  const n = keys.length;
  const x = keys.map((k) => k[0]);
  const y = keys.map((k) => k[column]);
  const slope = Array.from({ length: n - 1 }, (_, i) => (y[i + 1] - y[i]) / (x[i + 1] - x[i]));
  const tangent = y.map((_, i) => {
    const [before, after] = [slope[i - 1] ?? 0, slope[i] ?? 0];
    return before * after <= 0 ? 0 : (2 * before * after) / (before + after);
  });
  return (t) => {
    const i = clamp(x.findIndex((v) => v > t) - 1, 0, n - 2);
    if (t >= x[n - 1]) return y[n - 1];
    const span = x[i + 1] - x[i];
    const k = (t - x[i]) / span;
    const [k2, k3] = [k * k, k * k * k];
    return (
      (2 * k3 - 3 * k2 + 1) * y[i] +
      (k3 - 2 * k2 + k) * span * tangent[i] +
      (3 * k2 - 2 * k3) * y[i + 1] +
      (k3 - k2) * span * tangent[i + 1]
    );
  };
}

// ── The words beside it ─────────────────────────────────────────────────────

function script(data, spans) {
  const { results } = data;
  const when = (match) =>
    data.calls.flatMap((tool, i) => (match(tool) ? [spans[i]] : []));
  const named = (name) => when((tool) => tool === name);
  const passed = results.requirements.filter((r) => r.status === "pass").length;
  const checks = results.requirements.map((_, i, all) => {
    const from = mix(...AT.verify, i / all.length);
    return [from, from + 0.3];
  });
  const rows = [
    ["titleblock_apply", named("titleblock_apply"), () => "A3, ISO 7200"],
    ["mech_part_draw", named("mech_part_draw"), (n) => (n === 1 ? "1 part" : `${n} parts`)],
    ["mech_view_add", [[AT.cut[0], AT.print[1]]], () => "section A-A"],
    ["dimension_*", when((tool) => tool.startsWith("dimension_")), (n) => `${n} placed`],
    ["mech_hole_pattern", named("mech_hole_pattern"), () => "4 × Ø13.5"],
    ["std_part_insert", named("std_part_insert"), (n) => `${n} fasteners`],
    ["bom_table", named("bom_table"), () => "ISO 7573"],
    ["drawing_verify_requirements", checks, (n) => `${n} of ${passed}`, true],
    ["drawing_critique", [[AT.critique - 0.2, AT.critique]], () => `${results.issues} issues`, true],
    ["drawing_finalize", [[AT.finalize - 0.2, AT.finalize]], () => `score ${results.score}`, true],
  ];
  return { rows, checks };
}

function writeWords(root, rows) {
  const make = (tag, className, parent, text = "") => {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    parent.append(node);
    return node;
  };
  make("h2", "label", root, "You ask");
  const prompt = make("p", "prompt", root);
  const typed = make("span", "typed", prompt);
  const caret = make("span", "caret", prompt);
  const rest = make("span", "untyped", prompt);
  make("h2", "label", root, "The agent calls");
  const list = make("ol", "calls", root);
  const items = rows.map(([tool, spans, result, checked]) => {
    const item = make("li", checked ? "call checked" : "call", list);
    const button = make("button", "", item);
    button.type = "button";
    make("span", "tool", button, tool);
    const out = make("span", "result", button);
    button.addEventListener("click", () => root.dispatchEvent(new CustomEvent("jump", { detail: spans[0][0] })));
    return { item, out, spans, result };
  });
  return (t, played) => {
    const shown = played ? Math.round(PROMPT.length * linear(t, ...AT.ask)) : PROMPT.length;
    typed.textContent = PROMPT.slice(0, shown);
    rest.textContent = PROMPT.slice(shown);
    caret.hidden = !played || t > AT.ask[1] + 0.35;
    for (const { item, out, spans, result } of items) {
      const begun = !played || t >= spans[0][0];
      const done = played ? spans.filter(([, to]) => t >= to).length : spans.length;
      const running = played && spans.some(([from, to]) => t >= from && t < to);
      item.dataset.state = !begun ? "waiting" : running ? "running" : "done";
      out.textContent = done ? result(done) : "";
    }
  };
}

// ── The film ────────────────────────────────────────────────────────────────

export async function explain({ canvas, words, data }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene();
  scene.environment = studio(renderer);
  const camera = new THREE.PerspectiveCamera(26, 2, 60, 4000);

  const [sheetW, sheetH] = data.sheet;
  const key = new THREE.DirectionalLight("#fff6e8", 2.6);
  key.position.set(sheetW / 2 - 190, sheetH / 2 + 60, 420);
  key.target.position.set(sheetW / 2, sheetH / 2, 0);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.radius = 5;
  key.shadow.blurSamples = 16;
  key.shadow.bias = -0.0004;
  Object.assign(key.shadow.camera, { left: -270, right: 270, top: 200, bottom: -200, near: 80, far: 800 });
  const floor = ground();
  floor.position.set(sheetW / 2, sheetH / 2, -2.2);
  scene.add(key, key.target, floor);

  const spans = schedule(data);
  const sheet = drawSheet(data, spans);
  scene.add(sheet.group);

  const { hub } = data;
  const [cx, cy] = hub.centre;
  const sectionX = hub.section[0];
  const part = buildPart(hub);
  scene.add(part.group);
  // Hatch lines are x + c = y on the sheet; read their pitch and their offset.
  const hatch = data.layers.indexOf("HATCH");
  const offsets = data.strokes
    .filter((s) => s[1] === hatch)
    .map((s) => (s[5] - s[4]) / 100)
    .sort((p, q) => p - q);
  const pitch = offsets.map((v, i) => v - offsets[i - 1]).filter((v) => v > 0.05).sort((p, q) => p - q)[0];
  for (const holder of [...part.left.cut.children, ...part.right.cut.children, ...part.turning])
    if (holder.userData.face) holder.userData.face.uHatch.value.set(pitch, offsets[0] - cy + sectionX);

  const pen = crosshair();
  const plane = cuttingPlane(82, 96);
  plane.group.position.set(cx, cy, 0);
  const sky = rgb(COLOR.sky);
  const [bossR, step] = hub.boss;
  const rimR = hub.flange[0];
  const drop = (x, y, z) => ({ points: [[x, y, z], [x, y, 0]], color: sky, width: 0.45, opacity: 0.8 });
  const around = (r, z, count) =>
    Array.from({ length: count }, (_, i) => drop(r * Math.cos((i / count) * TAU), r * Math.sin((i / count) * TAU), z));
  // Unit height: scaled to where the part stands.
  const endRays = lines([...around(rimR, 1, 8), ...part.holes.map(([x, y]) => drop(x, y, 1))]);
  endRays.position.set(cx, cy, 0.1);
  const cutRays = lines(
    [1, -1].flatMap((s) =>
      [[0, hub.bore], [0, bossR], [step, rimR], [part.top, rimR], [part.top, hub.bore]].map(([x, r]) =>
        drop(x, s * r, 1),
      ),
    ),
  );
  cutRays.position.set(sectionX, cy, 0.1);
  scene.add(pen, plane.group, endRays, cutRays);

  const { rows, checks } = script(data, spans);
  const amber = rgb(COLOR.amber);
  const marks = data.results.requirements.map((row, i) => {
    const mesh = lines(
      row.marks.map((xy) => ({ points: pairs(xy, 0.2), color: amber, width: 1.05, from: checks[i][0], to: checks[i][1] })),
      { sheet: true },
    );
    scene.add(mesh);
    return mesh;
  });
  const write = writeWords(words, rows);

  const pose = [1, 2, 3, 4, 5, 6].map((column) => track(CAMERA, column));
  const nudge = { azimuth: 0, elevation: 0, zoom: 1 };
  const layout = { width: 1280, height: 640, column: 0 };

  function aim(t) {
    const [azimuth, elevation, distance, x, y, z] = pose.map((at) => at(t));
    const a = ((azimuth + nudge.azimuth) / 360) * TAU;
    const e = (clamp(elevation + nudge.elevation, 8, 90) / 360) * TAU;
    const { width, height, column } = layout;
    // The sheet has to fit what the words leave free, whatever the window.
    const room = (width - column) / height;
    const back = distance * nudge.zoom * Math.max(1, 1.36 / room);
    camera.aspect = width / height;
    camera.setViewOffset(width, height, -column / 2, 0, width, height);
    camera.position.set(
      x + back * Math.cos(e) * Math.cos(a),
      y + back * Math.cos(e) * Math.sin(a),
      z + back * Math.sin(e),
    );
    camera.up.set(-Math.sin(e) * Math.cos(a), -Math.sin(e) * Math.sin(a), Math.cos(e));
    camera.lookAt(x, y, z);
    camera.updateMatrixWorld();
  }

  function seek(time) {
    const t = clamp(time, 0, AT.end);
    const played = t >= AT.clear + 0.4; // before that the finished sheet is on show
    const rising = smooth(t, ...AT.rise);
    const leaving = smooth(t, AT.clear, AT.clear + 0.5);

    // Ink: finished, wiped, then drawn again; it steps back while it is checked.
    const checking = smooth(t, AT.verify[0] - 0.25, AT.verify[0]) * (1 - rising);
    sheet.show(played ? t : AT.end, played ? mix(1, 0.34, checking) : 1 - leaving);
    marks.forEach(({ material }) => {
      material.uniforms.uTime.value = t;
      material.uniforms.uOpacity.value = 1 - rising;
    });

    // The part: turned out of its profile, cut, rolled over, printed, put back.
    const { group, left, right, turning, sweep, top } = part;
    const sweepNow = linear(t, ...AT.solid);
    const building = t >= AT.solid[0] && t < AT.verify[0];
    const cut = building && t >= AT.cut[1] - 0.12;
    const printed = t >= AT.print[1];
    const hover = 56;
    group.visible = !played || (building && !printed) || t >= AT.rise[0];
    group.position.set(cx, cy, building ? 0 : mix(-top - 1, hover, played ? rising : 1 - leaving));
    sweep.uSweep.value = building ? sweepNow : 1;
    sweep.uStart.value = -RIGHT;
    sweep.uDrilled.value = building ? 0 : 1;
    for (const { rims, cut: faces } of [left, right]) {
      rims.visible = !building;
      faces.visible = cut;
    }
    turning.forEach((cap, i) => {
      cap.visible = building && sweepNow < 1;
      cap.rotation.z = sweep.uStart.value + i * sweepNow * TAU;
    });
    const sunk = building ? smooth(t, ...AT.sink) : 0;
    left.group.position.z = -(top + 2) * sunk;
    left.group.visible = sunk < 1;
    const rolled = building ? smooth(t, ...AT.roll) : 0;
    const lowered = building ? smooth(t, AT.print[0] - 0.05, mix(...AT.print, 0.72)) : 0;
    const angle = rolled * RIGHT;
    const clear = Math.max(0, bossR * Math.sin(angle), rimR * Math.sin(angle) - step * Math.cos(angle));
    const height = clear + 16 * Math.sin(rolled * Math.PI) + 10 * rolled;
    right.group.rotation.y = angle;
    right.group.position.set((sectionX - cx) * rolled, 0, mix(height, 0.05, lowered));
    // Level with the paper, the painted cut gives way to the drawn one.
    const paint = 1 - smooth(t, mix(...AT.print, 0.7), AT.print[1]);
    for (const child of right.cut.children) {
      const uniforms = child.userData.face ?? child.material?.uniforms;
      uniforms.uOpacity.value = building ? paint : 1;
    }

    const slice = linear(t, ...AT.cut);
    plane.group.visible = slice > 0 && t < AT.roll[0] + 0.3;
    plane.group.position.z = mix(150, 42, slice * (2 - slice));
    const thin = Math.min(1, slice * 5) * (1 - smooth(t, AT.roll[0], AT.roll[0] + 0.3));
    plane.pane.material.opacity = 0.17 * thin;
    plane.frame.material.uniforms.uOpacity.value = thin;

    const stand = group.position.z;
    endRays.visible = !building && stand > 0;
    endRays.scale.z = Math.max(stand + step, 0.01);
    endRays.material.uniforms.uOpacity.value = clamp(stand / hover) * 0.9;
    const above = right.group.position.z;
    cutRays.visible = building && rolled > 0.7 && !printed;
    cutRays.scale.z = Math.max(above, 0.01);
    cutRays.material.uniforms.uOpacity.value = smooth(rolled, 0.7, 1) * clamp(above / 12);

    const at = played && t < AT.rest[1] && !(t > AT.solid[0] && t < AT.print[1]) ? sheet.pen(t) : null;
    pen.visible = Boolean(at);
    if (at) pen.position.set(at[0], at[1], 0.3);

    write(t, played);
    aim(t);
    levelInk(camera);
    renderer.render(scene, camera);
  }

  function resize(width, height, ratio, column) {
    Object.assign(layout, { width, height, column });
    renderer.setPixelRatio(ratio);
    renderer.setSize(width, height, false);
    shared.uHalfView.value.set((width * ratio) / 2, (height * ratio) / 2);
    shared.uThin.value = Math.max(1, (height / 640) * 1.25) * ratio;
  }

  return { seek, resize, nudge, duration: AT.end, steps: rows.map(([tool, spans]) => ({ tool, at: spans[0][0] })) };
}
