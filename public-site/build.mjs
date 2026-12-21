import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import MarkdownIt from "markdown-it";

const markdown = new MarkdownIt({ html: false });
const source = await readFile(new URL("./ACCESS.md", import.meta.url), "utf8");
const tokens = markdown.parse(source, {});

// Use ordinary Markdown headings to lay out the same guide GitHub displays.
function sections(tokens, heading) {
  const starts = [];
  for (const [index, token] of tokens.entries()) {
    if (token.type === "heading_open" && token.tag === heading && token.level === 0) {
      starts.push(index);
    }
  }
  return starts.map((start, index) => ({
    title: markdown.renderer.renderInline(tokens[start + 1].children, markdown.options, {}),
    body: tokens.slice(start + 3, starts[index + 1]),
  }));
}

function render(tokens) {
  return markdown.renderer.render(tokens, markdown.options, {});
}

function introduction(tokens, heading) {
  const firstHeading = tokens.findIndex(token =>
    token.type === "heading_open" && token.level === 0 && (!heading || token.tag === heading)
  );
  return render(firstHeading < 0 ? tokens : tokens.slice(0, firstHeading));
}

const pages = sections(tokens, "h1");
const chapters = sections(tokens, "h2");
if (pages.length !== 1 || chapters.length !== 2) {
  throw new Error("ACCESS.md needs one page title and two ## sections for setup and help.");
}
const [setup, help] = chapters;
const steps = sections(setup.body, "h3");
const questions = sections(help.body, "h3");
if (!steps.length || !questions.length) {
  throw new Error("Add a ### heading for each setup step and each help question.");
}
// Step two supplies both disclosures in the private portal.
const registration = steps[1];
const subsections = registration && sections(registration.body, "h4");
const [keyHelp, terms] = subsections ?? [];
const TERMS_TITLE = "UTMIST compute terms and conditions";
if (subsections?.length !== 2 || terms.title !== TERMS_TITLE) {
  throw new Error(`Step two needs #### SSH key help followed by #### ${TERMS_TITLE}.`);
}
function disclosure(section) {
  // compute.utmist.ca/#terms is the link to send a member.
  const id = section.title === TERMS_TITLE ? ' id="terms"' : "";
  return `<details class="help-box"${id}><summary>${section.title}<span aria-hidden="true">+</span></summary><div>${render(section.body)}</div></details>`;
}
const values = {
  title: pages[0].title,
  intro: introduction(pages[0].body),
  setupTitle: setup.title,
  setupIntro: introduction(setup.body),
  steps: steps.map((step, index) => {
    const body = introduction(step.body, "h4") + sections(step.body, "h4").map(disclosure).join("\n");
    return `<li class="step-card"${index === 2 ? ' id="ssh"' : ""}><h3>${step.title}</h3>${body}</li>`;
  }).join("\n"),
  helpTitle: help.title,
  helpIntro: introduction(help.body),
  questions: questions.map(question =>
    `<details><summary>${question.title}<span aria-hidden="true">+</span></summary><div>${render(question.body)}</div></details>`
  ).join("\n"),
};
const template = await readFile(new URL("./layout.html", import.meta.url), "utf8");
const html = template.replace(/{{(\w+)}}/g, (_, name) => {
  if (!Object.hasOwn(values, name)) throw new Error(`Unknown layout field: ${name}`);
  return values[name];
});
await writeFile(new URL("./site/index.html", import.meta.url), html);
if (process.argv.includes("--portal")) {
  const header = "{# Generated from public-site/ACCESS.md by npm run build:all. #}\n";
  const templates = new URL("../src/rain/templates/", import.meta.url);
  await writeFile(new URL("ssh_key_help.html", templates), `${header}${disclosure(keyHelp)}\n`);
  // Registration asks a member to agree to exactly this text, so its version is a digest of it.
  const text = disclosure(terms);
  const version = createHash("sha256").update(text).digest("hex").slice(0, 12);
  await writeFile(
    new URL("terms.html", templates),
    `${header}{% set terms_version = "${version}" %}\n{% raw %}${text}{% endraw %}\n`,
  );
}
