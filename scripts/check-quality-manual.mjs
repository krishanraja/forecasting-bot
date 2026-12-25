#!/usr/bin/env node
// Fails when the quality manual says something about this repository that is not true.
//
//   node <this file> [path/to/QUALITY_MANUAL.md]
//   node <this file> --self-test
//
// It proves four things about every part under "## The parts":
//   1. the part has every field a person needs to improve it;
//   2. every repository path, script file and npm script it names exists;
//   3. every command in a "Blocks the merge" group is run by a pull request job that can fail it, every command in a
//      "Runs after the merge" group is run when main moves, and no "Run by hand" command is run by either;
//   4. a part with no check says "None yet", with what the check should be.
// A job or step with an `if:` it does not recognise, or a workflow that only some files start, counts as not run.
// It does not judge quality. It cannot tell whether GitHub refuses a red merge, whether a test runner's own settings
// leave a named test out, or whether the sentence beside a command describes it. A reader still checks those.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const FIELDS = ['Bar', 'Good', 'Bad', 'Check', 'Judge', 'Last result', 'Raise it', 'Stop when'];
const STATES = ['Blocks the merge:', 'Runs after the merge:', 'Run by hand:', 'None yet:'];
const HOMES = ['docs/QUALITY_MANUAL.md', 'docs/current/quality-manual.md', 'project-documentation/08_QUALITY_MANUAL.md',
  'project-documentation/QUALITY_MANUAL.md', 'docs-internal/QUALITY_MANUAL.md', 'QUALITY_MANUAL.md'];
const RUNNER = /^(?:npm|npx|node|python|pytest|bash|sh|deno|pnpm|yarn|make|uv)$/;

const ticks = (text) => [...text.matchAll(/`([^`\n]+)`/g)].map((m) => m[1].trim());
const read = (file) => readFileSync(file, 'utf8').replace(/\r\n/g, '\n');
const isPath = (t) => /^\.?[\w@-][\w.@-]*(?:\/[\w.@\[\]()-]+)+\/?$/.test(t) && !/^(?:https?:|krishanraja\/|origin\/)/.test(t);

function scriptsOf(root) {
  const file = join(root, 'package.json');
  return existsSync(file) ? JSON.parse(read(file)).scripts ?? {} : {};
}

/** One command as plain words: settings, flags and quotes dropped, and each way of writing the same thing made one. */
function words(command) {
  let list = command.trim().split(/\s+/).map((w) => w.replace(/^["']|["']$/g, '').replace(/^\.\//, ''));
  while (/^\w+=/.test(list[0] ?? '') || ['cross-env', 'env', 'exec', 'time'].includes(list[0])) list.shift();
  list = list.map((w) => (/^python(?:3(?:\.\d+)?)?$|^py$/.test(w) ? 'python' : w));
  if (list[0] === 'uv' && list[1] === 'run') list = list.slice(2);
  if (list[0] === 'python' && list.includes('-m')) list = [...list.slice(list.indexOf('-m') + 1)].map((w, i) => (i === 0 ? `-m:${w}` : w));
  if (list[0] === 'pytest') list[0] = '-m:pytest';
  if (list[0] === 'node' && list.includes('--test')) list = ['node:test', ...list.slice(1)];
  list = list.filter((w) => !/^-(?!m:)/.test(w) && w !== 'discover');
  if (list[0] === 'npm' && list[1] === 'test') list = ['npm', 'run', 'test', ...list.slice(2)];
  if (list[0] === 'npm' && list[1] === 'run-script') list[1] = 'run';
  return list;
}
const split = (shell) => shell.replace(/\\\n/g, ' ').replace(/^\s*#.*$/gm, '').split(/\n|&&|\|\||;|\|/).map((s) => s.trim()).filter(Boolean);
const isCommand = (list) => RUNNER.test(list[0] ?? '') || /^-m:|^node:test$/.test(list[0] ?? '');

/** Every command some shell text runs, and every command inside the npm scripts and shell files it calls. */
function expand(shell, root, scripts) {
  const seen = new Map();
  const queue = split(shell);
  while (queue.length) {
    const list = words(queue.pop());
    const key = list.join(' ');
    if (!key || seen.has(key)) continue;
    seen.set(key, list);
    if (list[0] === 'npm' && list[1] === 'run') queue.push(...split(scripts[list[2]] ?? ''));
    const file = /^(?:bash|sh)$/.test(list[0]) ? list[1] : /\.sh$/.test(list[0]) ? list[0] : null;
    if (file && isPath(file) && existsSync(join(root, file))) queue.push(...split(read(join(root, file))));
  }
  return [...seen.values()];
}

const glob = (pattern) => new RegExp(`^${pattern.replace(/\*\*\/|\*\*|\*|[.+^$()|[\]\\?{}]/g, (t) =>
  (t === '**/' ? '(?:.*/)?' : t === '**' ? '.*' : t === '*' ? '[^/]*' : `\\${t}`))}$`);
const takesIn = (ran, asked) => ran === asked || asked.startsWith(`${ran.replace(/\/$/, '')}/`) || (ran.includes('*') && glob(ran).test(asked));
const TESTS = (list) => /^-m:(?:pytest|unittest)$|^node:test$/.test(list[0]) || (list[0] === 'npx' && /^(?:vitest|jest)$/.test(list[1] ?? ''));

/** Whether a command that ran covers the command that was claimed. */
function covers(ran, asked) {
  const head = ran.findIndex((w, i) => w !== asked[i]);
  if (head === -1) return ran.length === asked.length || TESTS(ran);
  if (!TESTS(ran) || !TESTS(asked) || ran[0] !== asked[0]) {
    // More words after the claimed ones are only more input to the same script; fewer words claimed than run is a true claim.
    return asked.every((w, i) => ran[i] === w);
  }
  const base = ran[0] === 'npx' ? (ran[2] === 'run' ? 3 : 2) : 1;
  const [did, want] = [ran.slice(base), asked.slice(base)];
  return want.length > 0 && want.every((w) => did.some((d) => takesIn(d, w)));
}

const value = (block, name) => block.match(new RegExp(`^\\s*(?:- )?${name}:[ \\t]*(.*)$`, 'm'))?.[1].trim();
const condition = (block) => (value(block, 'if') ?? '').replace(/^\$\{\{\s*|\s*\}\}$/g, '').trim();
const ALWAYS = ['', 'always()', '!cancelled()', 'success()'];
const RUNS = {
  // Only a condition known to hold on a pull request, and only a failure that counts, can block a merge.
  pull: (block) => [...ALWAYS, "github.event_name == 'pull_request'"].includes(condition(block)) && [undefined, 'false'].includes(value(block, 'continue-on-error')),
  main: (block) => condition(block) !== 'false' && !/event_name == '(?!push')|ref != 'refs\/heads\/main'/.test(condition(block)),
};

/** The shell a workflow runs for an event: its live jobs, their live steps, and only what follows `run:`. */
function shellOf(text, runs) {
  const body = text.split(/^jobs:\s*$/m)[1] ?? '';
  const jobs = new Map(body.split(/^(?= {2}[\w-]+:\s*$)/m).filter((job) => /^ {2}[\w-]+:\s*$/m.test(job.split('\n', 1)[0])).map((job) => {
    const [head, ...rest] = job.split(/^ {4}steps:\s*$/m);
    return [job.trim().split(':')[0], { head, steps: rest.join('').split(/^(?= {4,6}- )/m) }];
  }));
  const needs = ({ head }) => head.match(/^ {4}needs:([\s\S]*?)(?=^ {4}\w|(?![\s\S]))/m)?.[1].match(/[\w-]*\w/g) ?? [];
  const live = new Set([...jobs].filter(([, { head }]) => runs(head)).map(([name]) => name));
  // A job that waits for one that never ran is skipped too.
  for (let size = -1; size !== live.size;) {
    size = live.size;
    for (const name of live) if (needs(jobs.get(name)).some((other) => !live.has(other))) live.delete(name);
  }
  return [...live].flatMap((name) => jobs.get(name).steps).filter(runs)
    .map((step) => step.match(/^( *)(?:- )?run:[ \t]*(?:[|>][+-]?[ \t]*\n)?(.*(?:\n(?:\1 +.*|[ \t]*(?=\n|$)))*)/m)?.[2] ?? '').join('\n');
}

function workflows(root, scripts) {
  const dir = join(root, '.github/workflows');
  const files = !existsSync(dir) ? [] : readdirSync(dir).filter((f) => /\.ya?ml$/.test(f))
    // Comments are not commands: a check named only in a comment does not run.
    .map((f) => read(join(dir, f)).replace(/^\s*#.*\n/gm, ''));
  const starts = (text) => text.match(/^["']?on["']?:([\s\S]*?)(?=^[a-z]|(?![\s\S]))/m)?.[1] ?? '';
  // A path filter lets some pull requests past, so a workflow that has one proves nothing here.
  const onPull = files.filter((t) => /\bpull_request\b/.test(starts(t)) && !/\bpaths(?:-ignore)?:/.test(starts(t)));
  const onMain = files.filter((t) => /\bpush\b/.test(starts(t)) && !/\bbranches:(?![^\n]*\bmain\b)[^\n]*\[/.test(starts(t)));
  const all = (list, runs) => expand(list.map((t) => shellOf(t, runs)).join('\n'), root, scripts);
  return { pull: all(onPull, RUNS.pull), main: all(onMain, RUNS.main) };
}

export function check(root, rel) {
  const problems = [];
  const file = join(root, rel);
  if (!existsSync(file)) return [`${rel}: there is no quality manual here`];
  const body = read(file);
  const scripts = scriptsOf(root);
  const flows = workflows(root, scripts);

  for (const token of new Set(ticks(body))) {
    const run = token.match(/\bnpm run ([\w:.-]+)/);
    if (run && !scripts[run[1]]) problems.push(`names \`${token}\`, but package.json has no script "${run[1]}"`);
    if (isPath(token) && !existsSync(join(root, token))) problems.push(`names \`${token}\`, which does not exist`);
    // The files inside a command. A git command may name one that is only in history.
    if (/\s/.test(token) && !token.startsWith('git ')) for (const word of token.split(/\s+/)) {
      if (isPath(word) && /\.\w+$/.test(word) && !existsSync(join(root, word))) problems.push(`names \`${token}\`, but ${word} does not exist`);
    }
  }
  for (const m of body.matchAll(/\]\(([^)#\s]+)(?:#[^)]*)?\)/g)) {
    if (/^[a-z]+:/i.test(m[1])) continue;
    if (!existsSync(resolve(dirname(file), decodeURIComponent(m[1])))) problems.push(`links to ${m[1]}, which does not exist`);
  }

  const start = body.search(/^## The parts\s*$/m);
  if (start < 0) return [...problems, 'has no "## The parts" section'].map((p) => `${rel}: ${p}`);
  const rest = body.slice(start).replace(/^## The parts\s*$/m, '');
  const end = rest.search(/^## /m);
  const parts = (end < 0 ? rest : rest.slice(0, end)).split(/^### /m).slice(1);
  if (!parts.length) problems.push('lists no parts');
  for (const part of parts) {
    const name = part.split('\n', 1)[0].trim();
    const field = (label) => part.match(new RegExp(`^- \\*\\*${label}\\.\\*\\*\\s*([\\s\\S]*?)(?=^- \\*\\*|(?![\\s\\S]))`, 'm'))?.[1].trim();
    for (const label of FIELDS) if (!field(label)) problems.push(`"${name}" has no ${label}`);
    const text = field('Check');
    if (!text) continue;
    if (!STATES.some((s) => text.startsWith(s))) { problems.push(`"${name}": Check must start with one of: ${STATES.join(' ')}`); continue; }
    // An entry may hold several groups, each opened by its own label. Every one of them is a claim.
    const groups = text.split(new RegExp(`(${STATES.join('|')})`)).slice(1);
    for (let i = 0; i < groups.length; i += 2) {
      const label = groups[i];
      if (label === 'None yet:') {
        if (!/\w{3}/.test(groups[i + 1])) problems.push(`"${name}": says "none yet" and not what the check should be`);
        continue;
      }
      const commands = ticks(groups[i + 1]).flatMap((t) => split(t).map((c) => ({ shown: c, list: words(c) }))).filter(({ list }) => isCommand(list));
      const says = `"${name}": says "${label.slice(0, -1).toLowerCase()}"`;
      if (!commands.length) { problems.push(`${says} and names no command`); continue; }
      const ran = (where, list) => where.some((did) => covers(did, list));
      for (const { shown, list } of commands) {
        if (label === 'Run by hand:') {
          if (ran(flows.pull, list) || ran(flows.main, list)) problems.push(`${says}, but a workflow runs \`${shown}\``);
        } else if (!ran(label === 'Blocks the merge:' ? flows.pull : flows.main, list)) problems.push(`${says}, but no such workflow runs \`${shown}\``);
      }
    }
  }
  return problems.map((p) => `${rel}: ${p}`);
}

function selfTest() {
  const good = ['# Manual', '', '## The parts', '', '### The page', '', '- **Bar.** Readable.', '- **Good.** One.', '- **Bad.** Two.',
    '- **Check.** Blocks the merge: `npm run qa:page`.', '- **Judge.** A reader.', '- **Last result.** Not run.', '- **Raise it.** Fix the worst.',
    '- **Stop when.** It passes twice.', '', '## After', ''].join('\n');
  const flow = 'on:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  a:\n    steps:\n      - run: npm run verify\n';
  // One file that runs a job on pull requests and another only on main.
  const both = `${flow}  b:\n    needs: a\n    if: github.ref == 'refs/heads/main'\n    steps:\n      - name: Slow\n        run: |\n          npm run slow\n  c:\n    needs: [a, b]\n    steps:\n      - run: npm run other\n`;
  const claim = (text) => good.replace('Blocks the merge: `npm run qa:page`.', text);
  const runs = (...lines) => flow.replace('- run: npm run verify', `- run: |\n${lines.map((l) => `          ${l}`).join('\n')}`);
  const no = 'no such workflow runs';
  const cases = [
    ['a true manual', good, flow, null],
    ['a missing field', good.replace('- **Bad.** Two.\n', ''), flow, 'has no Bad'],
    ['a blocking claim nothing runs', good, flow.replace('npm run verify', 'npm run other'), no],
    ['a blocking claim that runs only on main', good, flow.replace('  pull_request:\n', ''), no],
    ['a check named only in a comment', good, flow.replace('- run: npm run verify', '- run: npm run other\n      # npm run verify'), no],
    ['a check named only in a shell comment', good, runs('npm run other', '# npm run verify'), no],
    ['a script that does not exist', good.replace('qa:page', 'qa:gone'), flow, 'has no script "qa:gone"'],
    ['a file that does not exist', good.replace('Readable.', 'See `src/gone.ts`.'), flow, 'does not exist'],
    ['a script file that does not exist inside a command', good.replace('Fix the worst.', 'Run `python tools/gone.py`.'), flow, 'tools/gone.py does not exist'],
    ['a file only in history', good.replace('Fix the worst.', 'Read `git show 0fe109cc:tools/gone.py`.'), flow, null],
    ['a link to nothing', good.replace('Fix the worst.', 'See [it](gone.md).'), flow, 'links to gone.md'],
    ['a vague check', claim('We look at it.'), flow, 'Check must start with'],
    ['a blocking claim with no command', claim('Blocks the merge: the tests.'), flow, 'names no command'],
    ['no check and no idea of one', claim('None yet:'), flow, 'not what the check should be'],
    ['every kind of true claim', claim('Blocks the merge: `npm run qa:page`. Runs after the merge: `npm run slow` and `node slow.mjs`. Run by hand: `npm run qa:page:live`.'), both, null],
    ['a blocking claim for a job that runs only on main', claim('Blocks the merge: `npm run slow`.'), both, `${no} \`npm run slow\``],
    ['a blocking claim for a job that waits on one', claim('Blocks the merge: `npm run other`.'), both, `${no} \`npm run other\``],
    ['a blocking claim for a step that runs only on main', good, flow.replace('- run:', "- if: github.ref == 'refs/heads/main'\n        run:"), no],
    ['a blocking claim for a step allowed to fail', good, flow.replace('- run:', '- continue-on-error: true\n        run:'), no],
    ['a blocking claim for a workflow only some files start', good, flow.replace('pull_request:', 'pull_request:\n    paths: [docs/**]'), no],
    ['one false command beside a true one', claim('Blocks the merge: `npm run qa:page` and `npm run slow`.'), both, `${no} \`npm run slow\``],
    ['a second, false blocking claim', claim('Blocks the merge: `npm run qa:page`. Blocks the merge: `npm run qa:page:live`.'), both, `${no} \`npm run qa:page:live\``],
    ['a longer script name that starts the same', claim('Blocks the merge: `npm run qa:page:live`.'), flow, no],
    ['a false claim after the merge', claim('Runs after the merge: `npm run qa:page:live`.'), both, no],
    ['a by-hand check that a workflow runs', claim('Run by hand: `npm run slow`.'), both, 'but a workflow runs `npm run slow`'],
    ['no parts', '# Manual\n\n## The parts\n', flow, 'lists no parts'],
    ['a Python script', claim('Blocks the merge: `python tools/check.py`.'), runs('python3 tools/check.py --strict'), null],
    ['a Python script nothing runs', claim('Blocks the merge: `python tools/check.py`.'), runs('python3 tools/other.py'), no],
    ['one test out of all of them', claim('Blocks the merge: `python -m pytest tests/a_test.py`.'), runs('pytest -q'), null],
    ['one test in a folder that runs', claim('Blocks the merge: `pytest tests/a_test.py`.'), runs('python -m pytest tests'), null],
    ['a test in a folder that does not run', claim('Blocks the merge: `pytest tests/a_test.py`.'), runs('python -m pytest other'), no],
    ['every test claimed when one runs', claim('Blocks the merge: `pytest`.'), runs('echo pytest'), no],
    ['a Node test taken in by a pattern', claim('Blocks the merge: `node --test tests/a.test.mjs`.'), runs('node --test tests/*.test.mjs'), null],
    ['a Node test left out by a pattern', claim('Blocks the merge: `node --test tools/a.test.mjs`.'), runs('node --test tests/*.test.mjs'), no],
    ['a check inside a shell file', claim('Blocks the merge: `python tools/check.py`.'), runs('bash tools/all.sh'), null],
    ['a check run with a setting before it', claim('Blocks the merge: `node tools/check.mjs`.'), runs('CI=1 node tools/check.mjs && echo done'), null],
  ];
  let failed = 0;
  for (const [name, manual, workflow, want] of cases) {
    const root = mkdtempSync(join(tmpdir(), 'quality-manual-'));
    try {
      for (const d of ['.github/workflows', 'docs', 'tools', 'tests']) mkdirSync(join(root, d), { recursive: true });
      for (const f of ['tools/check.py', 'tools/other.py', 'tools/check.mjs', 'tools/a.test.mjs', 'tests/a_test.py', 'tests/a.test.mjs']) writeFileSync(join(root, f), '');
      writeFileSync(join(root, 'tools/all.sh'), '# everything\npython tools/check.py\n');
      writeFileSync(join(root, 'package.json'), JSON.stringify({ scripts: { verify: 'npm run qa:page', 'qa:page': 'node page.mjs', 'qa:page:live': 'node live.mjs', slow: 'node slow.mjs', other: 'node other.mjs' } }));
      writeFileSync(join(root, '.github/workflows/ci.yml'), workflow);
      writeFileSync(join(root, 'docs/QUALITY_MANUAL.md'), manual);
      const found = check(root, 'docs/QUALITY_MANUAL.md');
      const ok = want === null ? found.length === 0 : found.some((p) => p.includes(want));
      if (!ok) { failed += 1; console.error(`FAIL ${name}: wanted ${want ?? 'no problem'}, got ${JSON.stringify(found)}`); }
    } finally { rmSync(root, { recursive: true, force: true }); }
  }
  console.log(`${cases.length - failed} of ${cases.length} self-test cases passed`);
  return failed;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv.includes('--self-test')) process.exit(selfTest() ? 1 : 0);
  let root = dirname(fileURLToPath(import.meta.url));
  while (!existsSync(join(root, '.git')) && dirname(root) !== root) root = dirname(root);
  const rel = process.argv[2] ?? HOMES.find((h) => existsSync(join(root, h))) ?? HOMES[0];
  const problems = check(root, rel);
  for (const p of problems) console.error(p);
  if (problems.length) process.exit(1);
  console.log(`${rel}: every part is complete, every path and script it names exists, and every check runs when it says`);
}
