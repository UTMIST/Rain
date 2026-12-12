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

// The highlighted words resolve left to right out of random letters. Each real letter stays in
// place, transparent, so the headline keeps its size and line breaks. styles.css draws the
// random letter over it.
function decrypt(element) {
  const text = element.textContent;
  const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  const heading = element.closest("h1");
  heading.setAttribute("aria-label", heading.textContent);
  const slots = [...text].map((char) => {
    const slot = document.createElement("span");
    slot.textContent = char;
    return slot;
  });
  element.replaceChildren(...slots);
  let shown = 0;
  const timer = setInterval(() => {
    shown += 0.4;
    slots.forEach((slot, index) => {
      const char = slot.textContent;
      const hidden = index >= Math.floor(shown) && char !== " ";
      slot.classList.toggle("slot", hidden);
      if (hidden) slot.dataset.glyph = /[a-z]/.test(char) ? pick(LETTERS).toLowerCase() : pick(LETTERS);
    });
    if (shown < text.length) return;
    clearInterval(timer);
    element.textContent = text;
    heading.removeAttribute("aria-label");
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

// Types out a one-line command. The real command stays whole, selectable and readable the whole
// time; it is only drawn transparent while an unselectable copy on top of it types itself out.
// The copy holds the full text with its untyped part hidden, so it wraps exactly like the real one.
function typeOut(code) {
  const text = code.textContent;
  const typed = document.createElement("span");
  const untyped = document.createElement("span");
  const layer = document.createElement("span");
  layer.className = "type-layer";
  layer.setAttribute("aria-hidden", "true");
  untyped.className = "untyped";
  untyped.textContent = text;
  layer.append(typed, untyped);
  code.append(layer);
  code.classList.add("type-pending");
  return () => {
    let shown = 0;
    code.classList.replace("type-pending", "typing");
    const timer = setInterval(() => {
      shown++;
      typed.textContent = text.slice(0, shown);
      untyped.textContent = text.slice(shown);
      if (shown < text.length) return;
      clearInterval(timer);
      code.classList.remove("typing");
      layer.remove();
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

// Each effect checks for its own element, so a missing one never stops the others. A card is hidden
// only after its reveal handler is in place.
if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const canvas = document.querySelector(".glitch");
  if (canvas && "ResizeObserver" in window) letterGlitch(canvas);
  const highlight = document.querySelector("h1 strong");
  if (highlight) decrypt(highlight);
  for (const card of document.querySelectorAll(".step-card")) {
    spotlight(card);
    card.classList.add("lit");
  }
  if ("IntersectionObserver" in window) {
    for (const card of document.querySelectorAll(".step-card")) {
      whenSeen(card, () => card.classList.add("seen"));
      card.classList.add("reveal");
    }
    for (const code of document.querySelectorAll("pre code")) {
      if (!code.textContent.trim().includes("\n")) whenSeen(code, typeOut(code));
    }
  }
}
