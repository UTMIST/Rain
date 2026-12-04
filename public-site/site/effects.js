// Decoration only. The guide reads the same with this file missing.
const GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$&*()-_+=/[]{};:<>,";
const pick = (list) => list[Math.floor(Math.random() * list.length)];

function letterGlitch(canvas) {
  const COLORS = ["#24148a", "#24148a", "#24148a", "#2c1fa3", "#2c1fa3", "#3730c6", "#3730c6", "#5a55e0"];
  const CELL_W = 14;
  const CELL_H = 24;
  const ctx = canvas.getContext("2d");
  let cols = 0;
  let rows = 0;

  function drawCell(col, row) {
    ctx.clearRect(col * CELL_W, row * CELL_H, CELL_W, CELL_H);
    ctx.fillStyle = pick(COLORS);
    ctx.fillText(pick(GLYPHS), col * CELL_W, row * CELL_H + 3);
  }

  new ResizeObserver(() => {
    const scale = devicePixelRatio || 1;
    canvas.width = canvas.clientWidth * scale;
    canvas.height = canvas.clientHeight * scale;
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.font = "16px ui-monospace, Menlo, Consolas, monospace";
    ctx.textBaseline = "top";
    cols = Math.ceil(canvas.clientWidth / CELL_W);
    rows = Math.ceil(canvas.clientHeight / CELL_H);
    for (let col = 0; col < cols; col++) {
      for (let row = 0; row < rows; row++) drawCell(col, row);
    }
  }).observe(canvas);

  setInterval(() => {
    for (let n = cols * rows * 0.03; n > 0; n--) {
      drawCell(Math.floor(Math.random() * cols), Math.floor(Math.random() * rows));
    }
  }, 70);
}

// The highlighted words resolve left to right out of random letters.
function decrypt(element) {
  const text = element.textContent;
  const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  const scramble = (char) => (/[a-z]/.test(char) ? pick(LETTERS).toLowerCase() : pick(LETTERS));
  let shown = 0;
  const timer = setInterval(() => {
    shown += 0.4;
    element.textContent = text.slice(0, shown) + text.slice(Math.floor(shown)).replace(/\S/g, scramble);
    if (shown >= text.length) clearInterval(timer);
  }, 30);
}

// A soft glow follows the pointer across a card. styles.css draws it from --x and --y.
function spotlight(card) {
  card.addEventListener("pointermove", (event) => {
    const box = card.getBoundingClientRect();
    card.style.setProperty("--x", `${event.clientX - box.left}px`);
    card.style.setProperty("--y", `${event.clientY - box.top}px`);
  });
}

// Types out a one-line command. The untyped part stays in place, hidden, so nothing shifts.
function typeOut(code) {
  const text = code.textContent.trimEnd();
  const typed = document.createElement("span");
  const untyped = document.createElement("span");
  typed.className = "typed";
  untyped.className = "untyped";
  untyped.textContent = text;
  code.replaceChildren(typed, untyped);
  return () => {
    let shown = 0;
    code.classList.add("typing");
    const timer = setInterval(() => {
      shown++;
      typed.textContent = text.slice(0, shown);
      untyped.textContent = text.slice(shown);
      if (shown < text.length) return;
      clearInterval(timer);
      code.classList.remove("typing");
    }, 40);
  };
}

function whenSeen(element, callback) {
  new IntersectionObserver((entries, observer) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    observer.disconnect();
    callback();
  }, { threshold: 0.2 }).observe(element);
}

if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
  document.documentElement.classList.add("animated");
  letterGlitch(document.querySelector(".glitch"));
  decrypt(document.querySelector("h1 strong"));
  for (const card of document.querySelectorAll(".step-card")) {
    spotlight(card);
    whenSeen(card, () => card.classList.add("seen"));
  }
  for (const code of document.querySelectorAll("pre code")) {
    if (!code.textContent.trim().includes("\n")) whenSeen(code, typeOut(code));
  }
}
