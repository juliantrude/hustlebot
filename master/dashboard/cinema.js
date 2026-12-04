"use strict";
// Cinema view (/cinema): the always-on display. No controls, pure black for OLED. The energy core on the left
// feeds one beam per hustle; each beam bends into its hustle's lane and runs on as that lane: the last hour of
// sessions pulses inside it like a waveform, and it ends in the hustle's graph, where sparks hit the increments that
// are running right now. Only active hustles are shown; one without a share right now (waiting, done) is a ghost
// lane without a beam. The rings carry the thresholds as marks: the 5h stop and the weekly target.
// With several subscriptions (ADR 0017) the core is their pool: each subscription gets a small gauge of its own under
// it, its 5h window inside, its week outside; with one, the core's rings are that subscription's.

(() => {
  const NEON = { haiku: "#00f0ff", sonnet: "#ffb300", opus: "#b46bff", fable: "#ff3dbd" };
  const STATE = { done: "#3fd6b4", running: "#3fa9ff", open: "#3a4654", blocked: "#ff3355" };
  const FONT = "system-ui, sans-serif";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const canvas = document.getElementById("scene");
  const ctx = canvas.getContext("2d");
  let state = null;
  const sparks = [];
  const shown = new Map(); // hustle id -> smoothed thickness, so lanes swell and fade instead of jumping
  const room = new Map(); // hustle id -> smoothed half height of the waveform, so the text beside it glides
  let last = performance.now();

  async function poll() {
    try {
      const res = await fetch("/api/state");
      // an unattended display must not keep a stale picture for good once the login is gone
      if (res.status === 401) return void (location.href = "/login?next=%2Fcinema");
      state = await res.json();
    } catch (_) {
      // master away: keep the last picture
    }
  }
  poll();
  setInterval(poll, 1000);

  // cut text with an ellipsis so it ends before maxW in the current font
  const fit = (text, maxW) => {
    if (ctx.measureText(text).width <= maxW) return text;
    let lo = 0, hi = text.length;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (ctx.measureText(text.slice(0, mid) + "…").width <= maxW) lo = mid;
      else hi = mid - 1;
    }
    return text.slice(0, lo).trimEnd() + "…";
  };

  // break text into at most `lines` lines of maxW; what does not fit ends the last line with an ellipsis
  const wrap = (text, maxW, lines) => {
    const out = [];
    let rest = text.split(/\s+/);
    while (rest.length && out.length < lines - 1) {
      let k = 1;
      while (k < rest.length && ctx.measureText(rest.slice(0, k + 1).join(" ")).width <= maxW) k++;
      if (ctx.measureText(rest.slice(0, k).join(" ")).width > maxW) break; // one word too long: let fit cut it
      out.push(rest.slice(0, k).join(" "));
      rest = rest.slice(k);
    }
    if (rest.length) out.push(fit(rest.join(" "), maxW));
    return out;
  };

  const rgba = (hex, a) => {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  };

  // --- graph layout: layers by longest path, rows by the mean of the predecessors -----------------------------
  function layoutGraph(incs) {
    const after = Object.fromEntries(incs.map((i) => [i.id, i.after]));
    const layer = {};
    const L = (n) => layer[n] ?? (layer[n] = after[n].length ? 1 + Math.max(...after[n].map(L)) : 0);
    incs.forEach((i) => L(i.id));
    const byLayer = [];
    for (const i of incs) (byLayer[layer[i.id]] ??= []).push(i.id);
    const y = {};
    byLayer.forEach((ns) => {
      const want = Object.fromEntries(ns.map((n, k) => [n, after[n].length ? after[n].reduce((s, a) => s + y[a], 0) / after[n].length : k - (ns.length - 1) / 2]));
      ns.sort((a, b) => want[a] - want[b] || a.localeCompare(b));
      const placed = [];
      ns.forEach((n, k) => placed.push(k ? Math.max(want[n], placed[k - 1] + 1) : want[n]));
      const shift = ns.reduce((s, n) => s + want[n], 0) / ns.length - placed.reduce((s, v) => s + v, 0) / ns.length;
      ns.forEach((n, k) => (y[n] = placed[k] + shift));
    });
    const ys = Object.values(y);
    return { layer, y, layers: byLayer.length, minY: Math.min(...ys), maxY: Math.max(...ys) };
  }

  // --- scene geometry ------------------------------------------------------------------------------------------
  function geometry(W, H) {
    const core = { x: W * 0.11, y: H * 0.5, r: Math.min(W, H) * 0.085 };
    const hustles = state.hustles.filter((c) => c.active).sort((a, b) => (b.share - a.share) || b.weight - a.weight);
    const n = hustles.length;
    const top = H * 0.12, bottom = H * 0.92;
    const gap = (bottom - top) / Math.max(1, n);
    const perPoint = (H * 0.05) / Math.max(1, state.total_points);
    const laneX = W * 0.28, dagX = W * (n <= 1 ? 0.58 : n === 2 ? 0.62 : 0.66), endX = W * 0.95;
    // trunk at the core: beams stacked in lane order
    const lanes = hustles.map((c, i) => {
      const target = c.share > 0 ? Math.min(gap * 0.15, c.share * perPoint) : c.status === "blocked" ? 1.5 : 0;
      const prev = shown.get(c.id) ?? target;
      const thick = prev + (target - prev) * 0.06; // ease towards the new share
      shown.set(c.id, thick);
      // labels scale with the lane, but not past what three lanes would give: one or two active hustles would shout
      return { hustle: c, y: top + gap * (i + 0.5), thick, gap, type: Math.min(gap, (bottom - top) / 3) };
    });
    const trunk = lanes.reduce((s, l) => s + l.thick, 0);
    let y0 = core.y - trunk / 2;
    for (const l of lanes) {
      l.y0 = y0 + l.thick / 2;
      y0 += l.thick;
    }
    return { core, lanes, laneX, dagX, endX };
  }

  // centre line of a beam: bezier from the core into the lane, then straight on
  function beamPoint(g, l, t) {
    const split = 0.45; // share of t spent in the bend
    if (t < split) {
      const u = t / split, v = 1 - u, mx = (g.core.x + g.laneX) / 2;
      return {
        x: v * v * v * g.core.x + 3 * v * v * u * mx + 3 * v * u * u * mx + u * u * u * g.laneX,
        y: v * v * v * l.y0 + 3 * v * v * u * l.y0 + 3 * v * u * u * l.y + u * u * u * l.y,
      };
    }
    const u = (t - split) / (1 - split);
    return { x: g.laneX + (g.dagX - g.laneX) * u, y: l.y };
  }

  function beamShape(g, l, half) {
    const mx = (g.core.x + g.laneX) / 2;
    ctx.beginPath();
    ctx.moveTo(g.core.x, l.y0 - half);
    ctx.bezierCurveTo(mx, l.y0 - half, mx, l.y - half, g.laneX, l.y - half);
    ctx.lineTo(g.dagX, l.y - half);
    ctx.lineTo(g.dagX, l.y + half);
    ctx.lineTo(g.laneX, l.y + half);
    ctx.bezierCurveTo(mx, l.y + half, mx, l.y0 + half, g.core.x, l.y0 + half);
    ctx.closePath();
  }

  // --- drawing -------------------------------------------------------------------------------------------------
  function drawLane(g, l, now) {
    const c = l.hustle, t = now / 1000;
    const live = l.thick > 0.5;
    const half = Math.max(0.75, l.thick / 2);
    if (live && c.share > 0) {
      const burn = Math.min(1, c.points_in_use / c.share);
      const grad = ctx.createLinearGradient(g.core.x, 0, g.dagX, 0);
      grad.addColorStop(0, "rgba(63,169,255,0)");
      grad.addColorStop(0.12, `rgba(63,169,255,${0.35 + 0.2 * burn})`);
      grad.addColorStop(0.5, `rgba(63,169,255,${0.12 + 0.18 * burn})`);
      grad.addColorStop(0.88, `rgba(120,80,255,${0.08 + 0.15 * burn})`);
      grad.addColorStop(1, "rgba(120,80,255,0)");
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      for (const [k, a] of [[1, 0.35], [0.55, 0.45], [0.18, 0.8]]) {
        beamShape(g, l, Math.max(0.6, half * k));
        ctx.fillStyle = grad;
        ctx.globalAlpha = a;
        ctx.fill();
      }
      ctx.restore();
    } else if (live) {
      // active but blocked: a flickering red thread
      beamShape(g, l, 0.75);
      ctx.fillStyle = rgba(STATE.blocked, reduced || Math.random() > 0.1 ? 0.6 : 0.1);
      ctx.fill();
    } else {
      // no share right now: ghost lane, no connection to the core
      ctx.strokeStyle = "rgba(120,140,170,0.12)";
      ctx.setLineDash([2, 6]);
      ctx.beginPath();
      ctx.moveTo(g.laneX, l.y);
      ctx.lineTo(g.dagX, l.y);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // waveform: the last hour inside the lane, oldest at the bend, newest at the graph
    const hist = c.history || [];
    const span = g.dagX - g.laneX - 12;
    const colW = span / 60;
    const ptH = Math.min(l.gap * 0.3, Math.max(48, l.thick * 3)) / Math.max(1, state.total_points);
    const barW = Math.max(1.5, colW * 0.45);
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    hist.forEach((col, i) => {
      const age = hist.length - 1 - i;
      const x = g.dagX - 12 - (age + 1) * colW + (colW - barW) / 2;
      const a = Math.max(0.03, 0.75 * Math.pow(1 - age / 60, 2));
      const total = col.reduce((s, s2) => s + s2.points, 0);
      let off = -(total * ptH) / 2;
      for (const s of col) {
        const h = Math.max(barW, s.points * ptH - 2);
        ctx.fillStyle = rgba(NEON[s.model], a);
        ctx.beginPath();
        ctx.roundRect(x, l.y + off + 1, barW, h, barW / 2);
        ctx.fill();
        off += s.points * ptH;
      }
    });
    ctx.restore();

    // title above the lane, clear of the beam and of the tallest column of the last hour
    const peak = Math.max(0, ...hist.map((col) => col.reduce((s, s2) => s + s2.points, 0))) * ptH / 2;
    const wave = (room.get(c.id) ?? peak) + (peak - (room.get(c.id) ?? peak)) * 0.04;
    room.set(c.id, wave);
    const clear = Math.max(half, 2, wave) + Math.max(14, l.type * 0.08);
    const titleSize = Math.round(l.type * 0.13), projSize = Math.round(l.type * 0.08);
    const textW = g.dagX - g.laneX - 40; // the graph starts at dagX: text must end before it
    ctx.fillStyle = "#eaf4ff";
    ctx.font = `600 ${titleSize}px ${FONT}`;
    const lines = wrap(c.title, textW, 2);
    const above = l.y - clear;
    lines.forEach((line, k) => ctx.fillText(line, g.laneX, above - (lines.length - 1 - k) * titleSize * 1.15));
    ctx.fillStyle = "rgba(160,190,220,0.6)";
    ctx.font = `600 ${projSize}px ${FONT}`;
    ctx.letterSpacing = "3px";
    ctx.fillText(fit(c.project.toUpperCase(), textW), g.laneX, above - (lines.length - 1) * titleSize * 1.15 - titleSize - projSize * 0.6);
    ctx.letterSpacing = "0px";
    // progress as a thin line under nothing but light
    const pw = Math.min(260, (g.dagX - g.laneX) * 0.4);
    ctx.fillStyle = "rgba(255,255,255,0.08)";
    const below = l.y + clear;
    ctx.fillRect(g.laneX, below, pw, 2);
    ctx.save();
    ctx.shadowColor = STATE.done;
    ctx.shadowBlur = 8;
    ctx.fillStyle = STATE.done;
    ctx.fillRect(g.laneX, below, (pw * c.done) / c.total, 2);
    ctx.restore();
    ctx.fillStyle = "rgba(160,190,220,0.6)";
    ctx.font = `${Math.round(l.type * 0.09)}px ${FONT}`;
    ctx.fillText(`${c.done}/${c.total}  ·  ${c.status}`, g.laneX + pw + 12, below + 4);

    drawGraph(g, l, now);
  }

  function drawGraph(g, l, now) {
    const c = l.hustle, t = now / 1000;
    const lay = layoutGraph(c.increments);
    const x0 = g.dagX + 18, x1 = g.endX;
    const colW = lay.layers > 1 ? (x1 - x0) / (lay.layers - 1) : 0;
    const rowH = Math.min(l.gap * 0.18, lay.maxY > lay.minY ? (l.gap * 0.7) / (lay.maxY - lay.minY) : 0);
    const mid = (lay.maxY + lay.minY) / 2;
    const pos = {};
    for (const i of c.increments) pos[i.id] = { x: x0 + lay.layer[i.id] * colW, y: l.y + (lay.y[i.id] - mid) * rowH };
    l.nodes = pos;
    // a running node swells to 1.5 r: keep neighbours in a column or a row from melting into one blob
    const r = Math.max(3, Math.min(l.gap * 0.035, colW ? colW * 0.3 : Infinity, rowH ? rowH * 0.3 : Infinity));
    // the lane flows on into the roots of the graph
    if (c.share > 0) {
      for (const i of c.increments.filter((i) => !i.after.length)) {
        const grad = ctx.createLinearGradient(g.dagX - 40, 0, pos[i.id].x, 0);
        grad.addColorStop(0, "rgba(120,80,255,0)");
        grad.addColorStop(1, "rgba(120,120,255,0.5)");
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(g.dagX - 40, l.y);
        ctx.bezierCurveTo(g.dagX - 10, l.y, pos[i.id].x - 20, pos[i.id].y, pos[i.id].x, pos[i.id].y);
        ctx.stroke();
      }
    }
    const edge = { done: rgba(STATE.done, 0.3), open: "rgba(90,107,128,0.22)", blocked: rgba(STATE.blocked, 0.5) };
    for (const i of c.increments) for (const a of i.after) {
      const p = pos[a], q = pos[i.id], bend = Math.max(colW * 0.5, (q.x - p.x) * 0.5);
      ctx.strokeStyle = i.state === "running" ? rgba(NEON[i.model], 0.6) : edge[i.state];
      ctx.lineWidth = i.state === "running" ? 1.6 : 1.2;
      ctx.beginPath();
      ctx.moveTo(p.x, p.y);
      ctx.bezierCurveTo(p.x + bend, p.y, q.x - bend, q.y, q.x, q.y);
      ctx.stroke();
    }
    for (const i of c.increments) {
      const p = pos[i.id];
      ctx.save();
      if (i.state === "open") {
        ctx.strokeStyle = "rgba(120,140,170,0.45)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r * 0.6, 0, Math.PI * 2);
        ctx.stroke();
      } else if (i.state === "running") {
        const beat = reduced ? 0.5 : 0.5 + 0.5 * Math.sin(t * Math.PI * 2 * { haiku: 1.1, sonnet: 0.7, opus: 0.45, fable: 0.3 }[i.model]);
        const rr = r * (1.25 + 0.3 * beat);
        // a halo ring breathing around the node, then the node itself
        ctx.strokeStyle = rgba(NEON[i.model], 0.25 + 0.25 * beat);
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr + r * (0.5 + 0.4 * beat), 0, Math.PI * 2);
        ctx.stroke();
        ctx.shadowColor = NEON[i.model];
        ctx.shadowBlur = 18 + 16 * beat;
        ctx.fillStyle = NEON[i.model];
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
        ctx.fill();
      } else {
        const color = STATE[i.state], flicker = i.state === "blocked" && !reduced && Math.random() < 0.1;
        ctx.shadowColor = color;
        ctx.shadowBlur = i.state === "blocked" ? 8 : 3;
        ctx.fillStyle = rgba(color, flicker ? 0.15 : i.state === "done" ? 0.55 : 0.9);
        ctx.beginPath();
        ctx.arc(p.x, p.y, r * 0.6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
    ctx.globalAlpha = 1;
  }

  function drawCore(g, now) {
    const { x, y, r: R } = g.core, t = now / 1000;
    const used = state.points_in_use;
    const glow = 0.25 + 0.75 * Math.min(1, state.total_points / 40);
    const beat = reduced ? 0 : Math.sin(t * Math.PI * 2 * (0.35 + used / 28));
    const r = R * (1 + 0.04 * beat);
    const halo = ctx.createRadialGradient(x, y, r * 0.3, x, y, r * 3.2);
    halo.addColorStop(0, `rgba(63,169,255,${0.55 * glow})`);
    halo.addColorStop(0.35, `rgba(70,90,255,${0.18 * glow})`);
    halo.addColorStop(1, "rgba(40,0,120,0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(x, y, r * 3.2, 0, Math.PI * 2);
    ctx.fill();
    const orb = ctx.createRadialGradient(x - r * 0.3, y - r * 0.35, r * 0.05, x, y, r);
    orb.addColorStop(0, `rgba(255,255,255,${0.6 + 0.4 * glow})`);
    orb.addColorStop(0.3, `rgba(120,220,255,${0.4 + 0.6 * glow})`);
    orb.addColorStop(0.75, `rgba(40,80,255,${0.4 + 0.5 * glow})`);
    orb.addColorStop(1, "rgba(30,10,120,0.3)");
    ctx.fillStyle = orb;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
    if (!reduced) {
      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      for (let i = 0; i < 7; i++) {
        ctx.strokeStyle = `rgba(150,230,255,${0.06 + 0.1 * glow})`;
        ctx.lineWidth = 1.3;
        ctx.beginPath();
        ctx.ellipse(x, y, r * (0.5 + 0.07 * i), r * (0.15 + 0.05 * i), t * (0.25 + i * 0.11) + i, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.restore();
    }
    const ring = (rad, pct, color, w) => {
      ctx.lineCap = "round";
      ctx.lineWidth = w;
      ctx.strokeStyle = "rgba(255,255,255,0.06)";
      ctx.beginPath();
      ctx.arc(x, y, rad, 0, Math.PI * 2);
      ctx.stroke();
      ctx.save();
      ctx.shadowColor = color;
      ctx.shadowBlur = 16;
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.arc(x, y, rad, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * Math.min(100, pct)) / 100);
      ctx.stroke();
      ctx.restore();
    };
    const hot = (p, base) => (p >= 90 ? STATE.blocked : p >= 75 ? "#ffb300" : base);
    // threshold marks: a short bar across the ring at the value
    const mark = (cx, cy, rad, pct, color, len, w) => {
      const a = -Math.PI / 2 + (Math.PI * 2 * Math.min(100, pct)) / 100;
      ctx.save();
      ctx.shadowColor = color;
      ctx.shadowBlur = 10;
      ctx.strokeStyle = color;
      ctx.lineWidth = w;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * (rad - len), cy + Math.sin(a) * (rad - len));
      ctx.lineTo(cx + Math.cos(a) * (rad + len), cy + Math.sin(a) * (rad + len));
      ctx.stroke();
      ctx.restore();
    };
    const subs = state.subscriptions || [];
    ctx.textAlign = "center";
    if (subs.length === 1) {
      const sub = subs[0];
      ring(R * 1.18, sub.usage.session.percent, hot(sub.usage.session.percent, "#00d0ff"), 4);
      ring(R * 1.34, sub.usage.week.percent, hot(sub.usage.week.percent, "#b46bff"), 2.5);
      mark(x, y, R * 1.18, sub.thresholds.session, STATE.blocked, R * 0.07, 2.5);
      mark(x, y, R * 1.34, sub.thresholds.week, "#e0c8ff", R * 0.06, 2.5);
      ctx.fillStyle = "#ffffff";
      ctx.save();
      ctx.shadowColor = "#3fa9ff";
      ctx.shadowBlur = 18;
      ctx.font = `700 ${Math.round(R * 0.55)}px ${FONT}`;
      ctx.fillText(`${Math.round(sub.usage.session.percent)}%`, x, y + R * 0.12);
      ctx.restore();
      ctx.font = `600 ${Math.round(R * 0.13)}px ${FONT}`;
      ctx.letterSpacing = "3px";
      ctx.fillStyle = "rgba(200,230,255,0.8)";
      ctx.fillText("5H SESSION", x, y + R * 0.38);
      ctx.letterSpacing = "0px";
      ctx.fillStyle = "rgba(180,107,255,0.9)";
      ctx.font = `${Math.round(R * 0.14)}px ${FONT}`;
      ctx.fillText(`week ${Math.round(sub.usage.week.percent)}%`, x, y + R * 0.58);
    } else {
      ctx.fillStyle = "#ffffff";
      ctx.save();
      ctx.shadowColor = "#3fa9ff";
      ctx.shadowBlur = 18;
      ctx.font = `700 ${Math.round(R * 0.5)}px ${FONT}`;
      ctx.fillText(`${state.points_in_use}`, x, y + R * 0.12);
      ctx.restore();
      ctx.font = `600 ${Math.round(R * 0.13)}px ${FONT}`;
      ctx.letterSpacing = "3px";
      ctx.fillStyle = "rgba(200,230,255,0.8)";
      ctx.fillText(subs.length ? "POINTS" : "NO SUBSCRIPTION", x, y + R * 0.38);
      ctx.letterSpacing = "0px";
      // a gauge per subscription, in a row under the core
      const gr = R * 0.32, gap = gr * 3.1, gy = y + R * 2.25;
      subs.forEach((sub, i) => {
        const gx = x + (i - (subs.length - 1) / 2) * gap;
        const out = sub.state === "signed_out" || sub.state === "removing";
        const arc = (rad, pct, color, w) => {
          ctx.lineCap = "round";
          ctx.lineWidth = w;
          ctx.strokeStyle = "rgba(255,255,255,0.07)";
          ctx.beginPath();
          ctx.arc(gx, gy, rad, 0, Math.PI * 2);
          ctx.stroke();
          ctx.save();
          ctx.shadowColor = color;
          ctx.shadowBlur = 10;
          ctx.strokeStyle = color;
          ctx.beginPath();
          ctx.arc(gx, gy, rad, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * Math.min(100, pct)) / 100);
          ctx.stroke();
          ctx.restore();
        };
        ctx.globalAlpha = out ? 0.35 : 1;
        arc(gr, sub.usage.session.percent, hot(sub.usage.session.percent, "#00d0ff"), 3);
        arc(gr * 1.25, sub.usage.week.percent, hot(sub.usage.week.percent, "#b46bff"), 2);
        mark(gx, gy, gr, sub.thresholds.session, STATE.blocked, gr * 0.12, 2);
        ctx.fillStyle = "#ffffff";
        ctx.font = `700 ${Math.round(gr * 0.55)}px ${FONT}`;
        ctx.fillText(`${Math.round(sub.usage.session.percent)}%`, gx, gy + gr * 0.2);
        ctx.fillStyle = out ? STATE.blocked : "rgba(160,190,220,0.75)";
        ctx.font = `${Math.round(gr * 0.38)}px ${FONT}`;
        ctx.fillText(out ? `${sub.name} · signed out` : `${sub.name} · ${sub.points_in_use}/${sub.points}`, gx, gy + gr * 1.75);
        ctx.globalAlpha = 1;
      });
    }
    ctx.font = `${Math.round(R * 0.14)}px ${FONT}`;
    ctx.fillStyle = "rgba(160,190,220,0.6)";
    if (subs.length <= 1) ctx.fillText(`${state.points_in_use} / ${state.total_points} points burning`, x, y + R * 1.7);
    ctx.textAlign = "left";
  }

  function drawSparks(g, dt) {
    const byId = new Map(g.lanes.map((l) => [l.hustle.id, l]));
    if (!reduced) {
      for (const l of g.lanes) {
        if (!(l.hustle.share > 0)) continue;
        for (const s of l.hustle.sessions) {
          if (Math.random() < dt * s.points * 1.8) {
            sparks.push({ hustle: l.hustle.id, model: s.model, target: s.increment, t: 0, v: 0.22 + Math.random() * 0.12, off: (Math.random() - 0.5) * 0.8 });
          }
        }
      }
    }
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      const l = byId.get(s.hustle);
      s.t += s.v * dt;
      const node = l && l.nodes && l.nodes[s.target];
      if (!l || !node || s.t >= 1.25) {
        sparks.splice(i, 1);
        continue;
      }
      let p;
      if (s.t <= 1) {
        p = beamPoint(g, l, s.t);
        p.y += s.off * l.thick * 0.5 * Math.min(1, s.t * 4);
      } else {
        const u = (s.t - 1) / 0.25, a = beamPoint(g, l, 1);
        p = { x: a.x + (node.x - a.x) * u, y: a.y + s.off * l.thick * 0.5 * (1 - u) + (node.y - a.y) * u };
      }
      const g2 = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, 7);
      g2.addColorStop(0, "#ffffff");
      g2.addColorStop(0.3, NEON[s.model]);
      g2.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g2;
      ctx.globalAlpha = Math.min(1, s.t * 6);
      ctx.fillRect(p.x - 7, p.y - 7, 14, 14);
    }
    ctx.restore();
  }

  function frame(now) {
    requestAnimationFrame(frame);
    if (!state) return;
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    const dpr = window.devicePixelRatio || 1;
    const W = innerWidth, H = innerHeight;
    if (canvas.width !== Math.round(W * dpr)) {
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, W, H);
    // OLED: drift the whole scene a few pixels over minutes so nothing burns in
    const t = now / 1000;
    ctx.translate(Math.sin(t / 290) * 6, Math.cos(t / 370) * 5);
    const g = geometry(W, H);
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (const l of g.lanes) if (l.hustle.share > 0) drawLaneBeamOnly(g, l);
    ctx.restore();
    for (const l of g.lanes) drawLane(g, l, now);
    drawSparks(g, dt);
    drawCore(g, now);
    ctx.font = `600 12px ${FONT}`;
    ctx.letterSpacing = "4px";
    ctx.fillStyle = "rgba(120,140,170,0.45)";
    ctx.fillText("HUSTLEBOT", 28, 34);
    ctx.letterSpacing = "0px";
  }

  // soft outer glow under every live beam
  function drawLaneBeamOnly(g, l) {
    ctx.save();
    ctx.shadowColor = "#3fa9ff";
    ctx.shadowBlur = 30;
    beamShape(g, l, Math.max(1, l.thick / 2));
    ctx.fillStyle = "rgba(63,169,255,0.06)";
    ctx.fill();
    ctx.restore();
  }

  requestAnimationFrame(frame);
})();
