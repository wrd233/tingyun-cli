import test, { after } from 'node:test'
import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { execFile } from 'node:child_process'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { chmod, lstat, mkdir, mkdtemp, readFile, readdir, realpath, rm, symlink, writeFile } from 'node:fs/promises'
import net from 'node:net'
import { tmpdir } from 'node:os'
import { basename, delimiter, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import { gunzipSync } from 'node:zlib'
import { atomicWritePrivate, buildChildEnv, findPython, resolveCommand, securePath, securePathsBatch } from '../dsh-plugin-tingyun/platform.js'
import { packPlugin, stageDistTree } from '../dsh-plugin-tingyun/scripts/pack.mjs'
import { writeMarketSite } from '../dsh-plugin-tingyun/scripts/market-index.mjs'
import { registerSkills, skillFiles } from '../dsh-plugin-tingyun/skills.js'
import { formatRuntimeContextLine, TINGYUN_PROMPT_SECTION, TINGYUN_RUNTIME_CONTEXT_NAME } from '../dsh-plugin-tingyun/prompt.js'

const repo = resolve(import.meta.dirname, '../..')
const temp = await mkdtemp(join(tmpdir(), 'ty-node-check-'))
const home = join(temp, 'private')
const win = process.platform === 'win32'
const run = promisify(execFile)
// node --test gives this file its own process; never inherit a real profile.
for (const key of Object.keys(process.env))
  if (/^(?:TY_|TINGYUN_|DSH_)/i.test(key)) delete process.env[key]
Object.assign(process.env, { TY_HOME: home, TY_PROVIDER_TRANSPORT: 'tcp', DSH_HOME: join(temp, 'dsh') })
after(() => rm(temp, { recursive: true, force: true }))
const { startCredentialProvider } = await import('../dsh-plugin-tingyun/index.js')
const { ensurePrivateHome, gatewayKey, providerFilePath, providerReady } = await import('../dsh-plugin-tingyun/runtime.js')
await ensurePrivateHome()
const meta = async file => JSON.parse(await readFile(file, 'utf8'))
const marker = () => randomBytes(12).toString('hex')
async function freePort() {
  const server = net.createServer()
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const { port } = server.address()
  await new Promise(done => server.close(done))
  return port
}
function request(port, line) {
  return new Promise((done, fail) => {
    const socket = net.createConnection({ host: '127.0.0.1', port })
    const chunks = []
    socket.setTimeout(3000, () => { socket.destroy(); fail(Error('local provider did not terminate response')) })
    socket.once('connect', () => socket.end(line))
    socket.on('data', chunk => chunks.push(chunk))
    socket.on('error', err => { if (err.code !== 'ECONNRESET') fail(err) })
    socket.on('close', () => done(Buffer.concat(chunks).toString()))
  })
}
const frame = data => JSON.stringify(data) + '\n'

test('loopback provider: authenticated current/refresh; rejects mismatched and oversized frames without touching credentials', async t => {
  const reads = []
  const mock = { base: 'https://fixture.invalid', account: marker(), token: marker(), password: marker() }
  const provider = await startCredentialProvider(op => { reads.push(op); return { ...mock, token: mock.token + op } })
  t.after(() => provider.close())
  const desc = await meta(provider.file)
  assert.deepEqual([desc.version, desc.transport, desc.host, desc.pid], [1, 'loopback-tcp', '127.0.0.1', process.pid])
  assert.ok(Number.isInteger(desc.port) && desc.port > 0 && desc.port < 65536)
  assert.ok(/^[a-f0-9]{64}$/.test(desc.secret))
  assert.equal(provider.file, providerFilePath(''))
  if (!win) assert.equal((await lstat(provider.file)).mode & 0o777, 0o600)
  for (const op of ['current', 'refresh']) {
    const out = JSON.parse(await request(desc.port, frame({ secret: desc.secret, op })))
    assert.deepEqual(Object.keys(out).sort(), ['account', 'base', 'token'])
    assert.ok(out.base === mock.base && out.account === mock.account && out.token === mock.token + op)
  }
  assert.deepEqual(reads, ['current', 'refresh'])
  for (const data of [
    { op: 'current', secret: 'invalid' }, { op: 'refresh', secret: 'x'.repeat(64) },
    { op: 'current', secret: desc.secret, pad: ' '.repeat(257) },
  ]) assert.ok((await request(desc.port, frame(data))).length === 0, 'invalid request returned bytes')
  assert.deepEqual(reads, ['current', 'refresh'])
  await provider.close()
  assert.ok(!existsSync(provider.file))
})

test('default provider in use: alternate web-port descriptor is independent; closing it does not remove the first', async t => {
  const first = await startCredentialProvider(() => ({ account: 'fixture-one' }), { port: '' })
  t.after(() => first.close())
  const webPort = await freePort()
  const second = await startCredentialProvider(() => ({ account: 'fixture-two' }), { port: '', webPort })
  t.after(() => second.close())
  const a = await meta(first.file), b = await meta(second.file)
  assert.equal(basename(first.file), 'provider.json')
  assert.equal(basename(second.file), 'provider-' + webPort + '.json')
  assert.equal(second.providerPort, String(webPort))
  assert.notEqual(a.port, b.port)
  assert.ok(a.secret !== b.secret)
  assert.ok(!(await request(a.port, frame({ op: 'current', secret: b.secret }))).length)
  assert.equal(JSON.parse(await request(b.port, frame({ op: 'current', secret: b.secret }))).account, 'fixture-two')
  await assert.rejects(() => startCredentialProvider(() => ({}), { port: '', webPort }))
  await second.close()
  assert.ok(!existsSync(second.file))
  assert.ok((await meta(first.file)).secret === a.secret)
  assert.equal(JSON.parse(await request(a.port, frame({ op: 'current', secret: a.secret }))).account, 'fixture-one')
})

test('stale descriptor can be reclaimed, and an old handle cannot unlink a replacement', async t => {
  const file = providerFilePath('21731')
  const stale = { version: 1, transport: 'loopback-tcp', host: '127.0.0.1', port: await freePort(),
    pid: process.pid, secret: randomBytes(32).toString('hex') }
  await atomicWritePrivate(file, frame(stale))
  t.after(() => rm(file, { force: true }))
  const provider = await startCredentialProvider(() => ({}), { port: '21731' })
  t.after(() => provider.close())
  const owner = await meta(file)
  assert.ok(owner.secret !== stale.secret)
  const replacement = { ...owner, secret: randomBytes(32).toString('hex') }
  await atomicWritePrivate(file, frame(replacement))
  await provider.close()
  assert.ok((await meta(file)).secret === replacement.secret)
})

test('readiness checks the selected live endpoint without fetching credentials or trusting a different profile', async t => {
  let reads = 0
  const known = '21732', other = '21733'
  const server = await startCredentialProvider(() => { reads++; return {} }, { port: known })
  t.after(async () => { delete process.env.TY_PROVIDER_PORT; await server.close() })
  process.env.TY_PROVIDER_PORT = known
  assert.equal(await providerReady(other), true)
  process.env.TY_PROVIDER_PORT = other
  assert.equal(await providerReady(known), false)
  assert.equal(reads, 0, 'starting the UI must not read a session')
  await server.close()
  assert.equal(await providerReady(known), false)
})

test('read-only permission checks never repair an unsafe path or follow a link', async () => {
  const target = join(temp, 'permission-probe')
  await mkdir(target, { mode: 0o700 })
  await securePath(target, { directory: true, created: true })
  await securePath(target, { directory: true, verifyOnly: true })
  if (!win) {
    await chmod(target, 0o750)
    await assert.rejects(securePath(target, { directory: true, verifyOnly: true }))
    assert.equal((await lstat(target)).mode & 0o777, 0o750)
  }
  const link = join(temp, 'permission-alias')
  await symlink(target, link, win ? 'junction' : 'dir')
  await assert.rejects(securePath(link, { directory: true, verifyOnly: true }))
})

test('securePath rejects symlinks/directory junctions and never changes their destination', async () => {
  const real = join(temp, 'real-dir'), link = join(temp, 'indirect')
  await mkdir(real, { mode: 0o750 })
  const before = await lstat(real)
  await symlink(real, link, win ? 'junction' : 'dir')
  await assert.rejects(securePath(link, { directory: true }))
  assert.equal((await lstat(real)).mode, before.mode)
  await assert.rejects(securePath(real))
})

test('child environment: Windows system paths survive, duplicates fold, explicit and inherited credentials never pass', () => {
  const canary = marker()
  const windows = { Path: 'first', SystemRoot: 'win', ComSpec: 'shell', TEMP: 'tmp', UserProfile: 'profile',
    LOCALAPPDATA: 'local', APPDATA: 'roam', PATHEXT: '.EXE', notNeeded: 'discard', Tingyun_Authorization: canary }
  const explicit = { PATH: 'second', TY_PORT: '3131', PYTHONUTF8: '0', Tingyun_Base_Url: canary }
  const child = buildChildEnv(windows, explicit, 'win32')
  const keys = Object.keys(child).map(name => name.toUpperCase())
  for (const name of ['PATH', 'SYSTEMROOT', 'COMSPEC', 'TEMP', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'PATHEXT'])
    assert.equal(keys.filter(key => key === name).length, 1, name)
  assert.equal(child.PATH, 'second')
  assert.equal(child.PYTHONUTF8, '1')
  assert.ok(!keys.includes('NOTNEEDED') && !Object.values(child).includes(canary))
  const posix = buildChildEnv({ HOME: '/virtual', PATH: '/bin', APPDATA: 'ignore', TINGYUN_BASE_URL: canary },
    { TINGYUN_AUTHORIZATION: canary }, 'linux')
  assert.deepEqual(Object.keys(posix).sort(), ['HOME', 'PATH', 'PYTHONUTF8'])
})

test('findPython real interpreter is absolute and >=3.9; invalid explicit programs cannot displace verified Python', async () => {
  const python = await findPython()
  assert.ok(isAbsolute(python))
  const { stdout } = await run(python, ['-B', '-c', 'import sys; print(sys.version_info >= (3,9))'])
  assert.equal(stdout.trim(), 'True')
  const stub = join(temp, win ? 'python-store-stub.cmd' : 'python-store-stub')
  await writeFile(stub, win ? '@echo relative-interpreter\r\n' : '#!/usr/bin/env node\nconsole.log("relative-interpreter")\n', {mode:0o700})
  for (const invalid of [stub, process.execPath, join(temp, 'missing-interpreter')])
    assert.equal(await findPython({ explicit: invalid, configured: python }), python)
  const venv = join(temp,'project virtual environment')
  await run(python,['-B','-m','venv','--without-pip',venv],{timeout:30000})
  const selected = await findPython({explicit:join(venv,...(win ? ['Scripts','python.exe'] : ['bin','python']))})
  const command = resolveCommand(selected,['-B','-c','import sys; print(sys.prefix)'])
  const prefix = await run(command.command,command.args,{...command.options,timeout:10000})
  assert.equal(await realpath(prefix.stdout.trim()),await realpath(venv),'executing a Python alias must preserve its venv')
})

async function digestTree(root) {
  const tree = new Map()
  async function walk(dir) {
    for (const entry of await readdir(dir, { withFileTypes: true })) {
      const p = join(dir, entry.name)
      const name = relative(root, p).split(sep).join('/')
      tree.set(name, entry.isDirectory() ? 'dir' : createHash('sha256').update(await readFile(p)).digest('hex'))
      if (entry.isDirectory()) await walk(p)
    }
  }
  await walk(root)
  return [...tree].sort(([a],[b]) => a.localeCompare(b))
}
// A second reader examines the actual npm bytes. Extract regular files only,
// below a newly created private directory, never an OS tar or a source symlink.
async function extract(archive, out) {
  const raw = gunzipSync(await readFile(archive), { maxOutputLength: 32 * 1024 * 1024 })
  const present = new Map()
  let p = 0
  for (; p + 512 <= raw.length; ) {
    const header = raw.subarray(p, p + 512)
    if (header.every(byte => byte === 0)) break
    const str = (a,b) => header.toString('utf8', a, b).split('\0')[0]
    const name = str(0,100), prefix = str(345,500), size = Number.parseInt(str(124,136), 8)
    assert.ok(!prefix && name.startsWith('package/') && [0,48].includes(header[156]))
    const path = name.slice(8), parts = path.split('/')
    assert.ok(parts.every(part => /^[A-Za-z0-9_.-]+$/.test(part) && part !== '..' && part !== '.'))
    assert.ok(!present.has(path) && Number.isSafeInteger(size) && size >= 0 && p + 512 + size <= raw.length)
    const bytes = raw.subarray(p + 512, p + 512 + size)
    const dest = join(out, ...parts)
    await mkdir(dirname(dest), { recursive: true, mode: 0o700 })
    await writeFile(dest, bytes, { flag: 'wx', mode: 0o600 })
    present.set(path, bytes)
    p += 512 + Math.ceil(size / 512) * 512
  }
  assert.ok(p + 1024 <= raw.length && raw.subarray(p).every(byte => byte === 0))
  return present
}
const listed = ['endpoint-contracts.yaml', 'workflows.yaml', 'gaps-and-conflicts.md', 'tingyun-capability-protocol.md']
test('real npm archive: exact productive backend, no runtime debris; standalone install writes only to private home', async t => {
  const out = join(temp, 'pack output'), installed = join(temp, 'detached','npm','node_modules','dsh-plugin-tingyun')
  await mkdir(out)
  await writeFile(join(out, 'dsh-plugin-tingyun-0.0.1.tgz'), 'previous package fixture')
  await writeFile(join(out, 'unrelated.tgz'), 'must survive')
  const workingStage = join(repo,'integrations','dsh-plugin-tingyun','backend')
  assert.ok(!existsSync(workingStage), 'untracked staging backend in checkout before packing')
  const canary = marker()
  await writeFile(join(home,'pack-secret-fixture'),canary,{mode:0o600})
  process.env.TINGYUN_AUTHORIZATION=canary
  let archive
  try { archive = packPlugin(out) } finally { delete process.env.TINGYUN_AUTHORIZATION }
  assert.ok(!existsSync(workingStage), 'packer left backend in checkout')
  assert.ok(!existsSync(join(out, 'dsh-plugin-tingyun-0.0.1.tgz')))
  assert.ok(existsSync(join(out, 'unrelated.tgz')))
  assert.equal(archive.sha256, createHash('sha256').update(await readFile(archive.path)).digest('hex'))
  const files = await extract(archive.path, installed)
  for (const bytes of files.values()) assert.ok(!bytes.includes(canary), 'synthetic secret entered package')
  const sourceFiles = []
  async function list(dir) {
    for (const entry of await readdir(dir, {withFileTypes:true})) {
      const file = join(dir, entry.name)
      if (entry.name.startsWith('.') || ['tests','test','fixtures','__pycache__'].includes(entry.name)) continue
      if (entry.isDirectory()) await list(file)
      else if (/\.py$/.test(entry.name) && !entry.name.startsWith('test_')) sourceFiles.push(relative(repo, file).split(sep).join('/'))
    }
  }
  await list(join(repo, 'src', 'tingyun_cli'))
  sourceFiles.push(...(await readdir(join(repo,'schemas'))).filter(name=>name.endsWith('.schema.json')).map(name=>'schemas/'+name),
    ...listed.map(name => 'research/protocol/' + name))
  assert.deepEqual([...files.keys()].filter(name=>name.startsWith('backend/')).sort(), sourceFiles.map(f=>'backend/'+f).sort())
  for (const f of sourceFiles) assert.ok(files.get('backend/'+f).equals(await readFile(join(repo,f))), f)
  assert.deepEqual([...files.keys()].filter(name=>!name.startsWith('backend/')).sort(),
    ['capture.js client.js cordis.patch.yml docs/DETAIL.md docs/DETAIL.zh.md icon.svg index.js locale/en.json locale/zh.json managed.js package.json platform.js prompt.js proxy.js runtime.js skills.js'.split(' '),
      ...skillFiles].flat().sort())
  for (const file of skillFiles) assert.deepEqual(files.get(file), await readFile(join(repo, 'integrations', 'dsh-plugin-tingyun', file)))
  assert.ok(!existsSync(join(installed, '.git')) && !existsSync(join(home, 'runtime.json')))
  const before = await digestTree(installed)
  const load = name => import(pathToFileURL(join(installed,name)).href)
  const { runtimePaths, startGateway } = await load('runtime.js')
  const paths = await runtimePaths()
  assert.ok(paths.bundled)
  assert.equal(await realpath(paths.repo), await realpath(join(installed, 'backend')))
  assert.ok(isAbsolute(paths.python))
  for (const [pkg,code] of [['dsh-tools','export const defineTool = x => x'],['dsh-credentials','export const credentialKey = (a,b) => a+":"+b']]) {
    const p = join(temp,'peer','node_modules','@deepseek-ai',pkg)
    await mkdir(p,{recursive:true})
    await writeFile(join(p,'package.json'), JSON.stringify({type:'module',main:'index.js'}))
    await writeFile(join(p,'index.js'), code)
  }
  process.env.TY_DSH_BIN = join(temp,'peer','fake-host.cjs')
  await writeFile(process.env.TY_DSH_BIN, '// test host supplies two peer bindings, not an installed dsh\n')
  process.env.TY_PORT = String(await freePort())
  process.env.TY_AUTO_GATEWAY = '0'
  const { startHost } = await load('index.js')
  let registered, disposed = 0
  const host = await startHost({credentials:{readRecord:async()=>undefined},
    skills:{registerProvider(create) { registered = create(new AbortController()); return () => disposed++ }},
    tools:{register:()=>()=>{}}, authorization:{registerFlow:()=>{}}, webServer:{register:()=>()=>{}}})
  try {
    assert.equal((await registered.list({})).length, 3)
    assert.equal((await host.control({op:'start',slug:'test-record'})).recording,true)
    const created = await readdir(join(home,'captures'))
    assert.equal(created.length,1)
    assert.ok(created[0].endsWith('-test-record'))
    assert.equal((await host.control({op:'stop'})).recording,false)
    assert.ok(existsSync(join(home,'captures',created[0],'routes.json')))
  } finally { await host.close() }
  assert.equal(disposed, 1)
  delete process.env.TY_AUTO_GATEWAY
  // On every OS, actually launch a tiny child and let it write through the
  // received DATA_ROOT. This tests host/child routing independent of Dot1's Python work.
  const fixture = join(temp,'child-environment','src','tingyun_cli')
  await mkdir(fixture,{recursive:true})
  await writeFile(join(fixture,'gateway.py'), [
    'import json, os, hmac, hashlib, http.server, pathlib',
    'base=pathlib.Path(os.environ["TY_HOME"])',
    'data=pathlib.Path(os.environ["TINGYUN_DATA_ROOT"])',
    '(data/"isolated-write.txt").write_text("fixture", encoding="utf8")',
    'class Health(http.server.BaseHTTPRequestHandler):',
    ' def do_GET(self):',
    '  key=(base/"gateway.key").read_bytes().strip()',
    '  proof=hmac.new(key,self.headers["X-Ty-Nonce"].encode(),hashlib.sha256).hexdigest()',
    '  self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"proof":proof}).encode())',
    ' def log_message(self,*args): pass',
    'http.server.HTTPServer(("127.0.0.1",int(os.environ["TY_PORT"])), Health).serve_forever()',
  ].join('\n'))
  const harness = await startGateway({...paths,repo:resolve(fixture,'../..')})
  try { assert.ok(await harness.online()); assert.equal(await readFile(join(home,'runs','isolated-write.txt'),'utf8'),'fixture') }
  finally { await harness.close() }
  const service = await startGateway(paths)
  try { assert.ok(await service.online()) } finally { await service.close() }
  t.diagnostic('Actual bundled gateway started, authenticated health probe, then stopped')
  assert.deepEqual(await digestTree(installed),before)
  assert.ok(!existsSync(join(home,'runtime.json')))
})

test('doctor succeeds with isolated version-only dsh fixture, never prints gateway/provider keys or upstream credentials', async () => {
  const bin = join(temp,'diagnostic-tools')
  await mkdir(bin)
  const js = join(bin, win ? 'dsh-fixture.cjs' : 'dsh')
  await writeFile(js, '#!/usr/bin/env node\nif (process.argv[2] !== "--version") process.exit(7); console.log("0.2.1-rc.2")\n', {mode:0o700})
  if (win) await writeFile(join(bin,'dsh.cmd'),'@node "%~dp0dsh-fixture.cjs" %*\r\n')
  const canary = marker(), extra = { PATH: bin+delimiter+process.env.PATH, TY_HOME: home, DSH_HOME: join(temp,'doctor-dsh') }
  const env = {...buildChildEnv(process.env,extra), TINGYUN_AUTHORIZATION:canary, TINGYUN_BASE_URL:'https://'+canary+'.invalid'}
  const key = await gatewayKey(true)
  const provider = await startCredentialProvider(()=>({}), {port:''})
  try {
    const {secret} = await meta(provider.file)
    const result = await run(process.execPath,[join(repo,'integrations','local.mjs'),'doctor'],{env,timeout:30000,windowsHide:true})
    const combined = result.stdout + result.stderr
    for (const text of [key,canary,secret]) assert.ok(!combined.includes(text))
    assert.match(combined, /Python：[^\n]+ · Python 3\.\d+\.\d+/)
    for (const label of ['Node','npm','dsh','0.2.1-rc.2']) assert.ok(combined.includes(label),label)
  } finally { await provider.close() }
})

test('non-Web CLI host loads without webServer and registers/disposes static systemPrompt contract', async t => {
  const registeredTools = []
  const registeredFlows = []
  const sections = []
  let promptDisposed = false
  const fakePeer = join(temp, 'cli-peer')
  for (const [pkg, code] of [
    ['dsh-tools', 'export const defineTool = x => x'],
    ['dsh-credentials', 'export const credentialKey = (a, b) => a + ":" + b'],
  ]) {
    const p = join(fakePeer, 'node_modules', '@deepseek-ai', pkg)
    await mkdir(p, { recursive: true })
    await writeFile(join(p, 'package.json'), JSON.stringify({ type: 'module', main: 'index.js' }))
    await writeFile(join(p, 'index.js'), code)
  }
  const prevDshBin = process.env.TY_DSH_BIN
  const prevAuto = process.env.TY_AUTO_GATEWAY
  const prevPort = process.env.TY_PORT
  process.env.TY_DSH_BIN = join(fakePeer, 'cli-host.cjs')
  await writeFile(process.env.TY_DSH_BIN, '// fake non-web CLI host\n')
  process.env.TY_AUTO_GATEWAY = '0'
  process.env.TY_PORT = String(await freePort())
  t.after(() => {
    if (prevDshBin === undefined) delete process.env.TY_DSH_BIN; else process.env.TY_DSH_BIN = prevDshBin
    if (prevAuto === undefined) delete process.env.TY_AUTO_GATEWAY; else process.env.TY_AUTO_GATEWAY = prevAuto
    if (prevPort === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = prevPort
  })
  const { startHost } = await import('../dsh-plugin-tingyun/index.js')
  const host = await startHost({
    credentials: { readRecord: async () => undefined },
    tools: { register: (tool) => registeredTools.push(tool) },
    authorization: { registerFlow: (flow) => registeredFlows.push(flow) },
    systemPrompt: {
      section: (spec) => {
        sections.push(spec)
        return () => { promptDisposed = true }
      },
    },
  })
  try {
    assert.equal(registeredTools.length, 1)
    assert.equal(registeredTools[0].name, 'tingyun_read')
    // --- v1.5 Track B ---
    const tool = registeredTools[0]
    for (const analysis of ['audit_observability_config', 'diff_app_configs', 'evidence_readiness']) {
      assert.ok(tool.parameters.analysis.enum.includes(analysis))
      assert.ok(sections[0].text.includes(analysis))
    }
    const exec = { signal: new AbortController().signal }
    for (const run_ids of ['a,b,c,d,e,f,g,h,i', '../x', 'a,,b', 'a,a', 'a'.repeat(1025)]) {
      await assert.rejects(() => tool.execute({ command: 'analyze', analysis: 'evidence_readiness', run_ids }, exec), /Invalid/)
    }
    await assert.rejects(() => tool.execute({ command: 'source', mode: 'A/B' }, exec), /Invalid/)
    assert.equal(registeredFlows.length, 1)
    assert.equal(sections.length, 1)
    assert.equal(sections[0].name, TINGYUN_PROMPT_SECTION.name)
    assert.equal(sections[0].order, 3500)
    assert.equal(sections[0].interpolate, false)
    assert.ok(sections[0].retirement.trim().length > 0)
    assert.ok(sections[0].text.includes('discover') && sections[0].text.includes('AVAILABLE'))
    assert.equal(promptDisposed, false)
  } finally {
    await host.close()
  }
  assert.equal(promptDisposed, true)
})

test('packaged Desktop App host without exposed peer node_modules falls back to standard ToolDefinition', async t => {
  const registeredTools = []
  const registeredFlows = []
  const prevDshBin = process.env.TY_DSH_BIN
  const prevAuto = process.env.TY_AUTO_GATEWAY
  const prevPort = process.env.TY_PORT
  const desktopHost = join(temp, 'packaged-desktop-host.cjs')
  await writeFile(desktopHost, '// bundled Desktop App host with no sibling @deepseek-ai/dsh-tools\n')
  process.env.TY_DSH_BIN = desktopHost
  process.env.TY_AUTO_GATEWAY = '0'
  process.env.TY_PORT = String(await freePort())
  t.after(() => {
    if (prevDshBin === undefined) delete process.env.TY_DSH_BIN; else process.env.TY_DSH_BIN = prevDshBin
    if (prevAuto === undefined) delete process.env.TY_AUTO_GATEWAY; else process.env.TY_AUTO_GATEWAY = prevAuto
    if (prevPort === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = prevPort
  })
  const { startHost } = await import('../dsh-plugin-tingyun/index.js')
  const host = await startHost({
    credentials: { readRecord: async () => undefined },
    tools: { register: (tool) => registeredTools.push(tool) },
    authorization: { registerFlow: (flow) => registeredFlows.push(flow) },
  })
  try {
    assert.equal(registeredTools.length, 1)
    assert.equal(registeredTools[0].name, 'tingyun_read')
    assert.equal(registeredTools[0].parameters.type, 'object')
    assert.deepEqual(registeredTools[0].parameters.required, ['command'])
    assert.deepEqual(registeredTools[0].output.schema, {})
    assert.equal(registeredFlows[0].key, 'dsh-plugin-tingyun/web')
  } finally {
    await host.close()
  }
})

test('Desktop App connection.fetch control route auto-opens default origin without requiring credentials', async t => {
  const routes = []
  let savedRecord
  let openedParent
  const prevAuto = process.env.TY_AUTO_GATEWAY
  const prevPort = process.env.TY_PORT
  const prevNoDefault = process.env.TY_NO_DEFAULT_BASE
  process.env.TY_AUTO_GATEWAY = '0'
  process.env.TY_PORT = String(await freePort())
  delete process.env.TY_NO_DEFAULT_BASE
  t.after(() => {
    if (prevAuto === undefined) delete process.env.TY_AUTO_GATEWAY; else process.env.TY_AUTO_GATEWAY = prevAuto
    if (prevPort === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = prevPort
    if (prevNoDefault === undefined) delete process.env.TY_NO_DEFAULT_BASE; else process.env.TY_NO_DEFAULT_BASE = prevNoDefault
  })
  const { startHost, DEFAULT_BASE, CONTROL_API_PATH } = await import('../dsh-plugin-tingyun/index.js')
  const host = await startHost({
    credentials: {
      readRecord: async () => savedRecord,
      modifyRecord: async (_k, fn) => { savedRecord = await fn(savedRecord) },
    },
    tools: { register: () => {} },
    authorization: { registerFlow: () => {} },
    connection: {
      fetch: {
        register: (route) => { routes.push(route); return () => {} },
      },
    },
  }, {
    surfaceFactory: async (_h, parent) => {
      openedParent = parent
      return { origin: 'http://fake.localhost:12345', fill: async () => {}, close: async () => {} }
    },
  })
  try {
    assert.equal(routes.length, 1)
    assert.equal(routes[0].path, CONTROL_API_PATH)
    const denied = await routes[0].fetch(new Request('http://127.0.0.1/api/tingyun/control', {
      method: 'POST', body: JSON.stringify({ op: 'status' }),
    }))
    assert.equal(denied.status, 403)
    const openedRes = await routes[0].fetch(new Request('http://127.0.0.1/api/tingyun/control', {
      method: 'POST',
      headers: { 'x-ty-control': '1', 'content-type': 'application/json' },
      body: JSON.stringify({ op: 'open', parent: 'dsh-app://app' }),
    }))
    assert.equal(openedRes.status, 200)
    const opened = await openedRes.json()
    assert.equal(opened.configured, true)
    assert.equal(opened.base, DEFAULT_BASE)
    assert.equal(opened.hasCredentials, false)
    assert.equal(opened.canInsecureTls, true)
    assert.equal(opened.insecureTls, false)
    assert.equal(opened.origin, 'http://fake.localhost:12345')
    assert.equal(openedParent, 'dsh-app://app')
    // Configuring a custom private IP with insecureTls is allowed; public domains reject insecureTls.
    const cfgRes = await routes[0].fetch(new Request('http://127.0.0.1/api/tingyun/control', {
      method: 'POST',
      headers: { 'x-ty-control': '1', 'content-type': 'application/json' },
      body: JSON.stringify({ op: 'configure', base: 'https://10.190.11.88:8080', account: '', password: '', insecureTls: true }),
    }))
    assert.equal(cfgRes.status, 200)
    const cfg = await cfgRes.json()
    assert.equal(cfg.base, 'https://10.190.11.88:8080')
    assert.equal(cfg.hasCredentials, false)
    assert.equal(cfg.insecureTls, true)
    const pubRes = await routes[0].fetch(new Request('http://127.0.0.1/api/tingyun/control', {
      method: 'POST',
      headers: { 'x-ty-control': '1', 'content-type': 'application/json' },
      body: JSON.stringify({ op: 'configure', base: 'https://apm.example.com', account: '', password: '', insecureTls: true }),
    }))
    assert.equal(pubRes.status, 200)
    const pub = await pubRes.json()
    assert.equal(pub.insecureTls, false)
    assert.equal(pub.canInsecureTls, false)
  } finally {
    await host.close()
  }
})

test('stageDistTree strips dev scripts and passes DSH official plugin-detail & plugin-market validators', async t => {
  const distDir = join(temp, 'dist-tree')
  const staged = stageDistTree(distDir)
  assert.ok(staged.files >= 80)
  const distPkg = JSON.parse(await readFile(join(distDir, 'package.json'), 'utf8'))
  assert.equal(distPkg.scripts, undefined, 'git dist tree must omit dev-only prepack scripts')
  assert.equal(distPkg.icon, './icon.svg')
  assert.ok(existsSync(join(distDir, 'icon.svg')))
  assert.ok(existsSync(join(distDir, 'locale', 'zh.json')))
  assert.ok(existsSync(join(distDir, 'docs', 'DETAIL.zh.md')))
  assert.ok(existsSync(join(distDir, 'backend', 'src', 'tingyun_cli', 'gateway.py')))

  const siteDir = join(temp, 'market-site')
  const firstSha = 'a'.repeat(40)
  const secondSha = 'b'.repeat(40)
  writeMarketSite(siteDir, {
    sourceType: 'git',
    repoUrl: 'https://github.com/wrd233/tingyun-cli',
    commit: firstSha,
    version: '1.0.0',
    publishTimestamp: 1790000000,
  })
  const merged = writeMarketSite(siteDir, {
    sourceType: 'git',
    repoUrl: 'https://github.com/wrd233/tingyun-cli',
    commit: secondSha,
    version: '1.1.0',
    publishTimestamp: 1790001000,
  })
  assert.equal(merged.versions, 2)
  assert.ok(existsSync(merged.iconPath))
  const rawIndex = JSON.parse(await readFile(merged.indexPath, 'utf8'))
  assert.deepEqual(rawIndex.plugins[0].versions.map(v => v.version), ['1.1.0', '1.0.0'])

  const inlineSite = join(temp, 'market-inline')
  writeMarketSite(inlineSite, {
    sourceType: 'npm',
    version: '1.0.0',
    publishTimestamp: 1790000000,
    inlineIcon: true,
  })
  const inlineIndex = JSON.parse(await readFile(join(inlineSite, 'index.json'), 'utf8'))
  assert.match(inlineIndex.plugins[0].icon, /^data:image\/svg\+xml;base64,/)

  // When DSH is installed locally, validate directly against DSH's own official validators.
  let dshPath
  try { dshPath = resolveCommand('dsh').path } catch {}
  if (dshPath) {
    const { createRequire } = await import('node:module')
    const dshReq = createRequire(dshPath)
    const { parseMarketIndex } = await import(pathToFileURL(dshReq.resolve('@deepseek-ai/dsh-plugin-market-index')).href)
    const parsedGit = parseMarketIndex(rawIndex, new URL('https://wrd233.github.io/tingyun-cli/index.json'))
    assert.equal(parsedGit.plugins[0].name, 'dsh-plugin-tingyun')
    assert.equal(parsedGit.plugins[0].versions.length, 2)
    const parsedNpm = parseMarketIndex(inlineIndex, new URL('https://wrd233.github.io/tingyun-cli/index.json'))
    assert.equal(parsedNpm.plugins[0].versions[0].source.type, 'npm')

    const { languageChain, localFiles, readPackageDocument } = await import(pathToFileURL(dshReq.resolve('@deepseek-ai/dsh-plugin-detail')).href)
    const files = localFiles(distDir, '1.0.0')
    const zhDoc = await readPackageDocument(files, '', languageChain('zh-CN'), 256 * 1024, new AbortController().signal)
    const enDoc = await readPackageDocument(files, '', languageChain('en-US'), 256 * 1024, new AbortController().signal)
    assert.equal(zhDoc?.path, 'docs/DETAIL.zh.md')
    assert.equal(enDoc?.path, 'docs/DETAIL.md')
    assert.ok(zhDoc?.markdown.includes('听云 APM'))
    assert.ok(enDoc?.markdown.includes('Tingyun APM'))
    t.diagnostic('Validated against live DSH @deepseek-ai/dsh-plugin-market-index and @deepseek-ai/dsh-plugin-detail')
  }
})

test('dynamic runtime context line is <=256 UTF-8 B, 0-IO, properly disposed, and never leaks secrets or URLs', async t => {
  const contexts = []
  let contextDisposed = false
  let credentialReads = 0
  const prevAuto = process.env.TY_AUTO_GATEWAY
  const prevPort = process.env.TY_PORT
  process.env.TY_AUTO_GATEWAY = '0'
  process.env.TY_PORT = String(await freePort())
  t.after(() => {
    if (prevAuto === undefined) delete process.env.TY_AUTO_GATEWAY; else process.env.TY_AUTO_GATEWAY = prevAuto
    if (prevPort === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = prevPort
  })
  const canaryUrl = 'https://secret-internal.invalid:9443'
  const canaryToken = marker()
  let record = { kind: 'grant', payload: { base: canaryUrl, account: 'alice', password: 'pw', token: canaryToken } }
  const { startHost } = await import('../dsh-plugin-tingyun/index.js')
  const host = await startHost({
    credentials: {
      readRecord: async () => { credentialReads++; return record },
      modifyRecord: async (_k, fn) => { record = await fn(record) },
    },
    tools: { register: () => {} },
    authorization: { registerFlow: () => {} },
    systemPrompt: {
      section: () => () => {},
      context: (spec) => {
        contexts.push(spec)
        return () => { contextDisposed = true }
      },
    },
  })
  try {
    assert.equal(contexts.length, 1)
    assert.equal(contexts[0].name, TINGYUN_RUNTIME_CONTEXT_NAME)
    assert.equal(contexts[0].interpolate, false)
    const readsBefore = credentialReads
    for (let i = 0; i < 100; i++) {
      const line = contexts[0].text()
      assert.ok(!line.includes('\n'))
      assert.ok(Buffer.byteLength(line, 'utf8') <= 256)
      assert.ok(!line.includes(canaryUrl) && !line.includes(canaryToken) && !line.includes('alice'))
    }
    assert.equal(credentialReads, readsBefore, 'reading dynamic context 100 times must not read credentials')
    // Account switch on same origin must clear prior token!
    await host.control({ op: 'configure', base: canaryUrl, account: 'bob', password: 'pw2', insecureTls: false })
    assert.equal(record.payload.token, '')
    assert.equal(record.payload.account, 'bob')
  } finally {
    await host.close()
  }
  assert.equal(contextDisposed, true)
  const longLine = formatRuntimeContextLine({
    gatewayState: 'LAST_ONLINE', authState: 'AUTH_EXPIRED', configured: true, lastRunSummary: 'A'.repeat(400),
  })
  assert.ok(Buffer.byteLength(longLine, 'utf8') <= 256)
  assert.ok(longLine.includes('已过期'))
})

test('provider error emits explicit marker (never empty session) and securePathsBatch enforces link/mode checks', async t => {
  const provider = await startCredentialProvider(() => { throw Error('vault offline') })
  t.after(() => provider.close())
  const desc = await meta(provider.file)
  const reply = JSON.parse(await request(desc.port, frame({ op: 'current', secret: desc.secret })))
  assert.deepEqual(reply, { _provider_error: true })

  const okDir = join(temp, 'batch-dir')
  const okFile = join(okDir, 'ok.json')
  const linkPath = join(temp, 'batch-link')
  await mkdir(okDir, { mode: 0o700 })
  await writeFile(okFile, '{}', { mode: 0o600 })
  await symlink(okFile, linkPath)
  const batch = await securePathsBatch([
    { path: okDir, directory: true },
    { path: okFile, directory: false },
    { path: linkPath, directory: false },
    { path: join(temp, 'does-not-exist'), directory: false },
  ])
  assert.deepEqual(batch, [true, true, false, false])
})

test('display heartbeat uses since_seq cache while tingyun_read forces fresh challenge and rejects v2 on legacy v1 gateway', async t => {
  const http = await import('node:http')
  const { createHmac } = await import('node:crypto')
  const key = await gatewayKey(true)
  let healthzCalls = 0
  const commandsSeen = []
  const legacyGateway = http.createServer(async (req, res) => {
    if (req.url === '/healthz') {
      healthzCalls++
      const nonce = req.headers['x-ty-nonce'] || ''
      const proof = createHmac('sha256', key).update(nonce).digest('hex')
      res.writeHead(200, { 'Content-Type': 'application/json' })
      return res.end(JSON.stringify({ ok: true, proof }))
    }
    const chunks = []
    for await (const c of req) chunks.push(c)
    const body = JSON.parse(Buffer.concat(chunks).toString())
    commandsSeen.push(body)
    // Legacy v1 gateway: status has NO `capabilities` field.
    res.writeHead(200, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ schema_version: 1, command: body.command, status: 'SUCCESS', auth: 'CONFIGURED' }))
  })
  legacyGateway.listen(0, '127.0.0.1')
  await once(legacyGateway, 'listening')
  t.after(() => new Promise(done => legacyGateway.close(done)))

  const prevAuto = process.env.TY_AUTO_GATEWAY
  const prevPort = process.env.TY_PORT
  process.env.TY_AUTO_GATEWAY = '0'
  process.env.TY_PORT = String(legacyGateway.address().port)
  t.after(() => {
    if (prevAuto === undefined) delete process.env.TY_AUTO_GATEWAY; else process.env.TY_AUTO_GATEWAY = prevAuto
    if (prevPort === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = prevPort
  })

  let tool
  let credReads = 0
  const { startHost } = await import('../dsh-plugin-tingyun/index.js')
  const host = await startHost({
    credentials: { readRecord: async () => { credReads++; return { payload: { base: 'https://10.190.11.88:8080', token: 't' } } } },
    tools: { register: (def) => { tool = def } },
    authorization: { registerFlow: () => {} },
  })
  try {
    const s1 = await host.control({ op: 'status' })
    assert.equal(s1.gateway, true)
    assert.equal(s1.gatewayState, 'LAST_ONLINE')
    const hAfterFirst = healthzCalls
    const readsAfterFirst = credReads
    // 10 steady-state conditional polls with matching since_seq -> 0 extra healthz probes & 0 extra credential reads!
    for (let i = 0; i < 10; i++) {
      const sNext = await host.control({ op: 'status', since_seq: s1.seq })
      assert.equal(sNext.unchanged, true)
      assert.equal(sNext.gateway, true)
    }
    assert.equal(healthzCalls, hAfterFirst)
    assert.equal(credReads, readsAfterFirst)

    // Calling tingyun_read ALWAYS performs a fresh /healthz challenge before sending Bearer!
    const st = await tool.execute({ command: 'status' }, { signal: new AbortController().signal })
    assert.equal(st.status, 'SUCCESS')
    assert.equal(healthzCalls, hAfterFirst + 1)

    // --- v1.5 Track A ---
    const exec = { signal: new AbortController().signal }
    const probes = healthzCalls
    for (const args of [
      { command: 'source', mode: 'bad/mode' },
      { command: 'source', mode: 'x'.repeat(49) },
      { command: 'analyze', analysis: 'compare_instances', run_ids: 'a,,b' },
      { command: 'analyze', analysis: 'compare_instances', run_ids: 'a,b,c,d,e,f,g,h,i' },
      { command: 'analyze', analysis: 'compare_instances', run_ids: '../a,b' },
    ]) await assert.rejects(() => tool.execute(args, exec), /Invalid/)
    assert.equal(healthzCalls, probes)
    for (const args of [
      { command: 'analyze', analysis: 'compare_instances', run_ids: 'a,b' },
      { command: 'analyze', analysis: 'summarize_call_tree', run_id: 'a' },
      { command: 'analyze', analysis: 'diff_call_trees', before: 'a', incident: 'b' },
    ]) await assert.rejects(() => tool.execute(args, exec), /v2/)

    // Legacy v1 gateway did NOT advertise v2 capabilities: v2-only command must be rejected locally without sending it!
    const beforeV2 = commandsSeen.length
    await assert.rejects(
      () => tool.execute({ command: 'help', recipe: 'trace-search' }, { signal: new AbortController().signal }),
      /v2/,
    )
    assert.equal(commandsSeen.length, beforeV2)
    await tool.execute({ command: 'can', from: 'run/i' }, exec)
    assert.deepEqual(commandsSeen.at(-1), { command: 'can', from: 'run/i' })
  } finally {
    await host.close()
  }
})

test('optional skills: provider preference, metadata-only routes, legacy cleanup and service reload', async () => {
  const expected = ['tingyun-trace', 'tingyun-resources', 'tingyun-governance']
  assert.deepEqual(skillFiles, expected.map(n => 'skills/' + n + '/SKILL.md'))
  registerSkills({})()
  registerSkills({ skills: {} })()
  let provider, scopeDispose, forkDisposed = 0, released = 0
  const off = registerSkills({
    inject(deps, callback) {
      assert.deepEqual(deps, ['skills'])
      callback({
        skills: {
          registerProvider(create) {
            provider = create(new AbortController())
            return () => released++
          },
          register() { assert.fail('provider takes precedence') },
        },
        effect(setup) { scopeDispose = setup() },
      })
      return { dispose() { forkDisposed++ } }
    },
  })
  const candidates = await provider.list({})
  assert.deepEqual(candidates.map(c => c.name), expected)
  for (const c of candidates) {
    assert.equal(c.rank, 600)
    assert.equal(c.source, 'bundled')
    assert.equal(c.provider, provider.name)
    assert.ok(c.invocation.modelInvocable && c.invocation.userInvocable)
    assert.ok(c.whenToUse && c.description && !('content' in c))
    const loaded = await provider.get(c, {})
    assert.equal(loaded.content, (await readFile(join(repo, 'integrations', 'dsh-plugin-tingyun',
      'skills', c.name, 'SKILL.md'), 'utf8')).trim())
    assert.ok(Buffer.byteLength(loaded.content) < 1800)
    assert.equal(await provider.get({ ...c, locator: '../index.js' }, {}), undefined)
  }
  await assert.rejects(provider.get(candidates[0], { signal: AbortSignal.abort() }))
  scopeDispose()
  off()
  assert.deepEqual([released, forkDisposed], [1, 1])
  for (const failAt of [2, 4]) {
    const live = new Set()
    const dispose = registerSkills({ skills: { register(skill) {
      if (live.size + 1 === failAt) throw Error('optional service unavailable')
      assert.ok(skill.content && skill.source === 'bundled')
      live.add(skill.name)
      return () => live.delete(skill.name)
    } } })
    assert.deepEqual([...live], failAt === 2 ? [] : expected)
    dispose()
    assert.equal(live.size, 0)
  }
})

test('actual tgz loads via DSH SkillRegistry with user/project overrides, market and detail validators', async t => {
  let bin
  try { bin = resolveCommand('dsh').path } catch { return t.skip('DSH not installed') }
  const { createRequire } = await import('node:module')
  const runtime = createRequire(bin)
  const peer = name => import(pathToFileURL(runtime.resolve('@deepseek-ai/' + name)).href)
  const root = join(temp, '安装 package #1')
  const archive = packPlugin(join(temp, 'skills-archive'))
  await extract(archive.path, root)
  const pkg = await meta(join(root, 'package.json'))
  const expectedPkg = await meta(join(repo, 'integrations', 'dsh-plugin-tingyun', 'package.json'))
  assert.equal(pkg.version, expectedPkg.version)
  assert.equal(pkg.dependencies, undefined)
  const { languageChain, localFiles, readPackageDocument } = await peer('dsh-plugin-detail')
  for (const [locale, file] of [['zh-CN', 'DETAIL.zh.md'], ['en-US', 'DETAIL.md']]) {
    const doc = await readPackageDocument(localFiles(root, pkg.version), '', languageChain(locale),
      256 * 1024, new AbortController().signal)
    assert.equal(doc.path, 'docs/' + file)
    assert.equal(doc.markdown.trim(), (await readFile(join(root, doc.path), 'utf8')).trim())
  }
  const { parseMarketIndex } = await peer('dsh-plugin-market-index')
  const site = writeMarketSite(join(temp, 'archive-site'), { sourceType: 'npm', version: pkg.version, inlineIcon: true })
  const index = parseMarketIndex(await meta(site.indexPath), new URL('https://example.invalid/index.json'))
  assert.equal(index.plugins[0].name, pkg.name)
  assert.equal(index.plugins[0].versions[0].version, pkg.version)
  assert.equal(index.plugins[0].icon, 'data:image/svg+xml;base64,' + (await readFile(join(root, 'icon.svg'))).toString('base64'))
  try { runtime.resolve('@deepseek-ai/dsh-skill') } catch { return t.skip('legacy DSH without skills') }
  const { Context } = await peer('cordis')
  const { default: Registry, BUNDLED_SKILL_RANK, renderSkillContent } = await peer('dsh-skill')
  const ctx = new Context()
  const registry = new Registry(ctx)
  const { registerSkills: mount } = await import(pathToFileURL(join(root, 'skills.js')).href)
  const unmount = mount(ctx)
  assert.equal(BUNDLED_SKILL_RANK, 600)
  const list = await registry.list()
  assert.equal(list.length, 3)
  for (const row of list) {
    assert.ok(!('content' in row) && row.source === 'bundled')
    const skill = await registry.get(row.name)
    assert.equal(skill.content, (await readFile(join(root, 'skills', row.name, 'SKILL.md'), 'utf8')).trim())
    assert.ok(renderSkillContent(skill).includes(skill.content))
  }
  const { FileSystemSkillProvider } = await peer('dsh-skill-filesystem')
  const dshHome = join(temp, 'override-user'), cwd = join(temp, 'override-project')
  const name = list[0].name
  for (const [dir, body] of [[dshHome, 'user'], [join(cwd, '.dsh'), 'project']]) {
    const dest = join(dir, 'skills', name)
    await mkdir(dest, { recursive: true })
    await writeFile(join(dest, 'SKILL.md'), ['---', 'name: ' + name, 'description: override', '---', body].join('\n'))
  }
  const removeFiles = registry.registerProvider(control => new FileSystemSkillProvider(ctx, control, {
    dshHome, agentsHome: join(temp, 'empty-agents'), watch: false,
  }))
  assert.equal((await registry.get(name)).content, 'user')
  assert.equal((await registry.get(name, { cwd })).content, 'project')
  removeFiles()
  assert.equal((await registry.get(name)).source, 'bundled')
  unmount()
  assert.deepEqual(await registry.list(), [])
  assert.equal(await registry.get(name), undefined)
  t.diagnostic('DSH SkillRegistry + FileSystemSkillProvider + detail + market passed on extracted npm tarball')
})

test('tingyun_read negotiates compact defaults, explicit full pages and structured errors on real gateway', async t => {
  const { startHost } = await import('../dsh-plugin-tingyun/index.js')
  const previous = process.env.TY_PORT
  process.env.TY_PORT = String(await freePort())
  t.after(() => { if (previous === undefined) delete process.env.TY_PORT; else process.env.TY_PORT = previous })
  let tool
  const host = await startHost({
    credentials: { readRecord: async () => undefined },
    tools: { register(value) { tool = value } },
    authorization: { registerFlow() {} },
  })
  try {
    const call = args => tool.execute(args, { signal: AbortSignal.timeout(10000) })
    assert.equal((await call({ command: 'recipes' })).total, 83)
    const index = await call({ command: 'recipes', query: 'remote_cpu' })
    assert.equal(tool.output.render({}, index)[0].text, JSON.stringify(index))
    assert.deepEqual(index.chart['host-chart'], ['remote_cpu'])
    const page = await call({ command: 'recipes', limit: 2 })
    assert.equal(page.recipes.length, 2)
    assert.equal((await call({ command: 'recipes', view: 'full' })).recipes.length, 12)
    const help = await call({ command: 'help', recipe: 'collection-settings', mode: 'application' })
    assert.ok(help.requires_from && help.example.from)
    for (const args of [{ command: 'can', view: 'bad' }, { command: 'source', view: 'compact' },
      { command: 'recipes', query: '../bad' }, { command: 'help', recipe: 'data-items', mode: 'bad/mode' },
      { command: 'recipes', view: 'compact', limit: 2 }, { command: 'help', recipe: 'host-chart', chart: 'unknown' }])
      assert.equal((await call(args)).code, 'INVALID_FIELD')
  } finally { await host.close() }
})
