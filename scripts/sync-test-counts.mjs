#!/usr/bin/env node
// Keep the test-count claims in README.md / README.zh-CN.md honest.
//
// The review loop fixed the same "README says N tests, the suite collects M"
// drift three times by hand.  A number a human has to remember to bump is a
// number that will rot, so this script is the single source of truth:
//
//   node scripts/sync-test-counts.mjs          # verify (default) — exits 1 on drift
//   node scripts/sync-test-counts.mjs --write  # rewrite the numbers in place
//
// The total comes from `pytest --collect-only -q` (platform independent).  The
// "Windows: X passed / Y skipped" split is platform specific, so it is only
// checked for arithmetic consistency (X + Y === total), never re-derived here.

import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = join(dirname(fileURLToPath(import.meta.url)), "..");
const write = process.argv.includes("--write");

function pythonCommand() {
  // Prefer the interpreter npm was run with; fall back to the usual names.
  const candidates = process.env.PYTHON ? [process.env.PYTHON] : [];
  candidates.push("python", "python3");
  for (const candidate of candidates) {
    try {
      execFileSync(candidate, ["--version"], { stdio: "ignore" });
      return candidate;
    } catch {
      continue;
    }
  }
  throw new Error("no python interpreter found (set PYTHON=... to point at one)");
}

function collectedTotal() {
  const python = pythonCommand();
  const output = execFileSync(
    python,
    ["-m", "pytest", "skills/proj-doc-builder/tests", "--collect-only", "-q"],
    { cwd: repoRoot, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] },
  );
  const match = output.match(/(\d+)\s+tests?\s+collected/i);
  if (!match) {
    throw new Error(`could not parse the collected test count from:\n${output.slice(-500)}`);
  }
  return Number(match[1]);
}

// Each rule finds one documented number; `expected` is what the text must say.
const rules = [
  {
    file: "README.md",
    label: "repo-tree comment",
    pattern: /(#\s*)(\d+)(\s*pytest cases \+ conftest\.py)/,
    expected: (total) => total,
  },
  {
    file: "README.md",
    label: "pytest invocation comment",
    pattern: /(the Python tools \()(\d+)(\s*cases\))/,
    expected: (total) => total,
  },
  {
    file: "README.md",
    label: "headline test count",
    pattern: /(\*\*)(\d+)(\s*tests\*\*)/,
    expected: (total) => total,
  },
  {
    file: "README.md",
    label: "windows split (passed)",
    pattern: /(Windows:\s*)(\d+)(\s*passed)/,
    expected: null, // consistency-only
  },
  {
    file: "README.md",
    label: "windows split (skipped)",
    pattern: /(\/\s*)(\d+)(\s*skipped)/,
    expected: null, // consistency-only
  },
  {
    file: "README.zh-CN.md",
    label: "repo-tree comment",
    pattern: /(#\s*)(\d+)(\s*条 pytest 用例)/,
    expected: (total) => total,
  },
  {
    file: "README.zh-CN.md",
    label: "headline test count",
    pattern: /(\*\*)(\d+)(\s*个用例\*\*)/,
    expected: (total) => total,
  },
  {
    file: "README.zh-CN.md",
    label: "windows split (passed)",
    pattern: /(Windows：\s*)(\d+)(\s*passed)/,
    expected: null,
  },
  {
    file: "README.zh-CN.md",
    label: "windows split (skipped)",
    pattern: /(\/\s*)(\d+)(\s*skipped)/,
    expected: null,
  },
];

const total = collectedTotal();
const documents = new Map();
const problems = [];
const windowsSplit = {};

for (const rule of rules) {
  if (!documents.has(rule.file)) {
    documents.set(rule.file, readFileSync(join(repoRoot, rule.file), "utf8"));
  }
  const text = documents.get(rule.file);
  const match = text.match(rule.pattern);
  if (!match) {
    problems.push(`${rule.file}: could not find the ${rule.label} (pattern ${rule.pattern})`);
    continue;
  }
  const actual = Number(match[2]);
  if (rule.expected) {
    const wanted = rule.expected(total);
    if (actual !== wanted) {
      problems.push(
        `${rule.file}: ${rule.label} says ${actual}, but pytest collects ${wanted}`,
      );
      documents.set(rule.file, text.replace(rule.pattern, `$1${wanted}$3`));
    }
  } else {
    const key = `${rule.file}:${rule.label}`;
    windowsSplit[key] = actual;
  }
}

// passed + skipped must equal the collected total (the split is Windows-only,
// but the arithmetic holds on every platform).
for (const file of ["README.md", "README.zh-CN.md"]) {
  const passed = windowsSplit[`${file}:windows split (passed)`];
  const skipped = windowsSplit[`${file}:windows split (skipped)`];
  if (passed === undefined || skipped === undefined) continue;
  if (passed + skipped !== total) {
    problems.push(
      `${file}: Windows split ${passed} passed + ${skipped} skipped = ${
        passed + skipped
      }, but ${total} tests are collected`,
    );
    const text = documents.get(file);
    const fixed = text
      .replace(/(Windows:\s*)(\d+)(\s*passed)/, `$1${total - skipped}$3`)
      .replace(/(Windows：\s*)(\d+)(\s*passed)/, `$1${total - skipped}$3`);
    documents.set(file, fixed);
  }
}

if (problems.length === 0) {
  console.log(`ok   test counts are in step with pytest (${total} collected)`);
  process.exit(0);
}

if (write) {
  for (const [file, text] of documents) {
    writeFileSync(join(repoRoot, file), text, "utf8");
  }
  console.log(`wrote corrected test counts (${total} collected):`);
  for (const problem of problems) console.log(`  fixed ${problem}`);
  process.exit(0);
}

console.error(`test-count drift detected (pytest collects ${total}):`);
for (const problem of problems) console.error(`  ${problem}`);
console.error("\nrun `node scripts/sync-test-counts.mjs --write` to update the READMEs");
process.exit(1);
