// Offline harness. All upstream URLs are allocated here on IPv4 loopback.
import assert from 'node:assert/strict'
import http from 'node:http'
import net from 'node:net'
import { randomBytes } from 'node:crypto'
import { playwrightPath } from './playwright.mjs'
import { existsSync, realpathSync } from 'node:fs'
import { cp, stat, mkdtemp, readFile, writeFile, mkdir, symlink, readdir, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { once } from 'node:events'
import { promisify } from 'node:util'
import { execFile, spawn, execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { setTimeout as wait } from 'node:timers/promises'

const real = process.argv.includes('--profile')
const managed = process.argv.includes('--managed')
const repo = resolve(import.meta.dirname, '..')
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
  s.close()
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
let host,
  browser,
  logs = ''
function launch(cmd, args, cwd = work) {
  const child = spawn(cmd, args, { cwd, stdio: ['ignore', 'pipe', 'pipe'] })
  procs.push(child)
  for (const stream of [child.stdout, child.stderr])
    stream.on('data', (chunk) => {
      logs += chunk
    })
  return child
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
  const { chromium } = createRequire(import.meta.url)(playwrightPath())
  await mkdir(join(work, 'research'))
  await symlink(join(repo, 'research/protocol'), join(work, 'research/protocol'))
  await symlink(join(repo, 'src'), join(work, 'src'))
  Object.assign(process.env, {
    DSH_TELEMETRY_DISABLED: '1',
    DSH_HOME: join(work, 'profile'),
    TY_HOME: home,
    TY_REPO: work,
    TY_MODE: 'proxy',
    TY_BIND: '127.0.0.1',
    TY_PORT: await port(),
    TINGYUN_DATA_ROOT: join(work, 'runs'),
    TY_DSH_BIN: execFileSync('which', ['dsh'], { encoding: 'utf8' }).trim(),
    PYTHONPATH: join(repo, 'src'),
  })
  for (const k of ['TINGYUN_AUTHORIZATION', 'TINGYUN_BASE_URL', 'DSH_WEB_URL', 'DEBUG', 'TY_AUTO_GATEWAY'])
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
    delete process.env.TY_DSH_BIN
    delete process.env.PYTHONPATH
    const project = join(work, 'project')
    await mkdir(project)
    await cp(join(repo, 'integrations'), join(work, 'integrations'), {
      recursive: true,
      filter: (path) => !path.endsWith('.tgz') && !path.endsWith('node_modules'),
    })
    await mkdir(home, { mode: 0o700 })
    await writeFile(join(home, 'runtime.json'), JSON.stringify({ extra: 123 }), { mode: 0o600 })
    const install = join(work, 'integrations/dsh-plugin-tingyun/install')
    for (let i = 0; i < 2; i++) {
      check(execFileSync(install, ['web'], { cwd: project, stdio: 'pipe', encoding: 'utf8' }))
    }
    assert.equal(
      (await readdir(join(work, 'integrations/dsh-plugin-tingyun'))).filter((f) => f.endsWith('.tgz')).length,
      1,
    )
    const config = JSON.parse(await readFile(join(home, 'runtime.json'), 'utf8'))
    assert.equal(config.repo, realpathSync(work))
    assert.equal(config.extra, 123)
    assert.ok(config.python.startsWith('/'))
    assert.ok(!existsSync(join(home, 'gateway.key')))
    web = launch('dsh', ['web', '--host', '127.0.0.1', '--port', new URL(url).port, '--no-open'], project)
    await until(() => logs.match(/dsh web: http[^\s]+/))
  } else {
    if (managed) process.env.TY_AUTO_GATEWAY = '0'
    external = launch('python3', ['-m', 'tingyun_cli.gateway'])
  }
  await until(online)
  const key = (await readFile(join(home, 'gateway.key'), 'utf8')).trim()
  secrets.push(key)
  for (const file of ['', 'gateway.key', ...(real ? ['runtime.json'] : [])])
    assert.equal((await stat(join(home, file))).mode & 0o777, file ? 0o600 : 0o700)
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
  browser = await chromium.launch({ channel: 'chrome', args: ['--disable-background-networking'] })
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
    await page.getByText('保存到 dsh 凭据并打开').click()
    await page.getByText(/地址必须仅填 Origin/).waitFor()
    for (const [name, value] of Object.entries({ base, account, password }))
      await page.locator('input[name=' + name + ']').fill(value)
    await page.getByText('保存到 dsh 凭据并打开').click()
    frame = page.frameLocator('iframe[title=听云]')
    await frame.locator('form').first().waitFor()
    page.once('dialog', (d) => d.accept('offline'))
    await page.getByText('🔴 开始录制').click()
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
  const smoke = await promisify(execFile)(join(repo, 'integrations/gateway/gateway'), ['check'], {
    env: { ...process.env, TY_URL: gateway, TY_QUERY: 'orders', TY_REF: from },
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
    const exported = await promisify(execFile)('python3', [
      '-m',
      'tingyun_cli',
      'sanitized-export',
      '--run-id',
      data.run_id,
      '--output',
      dest,
    ])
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
    web.kill('SIGTERM')
    await Promise.race([
      exited,
      wait(10000, undefined, { ref: false }).then(() => {
        throw Error('dsh shutdown timeout')
      }),
    ])
    await until(async () => !(await online()) && !existsSync(join(home, 'provider.sock')))
    // Exercise launcher refresh and shutdown without creating a public tunnel.
    const local = join(work, 'integrations/start-local')
    const client = 'integrations/dsh-plugin-tingyun/client.js'
    const updated = (await readFile(join(work, client), 'utf8')) + '\n// refresh fixture\n'
    await writeFile(join(work, client), updated)
    const bin = join(work, 'bin')
    await mkdir(bin)
    await writeFile(
      join(bin, 'cloudflared'),
      `#!/bin/sh
[ "$1" = "--version" ] && exit 0
[ "$*" = "tunnel --url ${gateway}" ] || exit 1
trap 'touch "${work}/tunnel-stopped"; exit 0' TERM
echo 'https://offline-test.trycloudflare.com' >&2
while true; do sleep 0.1; done
`,
      { mode: 0o700 },
    )
    Object.assign(process.env, {
      PATH: bin + ':' + process.env.PATH,
      TY_WEB_PORT: await port(),
      SSH_CONNECTION: 'offline',
      TY_PROFILE: 'web',
    })
    assert.throws(() => execFileSync(local, ['--bind', '0.0.0.0'], { stdio: 'pipe' }))
    // Simulate a second dsh process keeping the shared profile socket open.
    const other = net.createServer((socket) => socket.destroy()).unref()
    other.listen(join(home, 'provider.sock'))
    await once(other, 'listening')
    const owned = join(home, 'provider-' + process.env.TY_WEB_PORT + '.sock')
    const launcher = launch(local, ['--tunnel', 'cloudflared', '--managed'])
    await until(() => logs.includes('https://offline-test.trycloudflare.com'))
    assert.ok(await online())
    assert.ok(existsSync(owned))
    const status = await send({ command: 'status' })
    assert.equal(status.status, 200)
    assert.equal((await status.json()).auth, 'CONFIGURED')
    assert.ok(
      (await readFile(
        join(process.env.DSH_HOME, 'profiles/web/node_modules/dsh-plugin-tingyun/client.js'),
        'utf8',
      )) === updated,
    )
    launcher.kill('SIGINT')
    await until(() => launcher.exitCode !== null)
    assert.equal(launcher.exitCode, 0)
    assert.ok(existsSync(join(work, 'tunnel-stopped')))
    assert.ok(!existsSync(owned))
    assert.ok(existsSync(join(home, 'provider.sock')))
    other.close()
    await once(other, 'close')
    assert.ok(!existsSync(join(home, 'provider.sock')))
    assert.ok(!(await online()))
  } else {
    await host.close()
    host = null
    assert.ok(!existsSync(join(home, 'provider.sock')))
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
    err.name,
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
  for (const p of procs)
    if (p.exitCode === null && !p.signalCode) {
      p.kill()
      await Promise.race([once(p, 'exit'), wait(2000).then(() => p.kill('SIGKILL'))])
    }
  fake.close()
  fake.closeAllConnections()
  await rm(work, { recursive: true, force: true })
}
