// Repo Builder landing page. The scroll story is one pinned GSAP timeline:
// question -> pile of installs -> "That's what we solve." -> everything is pulled
// into the full stop -> the full stop opens into the hero.
{
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

// The app only exists where Repo Builder itself is running. Hosted anywhere else, the page
// offers the download instead.
if (!["127.0.0.1", "localhost"].includes(location.hostname)) {
  $("[data-local]").hidden = true;
  $("[data-download]").classList.remove("ghost");
}

// ---------------------------------------------------------------- what lands on the pile
// Each entry: [style, title, ...lines]. A line starting "!" is an error, "$" is bold, "#" is quiet.
const CARDS = [
  ["", "Terminal", "$ pip install -r requirements.txt", "Collecting tensorflow==1.15.0", "!ERROR: Could not find a version that satisfies the requirement tensorflow==1.15.0", "!ERROR: No matching distribution found for tensorflow==1.15.0", "$ pip install tensorflow", "#Downloading (431.8 MB)"],
  ["paper", "README.md", "$Installation (step 1 of 27)", "1. Install Python 3.8.10. Not 3.9. Not 3.8.11.", "2. Add Python to your PATH.", "3. Restart your computer.", "4. Install the build tools listed in Appendix B.", "5. Repeat step 2.", "6. If it still fails, see step 19."],
  ["ps", "Windows PowerShell", "$PS C:\\project> .venv\\Scripts\\Activate.ps1", "!Activate.ps1 cannot be loaded because running scripts is disabled on this system.", "#CategoryInfo: SecurityError", "$PS C:\\project> python app.py", "!'python' is not recognized as an internal or external command, operable program or batch file."],
  ["box", "Restart required", "$You must restart your computer for these changes to take effect.", "Restart now, or restart later and wonder why nothing works?", " ", "[ Restart now ]   [ Later ]"],
  ["ub", "user@laptop: ~", "$ sudo apt install python3-dev", "!E: Could not get lock /var/lib/dpkg/lock-frontend", "$ make all", "gcc -c -o main.o main.c", "!fatal error: openssl/ssl.h: No such file or directory", "!make: *** [main.o] Error 1"],
  ["", "Traceback", "$ streamlit run app.py", "Traceback (most recent call last):", "#  File \"app.py\", line 3, in <module>", "    import yaml", "!ModuleNotFoundError: No module named 'yaml'", "$ pip install yaml", "!ERROR: No matching distribution found for yaml"],
  ["crt", "npm install", "$ npm install", "!npm ERR! code ERESOLVE", "!npm ERR! unable to resolve dependency tree", "npm ERR! Found: react@18.2.0", "npm ERR! Could not resolve dependency:", "npm ERR! peer react@\"^16.8.0\"", "$ npm install --legacy-peer-deps"],
  ["sol", "requirements.txt", "numpy==1.19.5", "pandas==1.1.5", "scipy==1.5.4", "torch==1.7.1+cu110", "opencv-python==4.5.1.48", "protobuf==3.20.0", "#do not upgrade, it breaks everything", "pillow==8.1.0", "h5py==2.10.0"],
  ["red", "Setup failed", "$error: Microsoft Visual C++ 14.0 or greater is required.", "Get it with Microsoft C++ Build Tools.", " ", "Download size: 6.8 GB", "[ Download ]   [ Give up ]"],
  ["", "Docker", "$ docker compose up", "!Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", "$ sudo systemctl start docker", "$ docker compose up", "!Error: port 5432 is already in use"],
  ["paper", "Troubleshooting", "$“It doesn’t work”", "Make sure you followed every step in order. If you did, delete the folder and start again.", "If you see error 0x80070005, try running as administrator.", "If you are running as administrator, try not running as administrator."],
  ["ps", "Administrator: PowerShell", "$PS C:\\> setx PATH \"C:\\Python38;C:\\Tools\"", "!WARNING: The data being saved is truncated to 1024 characters.", "SUCCESS: Specified value was saved.", "$PS C:\\> python --version", "!Python was not found; run without arguments to install from the Microsoft Store."],
  ["crt", "conda", "$ conda env create -f environment.yml", "Collecting package metadata: done", "Solving environment: failed", "Solving environment: |", "Solving environment: /", "Solving environment: -", "!Found conflicts! Looking for incompatible packages.", "#This can take several minutes."],
  ["paper", "Forum: 1 reply", "$Same error on a fresh install. Any ideas?", "Asked 4 years ago. Viewed 83,000 times.", " ", "$Never mind, fixed it.", "#No further replies."],
  ["", "zsh", "$ pip install flask", "!zsh: command not found: pip", "$ pip3 install flask", "!error: externally-managed-environment", "#This environment is externally managed.", "$ python3 -m venv venv", "$ source venv/bin/activate"],
  ["box", "Edit environment variables", "$System variables", "Path    C:\\Windows\\system32", "Path    C:\\Python38\\Scripts", "Path    C:\\Python311\\Scripts", "Path    C:\\Program Files\\nodejs", "[ New ]   [ Edit ]   [ Delete ]"],
  ["ub", "git", "$ git clone git@github.com:owner/project.git", "Cloning into 'project'...", "!git@github.com: Permission denied (publickey).", "!fatal: Could not read from remote repository.", "$ ssh-keygen -t ed25519", "Generating public/private ed25519 key pair."],
  ["", "python", "$ python app.py", "Traceback (most recent call last):", "#  File \"app.py\", line 10, in <module>", "    sales = pd.read_csv(path)", "!FileNotFoundError: [Errno 2] No such file or directory: 'C:/Users/me/Desktop/sales.csv'"],
  ["sol", ".env.example", "#Copy this file to .env and fill it in", "GEMINI_API_KEY=", "DATABASE_URL=", "SECRET_KEY=", "REDIS_URL=", "S3_BUCKET=", "#Ask the team for the values"],
  ["red", "Error", "$KeyError: 'GEMINI_API_KEY'", "The program can’t start because a setting is missing.", "Reinstalling the program may fix this problem.", " ", "[ OK ]"],
  ["paper", "Prerequisites", "$Before you begin, install:", "• Python 3.8 and Python 3.11", "• Node.js 14, 16 and 18", "• CUDA Toolkit 11.0", "• CMake 3.18 or later", "• Java (any version except 9)", "• Patience"],
  ["", "pip", "$ pip install torch", "Downloading torch (755.5 MB)", "#━━━━╺━━━━━━━━━━━━  92.1/755.5 MB", "#eta 0:47:12", "!ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device"],
  ["crt", "node-gyp", "gyp info it worked if it ends with ok", "!gyp ERR! find Python", "gyp ERR! stack Error: Could not find any Python installation to use", "!gyp ERR! not ok", "$ npm rebuild", "!npm ERR! code 1"],
  ["box", "Installer", "$Are you sure you want to cancel?", "Setup is 99% complete.", "Time remaining: about 3 hours", " ", "[ Yes ]   [ No ]   [ Cancel ]"],
];
const KIND = { "!": "e", "$": "p", "#": "m" };

function makeCard([style, title, ...lines]) {
  const card = document.createElement("div");
  card.className = "card " + style;
  const ttl = card.appendChild(document.createElement("div"));
  ttl.className = "ttl";
  ttl.textContent = title;
  const txt = card.appendChild(document.createElement("div"));
  txt.className = "txt";
  for (const line of lines) {
    const kind = KIND[line[0]];
    const row = txt.appendChild(document.createElement("div"));
    // "$ " is a real shell prompt and stays; "$Word" only means bold.
    row.textContent = kind && !line.startsWith("$ ") ? line.slice(1) : line;
    if (kind) row.className = kind;
  }
  return card;
}

// The same "random" layout on every visit, so it can be checked once and trusted.
function seeded(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const stage = $("#stage"), pile = $("#pile"), question = $("#question"), answer = $("#answer"),
  dot = $("#dot"), hero = $("#hero"), skip = $("#skip");
const lerp = (a, b, t) => a + (b - a) * t;
let story = null;   // the pinned ScrollTrigger

function buildPile(W, H) {
  const rnd = seeded(11), phone = W < 700;
  const cols = phone ? 3 : Math.max(5, Math.round(W / 215));
  const rows = phone ? 7 : Math.max(5, Math.round(H / 150));
  const cw = W / cols, ch = H / rows, spots = [];
  // One oversized card per cell covers every inch; the extras make it look thrown, not tiled.
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      spots.push([(c + .5 + (rnd() - .5) * .4) * cw, (r + .5 + (rnd() - .5) * .4) * ch]);
    }
  }
  for (let i = 0; i < (phone ? 6 : 14); i++) spots.push([rnd() * W, rnd() * H]);

  const far = Math.hypot(W, H) / 2;
  const items = spots.map(([x, y]) => ({ x, y, key: Math.hypot(x - W / 2, y - H / 2) / far + rnd() * .55 }));
  items.sort((a, b) => b.key - a.key);   // edges first, so the question is buried last
  let recent = [];
  return items.map((s, i) => {
    let k;
    do { k = Math.floor(rnd() * CARDS.length); } while (recent.includes(k));
    recent = [...recent, k].slice(-12);
    const el = makeCard(CARDS[k]);
    const w = Math.max(cw * (1.95 + rnd() * .3), phone ? 200 : 330);
    const h = Math.max(ch * (2 + rnd() * .3), phone ? 170 : 215);
    Object.assign(el.style, { width: w + "px", height: h + "px", left: s.x - w / 2 + "px", top: s.y - h / 2 + "px", zIndex: i });
    pile.append(el);
    return { el, x: s.x, y: s.y, rot: (rnd() - .5) * 13, spin: 1.5 + rnd() * .9, in: 0, out: 0, big: 1.9 };
  });
}

// Draw one thing arriving (in: 0 to 1), at rest, or being swallowed (out: 0 to 1).
// While it is swallowed it circles the hole and stretches along the line towards it.
function place(o, hole) {
  if (o.in === o.wasIn && o.out === o.wasOut) return;   // at rest: nothing to redraw
  o.wasIn = o.in;
  o.wasOut = o.out;
  if (o.in <= .001 || o.out >= .995) { o.el.style.visibility = "hidden"; return; }
  const dx = o.x - hole.x, dy = o.y - hole.y, left = 1 - o.out;
  const pull = Math.sin(Math.PI * Math.min(1, o.out * 1.15));
  const dir = Math.atan2(dy, dx) + o.spin * o.out * o.out;
  const dist = Math.hypot(dx, dy) * left;
  const size = lerp(o.big, 1, o.in) * Math.pow(left, .85);
  const x = hole.x + Math.cos(dir) * dist - o.x, y = hole.y + Math.sin(dir) * dist - o.y;
  o.el.style.visibility = "visible";
  o.el.style.opacity = Math.min(1, o.in * 3);
  o.el.style.transform = `translate3d(${x}px,${y}px,0) rotate(${dir}rad) scale(${size * (1 + pull * .9)},${size * (1 - pull * .45)}) rotate(${-dir}rad) rotate(${o.rot + o.out * o.spin * 40}deg)`;
}

function buildStory() {
  const W = stage.clientWidth, H = stage.clientHeight, base = stage.getBoundingClientRect();
  const centre = (el) => {
    const r = el.getBoundingClientRect();
    return { x: r.left - base.left + r.width / 2, y: r.top - base.top + r.height / 2, r: r.width / 2 };
  };
  const hole = centre(dot);
  const words = $$(".word", answer).map((el, i) => ({ el, ...centre(el), rot: [-3, 2, -2, 1.5][i], spin: .9, in: 0, out: 0, big: 2.4 }));
  const cards = buildPile(W, H);
  const reach = Math.hypot(Math.max(hole.x, W - hole.x), Math.max(hole.y, H - hole.y)) + 4;
  const s = { dot: 0, open: 0 };

  function draw() {
    cards.forEach((c) => place(c, hole));
    words.forEach((w) => place(w, hole));
    dot.style.visibility = s.dot > .001 ? "visible" : "hidden";
    dot.style.transform = `scale(${s.dot})`;
    hero.style.visibility = s.open > 0 ? "visible" : "hidden";
    hero.style.clipPath = s.open >= 1 ? "none" : `circle(${lerp(hole.r * s.dot, reach, s.open)}px at ${hole.x}px ${hole.y}px)`;
  }

  const tl = gsap.timeline({
    onUpdate: draw,
    scrollTrigger: { trigger: stage, start: "top top", end: () => "+=" + innerHeight * 6.5, pin: true, scrub: .6, anticipatePin: 1 },
  });

  // 1. The pile: slow at first, then faster than anyone can read.
  cards.forEach((c, i) => tl.to(c, { in: 1, duration: .42, ease: "power3.out" }, .35 + 3.3 * Math.pow(i / cards.length, .58)));
  tl.to(".hint", { autoAlpha: 0, duration: .25 }, .2);
  tl.set(question, { autoAlpha: 0 }, 4.15);
  // 2. The answer lands.
  words.forEach((w, i) => tl.to(w, { in: 1, duration: .35, ease: "power4.out" }, 4.4 + i * .2));
  tl.to(s, { dot: 1, duration: .35, ease: "back.out(3)" }, 5.25);
  // 3. The full stop starts pulling. The nearest go first, and it swells as it eats.
  const far = Math.max(...cards.map((c) => Math.hypot(c.x - hole.x, c.y - hole.y)));
  cards.forEach((c) => tl.to(c, { out: 1, duration: 1.15, ease: "power2.in" }, 6 + 1.35 * Math.hypot(c.x - hole.x, c.y - hole.y) / far));
  tl.to(s, { dot: 1.55, duration: 2.4, ease: "power1.in" }, 6.1);
  // 4. The words go last.
  [3, 2, 1, 0].forEach((w, i) => tl.to(words[w], { out: 1, duration: .7, ease: "power2.in" }, 8.35 + i * .13));
  tl.to(s, { dot: .7, duration: .25, ease: "power2.inOut" }, 9.4);
  // 5. The full stop opens into the page.
  tl.set(skip, { autoAlpha: 0 }, 9.6);
  tl.to(s, { open: 1, duration: 1, ease: "power3.in" }, 9.65);
  tl.from(".pitch > *, .top", { y: 60, duration: .7, ease: "power3.out", stagger: .08 }, 10.1);
  tl.to({}, { duration: .35 });

  story = tl.scrollTrigger;
  draw();
}

// ---------------------------------------------------------------- start it
const still = matchMedia("(prefers-reduced-motion: reduce)");
const animated = () => !still.matches && !!window.gsap && !!window.ScrollTrigger;
let ctx = null, width = innerWidth, height = innerHeight;

function start() {
  if (ctx) ctx.revert();
  story = ctx = null;
  pile.replaceChildren();
  for (const el of [hero, dot, ...$$(".word")]) el.removeAttribute("style");
  document.documentElement.classList.toggle("anim", animated());
  width = innerWidth;
  height = innerHeight;
  if (!animated()) return;
  ctx = gsap.context(() => {
    buildStory();
    // The marker pen runs across each problem as you reach it.
    $$("mark").forEach((m) => gsap.fromTo(m, { "--m": "0%" }, { "--m": "100%", ease: "none", scrollTrigger: { trigger: m, start: "top 88%", end: "top 58%", scrub: .4 } }));
  });
  ScrollTrigger.refresh();
}

document.documentElement.classList.toggle("anim", animated());
if (animated()) {
  gsap.registerPlugin(ScrollTrigger);
  ScrollTrigger.config({ ignoreMobileResize: true });
}
// Word positions are measured, so wait for the real font, but never for long.
const fonts = document.fonts.load("780 100px Archivo").then(() => document.fonts.ready).catch(() => {});
Promise.race([fonts, new Promise((r) => setTimeout(r, 2500))]).then(start);
still.addEventListener("change", start);
let timer;
addEventListener("resize", () => {
  clearTimeout(timer);
  timer = setTimeout(() => {
    // Phones change height whenever the address bar moves: only rebuild for a real change.
    if (innerWidth === width && Math.abs(innerHeight - height) < 140) return;
    start();
  }, 200);
});

const toHero = (e) => {
  if (!story) return;
  e.preventDefault();
  scrollTo({ top: story.end, behavior: "instant" });
  ScrollTrigger.update();
  const catchUp = story.getTween();   // a skip should land at once, not replay the whole story
  if (catchUp) catchUp.progress(1);
};
skip.addEventListener("click", toHero);
$("[data-home]").addEventListener("click", toHero);

// ---------------------------------------------------------------- the demo
const SOURCE = ["import pandas as pd", "import streamlit as st", "import yaml", "", "st.title(\"Student budget\")", "", "with open(\"config.yaml\") as f:", "    budget = yaml.safe_load(f)[\"monthly_budget\"]", ""];
let project = "broken", wait;
function show(view) { $$("[data-view]").forEach((v) => { v.hidden = v.dataset.view !== view; }); }
function pick(name) {
  clearTimeout(wait);
  project = name;
  const broken = name === "broken", url = "https://github.com/Maze006/demo-" + name;
  $("#repo").textContent = url;
  $("#repo").href = url;
  $$(".toggle button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.pick === name));
  const lines = [...SOURCE, `sales = pd.read_csv("${broken ? "C:/Users/me/Desktop" : "data"}/sales.csv")`];
  $("#code").replaceChildren(...lines.map((text, i) => {
    const row = document.createElement("div");
    row.dataset.n = i + 1;
    row.textContent = text || " ";
    if (broken && (i === 2 || i === 9)) row.className = "hit";
    return row;
  }));
  show(name + "-read");
}
$$("[data-pick]").forEach((b) => b.addEventListener("click", () => pick(b.dataset.pick)));
$$("[data-run]").forEach((b) => b.addEventListener("click", () => {
  $("#step").textContent = project === "broken" ? "Adding PyYAML, which the project forgot to list." : "Following the recipe in repo-builder.json.";
  show("building");
  wait = setTimeout(() => show(project + "-done"), 1300);
}));
$("#budget").replaceChildren(...[["Rent", 12000, 12000], ["Food", 1750, 6000], ["Transport", 320, 1500], ["Fun", 1500, 2000]].map(([name, spent, all]) => {
  const row = document.createElement("div"), label = document.createElement("span"), bar = document.createElement("i");
  const money = (v) => "₹" + v.toLocaleString("en-IN");
  label.textContent = name;
  bar.style.setProperty("--w", spent / all * 100 + "%");
  row.append(label, bar, `${money(spent)} of ${money(all)}`);
  return row;
}));
pick("broken");

// ---------------------------------------------------------------- copy buttons
$$("#cmds button").forEach((b, i) => {
  b.setAttribute("aria-label", "Copy command " + (i + 1));
  b.addEventListener("click", async () => {
    const code = b.previousElementSibling;
    try {
      await navigator.clipboard.writeText(code.textContent);
      b.textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(code);   // the browser refused: select it instead
      b.textContent = "Ctrl+C";
    }
    setTimeout(() => { b.textContent = "Copy"; }, 2000);
  });
});
}
