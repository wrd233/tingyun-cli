import { execFileSync } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { join, resolve, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { findPython, buildChildEnv, resolveCommand } from './dsh-plugin-tingyun/platform.js'
import { build } from './dsh-plugin-tingyun/scripts/build.mjs'
import { packPlugin } from './dsh-plugin-tingyun/scripts/pack.mjs'

const repo = resolve(import.meta.dirname, '..')
const temp = mkdtempSync(join(tmpdir(), 'ty-check-'))
const extra = {
  PYTHONPATH: join(repo, 'src'), PYTHONDONTWRITEBYTECODE: '1',
  PYTHONPYCACHEPREFIX: join(temp, 'pycache'), DSH_TELEMETRY_DISABLED: '1',
  npm_config_offline: 'true', npm_config_update_notifier: 'false',
}
for (const name of ['TY_PLAYWRIGHT', 'PLAYWRIGHT_BROWSERS_PATH', 'TY_BROWSER_EXECUTABLE', 'TY_DSH_BIN', 'TY_PYTHON',
  'TY_PROVIDER_TRANSPORT',
  'DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR']) {
  if (process.env[name] !== undefined) extra[name] = process.env[name]
}
const env = buildChildEnv(process.env, extra)
function run(cmd, args, capture = false) {
  const resolved = resolveCommand(cmd, args)
  return execFileSync(resolved.command, resolved.args, {
    ...resolved.options, cwd: repo, env, windowsHide: true,
    ...(capture ? { encoding: 'utf8', stdio: 'pipe' } : { stdio: 'inherit' }),
  })
}

function docs() {
  const schemas = readdirSync(join(repo, 'schemas')).filter(file => file.endsWith('.json'))
  for (const schema of schemas) JSON.parse(readFileSync(join(repo, 'schemas', schema), 'utf8'))
  let count = 0
  const files = new Set(run('git', ['ls-files', '-z', '*.md'], true).split('\0').filter(Boolean))
  files.add('integrations/README.md')
  files.add('validation/gateway-offline.md')
  for (const file of files) {
    const text = readFileSync(join(repo, file), 'utf8')
    for (const match of text.matchAll(/\]\(([^)\s]+)\)/g)) {
      const href = match[1]
      if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(href)) continue
      const local = href.split(/[?#]/, 1)[0]
      if (!local) continue
      if (!existsSync(resolve(repo, dirname(file), decodeURIComponent(local)))) throw Error('broken local link in ' + file)
      count++
    }
  }
  console.log(schemas.length + ' schemas and ' + count + ' local file links PASS')
}

function nodeTests(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    if (entry.name.startsWith('.') || ['node_modules', 'backend', '__pycache__'].includes(entry.name)) return []
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return nodeTests(path)
    return entry.isFile() && /\.test\.[cm]?js$/.test(entry.name) ? [path] : []
  })
}

// Preserve every real failure and still run independent gates. One unavailable
// platform primitive in the legacy Python suite must not hide the Node checks.
async function gate(label, work) {
  try { await work() }
  catch (err) { process.exitCode = 1; console.error(label + ': ' + err.message) }
}
try {
  if (process.argv.length > 2) throw Error('check-offline.mjs 无需额外参数')
  let python
  await gate('Python', async () => { python = await findPython() })
  if (python) {
    await gate('pytest', () => run(python, ['-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider']))
    await gate('protocol', () => run(python, ['-B', 'research/tools/check_protocol_consistency.py']))
    await gate('transitions', () => run(python, ['-B', 'research/tools/generate_transition_reference.py', '--check']))
    await gate('research', () => run(python, ['-B', 'research/tools/research_views.py', 'check']))
    await gate('compileall', () => run(python, ['-X', 'pycache_prefix=' + join(temp, 'pycache'), '-m', 'compileall', '-q', 'src']))
  }
  await gate('docs', docs)
  await gate('diff', () => run('git', ['--no-pager', 'diff', '--check']))
  await gate('build', () => console.log('Node syntax checks PASS: ' + build()))
  await gate('node tests', () => {
    const tests = [...nodeTests(join(repo, 'integrations')), ...nodeTests(join(repo, 'tests'))].sort()
    if (!tests.length) throw Error('缺少 Node 集成回归测试')
    run(process.execPath, ['--test', ...tests])
  })
  await gate('pack', () => console.log('Self-contained package PASS: ' + JSON.stringify(packPlugin(temp))))
  // The E2E program itself distinguishes unavailable optional dependencies
  // from broken explicitly requested ones; never skip it pre-emptively here.
  for (const args of [[], ['--managed'], ['--profile']])
    await gate('E2E ' + (args[0] || 'proxy'), () => run(process.execPath, ['integrations/offline.mjs', ...args]))
} catch (err) {
  console.error(err.message)
  process.exitCode = 1
} finally {
  rmSync(temp, { recursive: true, force: true })
}
