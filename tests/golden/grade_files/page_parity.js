// One-time parity run: the standalone page's grade-file code (page/grading-core.js,
// copied from the page) reads every input and writes what the page would export.
// Its results are committed, so the Python tests never need Node.
//
//   node tests/golden/grade_files/page_parity.js
//
// Files are decoded as the browser's FileReader does (a UTF-8 BOM is dropped).
// Removed with the page in phase G6; the committed results stay as Painter's tests.
"use strict";
const fs = require("fs");
const path = require("path");
const G = require("./page/grading-core.js");

const dir = __dirname;
const read = (p) => new TextDecoder("utf-8").decode(fs.readFileSync(p));
const students = (P) => P.students.map((s) => ({ id: s.id, name: s.name, grade: s.grade, comments: s.comments }));
const updates = JSON.parse(read(path.join(dir, "updates.json")));

for (const name of fs.readdirSync(path.join(dir, "inputs")).sort()) {
  const stem = name.replace(/\.txt$/, "");
  const P = G.parseRoster(read(path.join(dir, "inputs", name)));
  fs.writeFileSync(path.join(dir, "page", `${stem}.parse.json`), JSON.stringify(students(P), null, 2) + "\n");
  const want = updates[name] || {}, byIndex = {};
  for (const s of P.students) if (want[s.id]) byIndex[s.index] = want[s.id];
  fs.writeFileSync(path.join(dir, "page", `${stem}.export.txt`), G.writeRoster(P, byIndex));
}
// The other direction: what the page reads from files Painter wrote (painter/*.txt).
for (const name of fs.readdirSync(path.join(dir, "painter")).sort()) {
  const stem = name.replace(/\.txt$/, "");
  const P = G.parseRoster(read(path.join(dir, "painter", name)));
  fs.writeFileSync(path.join(dir, "page", `${stem}.reads-painter.json`), JSON.stringify(students(P), null, 2) + "\n");
}
