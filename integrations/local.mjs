import { execFileSync, spawn } from 'node:child_process'
import { existsSync, readFileSync, readdirSync, renameSync, unlinkSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as wait } from 'node:timers/promises'
import { once } from 'node:events'
import { playwrightPath } from './playwright.mjs'
import {
  configPath,
  gatewayKey,
  gatewayUrl,
  healthy,
  home,
  keyPath,
  relativeRepo as repo,
  settings,
  stopChild,
} from './dsh-plugin-tingyun/runtime.js'

const env = process.env
delete env.TINGYUN_AUTHORIZATION
delete env.TINGYUN_BASE_URL
const name = 'dsh-plugin-tingyun'
const dir = join(import.meta.dirname, name)
const [mode, ...args] = process.argv.slice(2)
const profile = mode === 'install' ? args[0] : env.TY_PROFILE || 'web'
function run(cmd, ...params) {
  try {
    return execFileSync(cmd, params, {
      cwd: dir,
      encoding: 'utf8',
      stdio: 'pipe',
      env: { ...env, npm_config_offline: 'true' },
    }).trim()
  } catch {
    throw Error(cmd + ' 执行失败，请检查依赖、版本及 profile')
  }
}

async function install() {
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]*$/.test(profile)) throw Error('无效 profile')
  const config = await settings()
  const python = run('python3', '-c', 'import sys; assert sys.version_info >= (3,9); print(sys.executable)')
  const version = run('dsh', '--version')
  const [major, minor, patch] = process.versions.node.split('.').map(Number)
  if (
    version.startsWith('0.3.') &&
    !(
      (major === 24 && (minor > 22 || (minor === 22 && patch >= 3))) ||
      major > 26 ||
      (major === 26 && (minor > 13 || (minor === 13 && patch >= 1)))
    )
  )
    throw Error('dsh 0.3 需要 Node ^24.22.3 或 >=26.13.1')
  if (!/^0\.(2|3)\./.test(version) || major < 22 || (major === 22 && minor < 15))
    throw Error('需要 dsh 0.2.1-rc.2 至 0.3.x 及兼容的 Node')
  const root = resolve(env.DSH_HOME || join(env.HOME, '.dsh'), 'profiles', profile)
  const json = (path) => JSON.parse(readFileSync(join(path, 'package.json'), 'utf8'))
  const installed =
    existsSync(join(root, 'package.json')) && Object.hasOwn(json(root).dependencies || {}, name)
  const target = join(root, 'node_modules', name)
  const files = ['package.json', ...json(dir).files]
  const current =
    installed &&
    files.every(
      (file) =>
        existsSync(join(target, file)) &&
        readFileSync(join(target, file)).equals(readFileSync(join(dir, file))),
    )
  if (mode === 'install' || !current) {
    run('npm', 'run', 'build')
    const archive = run('npm', 'pack', '--silent', '--offline')
    const plugin = (...params) => run('dsh', 'plugin', '--profile', profile, ...params)
    if (installed) plugin('remove', name)
    plugin('add', '--offline', join(dir, archive))
    for (const file of readdirSync(dir))
      if (/^dsh-plugin-tingyun-[0-9][\w.-]*\.tgz$/.test(file) && file !== archive) unlinkSync(join(dir, file))
    console.log('已安装听云插件 · ' + profile)
  }
  if (config.repo !== repo || config.python !== python) {
    const tmp = configPath + '.' + process.pid
    writeFileSync(tmp, JSON.stringify({ ...config, repo, python }), { flag: 'wx', mode: 0o600 })
    renameSync(tmp, configPath)
  }
}

// Only emit fixed classifications. Child exceptions may contain launch URLs or credentials.
function diagnostic(line) {
  for (const [marker, message] of [
    ['Provider socket already active', '听云凭据套接字已被占用'],
    ['Unsafe provider socket path', '听云凭据套接字路径不安全'],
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
  await install()
  // Other Web hosts may load this same profile via HMR. Never take their socket.
  if (env.TY_AUTO_GATEWAY !== '0' && !(existsSync(keyPath) && await healthy(url, await gatewayKey()))) {
    env.TY_PROVIDER_PORT = String(port)
  } else delete env.TY_PROVIDER_PORT
  const socketName = env.TY_PROVIDER_PORT ? 'provider-' + port + '.sock' : 'provider.sock'
  let web, cloud, stopping
  const stop = () =>
    (stopping ??= (async () => {
      await stopChild(cloud)
      await stopChild(web, 7000)
    })())
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, stop)
  function launch(cmd, params, line) {
    const child = spawn(cmd, params, { cwd: repo, detached: true, stdio: ['ignore', 'pipe', 'pipe'] })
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
    child.on('error', stop)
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
      if (
        ready &&
        existsSync(join(home, socketName)) &&
        existsSync(keyPath) &&
        (await healthy(url, await gatewayKey())) &&
        (await controlReady(link))
      )
        break
      if (Date.now() >= deadline) throw Error('Web、/__tingyun 路由或网关未就绪，请检查端口、插件及 TY_AUTO_GATEWAY')
      await wait(100)
    }
    if (stopping) return
    console.log(
      '听云 APM 已启动\ndsh Web  ' +
        link +
        '\n命令网关  ' +
        url +
        '\n密钥文件  ' +
        keyPath +
        '\n跨机测试请通过加密通道单独传送密钥，用 TY_URL 和 integrations/gateway/verify.py 验证。Ctrl+C 退出。',
    )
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
    } else if (!stopping) await once(web, 'exit')
  } finally {
    await stop()
  }
}

try {
  if (mode === 'install') await install()
  else await start()
} catch (err) {
  console.error(err.constructor === Error ? err.message : '启动失败，请检查依赖和私有配置')
  process.exitCode = 1
}
