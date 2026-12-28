import { createHmac, randomBytes } from 'node:crypto'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { statSync } from 'node:fs'
import { lstat, mkdir, readFile, writeFile } from 'node:fs/promises'
import { networkInterfaces, homedir } from 'node:os'
import { createConnection, isIPv4 } from 'node:net'
import { isAbsolute, join, resolve } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { buildChildEnv, findPython, isWindows, securePath, securePathsBatch, stopChild } from './platform.js'

export { stopChild } from './platform.js'

export const home = resolve(process.env.TY_HOME || join(homedir(), '.ty-gateway'))
export const configPath = join(home, 'runtime.json')
export const keyPath = join(home, 'gateway.key')
export const relativeRepo = resolve(import.meta.dirname, '../..')

export function providerFilePath(port = process.env.TY_PROVIDER_PORT) {
  const tag = /^[1-9][0-9]{0,4}$/.test(String(port ?? '')) ? '-' + port : ''
  return join(home, 'provider' + tag + '.json')
}

// A readiness probe only connects and closes. It never asks the host for a
// session, sends the descriptor secret, or creates/fixes a private path.
function endpointListening(address) {
  return new Promise(done => {
    const socket = createConnection(address)
    const finish = result => { socket.destroy(); done(result) }
    socket.setTimeout(350, () => finish(false))
    socket.once('error', () => finish(false))
    socket.once('connect', () => finish(true))
  })
}

export async function providerReady(webPort) {
  const configured = process.env.TY_PROVIDER_PORT
  const labels = /^[1-9][0-9]{0,4}$/.test(configured || '') ? [configured] : ['', webPort]
  const files = [...new Set(labels.map(label => providerFilePath(label)))]
  const verified = await securePathsBatch([
    { path: home, directory: true },
    ...files.map(file => ({ path: file, directory: false })),
  ])
  if (!verified[0]) return false
  for (let i = 0; i < files.length; i++) {
    const file = files[i]
    if (verified[i + 1]) {
      try {
        if ((await lstat(file)).size > 4096) continue
        const value = JSON.parse(await readFile(file, 'utf8'))
        if (value?.version !== 1 || value.transport !== 'loopback-tcp' || value.host !== '127.0.0.1' ||
            !Number.isInteger(value.port) || value.port < 1 || value.port > 65535 ||
            !Number.isSafeInteger(value.pid) || value.pid <= 0 || typeof value.secret !== 'string' ||
            !/^[a-f0-9]{64}$/.test(value.secret)) continue
        if (await endpointListening({ host: '127.0.0.1', port: value.port })) return true
      } catch { /* corrupt/unreadable descriptor */ }
      continue
    }
    // Old, socket-only POSIX providers predate the descriptor. Never fall
    // back around a malformed/untrusted descriptor or access .sock on Windows.
    let missing = false
    try { await lstat(file) } catch (err) { missing = err.code === 'ENOENT' }
    if (!missing || isWindows || process.env.TY_PROVIDER_TRANSPORT === 'tcp') continue
    const sock = file.slice(0, -5) + '.sock'
    try {
      const info = await lstat(sock)
      if (info.isSocket() && info.uid === process.getuid() && (info.mode & 0o077) === 0 &&
          await endpointListening(sock)) return true
    } catch { /* No live legacy listener; try the other eligible label. */ }
  }
  return false
}

export async function ensurePrivateHome() {
  const first = await mkdir(home, { recursive: true, mode: 0o700 })
  await securePath(home, { directory: true, strictCustom: Boolean(process.env.TY_HOME),
    defaultHome: join(homedir(), '.ty-gateway'), created: first !== undefined })
}

export async function settings() {
  await ensurePrivateHome()
  try {
    await securePath(configPath)
    const config = JSON.parse(await readFile(configPath, 'utf8'))
    if (!config || typeof config !== 'object' || Array.isArray(config)) throw Error()
    if (
      /"[^"]*(?:password|account|authorization|cookie|token|secret|credential|gateway[._-]?key)[^"]*"\s*:/i.test(
        JSON.stringify(config),
      )
    )
      throw Error()
    return config
  } catch (err) {
    if (err.code === 'ENOENT') return {}
    throw Error('Invalid runtime.json')
  }
}

function isBackend(path) {
  if (typeof path !== 'string' || !isAbsolute(path)) return false
  try { return statSync(join(path, 'src', 'tingyun_cli', 'gateway.py')).isFile() } catch { return false }
}

export async function runtimePaths(override) {
  const config = await settings()
  const explicit = override || process.env.TY_REPO
  const bundledRepo = join(import.meta.dirname, 'backend')
  // An explicit development path is intentional. Never run a different backend
  // silently. A *saved* path may have moved since installation: skip stale ones.
  const choices = explicit ? [[explicit, false]] :
    [[config.repo, false], [relativeRepo, false], [bundledRepo, true]]
  const selected = choices.find(([repo]) => isBackend(repo))
  if (!selected) throw Error('Run the Tingyun installer: backend not found')
  const [repo, bundled] = selected
  const configured = typeof config.python === 'string' && isAbsolute(config.python) ? config.python : undefined
  const python = await findPython({ explicit: process.env.TY_PYTHON, configured })
  return { repo: resolve(repo), python, bundled }
}

export function gatewayUrl() {
  const host = process.env.TY_BIND || '127.0.0.1'
  const port = Number(process.env.TY_PORT || 18761)
  const [a, b] = host.split('.').map(Number)
  if (
    !isIPv4(host) ||
    !Number.isInteger(port) ||
    port < 1 ||
    port > 65535 ||
    !(
      a === 127 ||
      a === 10 ||
      (a === 192 && b === 168) ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 100 && b >= 64 && b <= 127)
    ) ||
    (a !== 127 &&
      !Object.values(networkInterfaces())
        .flat()
        .some((i) => i.address === host))
  )
    throw Error('Invalid local gateway address')
  return 'http://' + host + ':' + port
}

export async function gatewayKey(create = false) {
  await ensurePrivateHome()
  if (create) {
    try {
      // A gateway key is shared with other hosts and must never be replaced.
      await writeFile(keyPath, randomBytes(32).toString('hex'), { flag: 'wx', mode: 0o600 })
    } catch (err) {
      if (err.code !== 'EEXIST') throw err
    }
  }
  await securePath(keyPath)
  const key = (await readFile(keyPath, 'utf8')).trim()
  if (!/^[a-f0-9]{64}$/.test(key) || new Set(key).size < 10) throw Error('Invalid gateway key')
  return key
}

// Prove possession before sending the bearer or exposing an occupied port.
async function probe(url, key) {
  try {
    const nonce = randomBytes(16).toString('hex')
    const res = await fetch(url + '/healthz', {
      headers: { 'X-Ty-Nonce': nonce },
      redirect: 'error',
      signal: AbortSignal.timeout(1200),
    })
    return res.ok && (await res.json()).proof === createHmac('sha256', key).update(nonce).digest('hex')
  } catch (err) {
    // Only a refused connection allows a new listener. Never compete with a busy or foreign service.
    return err.cause?.code === 'ECONNREFUSED' ? null : false
  }
}

export async function healthy(url, key) {
  return (await probe(url, key)) === true
}

export async function startGateway({ repo, python, bundled = false }, providerPort) {
  const url = gatewayUrl()
  const key = await gatewayKey(true)
  // Fresh HMAC challenge before every sensitive Bearer POST.
  const online = () => healthy(url, key)
  // Single-flight display-only status snapshot for UI badges/heartbeats.
  // Never used to authorize sending the Bearer token.
  let displayCache = null
  let displayInflight = null
  function invalidateDisplay() { displayCache = null }
  async function displayOnline({ force = false, ttlMs = 12000 } = {}) {
    const now = Date.now()
    if (!force && displayCache && now < displayCache.expiresAt) return displayCache
    if (displayInflight) return displayInflight
    displayInflight = (async () => {
      const result = await probe(url, key)
      const observedAt = Date.now()
      const snapshot = {
        ok: result === true,
        state: result === true ? 'LAST_ONLINE' : result === null ? 'OFFLINE' : 'UNKNOWN',
        observedAt,
        expiresAt: observedAt + (result === true ? ttlMs : Math.min(ttlMs, 3000)),
      }
      displayCache = snapshot
      return snapshot
    })().finally(() => { displayInflight = null })
    return displayInflight
  }
  let child
  // exit hooks cannot await; on Windows Node terminates this direct Python
  // process synchronously. Normal shutdown awaits platform.stopChild (tree).
  const kill = () => { if (child?.pid && child.exitCode === null && !child.signalCode) child.kill('SIGTERM') }
  async function close() {
    invalidateDisplay()
    await stopChild(child)
    process.off('exit', kill)
  }
  if ((await probe(url, key)) === null && process.env.TY_AUTO_GATEWAY !== '0') {
    const childSettings = { PYTHONPATH: join(repo, 'src'), TY_HOME: home }
    if (providerPort) childSettings.TY_PROVIDER_PORT = String(providerPort)
    for (const k of [
      'TY_BIND', 'TY_PORT', 'TY_PROVIDER_TRANSPORT', 'TINGYUN_DATA_ROOT',
      'TY_GOVERNOR_ENABLED', 'TY_RATE_LIGHT_PER_MIN', 'TY_RATE_HEAVY_PER_MIN',
      'TY_RATE_MIN_ANY_SEC', 'TY_RATE_MIN_HEAVY_SEC', 'TY_RATE_MAX_WAIT_MS',
      'TY_LOCAL_FAST_PATH', 'TY_RUN_REUSE_ENABLED',
    ]) {
      if (process.env[k]) childSettings[k] = process.env[k]
    }
    if (bundled && !childSettings.TINGYUN_DATA_ROOT) {
      const runs = join(home, 'runs')
      const first = await mkdir(runs, { recursive: true, mode: 0o700 })
      await securePath(runs, { directory: true, created: first !== undefined })
      childSettings.TINGYUN_DATA_ROOT = runs
    } else if (bundled) {
      childSettings.TINGYUN_DATA_ROOT = resolve(childSettings.TINGYUN_DATA_ROOT)
    }
    const env = buildChildEnv(process.env, childSettings)
    child = spawn(python, ['-B', '-m', 'tingyun_cli.gateway'], {
      cwd: repo, env, stdio: 'ignore', windowsHide: true,
    })
    child.once('exit', invalidateDisplay)
    process.once('exit', kill)
    try {
      await once(child, 'spawn')
      for (let i = 0; i < 80 && child.exitCode === null && !child.signalCode; i++) {
        if (await online()) {
          const observedAt = Date.now()
          displayCache = { ok: true, state: 'LAST_ONLINE', observedAt, expiresAt: observedAt + 12000 }
          return { url, key, online, displayOnline, invalidateDisplay, close }
        }
        await wait(100)
      }
      throw Error()
    } catch {
      await close()
      throw Error('Tingyun gateway unavailable')
    }
  }
  return { url, key, online, displayOnline, invalidateDisplay, close }
}
