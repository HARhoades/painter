// One-time parity run: the browser grader's scoring (grading-core.js, copied
// in tests/golden/grade_files/page/) over generated cases for each rubric it
// can load. Results go to page/<rubric>.cases.json and are committed, so the
// Python tests (tests/test_rubric_parity.py) never need Node.
//
//   node tests/golden/rubrics/page_parity.js
//
// Cases are made from a fixed seed: the same run always writes the same files.
// Removed with the page in phase G6; the committed results stay as Painter's tests.
"use strict";
const fs = require("fs");
const path = require("path");
const G = require("../grade_files/page/grading-core.js");

const RUBRICS = {   // file -> how many cases
  "synthetic-page.json": 160,
  "ai105-digital-footprint.json": 80,
  "si105-usma-dashboard.json": 60,
  "si105-incremental-game.json": 40,
  "si105-create-an-application.json": 40,
};

function rng(seed) {           // mulberry32
  return () => {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function maker(R, rand) {
  const codes = [...R.codes.values()];
  const rules = R.rubric.deductionRules || {};
  const inc = rules.increment || 0.25, min = rules.minimum || inc;
  const pick = (xs) => xs[Math.floor(rand() * xs.length)];
  const points = () => {
    const r = rand();
    if (r < 0.06) return "";                                  // not entered
    if (r < 0.10) return String(+(min - inc).toFixed(2));     // below the minimum
    if (r < 0.13) return String(min + inc / 2 + 0.001);       // off the increment / 3 decimals
    return String(+(min + inc * Math.floor(rand() * 12)).toFixed(2));
  };
  const value = (c) => {
    if (c.mode === "once") return true;
    if (c.mode === "per") return 1 + Math.floor(rand() * ((c.maxCount || 3) + 1));
    return { points: points(), note: rand() < 0.1 ? "" : pick(["Missing part", "See p. 3: unclear", "Too short"]) };
  };
  const selection = (n) => {
    const sel = {};
    for (let i = 0; i < n; i++) { const c = pick(codes); sel[c.code] = value(c); }
    return sel;
  };
  const items = () => {
    const out = [];
    const n = rand() < 0.6 ? 0 : 1 + Math.floor(rand() * 2);
    for (let i = 0; i < n; i++)
      out.push({ points: String(+(inc * (1 + Math.floor(rand() * 20))).toFixed(2)), reason: pick(["Late submission (2 days)", "Resubmission", "Wrong file"]) });
    if (rand() < 0.1) out.push({ points: "", reason: "" });   // a blank row
    return out;
  };
  return { selection, items, rand };
}

function run(file, n, seed) {
  const R = G.loadRubric(fs.readFileSync(path.join(__dirname, file), "utf8"));
  if (R.errors.length) throw new Error(`${file}: ${R.errors.join("; ")}`);
  const m = maker(R, rng(seed));
  const cases = [];
  for (let i = 0; i < n; i++) {
    const group = m.rand() < 0.35;
    const shared = m.selection(Math.floor(m.rand() * 7));
    const individual = group ? m.selection(Math.floor(m.rand() * 3)) : {};
    if (group && m.rand() < 0.5) {                            // the same code in both
      const k = Object.keys(shared)[0];
      if (k) individual[k] = shared[k];
    }
    const items = m.items();
    const notes = group ? ["Group note.", m.rand() < 0.5 ? "Own note." : ""] : [m.rand() < 0.5 ? "Nice work." : ""];
    const res = G.scoreMember(R, shared, { sel: individual, items });
    const comment = group ? G.formatComment(res, notes) : G.formatComment(res, notes[0], { individualLabel: "Adjustments:" });
    cases.push({ group, shared, individual, items, notes,
      expect: { total_c: res.totalC, max_c: res.maxC, floored: res.floored, errors: res.errors,
                warnings: res.warnings, flags: res.flags.map((f) => f.code), comment } });
  }
  return cases;
}

let seed = 105;
for (const [file, n] of Object.entries(RUBRICS)) {
  const out = path.join(__dirname, "page", file.replace(/\.json$/, ".cases.json"));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, JSON.stringify(run(file, n, seed++), null, 1) + "\n");
}
