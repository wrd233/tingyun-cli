import http from 'node:http'
import https from 'node:https'
import { isIPv4 } from 'node:net'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { credentialSource } from './capture.js'

export async function readBody(req, max = 4194304) {
  const parts = []
  let size = 0
  for await (const chunk of req) {
    if ((size += chunk.length) > max) throw Error()
    parts.push(chunk)
  }
  return Buffer.concat(parts)
}

export function sensitive(record, headers = {}) {
  const auth = headers.authorization || record.token || ''
  return [
    record.account,
    record.password,
    record.token,
    headers['x-csrf-token'],
    headers['x-xsrf-token'],
    auth,
    auth.split(' ').at(-1),
    ...(headers.cookie || '').split(';').map((c) => c.trim().split('=').slice(1).join('=')),
  ]
}

// Runs only inside the isolated upstream frame. No secrets embedded in scripts.
function observe(upstream) {
  function local(value) {
    if (!value) return null
    try {
      const url = new URL(value, document.baseURI)
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null
      if (url.origin === upstream) return new URL(location.origin + url.pathname + url.search + url.hash)
      return url.origin === location.origin ? url : null
    } catch {
      return null
    }
  }
  window.open = (value) => {
    const target = local(value)
    if (!target) return null
    location.assign(target.href)
    return window
  }
  addEventListener('click', (event) => {
    const link = event.target.closest?.('a[target="_blank" i],area[target="_blank" i]')
    if (!link) return
    event.preventDefault()
    window.open(link.getAttribute('href'))
  }, true)
  addEventListener('submit', (event) => {
    const form = event.target
    const button = event.submitter
    if ((button?.formTarget || form.target).toLowerCase() !== '_blank') return
    const target = local(button?.getAttribute('formaction') || form.action)
    if (!target) return event.preventDefault()
    form.target = '_self'
    form.action = target.href
    if (button) {
      button.formTarget = '_self'
      button.formAction = target.href
    }
  }, true)
  const route = () =>
    fetch('/__ty_route', { method: 'POST', body: location.pathname + location.hash }).catch(() => {})
  for (const key of ['pushState', 'replaceState']) {
    const original = history[key]
    history[key] = function (...args) {
      const value = original.apply(this, args)
      route()
      return value
    }
  }
  for (const event of ['hashchange', 'popstate', 'DOMContentLoaded']) addEventListener(event, route)
  addEventListener('message', async (e) => {
    if (e.source !== parent) return
    if (e.data === 'ty-back') return history.back()
    if (e.data !== 'ty-fill') return
    const pass = document.querySelector('input[type=password]')
    const form = pass?.form || document
    const user = form.querySelector(
      'input[autocomplete=username],input[type=email],input[type=text],input:not([type])',
    )
    if (!pass || !user || (pass.form && new URL(pass.form.action).origin !== location.origin))
      return parent.postMessage('ty-no-form', e.origin)
    const response = await fetch('/__ty_fill', { method: 'POST' })
    if (!response.ok) return
    const data = await response.json()
    for (const [el, val] of [
      [user, data.account],
      [pass, data.password],
    ]) {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, val)
      el.dispatchEvent(new Event('input', { bubbles: true }))
      el.dispatchEvent(new Event('change', { bubbles: true }))
    }
  })
}

// A *.localhost origin can resolve to either loopback, including on Windows.
// Never bind a wildcard: the same private origin must work on both families.
function closeListeners(servers) {
  return Promise.all(servers.map((server) => new Promise((done) => {
    server.close(done)
    server.closeAllConnections()
  })))
}

async function listenLoopback(handler) {
  const bind = async (host, port) => {
    const server = http.createServer(handler)
    server.listen({ host, port, exclusive: true, ipv6Only: host === '::1' })
    await once(server, 'listening')
    return server
  }
  for (let attempt = 1; ; attempt++) {
    const ipv4 = await bind('127.0.0.1', 0)
    const port = ipv4.address().port
    try {
      return { port, servers: [ipv4, await bind('::1', port)] }
    } catch (err) {
      // IPv6 is disabled/unavailable. Keep the IPv4 listener only in that case.
      if (['EAFNOSUPPORT', 'EADDRNOTAVAIL', 'EPROTONOSUPPORT'].includes(err.code))
        return { port, servers: [ipv4] }
      await closeListeners([ipv4])
      // The port may already serve something else on ::1. Don't publish it.
      if (err.code !== 'EADDRINUSE' || attempt >= 5) throw err
    }
  }
}

function isPrivateHttps(url) {
  if (url.protocol !== 'https:' || !isIPv4(url.hostname)) return false
  const [a, b] = url.hostname.split('.').map(Number)
  return a === 127 || a === 10 || (a === 192 && b === 168) ||
    (a === 172 && b >= 16 && b <= 31) || (a === 100 && b >= 64 && b <= 127)
}

function requestUpstream(url, { method, headers, body, insecureTls }) {
  return new Promise((resolve, reject) => {
    const mod = url.protocol === 'https:' ? https : http
    const opts = {
      method,
      headers,
      timeout: 30000,
      ...(url.protocol === 'https:' && insecureTls && isPrivateHttps(url) ? { rejectUnauthorized: false } : {}),
    }
    const req = mod.request(url, opts, (res) => {
      const chunks = []
      res.on('data', (c) => chunks.push(c))
      res.on('end', () => {
        const setCookie = res.headers['set-cookie']
        resolve({
          status: res.statusCode || 502,
          type: String(res.headers['content-type'] || ''),
          location: typeof res.headers.location === 'string' ? res.headers.location : '',
          cookies: Array.isArray(setCookie) ? setCookie : (setCookie ? [setCookie] : []),
          data: Buffer.concat(chunks),
        })
      })
      res.on('error', reject)
    })
    req.on('timeout', () => req.destroy(Object.assign(Error('timeout'), { name: 'TimeoutError' })))
    req.on('error', reject)
    if (body && body.length) req.write(body)
    req.end()
  })
}

function classifyProxyError(err) {
  const code = err?.cause?.code || err?.code || ''
  const msg = String(err?.cause?.message || err?.message || '')
  if (/ERR_SSL_WRONG_VERSION_NUMBER|EPROTO/i.test(code) || /wrong version number|packet length too long/i.test(msg)) {
    return {
      kind: 'wrong_protocol',
      title: '目标端口可能使用 HTTP 而非 HTTPS',
      hint: 'TLS 握手收到非加密响应。请点击上方提示条或「设置」，将地址协议切换为 http:// 后重试。',
    }
  }
  if (
    /CERT|TLS|SSL/i.test(code) ||
    /certificate|self[- ]signed|unable to verify/i.test(msg)
  ) {
    return {
      kind: 'tls',
      title: '内网 HTTPS 证书未被本机信任',
      hint: '当前内网地址使用的是自签名或内部 CA 证书。点击上方「信任此内网证书并重试」即可放行该私有 IP 地址。',
    }
  }
  if (err?.name === 'TimeoutError' || /TIMEOUT|ETIMEDOUT/i.test(code)) {
    return {
      kind: 'timeout',
      title: '连接听云服务超时',
      hint: '请检查内网/VPN 连接是否通畅，然后点击上方「刷新」重试。',
    }
  }
  return {
    kind: 'unreachable',
    title: '无法连接到听云服务',
    hint: '请确认内网可达及右上角「设置」中的地址是否正确，确认后点击「刷新」重试。',
  }
}

function errorPageHtml(info) {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
  :root{color-scheme:light dark;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
  body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;box-sizing:border-box;background:#f8fafc;color:#0f172a}
  .card{max-width:360px;width:100%;padding:20px 22px;border-radius:12px;border:1px solid rgba(15,23,42,.1);background:#fff;box-shadow:0 4px 16px rgba(15,23,42,.06)}
  .badge{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:#b45309;background:rgba(245,158,11,.14);padding:3px 9px;border-radius:999px;margin-bottom:10px}
  h1{margin:0 0 8px;font-size:15px;font-weight:600;line-height:1.4}
  p{margin:0;font-size:13px;line-height:1.6;color:#475569}
  @media(prefers-color-scheme:dark){body{background:#111318;color:#f1f5f9}.card{background:#191c24;border-color:rgba(255,255,255,.1);box-shadow:none}p{color:#94a3b8}.badge{color:#fbbf24;background:rgba(251,191,36,.14)}}
  </style></head><body><main class="card"><div class="badge">连接中断 · 502</div><h1>${info.title}</h1><p>${info.hint}</p></main></body></html>`
}

// A random localhost subdomain isolates cookies and scripts from the dsh origin.
export async function openProxy(host, parent) {
  const base = (await host.read()).base
  const domain = randomBytes(20).toString('hex') + '.localhost'
  let origin,
    fillUntil = 0,
    closing
  const { port, servers } = await listenLoopback((req, res) =>
    serve(req, res).catch((err) => {
      const info = classifyProxyError(err)
      host.setProxyError?.(info.kind)
      if (res.headersSent) return res.end()
      const accept = String(req.headers.accept || '')
      if (req.method === 'GET' && accept.includes('text/html')) {
        res.setHeader('Content-Type', 'text/html; charset=utf-8')
        res.writeHead(502)
        return res.end(errorPageHtml(info))
      }
      res.writeHead(502)
      res.end()
    }),
  )
  origin = 'http://' + domain + ':' + port

  async function serve(req, res) {
    res.setHeader('Cache-Control', 'no-store')
    res.setHeader('Referrer-Policy', 'no-referrer')
    res.setHeader(
      'Content-Security-Policy',
      `frame-ancestors ${parent}; base-uri 'self'; form-action 'self'; connect-src 'self'; default-src 'self' data: blob: 'unsafe-inline' 'unsafe-eval'`,
    )
    const deny = () => {
      res.writeHead(403)
      res.end()
    }
    if (
      !origin || req.headers.host !== new URL(origin).host ||
      !/^\/(?!\/)/.test(req.url) ||
      !['GET', 'POST', 'HEAD', 'PUT', 'DELETE', 'PATCH'].includes(req.method)
    )
      return deny()
    const url = new URL(req.url, base)
    if (
      url.origin !== base ||
      (req.headers.origin && req.headers.origin !== origin) ||
      (req.headers['sec-fetch-site'] === 'cross-site' && req.headers['sec-fetch-dest'] !== 'iframe')
    )
      return deny()
    const record = await host.read()
    if (record.base !== base) return deny()
    const secrets = sensitive(record, req.headers)
    const bytes = await readBody(req)
    if (url.pathname.startsWith('/__ty_')) {
      if (req.headers.origin !== origin || req.method !== 'POST') return deny()
      if (url.pathname === '/__ty_route') {
        host.capture.route(bytes.toString(), secrets)
        return res.end()
      }
      if (url.pathname !== '/__ty_fill' || Date.now() > fillUntil) return deny()
      fillUntil = 0
      res.setHeader('Content-Type', 'application/json')
      return res.end(JSON.stringify({ account: record.account, password: record.password }))
    }
    const headers = {}
    for (const k of [
      'accept',
      'accept-language',
      'content-type',
      'authorization',
      'cookie',
      'x-requested-with',
      'x-xsrf-token',
      'x-csrf-token',
    ]) {
      if (req.headers[k]) headers[k] = req.headers[k]
    }
    if (req.headers.origin) headers.origin = base
    const xhr = req.headers['sec-fetch-dest'] === 'empty' ||
      (!req.headers['sec-fetch-dest'] && req.headers['x-requested-with'] === 'XMLHttpRequest')
    const finish = xhr ? host.capture.begin(
      req.method,
      url,
      headers['content-type'] || '',
      bytes.toString(),
      secrets,
    ) : () => {}
    let status = 0,
      type = '',
      text = ''
    try {
      const upstream = await requestUpstream(url, {
        method: req.method,
        headers,
        body: bytes.length ? bytes : undefined,
        insecureTls: Boolean(record.insecureTls),
      })
      host.setProxyError?.(null)
      status = upstream.status
      type = upstream.type
      let data = upstream.data
      text = data.toString()
      const cookies = upstream.cookies
      if (cookies.length) {
        secrets.push(...cookies.map((c) => c.split(';')[0].split('=').slice(1).join('=')))
        res.setHeader(
          'Set-Cookie',
          cookies.map((c) => c.replace(/;\s*domain=[^;]*/gi, '')),
        )
      }
      const location = upstream.location
      if (location) {
        const next = new URL(location, url)
        if (next.origin !== base) return deny()
        res.setHeader('Location', origin + next.pathname + next.search + next.hash)
      }
      if (
        credentialSource(url.pathname) &&
        headers.authorization &&
        headers.authorization !== record.token &&
        status >= 200 &&
        status < 300 &&
        !/AUTH_EXPIRED/.test(text)
      )
        await host.saveToken(base, headers.authorization)
      if (type.includes('text/html')) {
        host.capture.route(url.pathname, secrets)
        const hook = '<script>(' + observe.toString() + ')(' + JSON.stringify(base) + ')</script>'
        const html = text.replaceAll(base, origin)
        data = Buffer.from(
          /<head(?:\s[^>]*)?>/i.test(html)
            ? html.replace(/<head(?:\s[^>]*)?>/i, (m) => m + hook)
            : hook + html,
        )
      }
      res.setHeader('Content-Type', type || 'application/octet-stream')
      res.writeHead(status)
      res.end(data)
    } finally {
      await finish(status, text, type)
    }
  }
  return {
    origin,
    fill() {
      fillUntil = Date.now() + 5000
    },
    close() {
      return closing ??= closeListeners(servers)
    },
  }
}
