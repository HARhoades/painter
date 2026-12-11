// Copied unchanged from SI105_Game_Browser_Grader.html (the standalone page's
// grading-core.js) for the one-time parity run in page_parity.js.
// Removed with the page in phase G6.
/*
 * grading-core.js — rubric loading, roster I/O, scoring, and comment generation.
 * No dependencies. Works in Node (require) and in the browser (window.GradingCore).
 * All point math is done in hundredths (integers) to avoid floating-point drift.
 */
(function (root) {
  "use strict";

  const toC = (pts) => Math.round(pts * 100);          // points -> hundredths
  const fromC = (c) => c / 100;
  const fmt = (c) => (c / 100).toFixed(2);
  const fmtGrade = (c) => String(+(c / 100).toFixed(2)); // 75, 68.25, 70.5

  // ---------------------------------------------------------------- rubric

  function expandRange(token, known) {
    const m = /^([A-Za-z]+)(\d+)-([A-Za-z]+)?(\d+)$/.exec(token);
    if (!m) return [token];
    const prefix = m[1], lo = +m[2], hi = +m[4];
    const out = [];
    for (let i = lo; i <= hi; i++) out.push(prefix + i);
    return out.filter((c) => known.has(c));
  }

  /**
   * Validate and index a rubric. Returns { rubric, codes, errors }.
   * codes: Map code -> { ...code, category, absorbs: [expanded] }
   */
  function loadRubric(raw) {
    const errors = [];
    const rubric = typeof raw === "string" ? JSON.parse(raw) : raw;
    const rules = rubric.deductionRules || {};
    const codes = new Map();

    if (!Array.isArray(rubric.categories) || !rubric.categories.length)
      errors.push("Rubric has no categories.");

    for (const cat of rubric.categories || []) {
      if (cat.offTop === true) {
        if (cat.cap != null || cat.subcaps != null)
          errors.push(`Category ${cat.id}: off-the-top deductions cannot have a cap or sub-caps.`);
      } else if (!(cat.cap > 0)) {
        errors.push(`Category ${cat.id}: cap must be > 0.`);
      }
      const subIds = new Set((cat.subcaps || []).map((s) => s.id));
      if (cat.subcaps) {
        // Miscellaneous sub-caps ("misc": true) may absorb the whole section, so each must equal the
        // category cap, and they are left out of the sub-cap total. All other sub-caps must add up to the cap.
        for (const sc of cat.subcaps) {
          if (sc.misc !== undefined && typeof sc.misc !== "boolean")
            errors.push(`Category ${cat.id}: sub-cap ${sc.id} has "misc" set to ${JSON.stringify(sc.misc)}; use true or false.`);
          if (!(sc.cap > 0)) errors.push(`Category ${cat.id}: sub-cap ${sc.id} cap must be > 0.`);
          if (sc.misc === true && toC(sc.cap) !== toC(cat.cap))
            errors.push(`Category ${cat.id}: miscellaneous sub-cap ${sc.id} is worth ${fmt(toC(sc.cap))} but must equal the category cap of ${fmt(toC(cat.cap))}.`);
        }
        const regular = cat.subcaps.filter((sc) => sc.misc !== true);
        const sum = regular.reduce((a, sc) => a + toC(sc.cap), 0);
        if (sum !== toC(cat.cap))
          errors.push(`Category ${cat.id}: sub-caps (excluding miscellaneous) total ${fmt(sum)} but cap is ${fmt(toC(cat.cap))}.`);
        const ids = cat.subcaps.map((sc) => sc.id);
        const dup = ids.find((id, i) => ids.indexOf(id) !== i);
        if (dup) errors.push(`Category ${cat.id}: sub-cap id ${dup} is used twice.`);
      }
      for (const c of cat.codes || []) {
        if (codes.has(c.code)) errors.push(`Duplicate code ${c.code}.`);
        if (cat.offTop === true && c.zeroesCategory)
          errors.push(`${c.code}: off-the-top deductions cannot zero a category.`);
        if (!["once", "per", "custom"].includes(c.mode))
          errors.push(`${c.code}: mode must be once, per, or custom.`);
        if (c.mode !== "custom" && !(c.deduction > 0))
          errors.push(`${c.code}: needs a positive deduction.`);
        if (cat.subcaps && !subIds.has(c.sub))
          errors.push(`${c.code}: category ${cat.id} has sub-caps, so sub must be one of ${[...subIds].join(", ")}.`);
        if (!cat.subcaps && c.sub)
          errors.push(`${c.code}: has sub "${c.sub}" but category ${cat.id} has no sub-caps.`);
        codes.set(c.code, { ...c, category: cat.id });
      }
    }

    const known = new Set(codes.keys());
    for (const c of codes.values()) {
      const expanded = (c.absorbs || []).flatMap((t) => expandRange(t, known));
      for (const a of expanded) {
        if (!known.has(a)) errors.push(`${c.code}: absorbs unknown code ${a}.`);
        else if (codes.get(a).category !== c.category)
          errors.push(`${c.code}: absorbs ${a}, which is in a different category.`);
      }
      c.absorbs = expanded;
    }
    for (const cat of rubric.categories || []) {
      for (const group of cat.exclusive || []) {
        for (const g of group) {
          if (!known.has(g)) errors.push(`Category ${cat.id}: exclusive group names unknown code ${g}.`);
          else if (codes.get(g).category !== cat.id)
            errors.push(`Category ${cat.id}: exclusive group names ${g} from another category.`);
        }
      }
    }
    const sumCaps = (rubric.categories || []).reduce((a, c) => a + (c.offTop === true ? 0 : toC(c.cap)), 0);
    if (rubric.totalPoints != null && sumCaps !== toC(rubric.totalPoints))
      errors.push(`Category caps total ${fmt(sumCaps)} but totalPoints is ${rubric.totalPoints}.`);
    if (rules.minimum != null && !(rules.minimum > 0)) errors.push("deductionRules.minimum must be > 0.");

    return { rubric, codes, errors };
  }

  // ---------------------------------------------------------------- scoring

  /**
   * selections: { [code]: true | number (count) | { points, note } }
   * Returns { total, max, categories:[...], lines:[...], flags:[...], warnings:[...], errors:[...], valid }
   */
  function score(loaded, selections) {
    const { rubric, codes } = loaded;
    const rules = rubric.deductionRules || {};
    const minC = rules.minimum != null ? toC(rules.minimum) : 0;
    const incC = rules.increment != null ? toC(rules.increment) : 0;
    const warnings = [], errors = [], flags = [], lines = [];
    const sel = selections || {};

    const isOn = (code) => {
      const v = sel[code];
      if (v === true) return true;
      if (typeof v === "number") return v > 0;
      if (v && typeof v === "object") return true;
      return false;
    };

    // Absorption: anything absorbed by a selected code is ignored.
    const absorbedBy = new Map();
    for (const [code, c] of codes) {
      if (isOn(code)) for (const a of c.absorbs || []) if (!absorbedBy.has(a)) absorbedBy.set(a, code);
    }

    const categories = [];
    let totalC = 0, maxC = 0, offTopC = 0;

    for (const cat of rubric.categories) {
      const offTop = cat.offTop === true;
      const capC = offTop ? 0 : toC(cat.cap);
      maxC += capC;
      const catLines = [];
      let zeroed = false;

      for (const group of cat.exclusive || []) {
        const on = group.filter((g) => isOn(g) && !absorbedBy.has(g));
        if (on.length > 1) errors.push(`${on.join(" and ")} are mutually exclusive; select only one.`);
      }

      for (const c of cat.codes) {
        if (!isOn(c.code)) continue;
        const def = codes.get(c.code);
        if (absorbedBy.has(c.code)) {
          warnings.push(`${c.code} ignored: absorbed by ${absorbedBy.get(c.code)}.`);
          continue;
        }
        const v = sel[c.code];
        let pointsC = 0, count = 1, note = "";

        if (def.mode === "once") {
          pointsC = toC(def.deduction);
        } else if (def.mode === "per") {
          count = typeof v === "number" ? Math.floor(v) : 1;
          if (def.maxCount != null && count > def.maxCount) {
            warnings.push(`${c.code}: ${count} occurrences entered, limited to ${def.maxCount}.`);
            count = def.maxCount;
          }
          pointsC = toC(def.deduction) * count;
          if (def.maxPoints != null && pointsC > toC(def.maxPoints)) pointsC = toC(def.maxPoints);
        } else { // custom
          const p = v && typeof v === "object" ? Number(v.points) : NaN;
          note = v && typeof v === "object" ? String(v.note || "").trim() : "";
          if (!(p > 0) || !Number.isFinite(p)) errors.push(`${c.code}: enter a point deduction.`);
          else {
            pointsC = toC(p);
            if (incC === 1 && p !== fromC(pointsC))
              errors.push(`${c.code}: use at most two decimal places.`);
            if (pointsC < minC) errors.push(`${c.code}: deduction ${fmt(pointsC)} is below the ${fmt(minC)} minimum.`);
            if (incC && pointsC % incC !== 0) errors.push(`${c.code}: deduction must be in ${fmt(incC)}-point increments.`);
          }
          if (!note) errors.push(`${c.code}: a note explaining the deduction is required.`);
        }

        if (def.zeroesCategory) zeroed = true;
        if (def.flag) flags.push({ code: c.code, name: def.name });
        catLines.push({ code: c.code, name: def.name, sub: def.sub || null, count, pointsC, note, mode: def.mode });
      }

      // Sub-caps, then category cap.
      const subs = [];
      const rawC = catLines.reduce((a, l) => a + l.pointsC, 0);
      if (offTop) {
        offTopC += rawC;
        categories.push({ id: cat.id, name: cat.name, offTop, rawC, dedC: rawC, deduction: fromC(rawC), subs });
        lines.push(...catLines.map((l) => ({ ...l, category: cat.id })));
        continue;
      }
      let dedC;
      if (cat.subcaps) {
        dedC = 0;
        for (const s of cat.subcaps) {
          const sRaw = catLines.filter((l) => l.sub === s.id).reduce((a, l) => a + l.pointsC, 0);
          const sDed = Math.min(sRaw, toC(s.cap));
          subs.push({ id: s.id, name: s.name, misc: s.misc === true, capC: toC(s.cap), rawC: sRaw, dedC: sDed, capped: sRaw > sDed });
          dedC += sDed;
        }
      } else {
        dedC = rawC;
      }
      if (zeroed) dedC = capC;
      // Regular plus miscellaneous deductions can exceed the section value; the section never drops below 0.
      const overCap = dedC > capC && !zeroed;
      dedC = Math.min(dedC, capC);
      const scoreC = capC - dedC;
      totalC += scoreC;

      categories.push({
        id: cat.id, name: cat.name, capC, rawC, dedC, scoreC, zeroed,
        capped: rawC > dedC && !zeroed, overCap, subs,
        cap: fromC(capC), deduction: fromC(dedC), score: fromC(scoreC),
      });
      lines.push(...catLines.map((l) => ({ ...l, category: cat.id })));
    }

    const floored = offTopC > totalC;
    totalC = Math.max(0, totalC - offTopC);
    return {
      floored, total: fromC(totalC), totalC, max: fromC(maxC), maxC,
      categories, lines, flags, warnings, errors, valid: errors.length === 0,
    };
  }

  // ---------------------------------------------------------------- groups and individual adjustments

  const countOf = (v) => (typeof v === "number" ? Math.floor(v) : v === undefined ? 0 : 1);

  /**
   * Combine a shared (group) selection with one student's individual selection.
   * Per-occurrence codes add their counts; a once/custom code already in the shared
   * selection is not applied twice. Returns { sel, indOnly, split, warnings }.
   */
  function mergeSelections(loaded, shared, individual) {
    const sel = { ...(shared || {}) }, indOnly = new Set(), split = new Map(), warnings = [];
    for (const [code, v] of Object.entries(individual || {})) {
      const def = loaded.codes.get(code);
      if (!def || v === undefined) continue;
      if (sel[code] === undefined) { sel[code] = v; indOnly.add(code); }
      else if (def.mode === "per") { split.set(code, countOf(sel[code])); sel[code] = countOf(sel[code]) + countOf(v); }
      else warnings.push(`${code} is already applied to the whole group, so the individual entry has no effect.`);
    }
    return { sel, indOnly, split, warnings };
  }

  /**
   * Score one student: shared deductions + that student's own codes and point adjustments.
   * adj: { sel: {code: value}, items: [{ points, reason }] }
   * Section caps and the floor at 0 apply to the combined codes; point adjustments come off
   * the total afterwards, and the total never goes below 0.
   * Every line carries source "shared" or "individual".
   */
  function scoreMember(loaded, shared, adj) {
    adj = adj || {};
    const ind = adj.sel || {};
    const m = mergeSelections(loaded, shared, ind);
    const res = score(loaded, m.sel);
    const lines = [], warnings = [...res.warnings, ...m.warnings], errors = [...res.errors];

    for (const l of res.lines) {
      if (m.indOnly.has(l.code)) { lines.push({ ...l, source: "individual" }); continue; }
      if (!m.split.has(l.code)) { lines.push({ ...l, source: "shared" }); continue; }
      // A per-occurrence code counted by both: attribute the group's share first.
      const def = loaded.codes.get(l.code);
      const g = Math.min(m.split.get(l.code), def.maxCount ?? Infinity);
      let gP = toC(def.deduction) * g;
      if (def.maxPoints != null) gP = Math.min(gP, toC(def.maxPoints));
      gP = Math.min(gP, l.pointsC);
      if (g > 0) lines.push({ ...l, count: g, pointsC: gP, source: "shared" });
      const ic = l.count - g, ip = l.pointsC - gP;
      if (ic > 0 && ip > 0) lines.push({ ...l, count: ic, pointsC: ip, source: "individual" });
      else warnings.push(`${l.code}: the individual count adds nothing because the code's limit is already reached.`);
    }

    const items = [];
    (adj.items || []).forEach((it, k) => {
      const raw = it && it.points, reason = String((it && it.reason) || "").trim();
      if ((raw === "" || raw == null) && !reason) return; // blank row: ignore
      const p = Number(raw);
      if (!(p > 0)) errors.push(`Point adjustment ${k + 1}: enter the points to take off.`);
      else if (!/^\d*\.?\d{0,2}$/.test(String(raw).trim())) errors.push(`Point adjustment ${k + 1}: use at most two decimal places.`);
      if (!reason) errors.push(`Point adjustment ${k + 1}: a reason is required (it goes in the comment).`);
      if (p > 0) items.push({ pointsC: toC(p), reason });
    });
    const adjC = items.reduce((a, it) => a + it.pointsC, 0);
    const totalC = Math.max(0, res.totalC - adjC);

    return {
      ...res, lines, items, adjC, totalC, total: fromC(totalC),
      floored: res.floored || res.totalC - adjC < 0, member: true,
      warnings, errors, valid: errors.length === 0,
    };
  }

  // ---------------------------------------------------------------- comments

  function lineText(l) {
    let s = `${l.code} ${l.name}`;
    if (l.mode === "per" && l.count > 1) s += ` (x${l.count})`;
    if (l.note) s += `: ${l.note}`;
    return s + `: -${fmt(l.pointsC)}`;
  }

  /**
   * One line per item, matching the instructor's existing practice.
   * Review flags are reported separately (result.flags), not in the student comment.
   * extraNote: a string, or an array of notes (group comment, then the student's own note).
   * opts.individualLabel: heading above individual items (default "Individual adjustments:").
   */
  function formatComment(result, extraNote, opts) {
    opts = opts || {};
    const out = [`Score: ${fmtGrade(result.totalC)}/${fmtGrade(result.maxC)}`];
    const shared = result.lines.filter((l) => l.source !== "individual");
    const own = result.lines.filter((l) => l.source === "individual");
    const items = result.items || [];
    if (!result.lines.length && !items.length) out.push("No deficiencies noted.");
    for (const cat of result.categories) {
      for (const l of shared.filter((x) => x.category === cat.id)) out.push(lineText(l));
      for (const sub of cat.subs) {
        if (sub.capped) out.push(`${sub.name} deductions capped at ${fmt(sub.capC)}.`);
      }
      if (cat.zeroed && cat.rawC !== cat.capC) {
        out.push(`${cat.name}: category score set to 0.`);
      } else if (cat.overCap || (cat.capped && !cat.subs.some((s) => s.capped))) {
        out.push(`${cat.name}: deductions capped at ${fmt(cat.capC)}.`);
      }
    }
    if (own.length || items.length) {
      out.push(opts.individualLabel || "Individual adjustments:");
      for (const cat of result.categories) for (const l of own.filter((x) => x.category === cat.id)) out.push(lineText(l));
      for (const it of items) out.push(`${it.reason}: -${fmt(it.pointsC)}`);
    }
    if (result.floored) out.push("Score cannot go below 0.");
    const notes = (Array.isArray(extraNote) ? extraNote : [extraNote]).map((n) => String(n || "").trim()).filter(Boolean);
    out.push(...notes);
    return out.join("\n");
  }

  // ---------------------------------------------------------------- roster I/O

  const HEADER = /^\[([A-Za-z_]+)\]\s*$/;
  const MULTILINE_KEYS = new Set(["comments"]);

  /**
   * Parse the LMS grading file. Preserves order, unknown keys, and line endings.
   * Lines after `comments=` belong to the comment until the next [HEADER].
   */
  function parseRoster(text) {
    const eol = text.includes("\r\n") ? "\r\n" : "\n";
    const bom = text.charCodeAt(0) === 0xfeff ? "\ufeff" : "";
    const body = bom ? text.slice(1) : text;
    const rawLines = body.split(/\r?\n/);
    const finalNewline = body.endsWith("\n");
    if (finalNewline) rawLines.pop();

    const preamble = [];
    const blocks = [];
    let cur = null, multiKey = null;

    for (const line of rawLines) {
      const h = HEADER.exec(line);
      if (h) {
        cur = { type: h[1], entries: [], trailing: 0 };
        blocks.push(cur);
        multiKey = null;
        continue;
      }
      if (!cur) { preamble.push(line); continue; }
      if (multiKey) {
        cur.entries[cur.entries.length - 1].value += "\n" + line;
        continue;
      }
      const eq = line.indexOf("=");
      if (eq > 0) {
        const key = line.slice(0, eq);
        cur.entries.push({ key, value: line.slice(eq + 1) });
        if (MULTILINE_KEYS.has(key.toLowerCase())) multiKey = key;
      } else {
        cur.entries.push({ raw: line });
      }
    }

    // Blank lines at the end of a block are separators, not content.
    for (const b of blocks) {
      let n = 0;
      while (b.entries.length) {
        const last = b.entries[b.entries.length - 1];
        if (last.raw === "") { b.entries.pop(); n++; continue; }
        if (last.value != null && MULTILINE_KEYS.has(last.key.toLowerCase()) && /\n\s*$/.test(last.value)) {
          const m = /(\n[ \t]*)+$/.exec(last.value);
          n += (m[0].match(/\n/g) || []).length;
          last.value = last.value.slice(0, m.index);
          continue;
        }
        break;
      }
      b.trailing = n;
    }

    const get = (b, k) => { const e = b.entries.find((x) => x.key === k); return e ? e.value : undefined; };
    const assignment = blocks.find((b) => b.type === "ASSIGNMENT");
    const section = blocks.find((b) => b.type === "SECTION");
    const students = blocks
      .map((b, index) => ({ b, index }))
      .filter((x) => x.b.type === "STUDENT")
      .map(({ b, index }, i) => ({
        index: i, blockIndex: index,
        name: get(b, "name") || "", id: get(b, "id") || "",
        grade: get(b, "grade") || "", comments: get(b, "comments") || "",
        hasComments: get(b, "comments") !== undefined,
      }));

    return {
      eol, bom, finalNewline, preamble, blocks,
      assignment: assignment ? { title: get(assignment, "title") || "", id: get(assignment, "id") || "" } : null,
      section: section ? { title: get(section, "title") || "", instructor: get(section, "instructor") || "", id: get(section, "id") || "" } : null,
      students,
    };
  }

  function setField(block, key, value) {
    const e = block.entries.find((x) => x.key === key);
    if (e) { e.value = value; return; }
    // Insert after grade if present, else at end.
    const gi = block.entries.findIndex((x) => x.key === "grade");
    const entry = { key, value };
    if (gi >= 0) block.entries.splice(gi + 1, 0, entry);
    else block.entries.push(entry);
  }

  /**
   * Write the roster back out. updates: { [studentIndex]: { grade?, comments? } }
   * Untouched students are emitted exactly as read.
   */
  function writeRoster(parsed, updates) {
    const blocks = parsed.blocks.map((b) => ({ ...b, entries: b.entries.map((e) => ({ ...e })) }));
    for (const s of parsed.students) {
      const u = updates && updates[s.index];
      if (!u) continue;
      const b = blocks[s.blockIndex];
      if (u.grade !== undefined) setField(b, "grade", String(u.grade));
      if (u.comments !== undefined) setField(b, "comments", String(u.comments).replace(/\r?\n/g, "\n"));
    }
    const out = [...parsed.preamble];
    for (const b of blocks) {
      out.push(`[${b.type}]`);
      for (const e of b.entries) {
        if (e.raw !== undefined) out.push(e.raw);
        else out.push(...`${e.key}=${e.value}`.split("\n"));
      }
      for (let i = 0; i < b.trailing; i++) out.push("");
    }
    let text = out.join(parsed.eol);
    if (parsed.finalNewline) text += parsed.eol;
    return parsed.bom + text;
  }

  const api = { loadRubric, score, scoreMember, mergeSelections, formatComment, parseRoster, writeRoster, fmtGrade, expandRange };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.GradingCore = api;
})(typeof window !== "undefined" ? window : this);
