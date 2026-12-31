import page from "../../styles/tiles/home.module.css";

/**
 * Everything that moves on the home page: the tiles of people, the word that changes, and the parts that follow the
 * scroll. It only sets inline styles and adds classes that React does not manage here, so React's own updates leave it alone.
 * Returns a function that stops all of it.
 */
export function startHomeMotion(
  root: HTMLElement,
  on: { onQuestionsShown: () => void; onChatShown: () => void },
): () => void {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const all = <T extends HTMLElement = HTMLElement>(name: string) => [...root.querySelectorAll<T>(`[data-m="${name}"]`)];
  const one = (name: string) => all(name)[0];
  const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const ease = (t: number) => 1 - Math.pow(1 - t, 3);
  const seg = (p: number, a: number, b: number) => ease(clamp((p - a) / (b - a)));
  const pick = <T>(a: readonly T[]): T => a[Math.floor(Math.random() * a.length)];

  // everything to undo on leaving the page
  const off = new AbortController();
  const listen = { signal: off.signal };
  const timers = new Set<number>();
  const later = (fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      timers.delete(id);
      fn();
    }, ms);
    timers.add(id);
  };
  const loops: number[] = [];
  const every = (fn: () => void, ms: number) => loops.push(window.setInterval(fn, ms));

  /* the word in the heading */
  const words = ["Z-score", "subjects", "district", "future"];
  const rot = one("rot");
  let word = 0;
  every(() => {
    word = (word + 1) % words.length;
    if (reduce) {
      rot.textContent = words[word];
      return;
    }
    rot.style.transform = "translateY(-135%)";
    later(() => {
      rot.style.transition = "none";
      rot.textContent = words[word];
      rot.style.transform = "translateY(135%)";
      void rot.offsetWidth;
      rot.style.transition = "";
      rot.style.transform = "translateY(0)";
    }, 480);
  }, 2400);

  /* people in the tiles: they arrive in a random order */
  const mosaic = one("mosaic");
  const cells = all("cell");
  const turn = cells.map((_, i) => i).sort(() => Math.random() - 0.5);
  cells.forEach((cell, i) => {
    const wait = reduce ? 0 : turn[i] * 110;
    cell.classList.remove(page.out);
    (cell.firstElementChild as HTMLElement).style.transitionDelay = `${wait}ms`;
    cell.style.setProperty("--d", `${wait + 160}ms`);
    if (cell.tagName !== "BUTTON") return;
    cell.addEventListener(
      "click",
      () => {
        const show = !cell.classList.contains(page.on);
        cells.forEach((x) => x.classList.remove(page.on));
        cell.classList.toggle(page.on, show);
      },
      listen,
    );
  });
  later(() => mosaic.classList.add(page.in), 150);
  // then two at a time change places; one that is pointed at, tapped or focused stays
  if (!reduce) {
    later(() => {
      let last: HTMLElement[] = [];
      cells.forEach((cell) => {
        (cell.firstElementChild as HTMLElement).style.transitionDelay = "0ms";
        cell.style.setProperty("--d", "130ms");
      });
      every(() => {
        const box = mosaic.getBoundingClientRect();
        if (document.hidden || box.bottom < 80 || box.top > innerHeight) return;
        const free = cells.filter((x) => !last.includes(x) && !x.matches(`.${page.on},:hover,:focus-visible`));
        if (free.length < 2) return;
        const a = pick(free);
        const b = pick(free.filter((x) => x !== a));
        last = [a, b];
        a.classList.add(page.out);
        b.classList.add(page.out);
        later(() => {
          [a.style.order, b.style.order] = [b.style.order, a.style.order];
        }, 430);
        later(() => a.classList.remove(page.out), 470);
        later(() => b.classList.remove(page.out), 640);
      }, 2000);
    }, 2600);
  }

  /* the handbook hunt: where each card sits, [column, row] on wide and on narrow screens */
  const PLACES = [
    [[0, 0], [0, 0]],
    [[2, 0], [1, 0]],
    [[1, 1], [0, 1]],
    [[3, 1], [1, 1]],
    [[0, 2], [0, 2]],
    [[2, 2], [1, 2]],
  ];
  const grid = one("hgrid");
  const hunts = all("hc");
  const gaps = all("gcell");
  const notes = all("ht");
  let toMiddle: [number, number][] = hunts.map(() => [0, 0]);
  const layoutHunt = () => {
    const narrow = innerWidth <= 900;
    const cols = narrow ? 2 : 5;
    gaps.forEach((g, i) => {
      g.style.display = i < cols * 3 ? "" : "none";
      g.style.gridColumn = String((i % cols) + 1);
      g.style.gridRow = String(Math.floor(i / cols) + 1);
      g.classList.toggle(page.c0, i % cols === 0);
      g.classList.toggle(page.r0, i < cols);
    });
    hunts.forEach((el, i) => {
      const [col, row] = PLACES[i][narrow ? 1 : 0];
      el.style.gridColumn = String(col + 1);
      el.style.gridRow = String(row + 1);
      el.style.transform = "none";
    });
    notes.forEach((el, k) => {
      el.style.display = narrow ? "none" : "";
      el.style.gridArea = narrow ? "" : `${k + 2}/5`;
    });
    grid.style.setProperty("--S", `${Math.min(560, grid.clientWidth, grid.clientHeight * (narrow ? 0.8 : 1))}px`);
    const g = grid.getBoundingClientRect();
    toMiddle = hunts.map((el) => {
      const r = el.getBoundingClientRect();
      return [g.left + g.width / 2 - (r.left + r.width / 2), g.top + grid.clientHeight / 2 - (r.top + r.height / 2)];
    });
  };

  /* four steps on a dotted path through the middle of every circle */
  const steps = all("ts");
  const spots = all("spot");
  const stepBox = one("how");
  const [maskPath, dotPath] = [...one("trailsvg").querySelectorAll("path")];
  let trail = { len: 1, at: [0, 0, 0, 0], narrow: false };
  const layoutTrail = () => {
    const o = stepBox.getBoundingClientRect();
    const narrow = innerWidth <= 760;
    const mid = spots.map((s) => {
      const r = s.getBoundingClientRect();
      return [r.left - o.left + r.width / 2, r.top - o.top + r.height / 2];
    });
    const points = narrow ? mid : [[-20, mid[1][1]], ...mid, [o.width + 20, mid[0][1]]];
    let d = `M${points[0]}`;
    const at = [0];
    for (let i = 1; i < points.length; i++) {
      const [a, b] = points[i - 1];
      const [x, y] = points[i];
      const m = (a + x) / 2;
      d += narrow ? `L${x} ${y}` : `C${m} ${b} ${m} ${y} ${x} ${y}`;
      maskPath.setAttribute("d", d);
      at.push(maskPath.getTotalLength());
    }
    dotPath.setAttribute("d", d);
    const mask = maskPath.parentElement as Element;
    for (const [k, v] of Object.entries({ x: 0, y: 0, width: o.width, height: o.height })) mask.setAttribute(k, String(v));
    trail = { len: at[at.length - 1], at: narrow ? at : at.slice(1, -1), narrow };
    maskPath.style.strokeDasharray = String(trail.len);
  };

  /* things that happen once, when they come into view */
  const cards = all("fcard");
  cards.forEach((f, i) => {
    f.style.top = `calc(110px + ${i * 18}px)`;
  });
  const seen = new IntersectionObserver(
    (entries) => {
      for (const { isIntersecting, target } of entries) {
        if (!isIntersecting) continue;
        const el = target as HTMLElement;
        el.classList.add(el.dataset.m === "fcard" ? page.seen : page.in);
        if (el.dataset.m === "card") later(() => (el.style.transitionDelay = "0ms"), 1200);
        if (el === cards[3]) on.onChatShown();
        seen.unobserve(el);
      }
    },
    { threshold: 0.3 },
  );
  [one("sea"), one("pie"), ...all("card"), ...cards].forEach((el) => seen.observe(el));

  /* one frame of everything that follows the scroll */
  const about = one("reveal");
  const aboutWords = [...about.querySelectorAll(`.${page.w}`)];
  const chips = all("chip");
  const [qpin, qcard, pl, pr] = ["qpin", "qcard", "pl", "pr"].map(one);
  const [whypin, whyh, dash, helps, peek] = ["whypin", "whyh", "dashw", "helps", "peek"].map(one);
  const [huntpin, orb, sideL, sideR, wheelpin] = ["huntpin", "orb2", "sideL", "sideR", "wheelpin"].map(one);
  const children = (el: HTMLElement) => [...el.children] as HTMLElement[];
  let asked = false;
  const through = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    const total = r.height - innerHeight;
    return reduce || total <= 0 ? 1 : clamp(-r.top / total);
  };
  const frame = () => {
    const vh = innerHeight;
    const small = innerWidth <= 760;
    // the words light up
    const r = about.getBoundingClientRect();
    const lit = Math.round((reduce ? 1 : clamp((vh * 0.85 - r.top) / (r.height + vh * 0.35))) * aboutWords.length);
    aboutWords.forEach((w, i) => w.classList.toggle(page.lit, i < lit));
    // questions: the card grows to the edges
    const pq = through(qpin);
    const e0 = seg(pq, 0, 0.14);
    const side = (1 - e0) * (small ? 14 : 32);
    qcard.style.inset = `${side + (small ? 76 : 86) * (1 - e0)}px ${side}px ${side}px`;
    qcard.style.borderRadius = `${(1 - e0) * 28}px`;
    const spread = 24 + seg(pq, 0.1, 0.3) * (Math.min(innerWidth * 0.4, 400) - 24);
    pl.style.transform = `translateX(calc(-50% - ${spread}px))`;
    pr.style.transform = `translateX(calc(-50% + ${spread}px))`;
    chips.forEach((x, i) => x.classList.toggle(page.on, pq > 0.26 + i * 0.055));
    if (pq > 0.82 && !asked) {
      asked = true;
      on.onQuestionsShown();
    }
    // that's why: the heading shrinks and the app rises; on short screens it is scaled to stay in view
    const py = through(whypin);
    const e1 = seg(py, 0.05, 0.45);
    const e2 = seg(py, 0.15, 0.62);
    whyh.style.transform = `translate(-50%,-50%) translateY(${-(vh / 2 - (small ? 115 : 138)) * e1}px) scale(${1 - 0.58 * e1})`;
    const fit = Math.min(1, (vh - dash.offsetTop - 22) / dash.offsetHeight);
    dash.style.transform = `translate(-50%, ${(1 - e2) * vh}px) scale(${fit})`;
    children(helps).forEach((el, i) => {
      const k = seg(py, 0.52 + i * 0.1, 0.74 + i * 0.1);
      el.style.opacity = String(clamp(k * 2));
      el.style.transform = `translateY(${(1 - k) * 90}px)`;
    });
    children(peek).forEach((el, i) => {
      el.style.transform = `translateY(${(1 - seg(py, 0.58 + i * 0.08, 0.76 + i * 0.08)) * 105}%)`;
    });
    // the hunt: still for the first third, so all six cards can be read; then they join into the circle
    const pp = through(huntpin);
    const h1 = seg(pp, 0.36, 0.6);
    const h2 = seg(pp, 0.44, 0.64);
    const h3 = String(seg(pp, 0.64, 0.82));
    hunts.forEach((el, i) => {
      const [x, y] = toMiddle[i];
      el.style.transform = `translate(${x * h1}px, ${y * h1}px) scale(${1 - 0.55 * h1}) rotate(${(i % 2 ? 1 : -1) * 20 * h1}deg)`;
      el.style.opacity = String(1 - seg(h1, 0.55, 1));
    });
    notes.forEach((el) => (el.style.opacity = String(1 - h1)));
    orb.style.opacity = String(h2);
    orb.style.transform = `scale(${0.6 + 0.4 * h2}) rotate(${(1 - h2) * -90}deg)`;
    gaps.forEach((g) => (g.style.opacity = String(1 - h2)));
    sideL.style.opacity = h3;
    sideR.style.opacity = h3;
    // feature cards stack
    if (innerWidth > 900) {
      const tops = cards.map((f) => f.getBoundingClientRect().top);
      cards.forEach((f, i) => {
        let s = 0;
        for (let k = i + 1; k < cards.length; k++) s += clamp(1 - (tops[k] - tops[i] - 18 * (k - i)) / f.offsetHeight);
        f.style.transform = s ? `scale(${1 - 0.045 * s})` : "";
      });
    } else {
      cards.forEach((f) => (f.style.transform = ""));
    }
    // four steps: at step 4 by about three quarters of the way, then everything rests
    let run: number;
    if (reduce) run = trail.len;
    else if (trail.narrow) {
      const a = steps[0].getBoundingClientRect();
      const z = steps[3].getBoundingClientRect();
      run = clamp((vh * 0.72 - a.top - a.height / 2) / (z.top - a.top)) * trail.len;
    } else {
      const p = through(wheelpin);
      const [first, fourth] = [trail.at[0], trail.at[3]];
      run = first + (fourth - first) * clamp(p / 0.7) + (trail.len - fourth) * clamp((p - 0.7) / 0.12);
    }
    maskPath.style.strokeDashoffset = String(trail.len - run);
    steps.forEach((t, i) =>
      t.classList.toggle(
        page.on,
        run >= trail.at[i] - 60 && (!trail.narrow || reduce || i > 0 || t.getBoundingClientRect().top < vh * 0.8),
      ),
    );
  };

  let waiting = 0;
  const layout = () => {
    layoutHunt();
    layoutTrail();
    frame();
  };
  window.addEventListener(
    "scroll",
    () => {
      if (!waiting) {
        waiting = requestAnimationFrame(() => {
          waiting = 0;
          frame();
        });
      }
    },
    { passive: true, ...listen },
  );
  window.addEventListener("resize", layout, listen);
  layout();
  // the web font changes the size of the text
  void document.fonts?.ready.then(() => {
    if (!off.signal.aborted) layout();
  });

  return () => {
    off.abort();
    seen.disconnect();
    cancelAnimationFrame(waiting);
    timers.forEach((id) => window.clearTimeout(id));
    loops.forEach((id) => window.clearInterval(id));
  };
}
