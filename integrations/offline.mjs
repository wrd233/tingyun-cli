// Offline harness. All upstream URLs are allocated here on IPv4 loopback.
import assert from 'node:assert/strict'
import http from 'node:http'
import { randomBytes } from 'node:crypto'
import { skillFiles } from './dsh-plugin-tingyun/skills.js'
import { playwrightPath } from './playwright.mjs'
import { existsSync, realpathSync } from 'node:fs'
import { cp, stat, mkdtemp, readFile, writeFile, mkdir, copyFile, readdir, rm } from 'node:fs/promises'
import { basename, delimiter, isAbsolute, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { tmpdir } from 'node:os'
import { once } from 'node:events'
import { promisify } from 'node:util'
import { execFile, spawn, execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { setTimeout as wait } from 'node:timers/promises'

import { atomicWritePrivate, buildChildEnv, findPython, isWindows, resolveCommand, securePath, stopChild } from './dsh-plugin-tingyun/platform.js'

const real = process.argv.includes('--profile')
const managed = process.argv.includes('--managed')
const repo = resolve(import.meta.dirname, '..')
const mode = real ? 'profile' : managed ? 'managed' : 'proxy'
if (process.argv.slice(2).some(arg => !['--profile','--managed'].includes(arg)) || (real && managed))
  throw Error('offline.mjs [--managed | --profile]')
const requireHere = createRequire(import.meta.url)
let browserModule, dsh
try { browserModule = playwrightPath() } catch {
  if (process.env.TY_PLAYWRIGHT) throw Error('Configured TY_PLAYWRIGHT could not be resolved')
  console.log('ENVIRONMENT_SKIPPED ' + mode + ': Playwright unavailable')
  process.exit(0)
}
try { dsh = resolveCommand(process.env.TY_DSH_BIN || 'dsh').path } catch (err) {
  if (err.code !== 'ENOENT') throw err
  if (process.env.TY_DSH_BIN) throw Error('Configured TY_DSH_BIN is not an executable')
  if (!real) {
    // The synthetic host still calls the actual dsh functions, not stubs.
    try {
      requireHere.resolve('@deepseek-ai/dsh-tools')
      requireHere.resolve('@deepseek-ai/dsh-credentials')
      dsh = import.meta.filename
    } catch {}
  }
  if (!dsh) {
    console.log('ENVIRONMENT_SKIPPED ' + mode + ': ' + (real ? 'dsh executable unavailable' : 'dsh executable and real dsh peer packages unavailable'))
    process.exit(0)
  }
}
const python = await findPython()
const work = await mkdtemp(join(tmpdir(), 'ty-e2e-'))
const home = join(work, 'key')
const account = randomBytes(12).toString('hex'),
  password = randomBytes(24).toString('hex')
const cookie = randomBytes(16).toString('hex')
const secrets = [account, password, cookie]
const tree = '/server-api/data/business/getBusinessTree'
const alarm = '/nalarm-api/event/traceList'
const fixture = async (name) => JSON.parse(await readFile(join(repo, 'tests/fixtures', name + '.json')))
const runtime = await fixture('capture_2026_12_24_v14/recipes')
const ranking = await fixture('v1_1/recent_response_ranking')
const event = (await fixture('capture_2026_07_15/alarm_detail')).data
const bind = async (server) => {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  return server.address().port
}
async function port() {
  const s = http.createServer()
  const p = await bind(s)
  await new Promise(done => s.close(done))
  return String(p)
}
let token,
  expired = 0,
  logins = 0,
  trees = 0,
  receivedCookie = false
const fake = http.createServer(async (req, res) => {
  const path = new URL(req.url, 'http://127.0.0.1').pathname
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)
  const body = Buffer.concat(chunks).toString()
  function json(obj, status = 200) {
    res.writeHead(status, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify(obj))
  }
  if (['/detail', '/detail2', '/detail3'].includes(path)) {
    res.writeHead(200, { 'Content-Type': 'text/html' })
    return res.end('<main>' + req.url + '</main>')
  }
  if (path === '/') {
    res.writeHead(200, {
      'Content-Type': 'text/html; charset=utf-8',
      'X-Frame-Options': 'DENY',
      'Content-Security-Policy': "frame-ancestors 'none'",
    })
    return res.end(`<!doctype html><form><input name="account" type=text><input name="password" type=password><button>Login</button></form><output></output>
    <button onclick="window.open('/detail?id=1', '_blank')">Open detail</button>
    <a href="/detail2" target="_blank">Detail link</a>
    <form target="_blank" action="/detail3"><input type="hidden" name="id" value="3"><button>Form detail</button></form>
    <script>document.forms[0].onsubmit=async e=>{
      e.preventDefault()
      const response=await fetch('/login',{method:'POST',body:new URLSearchParams(new FormData(e.target))})
      if(!response.ok) return
      const {token}=await response.json()
      const api=(path,options={})=>fetch(path,{...options,headers:{Authorization:token,...options.headers}})
      const tree=await (await api('${tree}?extra=1')).json()
      history.pushState({},'', '/apps#instances')
      await api('${alarm}',{method:'POST',body:new URLSearchParams({id:tree.data[0].id})})
      await api('/server-api/new-metric?target='+tree.data[0].id)
      await api('/server-api/new-metric?target='+tree.data[0].id)
      await api('/server-api/rule/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:tree.data[0].id,token})})
      await api('/trace-api/new-metric?access_token=forbidden-echo')
      await api('/infra-api/download')
      await api('/api/auth/login')
      await api('/agent-api/keepalive')
      await api('/server-api/ping')
      await api('/server-api/ui.js')
      document.querySelector('output').textContent='done'
    }</script>`)
  }
  if (path === '/login') {
    const form = new URLSearchParams(body)
    if (form.get('account') !== account || form.get('password') !== password) return json({}, 403)
    token = 'Bearer ' + randomBytes(32).toString('hex')
    secrets.push(token.slice(7))
    logins++
    res.setHeader('Set-Cookie', 'sid=' + cookie + '; HttpOnly; SameSite=None; Secure; Partitioned; Path=/')
    return json({ token })
  }
  if (!token || req.headers.authorization !== token) {
    expired++
    return json({ code: 'AUTH_EXPIRED' }, 401)
  }
  if (req.headers.cookie?.includes(cookie)) receivedCookie = true
  if (path === '/infra-api/download') {
    res.setHeader('Content-Type', 'text/html')
    return res.end('<html>ignored</html>')
  }
  if (path === '/trace-api/new-metric')
    return json({
      nested: [{ password: 'discard-me', echo: 'forbidden-echo', note: 'token%3Dhidden-key' }],
      headers: [{ name: 'Authorization', value: 'hidden-header' }, ['Cookie', 'hidden-pair']],
    })
  if (path === tree) {
    trees++
    return json({
      status: 200,
      data: [{ id: 'biz-fake-1', name: 'orders' }],
      echo: { Authorization: token, Cookie: cookie, account, password, other: token },
    })
  }
  if (path.endsWith('/queryBizDetailGraph')) return json({ data: { nodes: [{ id: 'n' }] } })
  if (path.endsWith('/charts/response')) return json({ data: { avg: [42] } })
  if (path.endsWith('/query/overview') && req.url.includes('trace_current_overview')) {
    const { labels, page } = JSON.parse(body)
    if (labels.systemIds[0] !== 'biz-fake-1' || labels.traceStatus[0] !== '2' || page.size !== 7)
      return json({}, 400)
    return json({ status: 200, data: { code: 200, data: { content: [{
      id: 'trace-test', actionGuid: 'action-test', applicationId: 2, bizSystemId: 'biz-fake-1', timestamp: 1000,
    }] } } })
  }
  if (path.endsWith('/query/overview')) return json(ranking)
  if (path === '/server-api/Database/componentName/list') return json(runtime.components)
  if (path === '/server-api/component/database/actionList') {
    if (new URLSearchParams(body).get('componentName') !== 'db.example:3306') return json({}, 400)
    const row = { ...runtime.actions.data.content[0], bizSystemId: 'biz-fake-1' }
    return json({ code: 200, data: { content: [row] } })
  }
  if (path === '/server-api/component/database/actionTraceList')
    return json(runtime.samples, new URLSearchParams(body).get('actionId') === '3' ? 200 : 400)
  if (path === '/server-api/config/deploy/hosts')
    return json(runtime.hosts, JSON.parse(body).pageSize === 3 ? 200 : 400)
  if (path === '/server-api/config/deploy/processinstances')
    return json(runtime.instances, JSON.parse(body).hostId === 5 ? 200 : 400)
  if (path === '/sys-api/host/linux/druid/processCpu')
    return json(runtime.cpu, new URLSearchParams(body).get('name') === 'java: example.jar' ? 200 : 400)
  if (path === '/nalarm-api/topo/cross') return json(runtime.cross)
  if (path === '/nalarm-api/topo/vertical')
    return json(runtime.vertical, new URLSearchParams(body).get('filterNodeId') === 'app-node' ? 200 : 400)
  if (path === '/server-api/data/business/queryApplicationSetting') {
    const data = { ...runtime.settings.data, bizSystemId: 'biz-fake-1', applicationId: 'app-001' }
    return json({ status: 200, data }, new URLSearchParams(body).get('applicationId') === 'app-001' ? 200 : 400)
  }
  if (path === alarm) return json({ code: 200, data: { content: [event] } })
  return json({ data: { value: 12 } })
})
const base = 'http://127.0.0.1:' + (await bind(fake))
const procs = []
let host, browser, other, phase = 'setup', logs = ''
function fixtureEnv(extra = {}) {
  const names = ['DSH_HOME','DSH_TELEMETRY_DISABLED','TY_HOME','TY_PYTHON','TY_DSH_BIN','TY_REPO','TY_MODE',
    'TY_PORT','TY_BIND','TY_PROFILE','TY_WEB_PORT','TY_AUTO_GATEWAY','TY_PROVIDER_TRANSPORT','TY_PLAYWRIGHT','TY_BROWSER_EXECUTABLE',
    'TY_NO_DEFAULT_BASE','TY_DEFAULT_BASE','TY_GOVERNOR_ENABLED',
    'TINGYUN_DATA_ROOT','PYTHONPATH','PYTHONDONTWRITEBYTECODE','SSH_CONNECTION','XDG_CACHE_HOME','XDG_CONFIG_HOME',
    'XDG_DATA_HOME','XDG_STATE_HOME','XDG_RUNTIME_DIR','DISPLAY','XAUTHORITY','WAYLAND_DISPLAY','DBUS_SESSION_BUS_ADDRESS']
  return buildChildEnv(process.env, { ...Object.fromEntries(names.filter(k=>process.env[k] !== undefined).map(k=>[k,process.env[k]])),
    TY_GOVERNOR_ENABLED: '0',
    npm_config_offline:'true', npm_config_update_notifier:'false', ...extra })
}
function launch(cmd, args, cwd = work, controlled = false) {
  const resolved = resolveCommand(cmd, args)
  const ipc = isWindows && controlled && resolved.command === process.execPath
  // Windows does not deliver POSIX signals via ChildProcess.kill. For Node CLIs
  // alone, a private pipe delivers the same SIGINT/SIGTERM event to their real
  // cleanup handler. This is not a claim about a physical Windows console.
  const params = ipc ? ['--import', pathToFileURL(join(work, 'ctrl-event.mjs')).href, ...resolved.args] : resolved.args
  const child = spawn(resolved.command, params, { ...resolved.options, cwd, env:fixtureEnv(), windowsHide: true,
    stdio: ipc ? ['ignore', 'pipe', 'pipe', 'ipc'] : ['ignore', 'pipe', 'pipe'] })
  procs.push(child)
  for (const stream of [child.stdout, child.stderr])
    stream.on('data', (chunk) => {
      logs += chunk
    })
  return child
}
function interrupt(child, signal) {
  if (isWindows && child.connected) child.send(signal)
  else if (isWindows) return stopChild(child, 5000)
  else child.kill(signal)
}
async function providerAt(file) {
  const desc = JSON.parse(await readFile(file, 'utf8'))
  assert.deepEqual([desc.version,desc.transport,desc.host],[1,'loopback-tcp','127.0.0.1'])
  assert.ok(Number.isInteger(desc.port) && desc.port > 0 && desc.port < 65536)
  assert.ok(typeof desc.secret === 'string' && /^[a-z0-9]{64}$/.test(desc.secret))
  if (!secrets.includes(desc.secret)) secrets.push(desc.secret)
  await securePath(file)
  return desc
}
function alive(pid) {
  try { process.kill(pid, 0); return true } catch (err) { if (err.code === 'ESRCH') return false; throw err }
}
async function until(fn) {
  for (let i = 0; i < 240; i++) {
    if (await fn()) return
    await wait(100)
  }
  throw Error('timeout')
}
async function scan(folder) {
  for (const f of await readdir(folder, { withFileTypes: true })) {
    const path = join(folder, f.name)
    if (f.isDirectory()) await scan(path)
    if (f.isFile()) check(await readFile(path, 'utf8'))
  }
}
function check(text) {
  assert.ok(!secrets.some((k) => text.includes(k)), 'secret in artifact')
  assert.ok(!/authorization|cookie|bearer /i.test(text), 'sensitive header in artifact')
}

try {
  const { chromium } = requireHere(browserModule)
  const protocol = ['endpoint-contracts.yaml','workflows.yaml','gaps-and-conflicts.md','tingyun-capability-protocol.md']
  await mkdir(join(work, 'research','protocol'), { recursive: true })
  for (const file of protocol) await copyFile(join(repo,'research','protocol',file), join(work,'research','protocol',file))
  await cp(join(repo,'schemas'), join(work,'schemas'), { recursive:true })
  await cp(join(repo,'src'), join(work,'src'), { recursive:true,
    filter:path => basename(path) !== '__pycache__' && !path.endsWith('.pyc') })
  if (isWindows) await writeFile(join(work,'ctrl-event.mjs'),
    "if(process.send){process.on('message',s=>{if(['SIGINT','SIGTERM'].includes(s)){process.disconnect();process.emit(s)}});process.channel.unref()}\n")
  const userHome = join(work,'synthetic-user')
  await mkdir(userHome, { mode:0o700 })
  Object.assign(process.env, {
    HOME:userHome, ...(isWindows ? {USERPROFILE:userHome,APPDATA:join(userHome,'roaming'),LOCALAPPDATA:join(userHome,'local')} : {}),
    XDG_CACHE_HOME:join(userHome,'cache'), XDG_CONFIG_HOME:join(userHome,'config'),
    XDG_DATA_HOME:join(userHome,'data'), XDG_STATE_HOME:join(userHome,'state'), TY_PLAYWRIGHT:browserModule,
    DSH_TELEMETRY_DISABLED: '1',
    DSH_HOME: join(work, 'profile'),
    TY_HOME: home,
    TY_REPO: work,
    TY_MODE: 'proxy',
    TY_BIND: '127.0.0.1',
    TY_PORT: await port(),
    TINGYUN_DATA_ROOT: join(work, 'runs'),
    TY_DSH_BIN: dsh,
    TY_PYTHON: python,
    TY_NO_DEFAULT_BASE: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONPATH: join(work, 'src'),
  })
  for (const k of ['TINGYUN_AUTHORIZATION','TINGYUN_BASE_URL','DSH_WEB_URL','DEBUG','TY_AUTO_GATEWAY','TY_PROVIDER_PORT','TY_WEB_PORT','TY_URL'])
    delete process.env[k]
  const gateway = 'http://127.0.0.1:' + process.env.TY_PORT
  const online = () =>
    fetch(gateway + '/healthz')
      .then((r) => r.ok)
      .catch(() => false)
  const url = 'http://127.0.0.1:' + (await port())
  let web, external
  if (real) {
    delete process.env.TY_REPO
    delete process.env.PYTHONPATH
    const project = join(work, 'project')
    await mkdir(project)
    const integrationRoot = join(work,'integrations')
    await mkdir(join(integrationRoot,'gateway'),{recursive:true})
    await mkdir(join(integrationRoot,'dsh-plugin-tingyun','scripts'),{recursive:true})
    await mkdir(join(integrationRoot,'dsh-plugin-tingyun','locale'),{recursive:true})
    await mkdir(join(integrationRoot,'dsh-plugin-tingyun','docs'),{recursive:true})
    for (const file of skillFiles) await mkdir(join(integrationRoot, 'dsh-plugin-tingyun', file, '..'), {recursive:true})
    // Stage only real inputs used by the packer/launcher, not shell wrappers,
    // hidden config, developer profiles, previously built archives, or fixtures.
    const needed = ['local.mjs','playwright.mjs','gateway/verify.py',
      ...['package.json','platform.js','index.js','client.js','proxy.js','managed.js','capture.js','runtime.js',
        'prompt.js','skills.js',...skillFiles,'icon.svg','locale/en.json','locale/zh.json','docs/DETAIL.md','docs/DETAIL.zh.md',
        'cordis.patch.yml','scripts/pack.mjs','scripts/build.mjs'].map(name => 'dsh-plugin-tingyun/'+name)]
    for (const file of needed) await copyFile(join(repo,'integrations',file),join(integrationRoot,file))
    await mkdir(home, { mode: 0o700 })
    await securePath(home, { directory: true, strictCustom: true, created: true })
    await atomicWritePrivate(join(home,'runtime.json'), JSON.stringify({ extra: 123 }))
    phase = 'real archive/profile install'
    const plugin = join(work,'integrations','dsh-plugin-tingyun')
    const { packPlugin } = await import(pathToFileURL(join(plugin,'scripts','pack.mjs')).href)
    const packaged = packPlugin(join(work, 'detached-archives'))
    assert.ok(packaged.bytes > 0 && packaged.files > 0 && /^[0-9a-f]{64}$/.test(packaged.sha256))
    const install = join(work,'integrations','local.mjs')
    for (let i = 0; i < 2; i++) {
      check(execFileSync(process.execPath, [install, 'install', 'web'], { cwd: project, env:fixtureEnv(), stdio: 'pipe', encoding: 'utf8' }))
    }
    assert.equal(
      (await readdir(join(work, 'integrations/dsh-plugin-tingyun'))).filter((f) => f.endsWith('.tgz')).length,
      1,
    )
    const config = JSON.parse(await readFile(join(home, 'runtime.json'), 'utf8'))
    assert.equal(config.repo, realpathSync(work))
    assert.equal(config.extra, 123)
    assert.ok(isAbsolute(config.python))
    assert.ok(!existsSync(join(home, 'gateway.key')))
    phase = 'isolated real dsh web startup'
    web = launch(dsh, ['web', '--host', '127.0.0.1', '--port', new URL(url).port, '--no-open'], project, true)
    await until(() => logs.match(/dsh web: http[^\s]+/))
  } else {
    if (managed) process.env.TY_AUTO_GATEWAY = '0'
    external = launch(python, ['-B', '-m', 'tingyun_cli.gateway'])
  }
  phase = 'isolated Python gateway startup'
  await until(online)
  const key = (await readFile(join(home, 'gateway.key'), 'utf8')).trim()
  secrets.push(key)
  for (const file of ['', 'gateway.key', ...(real ? ['runtime.json'] : [])]) {
    if (isWindows) await securePath(join(home,file),{ directory: !file })
    else assert.equal((await stat(join(home, file))).mode & 0o777, file ? 0o600 : 0o700)
  }
  const send = (data, auth = key, path = '/v1/command') =>
    fetch(gateway + path, {
      method: 'POST',
      body: JSON.stringify(data),
      headers: { 'content-type': 'application/json', ...(auth ? { Authorization: 'Bearer ' + auth } : {}) },
    })
  assert.equal((await send({}, null)).status, 401)
  assert.equal((await send({}, 'wrong')).status, 401)
  assert.equal((await send({}, key, tree)).status, 404)
  for (const bad of [
    { command: 'discover', path: tree },
    { command: 'source', recipe: '--help' },
    { command: 'item show', from: '../x' },
  ])
    assert.equal((await send(bad)).status, 400)
  phase = 'isolated Chromium'
  browser = await chromium.launch({ ...(process.env.TY_BROWSER_EXECUTABLE ? { executablePath: process.env.TY_BROWSER_EXECUTABLE } : { channel:'chrome' }),
    args:['--disable-background-networking'], env:fixtureEnv() })
  phase = 'dsh provider / browser control'
  const page = await browser.newPage()
  page.setDefaultTimeout(12000)
  await page.route('**/*', (r) =>
    /^(127\.0\.0\.1|localhost|[a-f0-9]+\.localhost)$/.test(new URL(r.request().url()).hostname)
      ? r.continue()
      : r.abort(),
  )
  let tool, record, flow, frame, stop
  if (real) {
    assert.ok(
      [401, 403].includes(
        (
          await fetch(url + '/__tingyun', {
            method: 'POST',
            headers: { Origin: url, 'X-Ty-Control': '1' },
            body: '{}',
          })
        ).status,
      ),
    )
    await page.goto(logs.match(/dsh web: (http[^\s]+)/)[1])
    // First-run dialogs can arrive after the shell, and the sidebar may already be open.
    const guide = page.getByText('听云 APM').first()
    const openSidebar = page.locator(
      '[aria-label=打开右侧边栏],[title=打开右侧边栏],[aria-label="Open right sidebar" i],[title="Open right sidebar" i]',
    ).first()
    const welcome = page.getByText(/^(继续|Continue)$/).first()
    await until(async () => {
      if (await welcome.isVisible()) await welcome.click({ timeout: 1000 }).catch(() => {})
      else if (await page.getByRole('dialog').count()) await page.keyboard.press('Escape')
      else if (await guide.isVisible()) return true
      else if (await openSidebar.isVisible()) {
        await openSidebar.click({ timeout: 1000 }).catch(() => page.keyboard.press('Escape'))
      }
      return false
    })
    await guide.click()
    await page.getByText('● 网关在线').waitFor()
    for (const [name, value] of Object.entries({ base: base + '/path', account, password }))
      await page.locator('input[name=' + name + ']').fill(value)
    await page.getByText('保存并打开').click()
    await page.getByText(/地址必须仅填 Origin/).waitFor()
    for (const [name, value] of Object.entries({ base, account, password }))
      await page.locator('input[name=' + name + ']').fill(value)
    await page.getByText('保存并打开').click()
    frame = page.frameLocator('iframe[title=听云]')
    await frame.locator('form').first().waitFor()
    await page.getByText('🔴 开始录制').click()
    await page.locator('input[name=slug]').fill('offline')
    await page.locator('form.ty-rec-bar button[type=submit]').click()
    await page.getByText('⏹ 停止录制').waitFor()
    for (const [label, target] of [['Open detail', '/detail?id=1'], ['Detail link', '/detail2'], ['Form detail', '/detail3?id=3']]) {
      await frame.getByText(label).click()
      await frame.getByText(target, { exact: true }).waitFor()
      await page.getByText('← 返回').click()
      await frame.getByText('Login').waitFor()
    }
    assert.ok(await frame.locator('body').evaluate(() =>
      ['javascript:void(0)', 'data:text/plain,test', 'https://example.org/'].every(url => window.open(url) === null)))
    await page.getByText('自动填账密').click()
    stop = async () => {
      await page.getByText('● 已捕获 Token').waitFor()
      await page.getByText('录制中 · 6 条').waitFor()
      await page.getByText('验证工具').click()
      await page.getByText('tingyun_read 已确认凭据配置').waitFor()
      await page.getByText('⏹ 停止录制').click()
      await page.getByText(/捕获 6 条 · 新接口 3 · 结构变化 [1-9] · 疑似 WRITE 1/).waitFor()
      await page.getByText(/^research\/sources\/captures\/.*capture-diff.md$/).waitFor()
      await page.getByText('🔴 开始录制').waitFor()
    }
  } else {
    const { startHost } = await import('./dsh-plugin-tingyun/index.js')
    host = await startHost(
      {
        credentials: {
          async readRecord() {
            return record
          },
          async modifyRecord(k, fn) {
            record = await fn(record)
          },
        },
        tools: {
          register: (t) => {
            tool = t
          },
        },
        authorization: {
          registerFlow: (f) => {
            flow = f
          },
        },
        webServer: { register: () => () => {} },
      },
      {
        surfaceFactory: managed
          ? async (host) =>
              (await import('./dsh-plugin-tingyun/managed.js')).attachManaged(host, page, () => page.close())
          : undefined,
        async silentLogin({ base, account, password }, signal) {
          const res = await fetch(base + '/login', {
            method: 'POST',
            body: new URLSearchParams({ account, password }),
            signal,
          })
          return (await res.json()).token
        },
      },
    )
    const inputs = [base, account, password]
    await flow.run({ prompt: async () => inputs.shift(), signal: new AbortController().signal })
    const { origin } = await host.control({ op: 'open' }, 'http://127.0.0.1')
    await host.control({ op: 'start', slug: 'offline' })
    if (!managed) {
      const r = await page.goto(origin)
      assert.equal(r.headers()['x-frame-options'], undefined)
      assert.ok(!r.headers()['content-security-policy'].includes("frame-ancestors 'none'"))
    }
    frame = page
    await host.control({ op: 'fill' })
    if (!managed) await page.evaluate(() => window.postMessage('ty-fill', location.origin))
    stop = () => host.control({ op: 'stop' })
  }
  await until(async () => (await frame.locator('input[type=password]').inputValue()) === password)
  await frame.getByText('Login').click()
  await frame.getByText('done').waitFor()
  if (managed) await wait(300)
  await stop()
  const primaryFile = join(home,'provider.json')
  const primary = await providerAt(primaryFile)
  assert.ok(Number.isInteger(primary.pid) && primary.pid > 0)
  if (!real) assert.equal(primary.pid, process.pid, 'synthetic host provider owner')
  assert.ok(receivedCookie)
  const call = async (command, args = {}) => {
    const res = await send({ command, ...args })
    const text = await res.text()
    check(text)
    const data = JSON.parse(text)
    assert.equal(res.status, 200, command)
    assert.equal(data.status, 'SUCCESS', command + ' ' + data.status)
    return data
  }
  assert.equal((await call('status')).auth, 'CONFIGURED')
  const run = await call('discover', { query: 'orders' })
  assert.equal(run.artifact_summary[0].item_count, 1)
  const shown = await call('run show', { run_id: run.run_id, item_preview: 20, offset: 0, sort: 'default' })
  const from = shown.artifacts[0].preview[0].ref
  const compact = await call('item show', { from })
  const full = await call('item show', { from, with_transitions: true })
  const can = await call('can', { from })
  assert.deepEqual(full.transitions, can.transitions)
  assert.deepEqual(compact.available_transition_ids, can.transitions.map(t => t.transition_id))
  const collected = await call('collect', { from, time_context: 'last_30m' })
  const catalog = await call('run show', { run_id: collected.run_id })
  const candidate = catalog.artifacts.find(a => a.name === 'candidates').preview[0].ref
  const acquire = async (recipe, args = {}) => {
    const options = { recipe, time_context: 'last_60m', ...args }
    const receipt = real
      ? await call('source', options)
      : await tool.execute({ command: 'source', ...options }, { signal: new AbortController().signal })
    assert.equal(receipt.status, 'SUCCESS', recipe)
    const result = await call('run show', { run_id: receipt.run_id })
    return result.artifacts[0].preview[0].ref
  }
  const component = await acquire('db-list', { from })
  const sql = await acquire('db-sql-list', { from: component, mode: 'actions' })
  await acquire('db-sql-traces', { from: sql })
  const deployment = await acquire('deploy-hosts', { page_size: 3 })
  const processRef = await acquire('host-processes', { from: deployment })
  await acquire('process-chart', { from: processRef, chart: 'cpu' })
  const topo = await acquire('global-topo')
  await acquire('global-topo', { from: topo })
  await acquire('app-settings', { from: candidate })
  await call('run recent')
  const smoke = await promisify(execFile)(process.execPath, [join(repo,'integrations','local.mjs'),'gateway','check'], {
    env: fixtureEnv({ TY_URL: gateway, TY_QUERY: 'orders', TY_REF: from }),
  })
  check(smoke.stdout + smoke.stderr)
  assert.ok(smoke.stdout.includes('collect 200 SUCCESS'))
  await call('source', { recipe: 'alarm-events', time_context: 'last_30m', page: 2 })
  const search = { recipe: 'trace-search', from, time_context: 'last_30m', trace_status: '2', page_size: 7 }
  assert.equal((await call('source', search)).artifact_summary[0].item_count, 1)
  if (!real) {
    const hit = await tool.execute({ command: 'source', ...search }, { signal: new AbortController().signal })
    assert.equal(hit.artifact_summary[0].item_count, 1)
    assert.ok(record.payload.token === token)
    await assert.rejects(
      tool.execute({ command: 'status', path: '/' }, { signal: new AbortController().signal }),
    )
    for (const options of [{ page_size: true }, { timeframe: '300-20' }, { request_id: 'a/b' }, { action_type: 'any' }])
      await assert.rejects(tool.execute({ command: 'source', recipe: 'trace-search', ...options },
        { signal: new AbortController().signal }))
    await assert.rejects(tool.execute({ command: 'status' }, { signal: AbortSignal.abort() }))
    token = 'expired'
    const before = trees
    const data = await tool.execute({ command: 'discover' }, { signal: new AbortController().signal })
    assert.equal(data.status, 'SUCCESS')
    assert.equal(expired, 1)
    assert.equal(logins, 2)
    assert.equal(trees, before + 1)
    assert.ok(record.payload.token === token)
    check(JSON.stringify(data))
    const dest = join(work, 'export')
    const exported = await promisify(execFile)(python, [
      '-B', '-m',
      'tingyun_cli',
      'sanitized-export',
      '--run-id',
      data.run_id,
      '--output',
      dest,
    ], { env:fixtureEnv() })
    check(exported.stdout + exported.stderr)
    await scan(dest)
  }
  const captures = join(work, 'research/sources/captures')
  const folder = join(captures, (await readdir(captures))[0])
  assert.equal((await readdir(folder)).filter((f) => f.endsWith('-request.json')).length, 6)
  assert.ok((await readFile(join(folder, 'routes.json'), 'utf8')).includes('instances'))
  if (real) {
    const routes = await readFile(join(folder, 'routes.json'), 'utf8')
    for (const path of ['/detail"', '/detail2"', '/detail3"']) assert.ok(routes.includes(path))
  }
  const diff = await readFile(join(folder, 'capture-diff.md'), 'utf8')
  assert.ok(diff.includes('query.extra') && diff.includes('response_body.echo'))
  assert.ok(diff.includes('#1 response_body.data[0].id'))
  assert.equal(diff.match(/GET \/server-api\/new-metric/g)?.length, 1)
  assert.ok(diff.split('疑似 WRITE')[1].includes('POST /server-api/rule/delete'))
  await scan(join(work, 'runs'))
  assert.ok(diff.includes('GET /trace-api/new-metric'))
  for (const file of await readdir(folder))
    assert.doesNotMatch(await readFile(join(folder, file), 'utf8'), /forbidden-echo|discard-me|hidden-key|hidden-header|hidden-pair/)
  await scan(captures)
  if (real) {
    await browser.close()
    const exited = once(web, 'exit')
    await interrupt(web,'SIGTERM')
    await Promise.race([
      exited,
      wait(10000, undefined, { ref: false }).then(() => {
        throw Error('dsh shutdown timeout')
      }),
    ])
    await until(async () => !(await online()) && !existsSync(primaryFile) && (isWindows || !existsSync(join(home,'provider.sock'))))
    // Exercise launcher refresh and shutdown without creating a public tunnel.
    phase = 'managed launcher multi-profile ownership and shutdown'
    const local = join(work,'integrations','local.mjs')
    const client = 'integrations/dsh-plugin-tingyun/client.js'
    const updated = (await readFile(join(work, client), 'utf8')) + '\n// refresh fixture\n'
    await writeFile(join(work, client), updated)
    const bin = join(work, 'bin')
    await mkdir(bin)
    const marker = join(work,'tunnel-started.json')
    const fakeScript = join(bin,isWindows ? 'cloudflared.cjs' : 'cloudflared')
    await writeFile(fakeScript, [
      '#!/usr/bin/env node',
      "const fs = require('node:fs')",
      "if(process.argv[2] === '--version') process.exit(0)",
      "if(JSON.stringify(process.argv.slice(2)) !== JSON.stringify(['tunnel','--url'," + JSON.stringify(gateway) + "])) process.exit(1)",
      "fs.writeFileSync(" + JSON.stringify(marker) + ",JSON.stringify({pid:process.pid}))",
      "console.error('https://offline-test.trycloudflare.com')",
      "setInterval(()=>{},30000)",
    ].join('\n')+'\n', {mode:0o700})
    if (isWindows) await writeFile(join(bin,'cloudflared.cmd'),'@node "%~dp0cloudflared.cjs" %*\r\n')
    Object.assign(process.env, {
      PATH: bin + delimiter + process.env.PATH, TY_WEB_PORT: await port(), SSH_CONNECTION:'offline', TY_PROFILE:'web',
    })
    assert.ok(resolveCommand('cloudflared').path.startsWith(realpathSync(bin)), 'only the synthetic local tunnel is permitted')
    assert.throws(() => execFileSync(process.execPath,[local,'start','--bind','0.0.0.0'],{env:fixtureEnv(),stdio:'pipe'}))
    // A real second loopback provider owns the default descriptor. The launcher
    // must use its numbered namespace and must not tear the first one down.
    const { startCredentialProvider } = await import('./dsh-plugin-tingyun/index.js')
    other = await startCredentialProvider(()=>({account:'isolated-other'}),{port:''})
    const existing = await providerAt(other.file)
    const owned = join(home, 'provider-' + process.env.TY_WEB_PORT + '.json')
    const launcher = launch(process.execPath,[local,'start','--tunnel','cloudflared','--managed'], work, true)
    await until(() => logs.includes('https://offline-test.trycloudflare.com'))
    assert.ok(await online())
    const ours = await providerAt(owned)
    assert.notEqual(ours.port,existing.port)
    assert.ok(ours.secret !== existing.secret)
    const tunnelPid = JSON.parse(await readFile(marker,'utf8')).pid
    assert.ok(alive(tunnelPid))
    const status = await send({ command: 'status' })
    assert.equal(status.status, 200)
    assert.equal((await status.json()).auth, 'CONFIGURED')
    assert.ok(
      (await readFile(
        join(process.env.DSH_HOME, 'profiles/web/node_modules/dsh-plugin-tingyun/client.js'),
        'utf8',
      )) === updated,
    )
    await interrupt(launcher,'SIGINT')
    await until(() => launcher.exitCode !== null || launcher.signalCode)
    assert.equal(launcher.exitCode,0)
    await until(() => !alive(tunnelPid))
    assert.ok(!existsSync(owned))
    assert.ok((await providerAt(primaryFile)).secret === existing.secret)
    await other.close()
    other = null
    assert.ok(!existsSync(primaryFile) && (isWindows || !existsSync(join(home,'provider.sock'))))
    assert.ok(!(await online()))
  } else {
    await host.close()
    host = null
    assert.ok(!existsSync(primaryFile) && (isWindows || !existsSync(join(home, 'provider.sock'))))
    assert.equal(external.exitCode, null)
    assert.ok(await online())
  }
  assert.ok(!secrets.some((k) => logs.includes(k)))
  assert.ok(!logs.includes('entry did not activate'))
  console.log(
    managed
      ? 'PASS managed Playwright + gateway + capture + recovery'
      : real
        ? 'PASS dsh Web outside repo + install/update + auto gateway + tingyun_read + capture + mock tunnel shutdown'
        : 'PASS fake host + real defineTool + browser + gateway + 401 recovery + capture',
  )
} catch (err) {
  // Never include raw Playwright call logs, environment, launch URLs or assertion operands.
  console.error(
    'FAIL ' + mode + ' · ' + phase, err.code || err.name,
    err.stack
      .split('\n')
      .filter((l) => l.includes('offline.mjs:'))
      .slice(-3)
      .join(' '),
  )
  process.exitCode = 1
} finally {
  await browser?.close()
  await host?.close()
  await other?.close()
  for (const p of procs) await stopChild(p)
  fake.close()
  fake.closeAllConnections()
  await rm(work, { recursive: true, force: true })
}
