/* Page behavior. Python wrote every number, sentence and position. This file shows, moves and draws them.
   It never calculates a financial figure and never builds HTML from text. Each block below belongs to one figure. */
(() => {
  "use strict";
  const all = (selector, root = document) => [...root.querySelectorAll(selector)];
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const SWING = "cubic-bezier(.45, .05, .25, 1)"; // slow start, slow end, so the eye can follow
  const OUT = "cubic-bezier(.22, 1, .36, 1)";
  const run = (element, frames, ms, options) => (calm.matches ? Promise.resolve()
    : element.animate(frames, { duration: ms, easing: SWING, fill: "backwards", ...options }).finished.catch(() => {}));
  const press = (buttons, chosen) => buttons.forEach((b) => b.setAttribute("aria-pressed", String(b === chosen)));
  const once = (element, act) => new IntersectionObserver((seen, watch) => {
    if (seen.some((s) => s.isIntersecting)) { watch.disconnect(); act(); }
  }, { rootMargin: "0px 0px -20% 0px" }).observe(element);
  const make = (tag, name, text) => { const e = document.createElement(tag); e.className = name; e.textContent = text; return e; };
  /* A rate in two inks: the older version on the left, the newer one on the right. */
  const twoInks = (text, older, newer) => {
    const e = make("span", `mixed${older === "a" ? "" : ` from-${older}`}${newer === "b" ? "" : ` to-${newer}`}`, text);
    e.dataset.t = text;
    return e;
  };

  /* SEC pages open beside this one, so nobody loses their place. */
  all('a[href^="https://"]').forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });

  /* The circles are drawn in the page, each one part of its figure. This only draws them again, the way a pen would. */
  const circle = (root, ms) => Promise.all(all(".ring:not(.off) path", root).map((path) => run(path,
    [{ strokeDasharray: "1 1", strokeDashoffset: 1 }, { strokeDasharray: "1 1", strokeDashoffset: 0 }], ms)));

  /* Opening. Two statements, two circles, and the numbers travel down to where they are divided. */
  all("[data-open]").forEach((open) => {
    const stage = open.querySelector(".stage");
    const rings = all("[data-ring]", stage);
    const picks = all("[data-pick]", open);
    const lines = all("[data-calc]", stage);
    const box = (element) => {
      const a = stage.getBoundingClientRect(); const words = document.createRange();
      words.selectNodeContents(element.firstChild); // the digits alone, without the circle around them
      const b = words.getBoundingClientRect();
      return { x: b.left - a.left, y: b.top - a.top, h: b.height };
    };
    const fly = async (from, to) => {
      const a = box(from); const b = box(to);
      const copy = make("span", `flying ${to.className}`, to.textContent);
      copy.style.fontSize = getComputedStyle(to).fontSize;
      stage.append(copy);
      to.style.visibility = "hidden";
      const small = a.h / b.h;
      await run(copy, [{ transform: `translate(${a.x}px, ${a.y}px) scale(${small})`, transformOrigin: "0 0" }, { transform: `translate(${b.x}px, ${b.y}px)`, transformOrigin: "0 0" }], 700);
      to.style.visibility = "";
      copy.remove();
    };
    let turn = 0;
    const show = async (name, moving = true) => {
      const mine = ++turn;
      all(".flying", stage).forEach((e) => e.remove());
      picks.forEach((p) => p.setAttribute("aria-pressed", String(p.dataset.pick === name)));
      rings.forEach((ring) => ring.classList.toggle("off", !ring.dataset.ring.split(" ").includes(name)));
      lines.forEach((l) => { l.hidden = l.dataset.calc !== name; all("*", l).forEach((e) => { e.style.visibility = ""; }); });
      if (calm.matches || !moving) return;
      const line = lines.find((l) => !l.hidden);
      const slots = all("[data-slot]", line);
      const after = [line.querySelector(".mixed, b"), line.querySelector("small")];
      [...slots, ...after].forEach((e) => { e.style.visibility = "hidden"; });
      await circle(stage, 420);
      if (mine !== turn) return;
      const from = rings.filter((ring) => !ring.classList.contains("off"));
      await Promise.all(slots.map((slot, i) => fly(from[i], slot)));
      if (mine !== turn) return;
      after.forEach((e) => { e.style.visibility = ""; });
      run(after[0], [{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], 240);
    };
    picks.forEach((p) => p.addEventListener("click", () => show(p.dataset.pick)));
    show("latest", false);
    document.fonts.ready.then(() => circle(stage, 620));
  });

  /* The window. A frame three years wide slides over nine years. What leaves it stays on file. */
  all("[data-window]").forEach((win) => {
    const steps = JSON.parse(win.dataset.window);
    const part = win.closest("section");
    const [say, back, next, range, frame] = [".say", "[data-back]", "[data-next]", "input", ".win-frame"].map((s) => part.querySelector(s));
    const [printed, held, rates] = ["print", "held", "rate"].map((name) => all(`.win-${name} > i`, win));
    let at = 0;
    const show = (to, moving = true) => {
      const step = steps[to]; const was = steps[at]; const ahead = to > at;
      const go = (element, frames, ms, delay) => { if (moving) run(element, frames, ms, { delay }); };
      range.value = String(to);
      range.setAttribute("aria-valuetext", `10-K filed ${step.filed}`);
      frame.style.transform = `translateX(${(step.first * 100) / 3}%)`;
      frame.firstElementChild.textContent = `10-K filed ${step.filed}`;
      win.classList.toggle("late", step.first > 3);
      printed.forEach((cell, i) => {
        const fresh = step.printed[i] !== was.printed[i];
        cell.textContent = step.printed[i];
        if (fresh && step.printed[i]) go(cell, [{ opacity: 0 }, { opacity: 1 }], 260, 200);
      });
      held.forEach((cell, i) => {
        const now = step.held[i]; const before = was.held[i];
        cell.className = now ? `ink-${now.ink}` : "";
        cell.textContent = now ? now.val : "";
        if (!ahead || !now || (before && before.val === now.val)) return;
        go(cell, [{ opacity: 0, transform: "translateY(-30px)" }, { opacity: 1, transform: "none" }], 420, 260 + 70 * (i - step.first));
        if (before && moving && !calm.matches) {
          const gone = make("s", `ink-${before.ink}`, before.val);
          cell.append(gone);
          gone.animate([{ opacity: 1 }, { opacity: 1, offset: 0.35 }, { opacity: 0, transform: "translateY(16px)" }], { duration: 700, easing: OUT }).finished.then(() => gone.remove(), () => gone.remove());
        }
      });
      rates.forEach((cell, i) => {
        const now = step.growth[i]; const before = was.growth[i];
        cell.replaceChildren(!now ? "" : now.older === now.newer ? now.rate : twoInks(now.rate, now.older, now.newer));
        if (now && now.rate !== before?.rate) go(cell, [{ opacity: 0 }, { opacity: 1 }], 300, 560);
      });
      if (win.scrollWidth > win.clientWidth) { // on a phone the table is wider than the screen, so it follows the frame
        const column = (win.scrollWidth - 40) / steps[0].printed.length;
        win.scrollTo({ left: Math.max(0, column * (step.first - 1)), behavior: moving && !calm.matches ? "smooth" : "instant" });
      }
      say.textContent = step.say;
      back.disabled = to === 0;
      next.textContent = to === steps.length - 1 ? "Start again" : "Next report";
      at = to;
    };
    range.addEventListener("input", () => show(Number(range.value)));
    ["pointerdown", "pointerup", "pointercancel"].forEach((name) => range.addEventListener(name, () => win.classList.toggle("held", name === "pointerdown")));
    back.addEventListener("click", () => show(at - 1));
    next.addEventListener("click", () => show((at + 1) % steps.length));
    show(0, false);
  });

  /* Dots. Each one knows where it is and where it is going, and all of them read one clock. */
  const dots = (canvas) => {
    const pen = canvas.getContext("2d");
    let items = []; let frame = 0;
    const size = () => {
      const { width, height } = canvas.getBoundingClientRect();
      const ratio = Math.min(devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      pen.setTransform(ratio, 0, 0, ratio, 0, 0);
      return { width, height };
    };
    const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
    const paint = (t) => {
      pen.clearRect(0, 0, canvas.width, canvas.height);
      const k = ease(t);
      const mix = (a, b) => a + (b - a) * k;
      for (const { from, to } of items) {
        const alpha = mix(from.a, to.a);
        if (alpha < 0.01) continue;
        const x = mix(from.x, to.x); const y = mix(from.y, to.y); const r = mix(from.r, to.r);
        const look = t < 0.5 ? from.look : to.look;
        pen.globalAlpha = alpha;
        pen.beginPath();
        if (look.ring) {
          pen.strokeStyle = look.ring; pen.lineWidth = 1.2; pen.arc(x, y, Math.max(r - 0.6, 0.3), 0, 7); pen.stroke();
        } else {
          pen.fillStyle = look.fill; pen.arc(x, y, r, 0, 7); pen.fill();
          if (look.half) { pen.fillStyle = look.half; pen.beginPath(); pen.arc(x, y, r, -Math.PI / 2, Math.PI / 2); pen.fill(); }
        }
      }
      pen.globalAlpha = 1;
    };
    const go = (list, ms) => new Promise((done) => {
      cancelAnimationFrame(frame);
      items = list;
      if (calm.matches || !ms) { paint(1); done(); return; }
      const start = performance.now();
      const tick = (now) => {
        const t = Math.min(1, Math.max(0, (now - start) / ms));
        paint(t);
        if (t < 1) frame = requestAnimationFrame(tick); else done();
      };
      frame = requestAnimationFrame(tick);
    });
    return { size, go };
  };

  /* How the errors were found: seven looks at the same dots, one press apart. */
  all("[data-field]").forEach((field) => {
    const canvas = field.querySelector("canvas");
    const buttons = all("[data-step]", field);
    const [say, next, axis, tip] = [".say", "[data-next]", ".field-axis", ".tip"].map((s) => field.querySelector(s));
    const [REPORTS, ASIDE, RATES] = field.dataset.n.split(" ").map(Number);
    const held = JSON.parse(field.dataset.held);
    const more = JSON.parse(field.dataset.more);
    const engine = dots(canvas);
    const ink = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const LOOK = { plain: { fill: "#7f95c9" }, aside: { ring: "#8a94a6" }, pale: { fill: "#d3dbea" }, dark: { fill: ink("--ink") },
      small: { fill: "#98a2b3" }, wrong: { fill: ink("--a"), half: ink("--b") }, newer: { fill: ink("--b") }, older: { fill: ink("--a") } };
    /* A shuffle with a fixed seed, so the same dots stand out on every visit. */
    const shuffled = (n) => {
      let seed = 20261226;
      const next = () => { seed = (Math.imul(seed ^ (seed >>> 15), 1 | seed) + 0x6D2B79F5) | 0; return ((seed ^ (seed >>> 14)) >>> 0) / 4294967296; };
      return [...Array(n).keys()].map((i) => [next(), i]).sort((a, b) => a[0] - b[0]).map(([, i]) => i);
    };
    const aside = new Set(shuffled(REPORTS).slice(0, ASIDE));
    const heldAt = new Map(shuffled(RATES).slice(0, held.length).map((slot, i) => [slot, i]));
    let view = engine.size(); let step = 0; let spots = [];

    const grid = (n, { x, y, w, h }, fill = 0.36, widest = 99) => {
      const across = Math.max(1, Math.ceil(Math.sqrt((n * w) / h)));
      const gap = Math.min(w / across, h / Math.ceil(n / across), widest);
      return (i) => ({ x: x + gap * ((i % across) + 0.5), y: y + gap * (Math.floor(i / across) + 0.5), r: gap * fill });
    };
    /* Errors under a point sit in a tray on the left. The rest stack up over an axis, a dot wide at a time. */
    const tray = () => (view.width < 560 ? 74 : 132);
    const scale = (points) => tray() + 24 + (points / 80) * (view.width - tray() - 116);
    const stack = (rows, r) => {
      const high = {}; const base = view.height - 32 - r; const gap = 2 * r + 2;
      const small = rows.filter((row) => row[4] < 1).length;
      const across = Math.max(1, Math.floor(tray() / gap)); let n = 0;
      return rows.map((row) => {
        if (row[4] < 1) { const i = n++; return { x: r + (i % across) * gap, y: base - (Math.ceil(small / across) - 1 - Math.floor(i / across)) * gap, r }; }
        const x = Math.round(scale(row[4]) / gap) * gap;
        high[x] = (high[x] || 0) + 1;
        return { x, y: base - (high[x] - 1) * gap, r };
      });
    };
    const point = (spot, look, a = 1) => ({ ...spot, look, a });
    const layouts = () => {
      const { width: w, height: h } = view;
      const r = w < 560 ? 4.4 : Math.min(11, w / 90);
      const both = [...held.map((d) => [...d, "main"]), ...more.map((d) => [...d, "more"])].sort((a, b) => a[4] - b[4]);
      const alone = [...held].sort((a, b) => a[4] - b[4]);
      const spread = stack(both, r); const single = stack(alone, r);
      const split = w * 0.76;
      return { r, reports: grid(REPORTS, { x: 0, y: 0, w, h }), kept: grid(REPORTS - ASIDE, { x: 0, y: 0, w: split - 24, h }),
        tray: grid(ASIDE, { x: split, y: 0, w: w - split, h }), rates: grid(RATES, { x: 0, y: 0, w, h }),
        /* One column per error: this year in the newer report, then this year and the year before in the older one. */
        checks: (i) => ({ x: (w / 50) * ((i % 50) + 0.5), y: h / 2 + (Math.floor(i / 50) - 1) * Math.min(46, h / 5) - 14, r: Math.min(8, w / 125) }),
        where: new Map(both.map((d, i) => [d[5] + d[6], spread[i]])), single: new Map(alone.map((d, i) => [d[5], single[i]])),
        wrong: held.filter((d) => d[4] >= 1) };
    };
    /* What every dot looks like at a step. The first two steps are about reports, the rest about growth rates. */
    const scene = (s) => {
      const l = layouts();
      if (s < 2) {
        let good = 0; let bad = 0;
        return [...Array(REPORTS).keys()].map((i) => (s === 0 ? point(l.reports(i), LOOK.plain)
          : aside.has(i) ? point(l.tray(bad++), LOOK.aside) : point(l.kept(good++), LOOK.plain)));
      }
      const list = [...Array(RATES).keys()].map((i) => {
        const h = heldAt.has(i) ? held[heldAt.get(i)] : null;
        const home = l.rates(i);
        if (s === 2) return point(home, LOOK.plain);
        if (s === 3) return h ? point({ ...home, r: home.r * 1.6 }, LOOK.dark) : point(home, LOOK.pale);
        if (!h) return point({ ...home, y: home.y + 10 }, LOOK.pale, 0);
        const look = h[4] >= 1 ? LOOK.wrong : LOOK.small;
        if (s === 4) return point(l.single.get(h[5]), look);
        if (s === 5) return point(l.where.get(`${h[5]}main`), look);
        const n = l.wrong.indexOf(h);
        return n < 0 ? point(l.where.get(`${h[5]}main`), LOOK.small, 0) : point(l.checks(n), LOOK.newer);
      });
      more.forEach((d) => {
        const spot = l.where.get(`${d[5]}more`);
        list.push(s === 5 ? point(spot, { ring: LOOK.wrong.half }) : point({ ...spot, y: view.height + 12 }, { ring: LOOK.wrong.half }, 0));
      });
      for (let i = l.wrong.length; i < 150; i++) list.push(s === 6 ? point(l.checks(i), LOOK.older) : point({ ...l.checks(i % l.wrong.length), r: 1 }, LOOK.older, 0));
      return list;
    };
    const label = () => {
      const l = layouts();
      axis.hidden = step !== 4 && step !== 5;
      all("span", axis).forEach((t) => { t.style.left = `${t.dataset.t === "tray" ? tray() / 2 - 4 : scale(Number(t.dataset.t))}px`; });
      spots = step === 4 ? held.map((d) => ({ d, at: l.single.get(d[5]) }))
        : step === 5 ? [...held.map((d) => ({ d, at: l.where.get(`${d[5]}main`) })), ...more.map((d) => ({ d, at: l.where.get(`${d[5]}more`) }))] : [];
    };
    const show = async (to, ms = 1000) => {
      const same = (step < 2) === (to < 2);
      const before = scene(step); const after = scene(to);
      step = to;
      press(buttons, buttons[to]);
      const strip = buttons[to].closest("ol");
      strip.scrollTo({ left: buttons[to].parentElement.offsetLeft - 20, behavior: calm.matches ? "instant" : "smooth" });
      say.textContent = buttons[to].nextElementSibling.textContent;
      next.textContent = to === buttons.length - 1 ? "Start again" : "Next step";
      tip.hidden = true; axis.hidden = true; spots = [];
      if (same) {
        await engine.go(after.map((d, i) => ({ from: before[i] || d, to: d })), ms);
      } else { // reports and growth rates are different things, so one set leaves before the other arrives
        await engine.go(before.map((d) => ({ from: d, to: { ...d, a: 0 } })), ms * 0.3);
        if (step !== to) return;
        await engine.go(after.map((d) => ({ from: { ...d, a: 0 }, to: d })), ms * 0.45);
      }
      if (step === to) label();
    };
    new ResizeObserver(() => { view = engine.size(); engine.go(scene(step).map((d) => ({ from: d, to: d })), 0); label(); }).observe(canvas);
    say.textContent = buttons[0].nextElementSibling.textContent;
    buttons.forEach((b, i) => b.addEventListener("click", () => { if (i !== step) show(i); }));
    next.addEventListener("click", () => show((step + 1) % buttons.length));

    const point_at = (event) => {
      const a = canvas.getBoundingClientRect();
      const x = event.clientX - a.left; const y = event.clientY - a.top;
      const best = spots.map((s) => [(s.at.x - x) ** 2 + (s.at.y - y) ** 2, s]).sort((p, q) => p[0] - q[0])[0];
      const hit = best && best[0] < 18 ** 2 ? best[1] : null;
      tip.hidden = !hit;
      if (!hit) return;
      tip.replaceChildren(make("b", "", `${hit.d[0]}, ${hit.d[1]}`), `${hit.d[2]} in the report, ${hit.d[3]} from the latest figures`);
      const half = tip.offsetWidth / 2;
      tip.style.transform = `translate(${Math.min(Math.max(hit.at.x - half, 0), view.width - 2 * half)}px, ${Math.max(hit.at.y - tip.offsetHeight - 14, 0)}px)`;
    };
    canvas.addEventListener("pointermove", point_at);
    canvas.addEventListener("pointerdown", point_at);
    canvas.addEventListener("pointerleave", () => { tip.hidden = true; });
  });

  /* Fifty errors. Slide along the chart and the two reports below follow. */
  all("[data-fifty]").forEach((box) => {
    const items = all(".plot li", box);
    const buttons = items.map((item) => item.firstElementChild);
    const cards = all(".card", box);
    const chips = all("[data-show]", box);
    const plot = box.querySelector(".plot ul");
    const live = () => items.map((item, i) => i).filter((i) => !items[i].classList.contains("off"));
    let at = 0;
    const show = (i, ms = 300) => {
      if (i === at) return;
      cards[at].hidden = true; cards[i].hidden = false; at = i;
      press(buttons, buttons[i]);
      circle(cards[i], ms);
    };
    const nearest = (event) => {
      const r = plot.getBoundingClientRect();
      const i = ((event.clientX - r.left) / r.width) * items.length - 0.5;
      show(live().reduce((best, j) => (Math.abs(j - i) < Math.abs(best - i) ? j : best)));
    };
    plot.addEventListener("pointermove", (event) => { if (event.pointerType === "mouse" || event.buttons) nearest(event); });
    plot.addEventListener("pointerdown", nearest);
    buttons.forEach((button, i) => {
      button.addEventListener("focus", () => { if (button.matches(":focus-visible")) show(i); });
      button.addEventListener("click", () => show(i));
      button.addEventListener("keydown", (event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        const list = live();
        buttons[list[(list.indexOf(i) + step + list.length) % list.length]].focus();
      });
      button.tabIndex = i ? -1 : 0;
    });
    const keep = { all: () => true, flip: (d) => "flip" in d, other: (d) => "other" in d, finance: (d) => d.group === "finance", health: (d) => d.group === "health" };
    chips.forEach((chip) => chip.addEventListener("click", () => {
      press(chips, chip);
      items.forEach((item) => item.classList.toggle("off", !keep[chip.dataset.show](item.dataset)));
      const list = live();
      buttons.forEach((b, i) => { b.tabIndex = i === list[0] ? 0 : -1; });
      if (!list.includes(at)) show(list[0]);
    }));
    /* On arrival each wrong rate starts on the printed one and slides to where the latest figures put it. */
    once(plot, () => {
      const high = plot.clientHeight;
      const y = (element, name) => (parseFloat(element.getAttribute(name)) / 100) * high;
      items.forEach((item, i) => {
        const [line, dot] = [item.querySelector("line"), item.querySelector(".dot")];
        const home = y(line, "y1"); const options = { delay: i * 16 };
        run(dot, [{ transform: `translateY(${home - y(dot.parentElement, "y")}px)` }, { transform: "none" }], 620, options);
        line.style.transformOrigin = `50% ${home}px`;
        run(line, [{ transform: "scaleY(0)" }, { transform: "none" }], 620, options);
      });
      circle(cards[at], 700);
    });
  });

  /* The warning that comes first: three quarters against nine months. */
  all("[data-switch]").forEach((box) => {
    const tabs = all("[data-tab]", box);
    const panels = all("[data-panel]", box);
    const build = (panel) => {
      all(".block", panel).forEach((q, i) => { q.style.transformBox = "fill-box"; q.style.transformOrigin = "0 50%"; run(q, [{ transform: "scaleX(0)" }, { transform: "none" }], 260, { delay: i * 200 }); });
      all(".bars text", panel).forEach((t, i) => run(t, [{ opacity: 0 }, { opacity: 1 }], 200, { delay: 180 + i * 200 }));
      const nine = panel.querySelector(".nine");
      nine.style.transformBox = "fill-box"; nine.style.transformOrigin = "0 50%";
      run(nine, [{ transform: "scaleX(0)" }, { transform: "none" }], 420, { delay: 620 });
      [panel.querySelector(".over"), panel.querySelector(".bars-gap")].forEach((e) => run(e, [{ opacity: 0 }, { opacity: 1 }], 260, { delay: 1040 }));
    };
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      press(tabs, tab);
      panels.forEach((panel) => { panel.hidden = panel.dataset.panel !== tab.dataset.tab; });
      build(panels.find((panel) => !panel.hidden));
    }));
    once(panels[0], () => build(panels.find((panel) => !panel.hidden)));
    const record = box.querySelector(".record");
    const tip = make("p", "tip", "");
    tip.hidden = true;
    record.parentElement.append(tip);
    const point = (event) => {
      const cell = event.target.closest("[data-tip]");
      tip.hidden = !cell;
      if (!cell) return;
      const [name, text] = cell.dataset.tip.split("|");
      tip.replaceChildren(make("b", "", name), text);
      const x = cell.offsetLeft + cell.offsetWidth / 2 - tip.offsetWidth / 2;
      tip.style.transform = `translate(${Math.max(0, Math.min(x, record.offsetWidth - tip.offsetWidth))}px, ${cell.offsetTop - tip.offsetHeight - 8}px)`;
    };
    record.addEventListener("pointerover", point);
    record.addEventListener("pointerdown", point);
    record.addEventListener("pointerleave", () => { tip.hidden = true; });
  });

  /* Six numbers: publish or hold. */
  all("[data-judge]").forEach((desk) => {
    const cards = all("article.q", desk);
    const done = cards.at(-1);
    const questions = cards.slice(0, -1);
    const ticks = all("[data-go]", desk);
    const tally = desk.querySelector(".tally");
    const marks = questions.map(() => null);
    const show = (index, focus) => {
      cards.forEach((card, i) => { card.hidden = i !== index; });
      ticks.forEach((tick, i) => (i === index ? tick.setAttribute("aria-current", "true") : tick.removeAttribute("aria-current")));
      if (focus) cards[index].querySelector("button:not(:disabled), a")?.focus({ preventScroll: true });
      run(cards[index], [{ opacity: 0 }, { opacity: 1 }], 220);
    };
    const symbol = (name) => {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      svg.setAttribute("class", "i"); svg.setAttribute("aria-hidden", "true");
      use.setAttribute("href", `#i-${name}`);
      svg.append(use);
      return svg;
    };
    const answer = (index, picked) => {
      const card = questions[index];
      const right = card.dataset.answer === picked;
      marks[index] = right;
      all("[data-pick]", card).forEach((b) => { b.disabled = true; b.setAttribute("aria-pressed", String(b.dataset.pick === picked)); });
      card.classList.add("told");
      if (card.dataset.answer === "hold") card.querySelector(".q-num").classList.add("mixed");
      const end = card.querySelector(".q-end");
      end.inert = false;
      run(end.querySelector(".q-call"), [{ opacity: 0 }, { opacity: 1 }], 300, { delay: 160 });
      setTimeout(() => circle(end, 620), calm.matches ? 0 : 380);
      ticks[index].replaceChildren(symbol(right ? "yes" : "no"));
      ticks[index].classList.add(right ? "right" : "wrong");
      const score = marks.filter(Boolean).length;
      const seen = marks.filter((m) => m !== null).length;
      tally.textContent = `${score} of ${seen} right`;
      done.querySelector("[data-score]").textContent = String(score);
      const next = card.querySelector("[data-next]");
      next.textContent = seen === questions.length ? "See the result" : "Next number";
      next.focus({ preventScroll: true });
    };
    questions.forEach((card, index) => {
      all("[data-pick]", card).forEach((b) => b.addEventListener("click", () => answer(index, b.dataset.pick)));
      card.querySelector("[data-next]").addEventListener("click", () => {
        const open = marks.indexOf(null);
        show(open < 0 ? questions.length : open, true);
      });
    });
    ticks.forEach((tick, index) => tick.addEventListener("click", () => show(index)));
    done.querySelector("[data-again]").addEventListener("click", () => {
      questions.forEach((card, index) => {
        marks[index] = null;
        all("[data-pick]", card).forEach((b) => { b.disabled = false; b.removeAttribute("aria-pressed"); });
        card.classList.remove("told");
        card.querySelector(".q-num").classList.remove("mixed");
        card.querySelector(".q-end").inert = true;
        ticks[index].replaceChildren(String(index + 1));
        ticks[index].classList.remove("right", "wrong");
      });
      tally.textContent = "";
      show(0, true);
    });
    show(0);
  });

  /* An AI answer under test: the circle goes to the cell the amount came from, if there is one. */
  all("[data-answers]").forEach((box) => {
    const tabs = all("[data-tab]", box);
    const panels = all("[data-panel]", box);
    const body = box.querySelector(".ans-body");
    const rings = all("[data-ring]", box);
    const pick = (tab) => {
      press(tabs, tab);
      panels.forEach((panel) => { panel.hidden = panel.dataset.panel !== tab.dataset.tab; });
      rings.forEach((ring) => ring.classList.toggle("off", ring.dataset.ring !== tab.dataset.hit));
      circle(box, 460);
      const panel = panels.find((p) => !p.hidden);
      /* The checks run in order and stop at the first one that fails. */
      all(".lights .pass .lamp, .lights .fail .lamp", panel).forEach((lamp, i) => run(lamp, [{ transform: "scale(.5)", opacity: 0 }, { transform: "none", opacity: 1 }], 260, { delay: 120 + i * 180, easing: OUT }));
    };
    tabs.forEach((tab) => tab.addEventListener("click", () => pick(tab)));
    once(body, () => pick(tabs[0]));
  });

  /* The gate: every answer of a round is a dot, and a press shows what it said. */
  all("[data-gate]").forEach((gate) => {
    const tabs = all("[data-tab]", gate);
    const rounds = all("[data-panel]", gate);
    const read = (round, dot) => {
      const card = round.querySelector(".gate-card");
      press(all(".dots button", round), dot);
      const { kind, quote, why, rule } = JSON.parse(dot.dataset.say);
      card.replaceChildren(make("h3", "", kind[0].toUpperCase() + kind.slice(1)), make("q", "", quote), make("p", "", why), make("p", "", rule));
    };
    rounds.forEach((round) => {
      all(".dots button", round).forEach((dot) => {
        dot.addEventListener("click", () => read(round, dot));
        dot.addEventListener("pointerenter", (event) => { if (event.pointerType === "mouse") read(round, dot); });
      });
      const first = round.querySelector(".dots button");
      if (first) read(round, first);
    });
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      press(tabs, tab);
      rounds.forEach((round) => { round.hidden = round.dataset.panel !== tab.dataset.tab; });
      const shown = rounds.find((round) => !round.hidden);
      all(".dots button", shown).forEach((dot, i) => run(dot, [{ opacity: 0, transform: "translateY(-14px)" }, { opacity: 1, transform: "none" }], 300, { delay: i * 9, easing: OUT }));
    }));
  });

  /* Point at a figure in a company's table and see which reports it came from. Python wrote the row numbers. */
  const VERDICT = { broken: "Two versions of the company.", minor: "Two versions, less than a point apart.", ok: "A report prints this rate." };
  all("[data-trace]").forEach((table) => {
    const note = table.closest("[data-traced]").querySelector(".trace");
    const rest = note.textContent;
    const rows = table.tBodies[0].rows;
    const day = (cell) => cell.parentElement.cells[0].textContent.trim();
    const figure = (cell) => make("b", [...cell.classList].find((c) => c.startsWith("ink-")), cell.textContent);
    let picked = null;
    const show = (cell) => {
      if (cell === picked) return;
      picked = cell;
      all(".src", table).forEach((c) => c.classList.remove("src"));
      table.classList.toggle("tracing", Boolean(cell));
      if (!cell) { note.textContent = rest; return; }
      const [row, rowBefore = row] = cell.dataset.src.split(" ");
      const now = rows[row].cells[cell.cellIndex];
      now.classList.add("src");
      if (!cell.dataset.state) {
        note.replaceChildren(figure(now), ` is from the report filed ${day(now)}, the last one to print this year.`);
        return;
      }
      const before = rows[rowBefore].cells[cell.cellIndex - 1];
      before.classList.add("src");
      note.replaceChildren(...(row === rowBefore
        ? [figure(now), " ÷ ", figure(before), `, both in the report filed ${day(now)}. `]
        : [figure(now), ` filed ${day(now)} ÷ `, figure(before), ` filed ${day(before)}. `]), VERDICT[cell.dataset.state]);
    };
    const under = (node) => (node && table.contains(node) ? node.closest("[data-src]") : null);
    const held = () => under(document.activeElement);
    all("[data-src]", table).forEach((cell) => { cell.tabIndex = 0; });
    table.addEventListener("pointerover", (event) => { if (event.pointerType === "mouse") show(under(event.target) || held()); });
    table.addEventListener("pointerleave", () => show(held()));
    table.addEventListener("focusin", () => show(held()));
    table.addEventListener("focusout", (event) => show(under(event.relatedTarget)));
    table.addEventListener("click", (event) => { if (under(event.target)) show(under(event.target)); });
  });

  /* On a narrow screen a wide table opens with the year that went wrong in view, or else at its newest years. */
  const settle = () => all(".scroll:has(.stairs)").forEach((box) => {
    const wrong = all(".rates:not(.quiet) [data-state=broken]", box).pop() || all(".rates:not(.quiet) [data-state=minor]", box).pop();
    box.scrollLeft = wrong ? wrong.offsetLeft + wrong.offsetWidth * 1.5 - box.clientWidth : box.scrollWidth;
  });
  settle();

  /* Company lookup. Links and :target do the work. This adds search, filters and arrow keys. */
  all("[data-look]").forEach((look) => {
    const field = look.querySelector("input");
    const list = look.querySelector("#found-list");
    const items = all("li", list);
    const chips = all("[data-kind]", look.querySelector(".kinds"));
    const none = look.querySelector(".none");
    const link = (item) => item.firstElementChild;
    const start = items.find((item) => link(item).hasAttribute("aria-current"));
    const shown = () => [...list.children].filter((item) => !item.hidden);
    const filter = () => {
      const words = field.value.trim().toLowerCase();
      const kind = chips.find((c) => c.getAttribute("aria-pressed") === "true")?.dataset.kind;
      items.forEach((item) => { item.hidden = !(item.dataset.find.includes(words) && (!kind || item.dataset.kind === kind)); });
      const exact = items.find((item) => link(item).hash.toLowerCase() === `#${words}`); // an exact ticker goes on top
      items.forEach((item) => list.append(item));
      if (exact) list.prepend(exact);
      none.hidden = shown().length > 0;
      list.scrollTop = 0;
    };
    /* The address decides which company is marked, so Back and Forward move the mark too. */
    const mark = () => {
      const now = items.find((item) => link(item).hash === decodeURIComponent(location.hash)) || start;
      items.forEach((item) => (item === now ? link(item).setAttribute("aria-current", "true") : link(item).removeAttribute("aria-current")));
      if (now.offsetTop < list.scrollTop || now.offsetTop > list.scrollTop + list.clientHeight - 40) list.scrollTop = now.offsetTop - 120;
      settle();
    };
    const open = (item) => {
      const top = scrollY;
      location.hash = link(item).hash;
      scrollTo({ top, behavior: "instant" });
    };
    field.addEventListener("input", filter);
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && shown().length) open(shown()[0]);
      if (event.key === "ArrowDown" && shown().length) { event.preventDefault(); link(shown()[0]).focus(); }
    });
    list.addEventListener("keydown", (event) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      const seen = shown();
      const at = seen.findIndex((item) => link(item) === document.activeElement);
      if (!step || at < 0) return;
      event.preventDefault();
      if (at + step < 0) field.focus(); else link(seen[Math.min(at + step, seen.length - 1)]).focus();
    });
    list.addEventListener("click", (event) => {
      const item = event.target.closest("li");
      if (!item || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      open(item);
    });
    chips.forEach((chip) => chip.addEventListener("click", () => {
      press(chips, chip.getAttribute("aria-pressed") === "true" ? null : chip);
      filter();
    }));
    addEventListener("hashchange", mark);
    mark();
    if (location.hash) requestAnimationFrame(() => scrollTo({ top: 0, behavior: "instant" }));
  });
})();
