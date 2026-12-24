import { mkdir, writeFile } from 'node:fs/promises'
import { join, relative } from 'node:path'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

const privateKey =
  /authorization|cookie|password|passwd|pwd|token|secret|credential|session|account|user(name|id)?$|login|apikey|authcode|ticket|signature|accesskey|refreshkey/i
const privateText = /\b(bearer|basic)\s+|authorization|cookie|password|passwd|token\s*[:=]|secret\s*[:=]/i
export const business = (path) =>
  /^\/(server-api|nalarm-api|server-config|alarm-api)\//.test(path) &&
  !/login|logout|oauth|authenticate|password|captcha|heartbeat|keepalive|\/poll(?:ing)?\b|\/ping\b|\.(js|map|css|png|jpg|svg|woff2?|ico|gif|webp|ttf)$/i.test(
    path,
  )

export function clean(value, secrets) {
  if (Array.isArray(value)) return value.map((v) => clean(v, secrets))
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([k]) => !privateKey.test(k.replace(/[^a-z]/gi, '')) && clean(k, secrets) === k)
        .map(([k, v]) => [k, clean(v, secrets)]),
    )
  }
  if (typeof value === 'number' && secrets.includes(String(value))) return '<redacted>'
  if (typeof value === 'string') {
    if (privateText.test(value)) return '<redacted>'
    for (const part of secrets.filter(Boolean)) {
      if (
        value === part ||
        (part.length >= 3 && (value.includes(part) || value.includes(encodeURIComponent(part))))
      )
        return '<redacted>'
    }
    if (/^\s*[\[{]/.test(value)) {
      try {
        return JSON.stringify(clean(JSON.parse(value), secrets))
      } catch {
        return '<redacted>'
      }
    }
  }
  return value
}

function parse(body, kind) {
  if (kind === 'form') return params(new URLSearchParams(body))
  if (!body) return null
  try {
    return JSON.parse(body)
  } catch {
    return '<non-json>'
  }
}

function params(values) {
  return Object.fromEntries(
    [...new Set(values.keys())].map((k) => [
      k,
      values.getAll(k).length > 1 ? values.getAll(k) : values.get(k),
    ]),
  )
}

export class Capture {
  constructor(repo, python = 'python3') {
    this.python = python
    this.repo = repo
  }
  async start(slug, secrets) {
    if (
      this.active ||
      typeof slug !== 'string' ||
      !/^[a-z0-9][a-z0-9-]{0,47}$/.test(slug) ||
      clean(slug, secrets) !== slug
    )
      throw Error()
    const root = join(this.repo, 'research/sources/captures')
    const folder = join(root, new Date().toISOString().replace(/[:.]/g, '-') + '-' + slug)
    await mkdir(root, { recursive: true, mode: 0o700 })
    await mkdir(folder, { mode: 0o700 })
    this.active = { folder, seq: 0, pending: new Set(), routes: [], page: '/', failed: false }
    this.route(this.page || '/', secrets)
  }
  route(path, secrets) {
    const a = this.active
    const page = clean(path.split('?')[0].slice(0, 512), secrets)
    this.page = page
    if (!a || a.closing) return
    if (a.routes.length && a.page === page) return
    a.page = page
    a.routes.push({ timestamp: new Date().toISOString(), page_url: page })
  }
  begin(method, url, content, body, secrets) {
    const a = this.active
    if (!a || a.closing || !business(url.pathname)) return () => {}
    const seq = ++a.seq
    const started = Date.now()
    const prefix = 'LIVE-' + String(seq).padStart(3, '0')
    const kind = !body
      ? 'none'
      : content.includes('urlencoded')
        ? 'form'
        : content.includes('json')
          ? 'json'
          : 'other'
    const req = {
      seq,
      timestamp: new Date(started).toISOString(),
      page_url: a.page,
      method,
      path: url.pathname,
      query: params(url.searchParams),
      body_kind: kind,
      request_body: parse(body, kind),
      parameter_sources: 'observed browser request',
    }
    let release
    const pending = new Promise((resolve) => {
      release = resolve
    })
    a.pending.add(pending)
    return async (status, text) => {
      try {
        const response = parse(text, 'json')
        const code = response?.code ?? response?.status ?? null
        const result =
          !status || status >= 400 || response?.success === false || response === '<non-json>'
            ? 'FAILED'
            : code === null
              ? 'UNKNOWN'
              : ['200', '0', 'SUCCESS', 'OK'].includes(String(code))
                ? 'SUCCESS'
                : 'FAILED'
        const res = {
          seq,
          http_status: status,
          transport_status: status,
          business_status: code,
          result,
          response_body: response,
          elapsed_ms: Date.now() - started,
        }
        for (const [suffix, obj] of [
          ['request', req],
          ['response', res],
        ]) {
          await writeFile(
            join(a.folder, prefix + '-' + suffix + '.json'),
            JSON.stringify(clean(obj, secrets), null, 2),
            { mode: 0o600, flag: 'wx' },
          )
        }
      } catch {
        a.failed = true
      } finally {
        release()
        a.pending.delete(pending)
      }
    }
  }
  async stop() {
    const a = this.active
    if (!a || a.closing) throw Error()
    a.closing = true
    try {
      await Promise.all(a.pending)
      if (a.failed) throw Error()
      await writeFile(join(a.folder, 'routes.json'), JSON.stringify(a.routes, null, 2), { mode: 0o600 })
      const { stdout } = await promisify(execFile)(
        this.python,
        ['-m', 'tingyun_cli.capture_diff', a.folder],
        {
          cwd: this.repo,
          env: { PATH: process.env.PATH, PYTHONPATH: join(this.repo, 'src') },
          timeout: 30000,
        },
      )
      const { unknown, drift, writes } = JSON.parse(stdout)
      return {
        count: a.seq,
        unknown,
        drift,
        writes,
        path: relative(this.repo, join(a.folder, 'capture-diff.md')),
      }
    } finally {
      this.active = null
    }
  }
}
