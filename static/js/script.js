/* BloodBridge Frontend Interactions & REST API Integration */

document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.getElementById("navToggle");
  const sidebar = document.getElementById("appSidebar");
  const closeBtn = document.getElementById("sidebarClose");
  const backdrop = document.getElementById("sidebarBackdrop");

  function setSidebarOpen(open) {
    if (!sidebar || !backdrop || !toggle) return;
    sidebar.classList.toggle("open", open);
    backdrop.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  }

  if (toggle && sidebar) {
    toggle.addEventListener("click", () => {
      const isOpen = sidebar.classList.contains("open");
      setSidebarOpen(!isOpen);
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", () => setSidebarOpen(false));
  if (backdrop) backdrop.addEventListener("click", () => setSidebarOpen(false));

  initThemeToggle();
  initHomeSectionHeadlines();
  initHeroBoard3D();
  init3DTiltCards();
  initAI3DNetwork();
  initPureRedDrops3D();
  initTabBloodJump();
});

/* 3D Website Show-Board Tilt & Spotlight Depth on Hero Board */
function initHeroBoard3D() {
  const board = document.getElementById("heroStage");
  if (!board) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  board.addEventListener("mousemove", (e) => {
    const rect = board.getBoundingClientRect();
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    const rotateY = (px - 0.5) * 6.5;
    const rotateX = (0.5 - py) * 5.5;
    board.style.setProperty("--hmx", `${(px * 100).toFixed(1)}%`);
    board.style.setProperty("--hmy", `${(py * 100).toFixed(1)}%`);
    board.style.transform = `perspective(1400px) rotateX(${rotateX.toFixed(2)}deg) rotateY(${rotateY.toFixed(2)}deg)`;
  });

  board.addEventListener("mouseleave", () => {
    board.style.transform = "perspective(1400px) rotateX(0deg) rotateY(0deg)";
  });
}

/* Home Page One-Page Section Headlines: Smooth Jump + Scroll Spy */
function initHomeSectionHeadlines() {
  const sectionLinks = document.querySelectorAll(".nav-section-link");
  if (!sectionLinks.length) return;

  const onHome = Boolean(document.getElementById("sec-overview"));
  if (!onHome) return;

  const sidebar = document.getElementById("appSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const toggle = document.getElementById("navToggle");

  function activateLink(sectionId) {
    sectionLinks.forEach((link) => {
      link.classList.toggle("active", link.dataset.section === sectionId);
    });
  }

  sectionLinks.forEach((link) => {
    link.addEventListener("click", (e) => {
      const targetId = link.dataset.section;
      const targetEl = targetId ? document.getElementById(targetId) : null;
      if (!targetEl) return;
      e.preventDefault();
      activateLink(targetId);
      targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
      targetEl.classList.add("section-focus");
      setTimeout(() => targetEl.classList.remove("section-focus"), 950);

      // Close mobile drawer if open
      if (sidebar && sidebar.classList.contains("open")) {
        sidebar.classList.remove("open");
        if (backdrop) backdrop.classList.remove("open");
        if (toggle) toggle.setAttribute("aria-expanded", "false");
      }
    });
  });

  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            activateLink(entry.target.id);
            break;
          }
        }
      },
      { rootMargin: "-25% 0px -60% 0px", threshold: 0.05 }
    );
    document.querySelectorAll(".home-section[id]").forEach((sec) => observer.observe(sec));
  }
}

function initThemeToggle() {
  const btn = document.getElementById("themeToggleBtn");
  if (!btn) return;
  const isBlack = document.body.classList.contains("theme-black");
  btn.textContent = isBlack ? "White Theme" : "Dark Theme";
}

function toggleTheme() {
  const isBlack = document.body.classList.toggle("theme-black");
  localStorage.setItem("bb_theme", isBlack ? "black" : "light");
  initThemeToggle();
}

/* Interactive 3D Card Perspective Tilt + Specular Glow */
function init3DTiltCards() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const cards = document.querySelectorAll(".blood-card, .feature-card, .stat-card, .kpi-box, .donate-3d-emblem");
  cards.forEach((card) => {
    card.addEventListener("mousemove", (e) => {
      const rect = card.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const px = x / rect.width;
      const py = y / rect.height;
      const rotateY = (px - 0.5) * 10;
      const rotateX = (0.5 - py) * 10;
      card.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
      card.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
      card.style.transform = `perspective(950px) rotateX(${rotateX.toFixed(2)}deg) rotateY(${rotateY.toFixed(2)}deg) translateY(-3px) scale3d(1.015, 1.015, 1.015)`;
    });

    card.addEventListener("mouseleave", () => {
      card.style.transform = "";
    });
  });
}

/* Zero-Dependency 3D-Modeled Faceted Star + Orbiting Star Constellation inside Hero Card */
function initAI3DNetwork() {
  const starCanvas = document.getElementById("heroStarCanvas");
  const bgCanvas = document.getElementById("ai3dCanvas");
  const stage = document.getElementById("heroStage");
  if (!starCanvas && !bgCanvas) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  let pointerX = 0;
  let pointerY = 0;

  if (stage) {
    stage.addEventListener("mousemove", (e) => {
      const rect = stage.getBoundingClientRect();
      pointerX = ((e.clientX - rect.left) / rect.width - 0.5) * 0.9;
      pointerY = ((e.clientY - rect.top) / rect.height - 0.5) * 0.9;
    });
  }

  function rotate3D(v, ax, ay) {
    const cosY = Math.cos(ay);
    const sinY = Math.sin(ay);
    const x1 = v.x * cosY - v.z * sinY;
    const z1 = v.z * cosY + v.x * sinY;

    const cosX = Math.cos(ax);
    const sinX = Math.sin(ax);
    const y2 = v.y * cosX - z1 * sinX;
    const z2 = z1 * cosX + v.y * sinX;
    return { x: x1, y: y2, z: z2 };
  }

  function projectPoint(v, cx, cy, fov = 420) {
    const scale = fov / (fov + v.z + 180);
    return {
      sx: cx + v.x * scale,
      sy: cy + v.y * scale,
      scale,
      z: v.z,
    };
  }

  function drawMiniStar(ctx, cx, cy, r, alpha, isBright) {
    ctx.save();
    ctx.translate(cx, cy);
    ctx.globalAlpha = alpha;
    const spikes = 4;
    const outer = r * (isBright ? 2.6 : 1.85);
    const inner = r * 0.42;
    ctx.beginPath();
    for (let i = 0; i < spikes * 2; i++) {
      const rad = i % 2 === 0 ? outer : inner;
      const a = (i * Math.PI) / spikes;
      if (i === 0) ctx.moveTo(Math.cos(a) * rad, Math.sin(a) * rad);
      else ctx.lineTo(Math.cos(a) * rad, Math.sin(a) * rad);
    }
    ctx.closePath();
    ctx.fillStyle = isBright ? "#ffffff" : "#ff6b6b";
    ctx.shadowColor = isBright ? "rgba(255,255,255,0.9)" : "rgba(239,68,68,0.85)";
    ctx.shadowBlur = r * 3.2;
    ctx.fill();
    ctx.restore();
  }

  // Dedicated 220x220 HiDPI Canvas for Centerpiece 3D-Modeled Faceted Star
  const starCtx = starCanvas ? starCanvas.getContext("2d") : null;
  if (starCanvas && starCtx) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    starCanvas.width = 220 * dpr;
    starCanvas.height = 220 * dpr;
    starCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  // Background ambient 3D stars across the hero board
  const bgCtx = bgCanvas ? bgCanvas.getContext("2d") : null;
  let bgW = 0;
  let bgH = 0;
  function resizeBg() {
    if (!bgCanvas || !stage || !bgCtx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = stage.getBoundingClientRect();
    bgW = rect.width;
    bgH = rect.height;
    bgCanvas.width = Math.max(1, Math.floor(bgW * dpr));
    bgCanvas.height = Math.max(1, Math.floor(bgH * dpr));
    bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resizeBg();
  window.addEventListener("resize", resizeBg);

  // Build true 3D Polyhedral 5-Point Star Mesh (12 vertices, 20 triangular bevel faces)
  const starVerts = [];
  const outerR = 68;
  const innerR = 29;
  const apexZ = 25;
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI / 2 + (i * Math.PI) / 5;
    const r = i % 2 === 0 ? outerR : innerR;
    starVerts.push({ x: Math.cos(a) * r, y: Math.sin(a) * r, z: 0 });
  }
  const frontApexIdx = 10;
  const backApexIdx = 11;
  starVerts.push({ x: 0, y: 0, z: apexZ });
  starVerts.push({ x: 0, y: 0, z: -apexZ });

  const starFaces = [];
  for (let i = 0; i < 10; i++) {
    const next = (i + 1) % 10;
    starFaces.push([frontApexIdx, i, next]);
    starFaces.push([backApexIdx, next, i]);
  }

  // Orbiting 3D mini-stars around the centerpiece star
  const orbitStars = [];
  for (let i = 0; i < 24; i++) {
    const phi = Math.acos(1 - (2 * (i + 0.5)) / 24);
    const theta = Math.PI * (1 + Math.sqrt(5)) * i;
    const radius = 84 + (i % 3) * 14;
    orbitStars.push({
      x: Math.cos(theta) * Math.sin(phi) * radius,
      y: Math.cos(phi) * radius * 0.85,
      z: Math.sin(theta) * Math.sin(phi) * radius,
      isBright: i % 3 === 0,
      phase: i * 0.55,
    });
  }

  // Ambient twinkling field stars across the hero board
  const fieldStars = [];
  for (let i = 0; i < 36; i++) {
    fieldStars.push({
      rx: Math.random(),
      ry: Math.random(),
      r: 1.4 + Math.random() * 2.2,
      bright: i % 3 === 0,
      phase: Math.random() * Math.PI * 2,
    });
  }

  let angleY = 0.25;
  let angleX = 0.18;

  function frame(now) {
    angleY += 0.013;
    const targetAx = 0.16 + Math.sin(now * 0.0014) * 0.2 + pointerY * 0.55;
    angleX += (targetAx - angleX) * 0.07;
    const activeAy = angleY + pointerX * 0.75;

    // A) Draw Ambient 3D Twinkling Starfield on Hero Board Background
    if (bgCtx && bgW > 0 && bgH > 0) {
      bgCtx.clearRect(0, 0, bgW, bgH);
      for (const fs of fieldStars) {
        const px = fs.rx * bgW + pointerX * 14;
        const py = fs.ry * bgH + pointerY * 10;
        const tw = 0.35 + 0.55 * (0.5 + 0.5 * Math.sin(now * 0.0025 + fs.phase));
        drawMiniStar(bgCtx, px, py, fs.r, tw, fs.bright);
      }
    }

    // B) Draw Centerpiece 3D-Modeled Faceted Star + Orbiting Stars on #heroStarCanvas
    if (starCtx) {
      const cx = 110;
      const cy = 110;
      starCtx.clearRect(0, 0, 220, 220);

      // Volumetric crimson/rose glow behind the 3D Star
      const aura = starCtx.createRadialGradient(cx, cy, 8, cx, cy, 92);
      aura.addColorStop(0, "rgba(255, 77, 77, 0.48)");
      aura.addColorStop(0.5, "rgba(220, 38, 38, 0.18)");
      aura.addColorStop(1, "rgba(220, 38, 38, 0)");
      starCtx.beginPath();
      starCtx.arc(cx, cy, 92, 0, Math.PI * 2);
      starCtx.fillStyle = aura;
      starCtx.fill();

      const projectedOrbit = orbitStars.map((n) => {
        const pulse = 1 + 0.05 * Math.sin(now * 0.002 + n.phase);
        const r3 = rotate3D({ x: n.x * pulse, y: n.y * pulse, z: n.z * pulse }, angleX * 0.55, activeAy * 0.55);
        return { ...projectPoint(r3, cx, cy, 420), isBright: n.isBright };
      });

      for (const o of projectedOrbit) {
        if (o.z > 0) {
          drawMiniStar(starCtx, o.sx, o.sy, Math.max(1.5, (o.isBright ? 2.8 : 1.9) * o.scale), Math.min(0.85, o.scale * 0.8), o.isBright);
        }
      }

      const transformedVerts = starVerts.map((v) => rotate3D(v, angleX, activeAy));
      const projectedVerts = transformedVerts.map((v) => projectPoint(v, cx, cy, 380));
      const light = { x: -0.45, y: -0.6, z: 0.66 };

      const shadedFaces = [];
      for (let fIdx = 0; fIdx < starFaces.length; fIdx++) {
        const [i0, i1, i2] = starFaces[fIdx];
        const v0 = transformedVerts[i0];
        const v1 = transformedVerts[i1];
        const v2 = transformedVerts[i2];

        const ux = v1.x - v0.x, uy = v1.y - v0.y, uz = v1.z - v0.z;
        const vx = v2.x - v0.x, vy = v2.y - v0.y, vz = v2.z - v0.z;
        const nx = uy * vz - uz * vy;
        const ny = uz * vx - ux * vz;
        const nz = ux * vy - uy * vx;
        const nLen = Math.hypot(nx, ny, nz) || 1;
        const nDotL = Math.max(0.1, (nx * light.x + ny * light.y + nz * light.z) / nLen);

        const avgZ = (v0.z + v1.z + v2.z) / 3;
        shadedFaces.push({
          pts: [projectedVerts[i0], projectedVerts[i1], projectedVerts[i2]],
          avgZ,
          intensity: nDotL,
        });
      }

      shadedFaces.sort((a, b) => b.avgZ - a.avgZ);

      for (const face of shadedFaces) {
        const l = face.intensity;
        const r = Math.min(255, Math.round(160 + l * 95));
        const g = Math.min(250, Math.round(25 + l * 155 + (l > 0.68 ? 55 : 0)));
        const b = Math.min(250, Math.round(35 + l * 150 + (l > 0.68 ? 55 : 0)));

        starCtx.beginPath();
        starCtx.moveTo(face.pts[0].sx, face.pts[0].sy);
        starCtx.lineTo(face.pts[1].sx, face.pts[1].sy);
        starCtx.lineTo(face.pts[2].sx, face.pts[2].sy);
        starCtx.closePath();
        starCtx.fillStyle = `rgb(${r}, ${g}, ${b})`;
        starCtx.fill();
        starCtx.strokeStyle = `rgba(255, 235, 235, ${(0.28 + l * 0.52).toFixed(2)})`;
        starCtx.lineWidth = 1.1;
        starCtx.stroke();
      }

      for (const o of projectedOrbit) {
        if (o.z <= 0) {
          drawMiniStar(starCtx, o.sx, o.sy, Math.max(1.5, (o.isBright ? 3.0 : 2.0) * o.scale), Math.min(0.95, o.scale * 0.9), o.isBright);
        }
      }
    }

    window.requestAnimationFrame(frame);
  }

  window.requestAnimationFrame(frame);
}

/* White-Theme Clean 3D Pure-Red Blood Drops Falling into Bottom 3D Blood Storage Bottle */
function initPureRedDrops3D() {
  const canvas = document.getElementById("bloodDropCanvas");
  if (!canvas) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = 0;
  let height = 0;
  let fillLevel = 0.28;
  let targetFill = 0.28;
  const ripples = [];

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.max(1, Math.floor(width * dpr));
    canvas.height = Math.max(1, Math.floor(height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  resize();
  window.addEventListener("resize", resize);

  const drops = [];
  const dropCount = 16;
  function spawnX() {
    const startX = width > 900 ? 260 : 16;
    return startX + Math.random() * Math.max(200, width - startX - 32);
  }

  for (let i = 0; i < dropCount; i++) {
    const depth = 0.52 + Math.random() * 0.58;
    drops.push({
      x: spawnX(),
      y: 66 + Math.random() * Math.max(200, height - 180),
      depth,
      size: 5.2 * depth + Math.random() * 2.2,
      speedY: (0.48 + Math.random() * 0.36) * depth,
      swayPhase: Math.random() * Math.PI * 2,
      alpha: 0.45 + depth * 0.36,
    });
  }

  drops.sort((a, b) => a.depth - b.depth);

  function getBottleBounds() {
    const compact = width < 640;
    const bw = compact ? 58 : 74;
    const bh = compact ? 92 : 118;
    const bx = width - bw - (compact ? 14 : 26);
    const by = height - bh - (compact ? 48 : 56);
    return {
      bx,
      by,
      bw,
      bh,
      cx: bx + bw / 2,
      neckW: bw * 0.36,
      neckH: bh * 0.2,
    };
  }

  function drawStorageBottle(b, now) {
    const bodyTop = b.by + b.neckH;
    const bodyH = b.bh - b.neckH;
    const neckLeft = b.cx - b.neckW / 2;
    const neckRight = b.cx + b.neckW / 2;

    ctx.save();

    // Soft 3D pedestal shadow beneath bottle
    ctx.beginPath();
    ctx.ellipse(b.cx, b.by + b.bh + 6, b.bw * 0.46, 7, 0, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(153, 27, 27, 0.18)";
    ctx.fill();

    // Outer 3D glass bottle silhouette
    ctx.beginPath();
    ctx.moveTo(neckLeft - 3, b.by);
    ctx.lineTo(neckRight + 3, b.by);
    ctx.lineTo(neckRight, b.by + b.neckH * 0.85);
    ctx.quadraticCurveTo(b.bx + b.bw, bodyTop, b.bx + b.bw, bodyTop + 16);
    ctx.lineTo(b.bx + b.bw, b.by + b.bh - 14);
    ctx.quadraticCurveTo(b.bx + b.bw, b.by + b.bh, b.bx + b.bw - 14, b.by + b.bh);
    ctx.lineTo(b.bx + 14, b.by + b.bh);
    ctx.quadraticCurveTo(b.bx, b.by + b.bh, b.bx, b.by + b.bh - 14);
    ctx.lineTo(b.bx, bodyTop + 16);
    ctx.quadraticCurveTo(b.bx, bodyTop, neckLeft, b.by + b.neckH * 0.85);
    ctx.closePath();

    ctx.fillStyle = "rgba(255, 255, 255, 0.78)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(203, 213, 225, 0.95)";
    ctx.stroke();

    // Clip inside bottle body to draw stored pure-red blood
    ctx.save();
    ctx.clip();

    const liquidH = bodyH * fillLevel;
    const liquidTopY = b.by + b.bh - liquidH;

    ctx.beginPath();
    ctx.moveTo(b.bx, b.by + b.bh);
    ctx.lineTo(b.bx, liquidTopY);
    for (let lx = 0; lx <= b.bw; lx += 6) {
      const wave = Math.sin(lx * 0.14 + now * 0.005) * 2.2;
      ctx.lineTo(b.bx + lx, liquidTopY + wave);
    }
    ctx.lineTo(b.bx + b.bw, b.by + b.bh);
    ctx.closePath();

    const bloodGrad = ctx.createLinearGradient(b.bx, liquidTopY, b.bx + b.bw, b.by + b.bh);
    bloodGrad.addColorStop(0, "#ff2e2e");
    bloodGrad.addColorStop(0.45, "#e60012");
    bloodGrad.addColorStop(1, "#8c000b");
    ctx.fillStyle = bloodGrad;
    ctx.fill();

    // Splash ripples on liquid surface
    for (let i = ripples.length - 1; i >= 0; i--) {
      const rp = ripples[i];
      rp.r += 0.65;
      rp.alpha -= 0.03;
      if (rp.alpha <= 0) {
        ripples.splice(i, 1);
        continue;
      }
      ctx.beginPath();
      ctx.ellipse(b.cx, liquidTopY + 1, rp.r, rp.r * 0.3, 0, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(255, 220, 220, ${rp.alpha.toFixed(2)})`;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    ctx.restore();

    // 3D Glass specular shine & neck rim
    ctx.beginPath();
    ctx.roundRect(b.bx + 7, bodyTop + 14, 6, bodyH - 28, 3);
    ctx.fillStyle = "rgba(255, 255, 255, 0.55)";
    ctx.fill();

    ctx.beginPath();
    ctx.roundRect(neckLeft - 4, b.by - 2, b.neckW + 8, 5, 2.5);
    ctx.fillStyle = "#e2e8f0";
    ctx.fill();

    // Bottle Label showing live stored %
    const labelW = b.bw * 0.72;
    const labelX = b.cx - labelW / 2;
    const labelY = bodyTop + bodyH * 0.36;
    ctx.fillStyle = "rgba(255, 255, 255, 0.92)";
    ctx.strokeStyle = "rgba(220, 38, 38, 0.3)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(labelX, labelY, labelW, 24, 5);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#b91c1c";
    ctx.font = "bold 10px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(`${Math.round(fillLevel * 100)}%`, b.cx, labelY + 15.5);

    ctx.restore();
    return b.by + b.bh - (b.bh - b.neckH) * fillLevel;
  }

  function frame(now) {
    ctx.clearRect(0, 0, width, height);

    const bottle = getBottleBounds();
    fillLevel += (targetFill - fillLevel) * 0.08;
    const liquidSurfaceY = drawStorageBottle(bottle, now);

    // Drops fall from top all the way down, gently funneling into the bottom blood bottle
    for (const d of drops) {
      d.y += d.speedY;
      const sway = Math.sin(now * 0.0012 + d.swayPhase) * 0.22 * d.depth;

      // Gently guide drops into the blood bottle once past 62% viewport height
      if (d.y > height * 0.62) {
        const pull = (d.y - height * 0.62) / Math.max(120, height * 0.38);
        d.x += (bottle.cx - d.x) * Math.min(0.085, 0.015 + pull * 0.055);
      } else {
        d.x += sway;
      }

      const inBottleColumn = Math.abs(d.x - bottle.cx) < bottle.neckW * 0.75;
      const hitBottom = inBottleColumn ? d.y >= Math.min(liquidSurfaceY, bottle.by + 16) && d.y >= bottle.by + 4 : d.y >= height - 18;

      if (hitBottom) {
        if (inBottleColumn) {
          ripples.push({ r: 3, alpha: 0.9 });
          targetFill += 0.025;
          if (targetFill >= 0.94) {
            targetFill = 0.22;
          }
        }
        d.y = 62;
        d.x = spawnX();
      }

      const tilt = (bottle.cx - d.x) * 0.0005 + sway * 0.2;
      draw3DBloodDrop(ctx, d.x, d.y, d.size, tilt, d.alpha);
    }

    window.requestAnimationFrame(frame);
  }

  window.requestAnimationFrame(frame);
}

/* Glossy 3D Teardrop Blood Renderer (Shared by Falling & Tab-Jump Effects) */
function draw3DBloodDrop(ctx, x, y, size, rotation, alpha) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(rotation);
  ctx.globalAlpha = alpha;

  // Soft 3D depth drop shadow
  ctx.shadowColor = "rgba(127, 29, 29, 0.28)";
  ctx.shadowBlur = size * 0.65;
  ctx.shadowOffsetX = size * 0.14;
  ctx.shadowOffsetY = size * 0.22;

  // Classic pointed-top teardrop path
  ctx.beginPath();
  ctx.moveTo(0, -size * 1.15);
  ctx.bezierCurveTo(
    size * 0.52,
    -size * 0.38,
    size * 0.86,
    size * 0.16,
    size * 0.72,
    size * 0.58
  );
  ctx.arc(0, size * 0.55, size * 0.72, 0.06, Math.PI - 0.06, false);
  ctx.bezierCurveTo(
    -size * 0.86,
    size * 0.16,
    -size * 0.52,
    -size * 0.38,
    0,
    -size * 1.15
  );
  ctx.closePath();

  // Pure vibrant 3D glossy red blood gradient (paint-like wet sheen)
  const grad = ctx.createRadialGradient(
    -size * 0.22,
    size * 0.22,
    size * 0.08,
    0,
    size * 0.45,
    size * 1.15
  );
  grad.addColorStop(0, "#ff4d4d");
  grad.addColorStop(0.32, "#e60012");
  grad.addColorStop(0.78, "#b8000c");
  grad.addColorStop(1, "#7a0008");
  ctx.fillStyle = grad;
  ctx.fill();

  // Glossy 3D specular highlight on droplet curve
  ctx.shadowColor = "transparent";
  ctx.beginPath();
  ctx.ellipse(-size * 0.24, size * 0.34, size * 0.14, size * 0.3, -0.32, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255, 255, 255, 0.68)";
  ctx.fill();

  ctx.restore();
}

/* Interactive Tab/Button Tap: Little 3D Blood Drops Jump Upward */
function initTabBloodJump() {
  const canvas = document.getElementById("bloodSplashCanvas");
  if (!canvas) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = 0;
  let height = 0;
  const particles = [];
  let animating = false;

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.max(1, Math.floor(width * dpr));
    canvas.height = Math.max(1, Math.floor(height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  resize();
  window.addEventListener("resize", resize);

  function spawnJumpDrops(originX, originY) {
    const count = 9;
    for (let i = 0; i < count; i++) {
      const spreadAngle = -Math.PI / 2 + (Math.random() - 0.5) * 1.35;
      const speed = 3.2 + Math.random() * 3.8;
      particles.push({
        x: originX + (Math.random() - 0.5) * 26,
        y: originY + (Math.random() - 0.5) * 6,
        vx: Math.cos(spreadAngle) * speed,
        vy: Math.sin(spreadAngle) * speed,
        gravity: 0.24,
        size: 3.4 + Math.random() * 2.8,
        alpha: 0.95,
        decay: 0.022 + Math.random() * 0.012,
      });
    }
    if (!animating) {
      animating = true;
      window.requestAnimationFrame(stepSplash);
    }
  }

  function stepSplash() {
    ctx.clearRect(0, 0, width, height);
    for (let i = particles.length - 1; i >= 0; i--) {
      const p = particles[i];
      p.vy += p.gravity;
      p.x += p.vx;
      p.y += p.vy;
      p.alpha -= p.decay;

      if (p.alpha <= 0 || p.y > height + 30) {
        particles.splice(i, 1);
        continue;
      }

      const angle = Math.atan2(p.vy, p.vx) + Math.PI / 2;
      draw3DBloodDrop(ctx, p.x, p.y, p.size, angle * 0.35, Math.max(0, p.alpha));
    }

    if (particles.length > 0) {
      window.requestAnimationFrame(stepSplash);
    } else {
      animating = false;
      ctx.clearRect(0, 0, width, height);
    }
  }

  document.addEventListener("pointerdown", (e) => {
    const target = e.target.closest(".nav-link, .btn, .demo-account-btn");
    if (!target) return;
    const rect = target.getBoundingClientRect();
    const cx = e.clientX || rect.left + rect.width / 2;
    const cy = e.clientY || rect.top + rect.height / 2;
    spawnJumpDrops(cx, cy);
  });

  // Brief 200ms pause on cross-page nav tab click so jumping blood drops are visible before navigating
  document.addEventListener("click", (e) => {
    const navLink = e.target.closest("a.nav-link");
    if (!navLink) return;
    if (navLink.classList.contains("nav-section-link") && document.getElementById("sec-overview")) {
      return;
    }
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || navLink.target === "_blank") return;
    const href = navLink.getAttribute("href");
    if (!href || href.startsWith("#")) return;
    e.preventDefault();
    setTimeout(() => {
      window.location.href = href;
    }, 200);
  });
}

function showToast(message, type = "success") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 4200);
}

async function apiRequest(url, options = {}) {
  const config = {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  };
  const response = await fetch(url, config);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

function setButtonLoading(btn, loading, labelWhenDone) {
  if (!btn) return;
  if (loading) {
    btn.dataset.originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Processing...";
  } else {
    btn.disabled = false;
    btn.textContent = labelWhenDone || btn.dataset.originalText || "Submit";
  }
}

/* Login helper for saved website accounts */
function fillDemoLogin(identifier, password) {
  const idInput = document.getElementById("identifier") || document.getElementById("email");
  const pwInput = document.getElementById("password");
  if (idInput && pwInput) {
    idInput.value = identifier;
    pwInput.value = password;
    showToast(`Filled saved credentials for ${identifier}. Click Sign In to continue.`, "success");
  }
}

/* Compatibility Lookup */
async function lookupCompatibility(bloodGroup, containerId) {
  const container = document.getElementById(containerId);
  if (!container || !bloodGroup) return;
  container.innerHTML = `<span class="muted small-text">Checking compatibility...</span>`;

  try {
    const data = await apiRequest(`/api/compatibility/${encodeURIComponent(bloodGroup)}`);
    container.innerHTML = data.compatible_options
      .map(
        (opt) => `
          <div class="compat-item ${opt.exact_match ? "exact" : ""}">
            <div class="row-between">
              <strong>${opt.blood_group}</strong>
              <span class="status-pill status-${String(opt.status).toLowerCase()}">${opt.status}</span>
            </div>
            <div class="small-text muted mt-1">${opt.units_available} unit(s)</div>
          </div>
        `
      )
      .join("");
  } catch (err) {
    container.innerHTML = `<span class="muted small-text">${err.message}</span>`;
  }
}

/* Admin Inventory Modal & Update */
function openInventoryModal(bloodGroup, units, threshold, center) {
  const modal = document.getElementById("inventoryModal");
  if (!modal) return;
  document.getElementById("invModalTitle").textContent = `Update ${bloodGroup} Inventory`;
  document.getElementById("editBg").value = bloodGroup;
  document.getElementById("editUnits").value = units;
  document.getElementById("editThreshold").value = threshold;
  document.getElementById("editCenter").value = center;
  modal.classList.remove("hidden");
}

function closeInventoryModal() {
  const modal = document.getElementById("inventoryModal");
  if (modal) modal.classList.add("hidden");
}

async function submitInventoryUpdate(event) {
  event.preventDefault();
  const form = event.target;
  const submitBtn = form.querySelector('button[type="submit"]');
  const bg = document.getElementById("editBg").value;
  const payload = {
    units_available: Number(document.getElementById("editUnits").value),
    min_threshold: Number(document.getElementById("editThreshold").value),
    storage_center: document.getElementById("editCenter").value,
  };

  setButtonLoading(submitBtn, true);
  try {
    const res = await apiRequest(`/api/inventory/${encodeURIComponent(bg)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    showToast(res.message, "success");
    closeInventoryModal();
    setTimeout(() => window.location.reload(), 500);
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(submitBtn, false);
  }
}

/* Blood Requests CRUD */
async function submitBloodRequest(event) {
  event.preventDefault();
  const form = event.target;
  const submitBtn = form.querySelector('button[type="submit"]');

  const payload = {
    hospital_name: document.getElementById("reqHospital").value.trim(),
    blood_group: document.getElementById("reqBloodGroup").value,
    units_requested: Number(document.getElementById("reqUnits").value),
    urgency: document.getElementById("reqUrgency").value,
    notes: document.getElementById("reqNotes").value.trim(),
  };

  setButtonLoading(submitBtn, true);
  try {
    const res = await apiRequest("/api/requests", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const extra = res.notification ? ` (SNS alert ${res.notification.sns_message_id})` : "";
    showToast(`${res.message}${extra}`, "success");
    setTimeout(() => window.location.reload(), 650);
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(submitBtn, false);
  }
}

async function updateRequestStatus(requestId, action) {
  try {
    const res = await apiRequest(`/api/requests/${encodeURIComponent(requestId)}`, {
      method: "PATCH",
      body: JSON.stringify({ action }),
    });
    showToast(res.message, "success");
    setTimeout(() => window.location.reload(), 550);
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function deleteRequest(requestId) {
  if (!window.confirm(`Delete request ${requestId}?`)) return;
  try {
    const res = await apiRequest(`/api/requests/${encodeURIComponent(requestId)}`, {
      method: "DELETE",
    });
    showToast(res.message, "success");
    setTimeout(() => window.location.reload(), 450);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function filterTable(tableId, statusId, urgencyId, searchId) {
  const table = document.getElementById(tableId);
  if (!table) return;
  const statusVal = document.getElementById(statusId)?.value || "";
  const urgencyVal = document.getElementById(urgencyId)?.value || "";
  const query = (document.getElementById(searchId)?.value || "").trim().toLowerCase();
  const rows = table.querySelectorAll("tbody tr");
  rows.forEach((row) => {
    const matchStatus = !statusVal || row.dataset.status === statusVal;
    const matchUrgency = !urgencyVal || row.dataset.urgency === urgencyVal;
    const matchQuery = !query || (row.dataset.search || row.textContent || "").toLowerCase().includes(query);
    row.style.display = matchStatus && matchUrgency && matchQuery ? "" : "none";
  });
}

/* Donor Availability & Appointments */
async function toggleDonorAvailability(btn) {
  const currentlyAvailable = btn.dataset.available === "true";
  const nextState = !currentlyAvailable;
  setButtonLoading(btn, true);

  try {
    const res = await apiRequest("/api/donors/availability", {
      method: "PATCH",
      body: JSON.stringify({ is_available: nextState }),
    });
    btn.dataset.available = String(nextState);
    btn.className = `btn ${nextState ? "btn-success" : "btn-outline"}`;
    setButtonLoading(btn, false, nextState ? "Available to Donate" : "Marked Unavailable");
    showToast(res.message, "success");
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(btn, false);
  }
}

async function submitDonation(event) {
  event.preventDefault();
  const form = event.target;
  const submitBtn = form.querySelector('button[type="submit"]');

  const payload = {
    blood_group: document.getElementById("donBloodGroup").value,
    scheduled_date: document.getElementById("donDate").value,
    center_name: document.getElementById("donCenter").value,
    units: Number(document.getElementById("donUnits").value),
    notes: document.getElementById("donNotes").value.trim(),
  };

  setButtonLoading(submitBtn, true);
  try {
    const res = await apiRequest("/api/donations", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast(res.message, "success");
    setTimeout(() => window.location.reload(), 600);
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(submitBtn, false);
  }
}

async function updateDonationStatus(donationId, action) {
  try {
    const res = await apiRequest(`/api/donations/${encodeURIComponent(donationId)}`, {
      method: "PATCH",
      body: JSON.stringify({ action }),
    });
    showToast(res.message, "success");
    setTimeout(() => window.location.reload(), 550);
  } catch (err) {
    showToast(err.message, "error");
  }
}

function filterDonorDirectory() {
  const bg = document.getElementById("filterDonorBg")?.value || "";
  const query = (document.getElementById("searchDonorInput")?.value || "").trim().toLowerCase();
  const rows = document.querySelectorAll("#donorDirectoryTable tbody tr");
  rows.forEach((row) => {
    const matchBg = !bg || row.dataset.bg === bg;
    const matchQuery = !query || (row.dataset.search || row.textContent || "").toLowerCase().includes(query);
    row.style.display = matchBg && matchQuery ? "" : "none";
  });
}

/* Admin SNS Broadcast */
async function submitBroadcast(event) {
  event.preventDefault();
  const form = event.target;
  const submitBtn = form.querySelector('button[type="submit"]');
  const payload = {
    blood_group: document.getElementById("alertBloodGroup").value,
    subject: document.getElementById("alertSubject").value.trim(),
    message: document.getElementById("alertMessage").value.trim(),
  };

  setButtonLoading(submitBtn, true);
  try {
    const res = await apiRequest("/api/notifications/broadcast", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast(`${res.message} (${res.notification.sns_message_id})`, "success");
    setTimeout(() => window.location.reload(), 650);
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(submitBtn, false);
  }
}

/* Password Visibility Toggle */
function togglePasswordVisibility(inputId, btn) {
  const input = document.getElementById(inputId);
  if (!input) return;
  const showing = input.type === "text";
  input.type = showing ? "password" : "text";
  if (btn) btn.textContent = showing ? "Show" : "Hide";
}

/* Profile Update Modal */
function openProfileModal() {
  const modal = document.getElementById("profileModal");
  if (modal) modal.classList.remove("hidden");
}

function closeProfileModal() {
  const modal = document.getElementById("profileModal");
  if (modal) modal.classList.add("hidden");
}

async function submitProfileUpdate(event) {
  event.preventDefault();
  const form = event.target;
  const submitBtn = form.querySelector('button[type="submit"]');
  const payload = {
    full_name: document.getElementById("profName").value.trim(),
    phone: document.getElementById("profPhone").value.trim(),
    city: document.getElementById("profCity").value.trim(),
    blood_group: document.getElementById("profBg").value,
  };

  setButtonLoading(submitBtn, true);
  try {
    const res = await apiRequest("/api/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    showToast(res.message, "success");
    closeProfileModal();
    setTimeout(() => window.location.reload(), 550);
  } catch (err) {
    showToast(err.message, "error");
    setButtonLoading(submitBtn, false);
  }
}
