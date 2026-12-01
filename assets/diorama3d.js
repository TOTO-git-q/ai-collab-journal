(function () {
  'use strict';

  const TAU = 2 * Math.PI;
  const INK = 0x3b312b;
  const PAPER = 0xf4ebdc;
  const WOOD = 0xc89b6e;
  const RIM = 0xc9b28f;
  const BEECH = 0xe7d8be;
  const TERRACOTTA = 0xd96240;
  const SAGE = 0x4e8a65;
  const OCHRE = 0xdf9a36;
  const DENIM = 0x5682ab;
  const MOON = 0xf0b94e;
  const MUG = 0xfaf5eb;
  const TABLE_RADIUS = 5.4;
  const RING_RADIUS = 3.95;
  const MIN_HEIGHT = 0.14;

  const HARNESS_COLORS = new Map([
    ['overall', TERRACOTTA], ['claude_code', SAGE], ['codex', OCHRE], ['agy_gemini', 0x4d7ba6], ['antigravity', 0x4d7ba6],
  ]);
  const CUSTOM_SCARF_PALETTE = [SAGE, OCHRE, DENIM, 0x8a5a7a, 0x5c8c78, 0xb86d4b];
  function resolveHarnessColor(key) {
    if (HARNESS_COLORS.has(key)) return HARNESS_COLORS.get(key);
    let h = 0;
    const s = String(key || 'overall');
    for (let i = 0; i < s.length; i++) h = ((h * 31) + s.charCodeAt(i)) >>> 0;
    return CUSTOM_SCARF_PALETTE[h % CUSTOM_SCARF_PALETTE.length];
  }
  const CAMERA_PRESETS = new Map([
    ['default', [0.62, 14.6]], ['top', [1.05, 15.4]], ['low', [0.26, 15.1]],
  ]);

  window.createJournalDiorama = function (containerEl, callbacks = {}) {
    const THREE = window.THREE;
    const { clamp, lerp } = THREE.MathUtils;
    const renderer = new THREE.WebGLRenderer({
      antialias: true, alpha: false, preserveDrawingBuffer: true,
    });
    renderer.setClearColor(0xf6efe2);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    const canvas = renderer.domElement;
    Object.assign(canvas.style, {
      display: 'block', width: '100%', height: '100%', touchAction: 'none',
    });
    containerEl.appendChild(canvas);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(47, 1, 0.1, 60);
    const cameraTarget = new THREE.Vector3(0, 0.82, 0);
    const geometries = new Set();
    const textures = new Set();
    const materials = new Set();
    const outlines = new Map();
    const blockers = [];

    function geometry(value) {
      geometries.add(value);
      return value;
    }

    function material(value) {
      materials.add(value);
      return value;
    }

    function matte(color, options) {
      return material(new THREE.MeshStandardMaterial({
        color, roughness: 0.85, metalness: 0.04, ...options,
      }));
    }

    const ink = matte(INK);
    const paper = matte(PAPER);
    const wood = matte(WOOD);
    const rim = matte(RIM);
    const beech = matte(BEECH);
    const terracotta = matte(TERRACOTTA);
    const amber = matte(MOON, { emissive: 0xffcf87, emissiveIntensity: 0.22 });
    const white = matte(0xffffff);
    const edgeInk = material(new THREE.LineBasicMaterial({
      color: INK, transparent: true, opacity: 0.42, depthWrite: false,
    }));
    const boxGeometry = geometry(new THREE.BoxGeometry(1, 1, 1));
    const sphereGeometry = geometry(new THREE.SphereGeometry(1, 20, 14));
    const cylinderGeometry = geometry(new THREE.CylinderGeometry(1, 1, 1, 24));

    function group(parent, x = 0, y = 0, z = 0) {
      const result = new THREE.Group();
      result.position.set(x, y, z);
      parent.add(result);
      return result;
    }

    function mesh(parent, shape, finish, x, y, z, w, h, d, outlined = false) {
      const result = new THREE.Mesh(shape, finish);
      result.position.set(x, y, z);
      result.scale.set(w, h, d);
      result.castShadow = true;
      result.receiveShadow = true;
      parent.add(result);
      if (outlined) {
        if (!outlines.has(shape)) outlines.set(shape, geometry(new THREE.EdgesGeometry(shape)));
        result.add(new THREE.LineSegments(outlines.get(shape), edgeInk));
      }
      return result;
    }

    function box(parent, finish, x, y, z, w, h, d, outlined) {
      return mesh(parent, boxGeometry, finish, x, y, z, w, h, d, outlined);
    }

    function sphere(parent, finish, x, y, z, w, h, d) {
      return mesh(parent, sphereGeometry, finish, x, y, z, w, h, d);
    }

    function rod(parent, finish, start, end, radius) {
      const direction = new THREE.Vector3().subVectors(end, start);
      const center = new THREE.Vector3().addVectors(start, end).multiplyScalar(0.5);
      const result = mesh(parent, cylinderGeometry, finish, center.x, center.y, center.z,
        radius, direction.length(), radius);
      result.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
      return result;
    }

    function lightScene() {
      scene.add(new THREE.HemisphereLight(0xfff9ee, 0xd8c3a5, 1.15));
      const sun = new THREE.DirectionalLight(0xfff4df, 1.08);
      sun.position.set(-4, 9, 6);
      sun.castShadow = true;
      sun.shadow.mapSize.set(2048, 2048);
      Object.assign(sun.shadow.camera, {
        left: -7, right: 7, top: 7, bottom: -7, near: 0.5, far: 22,
      });
      sun.shadow.camera.updateProjectionMatrix();
      sun.shadow.normalBias = 0.025;
      sun.shadow.bias = -0.0002;
      scene.add(sun);

      const ground = mesh(scene, geometry(new THREE.PlaneGeometry(80, 80)),
        material(new THREE.ShadowMaterial({ opacity: 0.18 })), 0, -0.44, 0, 1, 1, 1);
      ground.rotation.x = -Math.PI / 2;
      ground.castShadow = false;
      return sun;
    }

    function buildTurntable() {
      const profile = [
        [0, -0.41], [5.24, -0.41], [5.36, -0.34], [TABLE_RADIUS, -0.26],
        [TABLE_RADIUS, -0.13], [5.35, -0.06], [5.27, 0], [0, 0],
      ].map(([r, y]) => new THREE.Vector2(r, y));
      const base = mesh(scene, geometry(new THREE.LatheGeometry(profile, 96)), rim,
        0, 0, 0, 1, 1, 1);
      blockers.push(base);

      const dial = document.createElement('canvas');
      dial.width = dial.height = 1024;
      const context = dial.getContext('2d');
      const unit = dial.width / (2 * TABLE_RADIUS);
      context.fillStyle = '#E7D8BE';
      context.fillRect(0, 0, dial.width, dial.height);
      context.translate(dial.width / 2, dial.height / 2);
      context.fillStyle = context.strokeStyle = '#3B312B';
      context.textAlign = 'center';
      context.textBaseline = 'middle';
      context.font = '700 21px system-ui, sans-serif';
      for (let hour = 0; hour < 24; hour++) {
        const angle = hour * TAU / 24;
        const x = Math.sin(angle);
        const y = -Math.cos(angle);
        const major = hour % 3 === 0;
        context.globalAlpha = major ? 0.9 : 0.55;
        context.lineWidth = major ? 2 : 1;
        context.beginPath();
        context.moveTo(x * unit * (major ? 4.95 : 4.72), y * unit * (major ? 4.95 : 4.72));
        context.lineTo(x * unit * 5.07, y * unit * 5.07);
        context.stroke();
        if (major) context.fillText(String(hour).padStart(2, '0'), x * unit * 4.75, y * unit * 4.75);
      }

      const dialTexture = new THREE.CanvasTexture(dial);
      dialTexture.colorSpace = THREE.SRGBColorSpace;
      dialTexture.anisotropy = Math.min(renderer.capabilities.getMaxAnisotropy(), 8);
      textures.add(dialTexture);
      const top = mesh(scene, geometry(new THREE.CircleGeometry(5.27, 96)),
        matte(0xffffff, { map: dialTexture }), 0, 0.002, 0, 1, 1, 1);
      // The texture uses the full turntable radius, including the beveled rim.
      const uv = top.geometry.getAttribute('uv');
      for (let i = 0; i < uv.count; i++) {
        uv.setXY(i, lerp(0.5, uv.getX(i), 5.27 / TABLE_RADIUS),
          lerp(0.5, uv.getY(i), 5.27 / TABLE_RADIUS));
      }
      top.rotation.x = -Math.PI / 2;
      top.castShadow = false;
    }

    function buildLaptop(desk) {
      const laptop = group(desk, -0.34, 0, 0.10);
      box(laptop, ink, 0, 0.065, 0, 1.21, 0.10, 0.81, true);
      for (let row = 0; row < 3; row++) {
        for (let col = 0; col < 8; col++) {
          box(laptop, rim, (col - 3.5) * 0.124, 0.12, -0.23 + row * 0.115, 0.093, 0.02, 0.075);
        }
      }
      box(laptop, rim, 0, 0.117, 0.24, 0.33, 0.012, 0.15);
      const lid = group(laptop, 0, 0.11, -0.38);
      lid.rotation.x = -0.23;
      box(lid, ink, 0, 0.40, 0, 1.21, 0.80, 0.075, true);
      const screen = matte(0xcfefd8, { emissive: 0xcfefd8, emissiveIntensity: 0.25 });
      box(lid, screen, 0, 0.41, 0.041, 1.08, 0.66, 0.012);
      const screenInk = matte(SAGE);
      [0.56, 0.40, 0.48].forEach((width, i) => {
        box(lid, screenInk, -0.40 + width / 2, 0.54 - i * 0.105, 0.050, width, 0.018, 0.006);
      });
    }

    function buildLamp(desk) {
      const lamp = group(desk, -1.47, 0, -0.42);
      const footing = new THREE.Vector3(0, 0.12, 0);
      const elbow = new THREE.Vector3(-0.22, 0.87, -0.10);
      const neck = new THREE.Vector3(0.32, 1.33, 0);
      const shadeDirection = new THREE.Vector3(0.36, -1, 0.16).normalize();
      mesh(lamp, cylinderGeometry, terracotta, 0, 0.06, 0, 0.25, 0.12, 0.25, true);
      rod(lamp, terracotta, footing, elbow, 0.046);
      rod(lamp, terracotta, elbow, neck, 0.043);
      sphere(lamp, rim, elbow.x, elbow.y, elbow.z, 0.081, 0.081, 0.081);
      sphere(lamp, terracotta, neck.x, neck.y, neck.z, 0.078, 0.078, 0.078);
      const shade = group(lamp, neck.x, neck.y, neck.z);
      shade.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), shadeDirection);
      const shadeShape = geometry(new THREE.LatheGeometry([
        [0.07, 0], [0.14, -0.05], [0.25, -0.23], [0.24, -0.25],
        [0.22, -0.24], [0.12, -0.07], [0.05, -0.02],
      ].reverse().map(([r, y]) => new THREE.Vector2(r, y)), 32));
      mesh(shade, shadeShape, terracotta, 0, 0, 0, 1, 1, 1);
      sphere(shade, amber, 0, -0.20, 0, 0.105, 0.066, 0.105);
      const bulbLight = new THREE.PointLight(0xffcf87, 1.25, 6.5);
      bulbLight.position.set(0, -0.31, 0);
      shade.add(bulbLight);
    }

    function buildMug(desk) {
      const mug = group(desk, 0.65, 0, 0.64);
      const clay = matte(MUG);
      const cupProfile = [
        [0, 0.026], [0.14, 0.026], [0.17, 0.065], [0.18, 0.34],
        [0.17, 0.36], [0.15, 0.35], [0.14, 0.10], [0, 0.10],
      ].map(([r, y]) => new THREE.Vector2(r, y));
      mesh(mug, geometry(new THREE.LatheGeometry(cupProfile, 32)), clay, 0, 0, 0, 1, 1, 1);
      mesh(mug, cylinderGeometry, ink, 0, 0.308, 0, 0.151, 0.012, 0.151);
      mesh(mug, geometry(new THREE.TorusGeometry(0.10, 0.029, 10, 24)), clay,
        0.184, 0.211, 0, 0.88, 1, 1);
      return Array.from({ length: 3 }, () => {
        const finish = matte(0xffffff, { transparent: true, depthWrite: false, opacity: 0 });
        const puff = sphere(mug, finish, 0, 0.37, 0, 0.05, 0.05, 0.05);
        puff.castShadow = puff.receiveShadow = false;
        return puff;
      });
    }

    function book(parent, finish, y, width, height, depth, shape = boxGeometry) {
      // The inset pages and the dark edge lines leave a visible cloth spine.
      const spine = mesh(parent, shape, finish, -width * 0.425, y, 0, width * 0.15, height, depth, true);
      const pages = box(parent, paper, width * 0.055, y, 0, width * 0.81, height * 0.65, depth * 0.91);
      const bottom = mesh(parent, shape, finish, 0, y - height * 0.40, 0, width, height * 0.20, depth, true);
      const top = mesh(parent, shape, finish, 0, y + height * 0.40, 0, width, height * 0.20, depth, true);
      return [spine, pages, bottom, top];
    }

    function buildStationery(desk) {
      const stack = group(desk, -1.34, 0, 0.49);
      [terracotta, matte(SAGE), matte(OCHRE)].forEach((finish, i) => {
        const level = group(stack);
        level.rotation.y = (i - 1) * 0.14;
        book(level, finish, 0.052 + i * 0.103, 0.73 - i * 0.045, 0.103, 0.49 - i * 0.035);
      });
      const cup = group(desk, 1.47, 0, -0.50);
      const cupProfile = [
        [0, 0.01], [0.15, 0.01], [0.17, 0.36], [0.147, 0.36], [0.12, 0.045], [0, 0.045],
      ].map(([r, y]) => new THREE.Vector2(r, y));
      mesh(cup, geometry(new THREE.LatheGeometry(cupProfile, 20)), rim, 0, 0, 0, 1, 1, 1);
      const tips = geometry(new THREE.ConeGeometry(1, 1, 8));
      [terracotta, matte(SAGE)].forEach((finish, i) => {
        const pencil = group(cup, (i - 0.5) * 0.12, 0.07, i * 0.07);
        pencil.rotation.z = i === 0 ? 0.14 : -0.25;
        const length = i === 0 ? 0.57 : 0.62;
        mesh(pencil, cylinderGeometry, finish, 0, length / 2, 0, 0.024, length, 0.024);
        mesh(pencil, tips, beech, 0, length + 0.034, 0, 0.024, 0.068, 0.024);
        mesh(pencil, tips, ink, 0, length + 0.061, 0, 0.009, 0.026, 0.009);
      });
    }

    function buildBuddy(desk) {
      const root = group(desk, 1.14, 0.015, 0.08);
      root.rotation.y = -0.12;
      const accent = matte(TERRACOTTA);
      const body = group(root, 0, 0.44, 0);
      sphere(body, wood, 0, 0, 0, 0.39, 0.41, 0.31);
      sphere(body, beech, 0, -0.10, 0.23, 0.26, 0.23, 0.11);
      const glasses = geometry(new THREE.TorusGeometry(0.128, 0.015, 8, 24));
      const ear = geometry(new THREE.ConeGeometry(1, 1, 4));
      const feet = matte(OCHRE);
      for (const side of [-1, 1]) {
        const wing = sphere(body, rim, side * 0.34, -0.10, 0, 0.11, 0.22, 0.17);
        wing.rotation.z = side * 0.18;
        const tuft = mesh(body, ear, wood, side * 0.22, 0.31, -0.015, 0.14, 0.26, 0.12);
        tuft.rotation.z = -side * 0.30;
        sphere(body, paper, side * 0.147, 0.11, 0.241, 0.158, 0.164, 0.094);
        sphere(body, ink, side * 0.133, 0.122, 0.330, 0.058, 0.070, 0.038);
        sphere(body, white, side * 0.133 - 0.015, 0.147, 0.360, 0.013, 0.014, 0.010);
        mesh(body, glasses, ink, side * 0.147, 0.11, 0.325, 1, 1, 1);
        sphere(body, ink, side * 0.38, 0.14, 0, 0.073, 0.15, 0.109);
        sphere(body, beech, side * 0.43, 0.14, 0, 0.030, 0.103, 0.081);
        sphere(root, feet, side * 0.15, 0.065, 0.145, 0.11, 0.058, 0.14);
      }
      box(body, ink, 0, 0.126, 0.332, 0.07, 0.024, 0.024);
      const beak = mesh(body, ear, amber, 0, 0.015, 0.322, 0.088, 0.115, 0.061);
      beak.rotation.z = Math.PI;
      mesh(body, geometry(new THREE.TorusGeometry(0.376, 0.023, 8, 32, Math.PI)), ink,
        0, 0.14, -0.025, 1, 0.79, 1);
      const scarf = mesh(body, geometry(new THREE.TorusGeometry(0.274, 0.044, 8, 32)), accent,
        0, -0.231, 0, 1, 0.85, 1);
      scarf.rotation.x = Math.PI / 2;
      const tail = box(body, accent, 0.177, -0.285, 0.184, 0.123, 0.176, 0.034, true);
      tail.rotation.z = 0.28;
      const antennaTop = new THREE.Vector3(-0.12, 0.55, 0);
      rod(body, ink, new THREE.Vector3(-0.07, 0.35, 0), antennaTop, 0.013);
      sphere(body, accent, antennaTop.x, antennaTop.y, antennaTop.z, 0.052, 0.051, 0.052);
      return { root, body, accent };
    }

    function buildDesk() {
      const table = group(scene);
      const legShape = geometry(new THREE.CylinderGeometry(1, 0.68, 1, 4, 1));
      for (const x of [-1.64, 1.64]) {
        for (const z of [-0.76, 0.76]) {
          const leg = mesh(table, legShape, wood, x, 0.53, z, 0.16, 1.06, 0.16, true);
          leg.rotation.y = Math.PI / 4;
        }
      }
      box(table, wood, 0, 1.04, 0, 3.60, 0.20, 1.83, true);
      box(table, wood, 0, 1.21, 0, 3.90, 0.17, 2.09, true);
      const desk = group(table, 0, 1.30, 0);
      box(desk, paper, 0.10, 0.012, 0.14, 2.38, 0.035, 1.47, true);
      buildLaptop(desk);
      buildLamp(desk);
      const steam = buildMug(desk);
      buildStationery(desk);
      const buddy = buildBuddy(desk);
      table.traverse(object => {
        if (object.isMesh && !object.material.transparent) blockers.push(object);
      });
      return { steam, buddy };
    }

    function buildSky() {
      const starFinish = matte(MOON);
      const moon = group(scene, -0.98, 3.09, -2.62);
      const crescent = new THREE.Shape();
      const outerRadius = 0.47;
      const innerRadius = 0.40;
      const offset = 0.23;
      const intersection = (outerRadius ** 2 - innerRadius ** 2 + offset ** 2) / (2 * offset);
      const angle = Math.acos(intersection / outerRadius);
      const cutAngle = Math.atan2(Math.sin(angle) * outerRadius, intersection - offset);
      crescent.absarc(0, 0, outerRadius, angle, TAU - angle, false);
      crescent.absarc(offset, 0, innerRadius, -cutAngle, cutAngle, true);
      const moonMesh = mesh(moon, geometry(new THREE.ExtrudeGeometry(crescent, {
        depth: 0.063, bevelEnabled: true, bevelSegments: 2, bevelSize: 0.014, bevelThickness: 0.012,
      })), starFinish, 0, 0, 0, 1, 1, 1);
      moonMesh.rotation.z = -0.30;

      const starShape = new THREE.Shape();
      for (let i = 0; i < 10; i++) {
        const turn = Math.PI / 2 + i * TAU / 10;
        const radius = i % 2 === 0 ? 1 : 0.45;
        const x = Math.cos(turn) * radius;
        const y = Math.sin(turn) * radius;
        if (i === 0) starShape.moveTo(x, y);
        else starShape.lineTo(x, y);
      }
      starShape.closePath();
      const starGeometry = geometry(new THREE.ExtrudeGeometry(starShape, {
        depth: 0.30, bevelEnabled: false,
      }));
      const stars = [
        [-0.60, 0.42, 0.04, 0.10], [0.49, 0.36, 0.01, 0.09],
        [0.78, 0.06, 0.12, 0.12], [-0.52, -0.27, 0.17, 0.077],
      ].map(([x, y, z, size], i) => {
        const star = mesh(moon, starGeometry, starFinish, x, y, z, size, size, size);
        star.rotation.z = i * 0.31;
        return { star, y };
      });

      const cloud = group(scene, 2.45, 3.15, 1.05);
      sphere(cloud, white, 0, -0.06, 0, 0.62, 0.18, 0.26);
      sphere(cloud, white, -0.31, 0.06, 0, 0.31, 0.21, 0.26);
      sphere(cloud, white, -0.05, 0.14, 0, 0.32, 0.28, 0.27);
      sphere(cloud, white, 0.31, 0.02, -0.01, 0.32, 0.21, 0.26);
      moon.traverse(object => { if (object.isMesh) blockers.push(object); });
      cloud.traverse(object => { if (object.isMesh) blockers.push(object); });
      return { moon, stars, cloud };
    }

    function buildFlag() {
      const root = group(scene);
      mesh(root, cylinderGeometry, ink, 0.14, 0.225, 0, 0.013, 0.45, 0.013);
      sphere(root, amber, 0.14, 0.452, 0, 0.023, 0.023, 0.023);
      const clothGeometry = geometry(new THREE.PlaneGeometry(0.34, 0.18, 10, 1));
      const clothPoints = clothGeometry.getAttribute('position');
      clothPoints.setUsage(THREE.DynamicDrawUsage);
      const cloth = matte(MOON, { side: THREE.DoubleSide });
      mesh(root, clothGeometry, cloth, -0.03, 0.335, 0, 1, 1, 1).frustumCulled = false;
      root.visible = false;
      return { root, clothGeometry, clothPoints };
    }

    function chamferedBlock() {
      const outline = new THREE.Shape();
      outline.moveTo(-0.36, -0.50);
      outline.lineTo(0.36, -0.50);
      outline.lineTo(0.50, -0.36);
      outline.lineTo(0.50, 0.36);
      outline.lineTo(0.36, 0.50);
      outline.lineTo(-0.36, 0.50);
      outline.lineTo(-0.50, 0.36);
      outline.lineTo(-0.50, -0.36);
      outline.closePath();
      return geometry(new THREE.ExtrudeGeometry(outline, { depth: 1, bevelEnabled: false }))
        .rotateX(-Math.PI / 2).translate(0, -0.5, 0);
    }

    const sun = lightScene();
    buildTurntable();
    const { steam, buddy } = buildDesk();
    const { moon, stars, cloud } = buildSky();
    const flag = buildFlag();
    const block = chamferedBlock();
    const clockRing = group(scene);
    const monthlyArc = group(scene);
    monthlyArc.visible = false;
    const paneShape = geometry(new THREE.PlaneGeometry(1, 1));
    const creamHighlight = new THREE.Color(MUG);
    const buddyColor = new THREE.Color(TERRACOTTA);
    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const hits = [];

    let nodeData = {};
    let harnessKey = 'overall';
    let mode = 'clock';
    let hovered = null;
    let hoverX;
    let hoverY;
    let pointer = null;
    let gesture = null;
    let spin = true;
    let focusing = false;
    let yaw = 0.55;
    let targetYaw = yaw;
    let [pitch, radius] = CAMERA_PRESETS.get('default');
    let targetPitch = pitch;
    let targetRadius = radius;
    let elapsed = 0;
    let hopStarted = -Infinity;
    let lastFrame;
    let frameId;
    let disposed = false;
    let activeBars;
    let pickables;
    const monthBars = [];

    function createBar(parent, journal) {
      const root = group(parent, 0, 0.006, 0);
      const heightGroup = group(root);
      heightGroup.scale.y = MIN_HEIGHT;
      const finish = matte(DENIM);
      const panes = [];
      const parts = [];
      if (journal) {
        for (let i = 0; i < 5; i++) {
          const level = group(heightGroup, 0, 0, 0);
          level.rotation.y = (i % 3 - 1) * 0.052;
          parts.push(...book(level, finish, (i + 0.5) / 5, 0.97 - i * 0.027, 0.19, 0.96, block));
        }
      } else {
        parts.push(mesh(heightGroup, block, finish, 0, 0.5, 0, 0.69, 1, 0.71, true));
        for (const y of [0.31, 0.57, 0.81]) {
          for (const x of [-0.11, 0.11]) {
            const pane = mesh(heightGroup, paneShape, amber, x, y, 0.357, 0.073, 0.077, 1);
            pane.castShadow = false;
            panes.push(pane);
          }
        }
      }
      const bar = {
        root, heightGroup, finish, panes, parts,
        color: new THREE.Color(DENIM), height: MIN_HEIGHT, target: MIN_HEIGHT,
        highlight: 0, label: '', value: 0, peak: false, angle: 0,
      };
      parts.forEach(part => { part.userData.bar = bar; });
      return bar;
    }

    function placeBar(bar, angle) {
      bar.root.position.x = RING_RADIUS * Math.sin(angle);
      bar.root.position.z = -RING_RADIUS * Math.cos(angle);
      bar.angle = Math.atan2(bar.root.position.x, bar.root.position.z);
      bar.root.rotation.y = bar.angle;
    }

    const hourBars = Array.from({ length: 24 }, (_, hour) => {
      const bar = createBar(clockRing, false);
      placeBar(bar, hour * TAU / 24);
      bar.label = String(hour).padStart(2, '0') + ':00';
      return bar;
    });

    function count(value) {
      return Number.isFinite(value) && value > 0 ? value : 0;
    }

    function updateBar(bar, value, max, color, peak) {
      bar.value = value;
      bar.target = Math.max(MIN_HEIGHT, max ? 2.62 * value / max : 0);
      bar.color.setHex(color);
      bar.peak = peak;
    }

    function updateHours() {
      const turns = hourBars.map((_, hour) => count(nodeData.hourly_24?.[hour]));
      const max = Math.max(...turns);
      hourBars.forEach((bar, hour) => {
        const peak = hour === nodeData.peak_hour;
        const night = hour >= 23 || hour < 5;
        updateBar(bar, turns[hour], max, peak ? SAGE : night ? TERRACOTTA : DENIM, peak);
        bar.panes.forEach(pane => { pane.visible = night; });
      });
    }

    function updateMonths() {
      const months = Array.isArray(nodeData.monthly) ? nodeData.monthly : [];
      const ranked = months.map((entry, i) => ({ value: count(entry.turns), i }));
      ranked.sort((a, b) => b.value - a.value || a.i - b.i);
      const upperHalf = new Set(ranked.slice(0, Math.ceil(ranked.length / 2)).map(entry => entry.i));
      const peakIndex = ranked[0]?.i;
      const max = ranked[0]?.value ?? 0;
      const step = Math.min(0.29, (Math.PI * 1.36) / Math.max(1, months.length - 1));
      const width = Math.min(0.91, RING_RADIUS * step * 0.79);
      while (monthBars.length > months.length) {
        const bar = monthBars.pop();
        bar.root.removeFromParent();
        bar.finish.dispose();
        materials.delete(bar.finish);
      }
      months.forEach((entry, i) => {
        const bar = monthBars[i] ?? createBar(monthlyArc, true);
        monthBars[i] = bar;
        bar.label = entry.month;
        bar.root.scale.set(width, 1, width);
        placeBar(bar, Math.PI - (i - (months.length - 1) / 2) * step);
        const peak = i === peakIndex;
        updateBar(bar, count(entry.turns), max, peak ? SAGE : upperHalf.has(i) ? OCHRE : DENIM, peak);
      });
    }

    function selectRing() {
      clockRing.visible = mode === 'clock';
      monthlyArc.visible = mode === 'monthly';
      activeBars = mode === 'clock' ? hourBars : monthBars;
      pickables = blockers.concat(activeBars.flatMap(bar => bar.parts));
    }

    function setData(data, key = 'overall') {
      if (disposed) return;
      nodeData = data || {};
      const nextKey = String(key || 'overall');
      if (nextKey !== harnessKey) {
        harnessKey = nextKey;
        buddyColor.setHex(resolveHarnessColor(harnessKey));
        hopStarted = elapsed;
      }
      updateHours();
      updateMonths();
      selectRing();
      reportHover(null);
    }

    function setMode(nextMode) {
      if (disposed || nextMode === mode || (nextMode !== 'clock' && nextMode !== 'monthly')) return;
      mode = nextMode;
      selectRing();
      reportHover(null);
    }

    function setCameraPreset(preset) {
      if (disposed || !CAMERA_PRESETS.has(preset)) return;
      [targetPitch, targetRadius] = CAMERA_PRESETS.get(preset);
    }

    function toggleSpin() {
      if (!disposed) spin = !spin;
      return spin;
    }

    function positionCamera() {
      const flatRadius = Math.cos(pitch) * radius;
      camera.position.set(Math.sin(yaw) * flatRadius, cameraTarget.y + Math.sin(pitch) * radius,
        Math.cos(yaw) * flatRadius);
      camera.lookAt(cameraTarget);
      camera.updateMatrixWorld();
    }

    function animateBars(dt) {
      const heightEase = 1 - Math.exp(-7 * dt);
      const hoverEase = 1 - Math.exp(-13 * dt);
      let peak = null;
      for (const bar of activeBars) {
        bar.height = lerp(bar.height, bar.target, heightEase);
        bar.highlight = lerp(bar.highlight, bar === hovered ? 1 : 0, hoverEase);
        bar.heightGroup.scale.y = bar.height + 0.22 * bar.highlight;
        bar.finish.color.copy(bar.color).lerp(creamHighlight, 0.24 * bar.highlight);
        if (bar.peak) peak = bar;
      }
      flag.root.visible = Boolean(peak);
      if (peak) {
        flag.root.position.copy(peak.root.position);
        flag.root.position.y += peak.heightGroup.scale.y;
        flag.root.rotation.y = peak.angle;
        for (let i = 0; i < flag.clothPoints.count; i++) {
          const u = (0.17 - flag.clothPoints.getX(i)) / 0.34;
          flag.clothPoints.setZ(i, 0.058 * u * Math.sin(elapsed * 5.2 - u * 5));
        }
        flag.clothPoints.needsUpdate = true;
        flag.clothGeometry.computeVertexNormals();
      }
    }

    function animateDesk(dt) {
      buddy.accent.color.lerp(buddyColor, 1 - Math.exp(-7 * dt));
      const hopTime = elapsed - hopStarted;
      const hop = hopTime < 0.9 ? 0.61 * Math.exp(-4.1 * hopTime) * Math.abs(Math.sin(8.6 * hopTime)) : 0;
      buddy.root.position.y = 0.015 + hop;
      buddy.body.position.y = 0.44 + 0.023 * Math.sin(elapsed * 2.8);
      buddy.body.scale.y = 1 + 0.024 * Math.sin(elapsed * 2.8);
      steam.forEach((puff, i) => {
        const rise = (elapsed * 0.44 + i / steam.length) % 1;
        const size = 0.035 + rise * 0.095;
        puff.position.set(0.07 * rise * Math.sin(elapsed * 2 + i), 0.39 + 0.67 * rise, -0.11 * rise);
        puff.scale.set(size, size * 0.78, size);
        puff.material.opacity = 0.56 * Math.sin(Math.PI * rise);
      });
      moon.position.y = 3.09 + 0.093 * Math.sin(elapsed * 1.24);
      moon.rotation.y = 0.14 * Math.sin(elapsed * 0.78);
      stars.forEach(({ star, y }, i) => { star.position.y = y + 0.046 * Math.sin(elapsed * 1.9 + i); });
      cloud.position.x = 2.45 + 0.25 * Math.sin(elapsed * 0.68);
      cloud.position.y = 3.15 + 0.065 * Math.sin(elapsed * 1.15);
    }

    function reportHover(bar, clientX, clientY) {
      if (bar === hovered && (!bar || (hoverX === clientX && hoverY === clientY))) return;
      hovered = bar;
      hoverX = clientX;
      hoverY = clientY;
      canvas.style.cursor = gesture?.dragging ? 'grabbing' : bar ? 'pointer' : '';
      callbacks.onHover?.(bar ? { label: bar.label, value: bar.value, sub: '', clientX, clientY } : null);
    }

    function pick(clientX, clientY) {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height || clientX < rect.left || clientX >= rect.right ||
          clientY < rect.top || clientY >= rect.bottom) return null;
      ndc.set((clientX - rect.left) / rect.width * 2 - 1, 1 - (clientY - rect.top) / rect.height * 2);
      raycaster.setFromCamera(ndc, camera);
      hits.length = 0;
      raycaster.intersectObjects(pickables, false, hits);
      return hits[0]?.object.userData.bar ?? null;
    }

    function render() {
      positionCamera();
      renderer.render(scene, camera);
    }

    function frame(now) {
      const dt = lastFrame === undefined ? 1 / 60 : clamp((now - lastFrame) / 1000, 0, 0.05);
      lastFrame = now;
      elapsed += dt;
      if (focusing && Math.abs(targetYaw - yaw) < 0.004) focusing = false;
      if (spin && !gesture && !pointer && !focusing) targetYaw += dt * 0.13;
      const orbitEase = 1 - Math.exp(-9 * dt);
      yaw = lerp(yaw, targetYaw, orbitEase);
      pitch = lerp(pitch, targetPitch, orbitEase);
      radius = lerp(radius, targetRadius, orbitEase);
      animateBars(dt);
      animateDesk(dt);
      render();
      if (pointer && !gesture?.dragging) reportHover(pick(pointer.x, pointer.y), pointer.x, pointer.y);
      if (!disposed) frameId = window.requestAnimationFrame(frame);
    }

    function rememberPointer(event) {
      if (event.pointerType !== 'touch') pointer = { x: event.clientX, y: event.clientY };
    }

    function pointerDown(event) {
      if (gesture || event.button !== 0 || !event.isPrimary) return;
      const x = event.clientX;
      const y = event.clientY;
      gesture = { id: event.pointerId, startX: x, startY: y, x, y, dragging: false, bar: pick(x, y) };
      rememberPointer(event);
      canvas.setPointerCapture(event.pointerId);
    }

    function pointerMove(event) {
      if (!event.isPrimary || (gesture && gesture.id !== event.pointerId)) return;
      rememberPointer(event);
      if (!gesture) return;
      if (!gesture.dragging && Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY) < 4) return;
      if (!gesture.dragging) {
        gesture.dragging = true;
        focusing = false;
        targetYaw = yaw;
        targetPitch = pitch;
        reportHover(null);
        canvas.style.cursor = 'grabbing';
      }
      targetYaw -= (event.clientX - gesture.x) * 0.008;
      targetPitch = clamp(targetPitch + (event.clientY - gesture.y) * 0.008, 0.26, 1.18);
      gesture.x = event.clientX;
      gesture.y = event.clientY;
    }

    function pointerEnd(event) {
      if (!gesture || gesture.id !== event.pointerId) return;
      const previous = gesture;
      gesture = null;
      if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
      const rect = canvas.getBoundingClientRect();
      const inside = event.clientX >= rect.left && event.clientX < rect.right &&
        event.clientY >= rect.top && event.clientY < rect.bottom;
      if (event.type === 'pointerup' && inside) {
        rememberPointer(event);
        const bar = pick(event.clientX, event.clientY);
        if (!previous.dragging && bar && bar === previous.bar) {
          hopStarted = elapsed;
          const turn = bar.angle - yaw;
          targetYaw = yaw + Math.atan2(Math.sin(turn), Math.cos(turn));
          focusing = true;
        }
      } else {
        pointer = null;
        reportHover(null);
      }
      canvas.style.cursor = hovered ? 'pointer' : '';
    }

    function pointerLeave() {
      pointer = null;
      reportHover(null);
    }

    function wheel(event) {
      const rect = containerEl.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX >= rect.right ||
          event.clientY < rect.top || event.clientY >= rect.bottom) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1;
      targetRadius = clamp(targetRadius + event.deltaY * unit * 0.012, 8.5, 16.5);
    }

    function resize() {
      if (disposed) return;
      const width = Math.max(1, containerEl.clientWidth);
      const height = Math.max(1, containerEl.clientHeight);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      const halfFov = THREE.MathUtils.degToRad(47 / 2);
      camera.fov = Math.min(110, THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(halfFov) / Math.min(1, camera.aspect))));
      camera.updateProjectionMatrix();
    }

    function getSnapshotDataUrl() {
      if (disposed) return null;
      animateBars(0);
      render();
      return canvas.toDataURL('image/png');
    }

    const listeners = [
      ['pointerdown', pointerDown], ['pointermove', pointerMove], ['pointerup', pointerEnd],
      ['pointercancel', pointerEnd], ['lostpointercapture', pointerEnd], ['pointerleave', pointerLeave],
    ];
    listeners.forEach(([event, handler]) => canvas.addEventListener(event, handler));
    containerEl.addEventListener('wheel', wheel, { passive: false });
    window.addEventListener('resize', resize);
    const observer = window.ResizeObserver ? new window.ResizeObserver(resize) : null;
    observer?.observe(containerEl);

    function dispose() {
      if (disposed) return;
      disposed = true;
      window.cancelAnimationFrame(frameId);
      observer?.disconnect();
      window.removeEventListener('resize', resize);
      containerEl.removeEventListener('wheel', wheel);
      listeners.forEach(([event, handler]) => canvas.removeEventListener(event, handler));
      if (gesture && canvas.hasPointerCapture(gesture.id)) canvas.releasePointerCapture(gesture.id);
      scene.clear();
      geometries.forEach(shape => shape.dispose());
      materials.forEach(finish => finish.dispose());
      textures.forEach(texture => texture.dispose());
      sun.shadow.dispose();
      renderer.forceContextLoss();
      renderer.dispose();
      canvas.remove();
      reportHover(null);
    }

    updateHours();
    selectRing();
    resize();
    frameId = window.requestAnimationFrame(frame);
    return { setData, setMode, setCameraPreset, toggleSpin, getSnapshotDataUrl, resize, dispose };
  };
}());
