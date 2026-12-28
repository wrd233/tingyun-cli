import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { business, credentialSource } from './capture.js'
import { sensitive } from './proxy.js'
import { buildChildEnv, isWindows } from './platform.js'

// Keep discovery in the shipped plugin as well as the source-tree launcher.
// Search known package locations, not browser profiles or every npm cache entry.
export function resolvePlaywright(requireFrom = createRequire(import.meta.url)) {
  const home = homedir()
  const candidates = ['playwright', join(home, '.ty-browser', 'node_modules', 'playwright')]
  if (isWindows) {
    const appDir = (key, fallback) =>
      process.env[key] && isAbsolute(process.env[key]) ? process.env[key] : join(home, 'AppData', fallback)
    const roaming = appDir('APPDATA', 'Roaming')
    const local = appDir('LOCALAPPDATA', 'Local')
    for (const root of [join(roaming, 'npm'), join(local, 'npm'), join(local, 'Programs', 'nodejs')])
      candidates.push(join(root, 'node_modules', 'playwright'))
  }
  candidates.push(join(home, '.cache', 'codex-runtimes', 'codex-primary-runtime', 'dependencies', 'node', 'node_modules', 'playwright'))
  for (const name of process.env.TY_PLAYWRIGHT ? [process.env.TY_PLAYWRIGHT] : candidates) {
    try {
      return requireFrom.resolve(name)
    } catch {}
  }
  throw Error('请安装 Playwright 或设置 TY_PLAYWRIGHT')
}

async function launchManaged(chromium) {
  const desktop = {}
  for (const key of ['DISPLAY', 'XAUTHORITY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS'])
    if (process.env[key]) desktop[key] = process.env[key]
  const env = buildChildEnv(process.env, desktop)
  // The second attempt is only for a failed browser launch, never a second
  // login/navigation. launch() + newPage() always uses a fresh context.
  for (const channel of isWindows ? ['chrome', 'msedge'] : ['chrome']) {
    try {
      return await chromium.launch({ headless: false, channel, env })
    } catch {}
  }
  throw Error(isWindows ? '无法启动 Chrome 或 Edge' : '无法启动 Chrome')
}

// Optional local Chromium surface. No persistent profile, HAR or browser tracing.
export async function openManaged(host) {
  const require = createRequire(import.meta.url)
  const { chromium } = require(resolvePlaywright(require))
  const browser = await launchManaged(chromium)
  try {
    const page = await browser.newPage({ serviceWorkers: 'block' })
    return await attachManaged(host, page, () => browser.close())
  } catch {
    await browser.close()
    throw Error('Managed window unavailable')
  }
}

export async function attachManaged(host, page, close) {
  const { base } = await host.read()
  const pending = new Map()
  page.on('framenavigated', async (frame) => {
    if (frame === page.mainFrame() && new URL(frame.url()).origin === base) {
      const u = new URL(frame.url())
      host.capture.route(u.pathname + u.hash, sensitive(await host.read()))
    }
  })
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (!['xhr', 'fetch'].includes(request.resourceType()) || url.origin !== base || !business(url.pathname)) return
    pending.set(
      request,
      (async () => {
        const headers = await request.allHeaders()
        const secrets = sensitive(await host.read(), headers)
        const finish = host.capture.begin(
          request.method(),
          url,
          headers['content-type'] || '',
          request.postData(),
          secrets,
        )
        return { finish, secrets, token: headers.authorization }
      })(),
    )
  })
  async function complete(request) {
    const task = pending.get(request)
    if (!task) return
    pending.delete(request)
    const { finish, token, secrets } = await task
    let status = 0,
      type = '',
      text = ''
    try {
      const res = await request.response()
      if (res) {
        for (const line of await res.headerValues('set-cookie'))
          secrets.push(line.split(';')[0].split('=').slice(1).join('='))
        type = res.headers()['content-type'] || ''
        text = await res.text()
        status = res.status()
      }
      if (token && credentialSource(new URL(request.url()).pathname) && status >= 200 && status < 300 && !text.includes('AUTH_EXPIRED'))
        await host.saveToken(base, token)
    } finally {
      await finish(status, text, type)
    }
  }
  for (const event of ['requestfinished', 'requestfailed']) page.on(event, (r) => complete(r).catch(() => {}))
  await page.goto(base)
  return {
    async fill() {
      if (new URL(page.url()).origin !== base) throw Error()
      const record = await host.read()
      await page
        .locator('input[type=text],input[type=email],input[autocomplete=username]')
        .first()
        .fill(record.account, { timeout: 2500 })
      await page.locator('input[type=password]').first().fill(record.password, { timeout: 2500 })
    },
    close,
  }
}
