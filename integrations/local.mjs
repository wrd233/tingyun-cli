import { execFileSync, spawn } from 'node:child_process'
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as wait } from 'node:timers/promises'
import { once } from 'node:events'
import { playwrightPath } from './playwright.mjs'
import { packPlugin, packageFiles, packageMatches } from './dsh-plugin-tingyun/scripts/pack.mjs'
import { atomicWritePrivate, buildChildEnv, findPython, isWindows, resolveCommand,
  securePath, stopChild } from './dsh-plugin-tingyun/platform.js'
import { configPath, gatewayKey, gatewayUrl, healthy, home, keyPath, providerReady,
  relativeRepo as localRepo, settings, startGateway } from './dsh-plugin-tingyun/runtime.js'

const env = process.env
const name = 'dsh-plugin-tingyun'
const repo = realpathSync(localRepo)
const dir = join(import.meta.dirname, name)
const [mode = 'start', ...args] = process.argv.slice(2)
const profile = mode === 'install' ? args[0] || env.TY_PROFILE || 'web' : env.TY_PROFILE || 'web'
const forwarded = ['DSH_HOME', 'DSH_TELEMETRY_DISABLED', 'TY_HOME', 'TY_REPO', 'TY_PYTHON',
  'TY_PROFILE', 'TY_PORT', 'TY_WEB_PORT', 'TY_BIND', 'TY_MODE', 'TY_PLAYWRIGHT',
  'TY_BROWSER_EXECUTABLE', 'TY_PROVIDER_PORT', 'TY_PROVIDER_TRANSPORT', 'TY_AUTO_GATEWAY',
  'TY_DSH_BIN', 'TINGYUN_DATA_ROOT', 'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY',
  'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS', 'SSH_CONNECTION', 'SSH_TTY',
  'PLAYWRIGHT_BROWSERS_PATH']
function childEnv(extra) {
  // Only explicit runtime settings cross into DSH/Python/npm. In particular,
  // legacy credentials and unrelated debug/env-file hooks never cross.
  return buildChildEnv(env, {
    ...Object.fromEntries(forwarded.filter(name => env[name] !== undefined).map(name => [name, env[name]])),
    npm_config_offline: 'true', npm_config_update_notifier: 'false', PYTHONDONTWRITEBYTECODE: '1',
    ...extra,
  })
}
function run(cmd, ...params) {
  try {
    const resolved = resolveCommand(cmd === 'dsh' ? env.TY_DSH_BIN || cmd : cmd, params)
    return execFileSync(resolved.command, resolved.args, {
      ...resolved.options, cwd: dir, encoding: 'utf8', stdio: 'pipe',
      env: childEnv(), timeout: 120000, windowsHide: true,
    }).trim()
  } catch {
    throw Error(cmd + ' 执行失败，请检查依赖、版本及 profile')
  }
}

function dshVersion() {
  const version = run('dsh', '--version')
  if (!/^0\.(?:2|3)\.\d+(?:[-+][\w.+-]+)?$/.test(version))
    throw Error('需要 dsh 0.2.1-rc.2 至 0.3.x')
  const [major, minor, patch] = process.versions.node.split('.').map(Number)
  const [,, dshPatch] = version.split('.')
  if (version.startsWith('0.2.') &&
      (parseInt(dshPatch, 10) < 1 || (/^0\.2\.1-/.test(version) &&
        !(Number(/^0\.2\.1-rc\.(\d+)(?:\+|$)/.exec(version)?.[1]) >= 2))))
    throw Error('需要 dsh 0.2.1-rc.2 至 0.3.x')
  if (version.startsWith('0.3.') &&
      !((major === 24 && (minor > 22 || (minor === 22 && patch >= 3))) ||
        major > 26 || (major === 26 && (minor > 13 || (minor === 13 && patch >= 1)))))
    throw Error('dsh 0.3 需要 Node ^24.22.3 或 >=26.13.1')
  if (major < 22 || (major === 22 && minor < 15)) throw Error('需要 Node 22.15+')
  return version
}

async function install() {
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]*$/.test(profile)) throw Error('无效 profile')
  if (mode === 'install' && args.length > 1) throw Error('install [profile]')
  const config = await settings()
  const python = await findPython({ configured: config.python })
  dshVersion()
  const root = resolve(env.DSH_HOME || join(homedir(), '.dsh'), 'profiles', profile)
  const json = path => JSON.parse(readFileSync(join(path, 'package.json'), 'utf8'))
  const installed = existsSync(join(root, 'package.json')) && Object.hasOwn(json(root).dependencies || {}, name)
  const target = join(root, 'node_modules', name)
  const expected = packageFiles()
  if (mode === 'install' || !installed || !packageMatches(target, expected)) {
    let archive
    try { archive = packPlugin().path }
    catch { throw Error('插件离线打包失败，请运行 npm run plugin:pack 检查') }
    const plugin = (...params) => run('dsh', 'plugin', '--profile', profile, ...params)
    if (installed) plugin('remove', name)
    plugin('add', '--offline', archive)
    if (!packageMatches(target, expected)) throw Error('已安装插件与打包内容不一致')
    console.log('已安装听云插件 · ' + profile)
  }
  if (config.repo !== repo || config.python !== python) {
    await atomicWritePrivate(configPath, JSON.stringify({ ...config, repo, python }) + '\n')
  }
}

// Only emit fixed classifications. Child exceptions may contain launch URLs or credentials.
function diagnostic(line) {
  for (const [marker, message] of [
    ['Provider socket already active', '听云凭据通道已被占用'],
    ['Unsafe provider socket path', '听云凭据通道路径不安全'],
    ['Unsafe gateway path', '听云私有配置权限不安全'],
    ['Tingyun gateway unavailable', '听云网关启动失败'],
    ['Invalid runtime.json', '听云 runtime.json 无效'],
    ['Run the Tingyun installer', '请重新运行听云插件安装器'],
    ['EADDRINUSE', '监听端口已被占用'],
    ['EACCES', '文件或端口权限不足'],
    ['MODULE_NOT_FOUND', '模块加载失败'],
    ['entry did not activate', '插件未激活'],
    ['entries did not activate', '插件未激活'],
    ['tingyun (dsh-plugin-tingyun):', '听云 Host 插件加载失败'],
  ]) if (line.includes(marker)) return message
  if (/error|failed|exception/i.test(line)) return '启动或运行异常（已隐藏原始内容）'
}

async function controlReady(link) {
  try {
    const response = await fetch(link + '/__tingyun', {
      method: 'POST', redirect: 'error', signal: AbortSignal.timeout(1200),
      headers: { Origin: link, 'X-Ty-Control': '1', 'Content-Type': 'application/json' },
      body: '{"op":"status"}',
    })
    await response.body?.cancel()
    return [401, 403].includes(response.status)
  } catch {
    return false
  }
}

async function doctor() {
  if (args.length) throw Error('doctor')
  let config = {}
  console.log('系统：' + process.platform + ' / ' + process.arch)
  console.log('Node：' + process.version)
  let ready = true
  const check = async (label, fn, optional = false) => {
    try { console.log(label + '：' + await fn()) }
    catch (err) {
      console.log(label + '：' + (optional ? '可选依赖未就绪' : '未就绪') + ' · ' + err.message)
      if (!optional) ready = false
    }
  }
  await check('私有目录', async () => {
    // Verification never repairs a possibly shared directory, follows a link,
    // creates a key, or reads gateway/provider secrets.
    try { await securePath(home, { directory: true, verifyOnly: true }) }
    catch (err) {
      if (err.code === 'ENOENT') return '首次启动时创建'
      throw Error('请指定当前用户专有目录（0700 / Windows ACL）')
    }
    try {
      await securePath(configPath, { verifyOnly: true })
      config = JSON.parse(readFileSync(configPath, 'utf8'))
      if (!config || typeof config !== 'object' || Array.isArray(config)) throw Error()
    } catch (err) {
      if (err.code !== 'ENOENT') throw Error('runtime.json 无效或权限不安全')
    }
    return isWindows ? '已核对 Windows 私有 ACL' : '已检查 0700 / 0600'
  })
  await check('Python', async () => {
    const python = await findPython({ configured: config?.python })
    let version
    try {
      version = execFileSync(python, ['--version'], { cwd: dir, env: childEnv(),
        stdio: 'pipe', encoding: 'utf8', windowsHide: true, timeout: 5000 }).trim()
      if (!/^Python \d+\.\d+\.\d+(?:[a-z]+\d+)?$/.test(version)) throw Error()
    } catch { throw Error('无法确认 Python 版本，请检查 TY_PYTHON') }
    return python + ' · ' + version
  })
  await check('npm', () => run('npm', '--version'))
  await check('dsh', dshVersion)
  await check('Playwright', () => { playwrightPath(); return '已找到 Playwright 包' }, true)
  await check('浏览器', () => {
    const candidates = isWindows ? [
      env.TY_BROWSER_EXECUTABLE,
      ...[env.ProgramFiles, env['ProgramFiles(x86)'], env.LOCALAPPDATA].filter(Boolean).flatMap(base => [
        join(base, 'Google', 'Chrome', 'Application', 'chrome.exe'),
        join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
      ]),
    ] : [env.TY_BROWSER_EXECUTABLE, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge', 'google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge']
    if (candidates.filter(Boolean).some(candidate => {
      try { resolveCommand(candidate); return true } catch { return false }
    })) return '已找到 Chrome/Chromium/Edge'
    throw Error('仅 --managed 需要浏览器或 TY_BROWSER_EXECUTABLE')
  }, true)
  if (!ready) process.exitCode = 1
}

async function gateway() {
  const [op = 'start', ...options] = args
  if (options.length || !['init', 'start', 'check'].includes(op))
    throw Error('gateway init | start | check（独立外部凭据模式请使用原 Python 入口）')
  if (op === 'init') {
    await gatewayKey(true)
    console.log('网关密钥已就绪 · ' + keyPath)
    return
  }
  if (op === 'check') {
    const url = env.TY_URL || gatewayUrl()
    const key = await gatewayKey()
    if (!(await healthy(url, key))) throw Error('网关身份验证失败')
    const config = await settings()
    const python = await findPython({ configured: config.python })
    try {
      const result = execFileSync(python, ['-B', join(import.meta.dirname, 'gateway/verify.py')], {
        cwd: repo, env: childEnv({ TY_URL: url, TY_HOME: home, TY_QUERY: env.TY_QUERY, TY_REF: env.TY_REF,
          PYTHONPATH: join(repo, 'src') }), stdio: 'pipe', encoding: 'utf8', windowsHide: true, timeout: 200000,
      })
      console.log(result.trim())
    } catch { throw Error('网关命令验证失败，请检查听云凭据和所选目标') }
    return
  }
  // startGateway authenticates occupied ports and owns only a newly created
  // child. Do not accept secrets on argv or from an inherited shell.
  const config = await settings()
  const python = await findPython({ configured: config.python })
  const instance = await startGateway({ repo, python }, env.TY_PROVIDER_PORT)
  try {
    if (!(await instance.online())) throw Error('Tingyun gateway unavailable')
    console.log('命令网关 · ' + instance.url + '\nCtrl+C 退出')
    let stopping = false
    for (const signal of ['SIGINT', 'SIGTERM', ...(isWindows ? [] : ['SIGHUP'])])
      process.once(signal, () => { stopping = true })
    while (!stopping) {
      await wait(1000)
      if (!stopping && !(await instance.online())) throw Error('网关失联')
    }
  } finally { await instance.close() }
}

async function start() {
  let tunnel = false
  while (args.length) {
    const arg = args.shift()
    if (arg === '--managed') env.TY_MODE = 'managed'
    else if (arg === '--bind' && args[0]) env.TY_BIND = args.shift()
    else if (arg === '--tunnel' && args.shift() === 'cloudflared') tunnel = true
    else throw Error('start-local [--bind IP] [--tunnel cloudflared] [--managed]')
  }
  const url = gatewayUrl()
  const port = Number(env.TY_WEB_PORT || 18762)
  if (!Number.isInteger(port) || port < 1 || port > 65535 || port === Number(new URL(url).port || 80))
    throw Error('Web 和网关需要独立有效端口')
  if (tunnel) {
    if (new URL(url).hostname !== '127.0.0.1') throw Error('隧道只允许回环网关')
    run('cloudflared', '--version')
  }
  if (env.TY_MODE === 'managed') env.TY_PLAYWRIGHT = playwrightPath()
  env.TY_HOME = home
  env.TY_REPO = repo
  env.TY_DSH_BIN = resolveCommand(env.TY_DSH_BIN || 'dsh').path
  await install()
  // Other Web hosts may load this same profile via HMR. Never take their provider.
  if (env.TY_AUTO_GATEWAY !== '0' && !(existsSync(keyPath) && await healthy(url, await gatewayKey()))) {
    env.TY_PROVIDER_PORT = String(port)
  } else delete env.TY_PROVIDER_PORT
  let web, cloud, stopping
  const stop = () =>
    (stopping ??= (async () => {
      try { await stopChild(cloud) } finally { await stopChild(web, 7000) }
    })().catch(() => { process.exitCode = 1; console.error('未能正常停止本次子进程') }))
  for (const signal of ['SIGINT', 'SIGTERM', ...(isWindows ? [] : ['SIGHUP'])]) process.on(signal, stop)
  function launch(cmd, params, line) {
    const resolved = resolveCommand(cmd === 'dsh' ? env.TY_DSH_BIN || cmd : cmd, params)
    const child = spawn(resolved.command, resolved.args, {
      ...resolved.options, cwd: repo, env: childEnv(), detached: false, windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    const reported = new Set()
    for (const stream of [child.stdout, child.stderr]) {
      createInterface({ input: stream }).on('line', (value) => {
        line(value)
        if (cmd !== 'dsh' || stream !== child.stderr) return
        const message = diagnostic(value)
        if (message && !reported.has(message)) {
          reported.add(message)
          console.error('dsh · ' + message)
        }
      })
    }
    child.on('error', () => { process.exitCode = 1; void stop() })
    child.on('exit', () => {
      if (!stopping) {
        console.error(cmd + ' 已退出')
        process.exitCode = 1
        void stop()
      }
    })
    return child
  }
  try {
    let ready = false
    const link = 'http://127.0.0.1:' + port
    web = launch('dsh', ['--profile', profile, '--host', '127.0.0.1', '--port', String(port)], (line) => {
      if (line.includes('dsh web: ' + link)) ready = true
    })
    const deadline = Date.now() + 30000
    while (!stopping) {
      if (ready && await providerReady(port) && existsSync(keyPath) &&
          (await healthy(url, await gatewayKey())) && (await controlReady(link))) break
      if (Date.now() >= deadline) throw Error('Web、/__tingyun 路由或网关未就绪，请检查端口、插件及 TY_AUTO_GATEWAY')
      await wait(100)
    }
    if (stopping) return
    console.log('听云 APM 已启动\ndsh Web  ' + link + '\n命令网关  ' + url + '\n密钥文件  ' +
      keyPath + '\n跨机测试请通过加密通道单独传送密钥，用 TY_URL 和 integrations/gateway/verify.py 验证。Ctrl+C 退出。')
    if (tunnel) {
      cloud = launch('cloudflared', ['tunnel', '--url', url], (line) => {
        const domain = line.match(/https:\/\/[a-z0-9-]+\.trycloudflare\.com\b/)
        if (domain) console.log('临时命令网关  ' + domain[0])
      })
      const key = await gatewayKey()
      while (!stopping) {
        await wait(1000)
        if (!stopping && !(await healthy(url, key))) throw Error('网关失联，关闭隧道')
      }
    } else if (!stopping && web.exitCode === null && !web.signalCode) await once(web, 'exit')
  } finally {
    await stop()
  }
}

try {
  if (mode === 'install') await install()
  else if (mode === 'start') await start()
  else if (mode === 'doctor') await doctor()
  else if (mode === 'gateway') await gateway()
  else if (mode === 'pack' && args.length <= 1) {
    try { console.log(JSON.stringify(packPlugin(args[0]))) } catch { throw Error('插件打包失败，请运行 npm run plugin:pack 检查') }
  } else throw Error('local.mjs start | install [profile] | pack [输出目录] | doctor | gateway init|start|check')
} catch (err) {
  console.error(err.constructor === Error ? err.message : '启动失败，请检查依赖和私有配置')
  process.exitCode = 1
}
