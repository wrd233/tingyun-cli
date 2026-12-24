import { createHmac, randomBytes } from 'node:crypto'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { chmod, lstat, mkdir, readFile, writeFile } from 'node:fs/promises'
import { networkInterfaces, homedir } from 'node:os'
import { isIPv4 } from 'node:net'
import { isAbsolute, join, resolve } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'

export const home = resolve(process.env.TY_HOME || join(homedir(), '.ty-gateway'))
export const configPath = join(home, 'runtime.json')
export const keyPath = join(home, 'gateway.key')
export const relativeRepo = resolve(import.meta.dirname, '../..')

async function secure(path, directory = false) {
  const info = await lstat(path)
  if (info.uid !== process.getuid() || !(directory ? info.isDirectory() : info.isFile() && info.nlink === 1))
    throw Error('Unsafe gateway path')
  const mode = directory ? 0o700 : 0o600
  if ((info.mode & 0o7777) !== mode) {
    if (directory && process.env.TY_HOME && path !== join(homedir(), '.ty-gateway'))
      throw Error('TY_HOME must be a private directory (0700)')
    await chmod(path, mode)
  }
}

export async function settings() {
  await mkdir(home, { recursive: true, mode: 0o700 })
  await secure(home, true)
  try {
    await secure(configPath)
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

export async function runtimePaths(override) {
  const config = await settings()
  const repo = override || process.env.TY_REPO || config.repo || relativeRepo
  const python = config.python || 'python3'
  if (
    !isAbsolute(repo) ||
    !existsSync(join(repo, 'src/tingyun_cli/gateway.py')) ||
    (config.python && !isAbsolute(python))
  )
    throw Error('Run the Tingyun installer')
  return { repo, python }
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
  if (create) {
    try {
      await writeFile(keyPath, randomBytes(32).toString('hex'), { flag: 'wx', mode: 0o600 })
    } catch (err) {
      if (err.code !== 'EEXIST') throw err
    }
  }
  await secure(keyPath)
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

export async function stopChild(child, timeout = 2500) {
  if (!child?.pid || child.exitCode !== null || child.signalCode) return
  const exited = once(child, 'exit')
  const timer = setTimeout(() => child.kill('SIGKILL'), timeout)
  child.kill('SIGTERM')
  try {
    await exited
  } finally {
    clearTimeout(timer)
  }
}

export async function startGateway({ repo, python }, providerPort) {
  const url = gatewayUrl()
  const key = await gatewayKey(true)
  const online = () => healthy(url, key)
  let child
  const kill = () => child?.kill('SIGTERM')
  async function close() {
    await stopChild(child)
    process.off('exit', kill)
  }
  if ((await probe(url, key)) === null && process.env.TY_AUTO_GATEWAY !== '0') {
    const env = { PATH: process.env.PATH, PYTHONPATH: join(repo, 'src'), TY_HOME: home }
    if (providerPort) env.TY_PROVIDER_PORT = providerPort
    for (const k of ['TY_BIND', 'TY_PORT', 'TINGYUN_DATA_ROOT']) if (process.env[k]) env[k] = process.env[k]
    child = spawn(python, ['-m', 'tingyun_cli.gateway'], { cwd: repo, env, stdio: 'ignore' })
    process.once('exit', kill)
    try {
      await once(child, 'spawn')
      for (let i = 0; i < 80 && child.exitCode === null && !child.signalCode; i++) {
        if (await online()) return { url, key, online, close }
        await wait(100)
      }
      throw Error()
    } catch {
      await close()
      throw Error('Tingyun gateway unavailable')
    }
  }
  return { url, key, online, close }
}
