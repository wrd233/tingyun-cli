import { lstat, mkdir, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { isAbsolute, join, relative, resolve, sep } from 'node:path'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { buildChildEnv, findPython } from './platform.js'

const privateKey =
  /authorization|cookie|password|passwd|pwd|token|secret|credential|session|account|user(name|id)?$|login|apikey|authcode|ticket|signature|accesskey|refreshkey/i
const privateText = /\b(bearer|basic)\s+|authorization|cookie|password|passwd|token|secret\s*[:=]/i

function decoded(value) {
  for (let i = 0; i < 3 && /%[a-f\d]{2}/i.test(value); i++) {
    try {
      value = decodeURIComponent(value)
    } catch {
      return '<redacted>'
    }
  }
  return /%[a-f\d]{2}/i.test(value) ? '<redacted>' : value
}

export function business(path) {
  const name = decoded(path)
  return name.startsWith('/') && !name.startsWith('//') &&
    !/log[-_]?in|log[-_]?out|sign[-_]?in|sign[-_]?out|oauth|\/auth|\/sso\b|password|captcha|verify[-_]?code|token|heart[-_]?beat|keep[-_]?alive|\/(?:poll|ping)|\/__ty_|\.(?:m?js|map|css|png|jpe?g|svg|woff2?|ico|gif|webp|ttf|otf|html?|wasm|webmanifest)(?:$|[;/])/i.test(name)
}

// A wider observation scope must not expand the credential renewal scope.
export function credentialSource(path) {
  return /^\/(server-api|nalarm-api|server-config|alarm-api)\//.test(path) && business(path)
}

// Some APIs return headers as { name, value } records or [name, value] tuples.
function credentialEntry(value) {
  const label = Array.isArray(value)
    ? (value.length === 2 ? value[0] : null)
    : (Object.hasOwn(value, 'value') ? value.name ?? value.key : null)
  return typeof label === 'string' && /authorization|cookie|password|passwd|token/i.test(
    decoded(label).replace(/[^a-z]/gi, ''),
  )
}

function privateValues(value, secrets, sensitive = false) {
  if (!value || typeof value !== 'object') return
  sensitive = sensitive || credentialEntry(value)
  for (const [key, child] of Object.entries(value)) {
    const hidden = sensitive || privateKey.test(decoded(key).replace(/[^a-z]/gi, ''))
    if (hidden && typeof child === 'string' && child) secrets.add(child)
    privateValues(child, secrets, hidden)
  }
}

export function clean(value, secrets) {
  if (value && typeof value === 'object' && credentialEntry(value)) return '<redacted>'
  if (Array.isArray(value)) return value.map((v) => clean(v, secrets))
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([k]) => !privateKey.test(decoded(k).replace(/[^a-z]/gi, '')) && clean(k, secrets) === k)
        .map(([k, v]) => [k, clean(v, secrets)]),
    )
  }
  if (typeof value === 'number' && secrets.includes(String(value))) return '<redacted>'
  if (typeof value === 'string') {
    const plain = decoded(value)
    if (plain === '<redacted>' || privateText.test(plain)) return '<redacted>'
    for (const part of secrets.filter(Boolean)) {
      if (
        plain === part || value === part ||
        (part.length >= 3 && (plain.includes(part) || value.includes(part) || value.includes(encodeURIComponent(part))))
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
  constructor(repo, python, capturesRoot = join(repo, 'research', 'sources', 'captures')) {
    this.python = python
    this.repo = resolve(repo)
    this.capturesRoot = resolve(capturesRoot)
  }
  async start(slug, secrets) {
    if (
      this.active ||
      typeof slug !== 'string' ||
      !/^[a-z0-9][a-z0-9-]{0,47}$/.test(slug) ||
      clean(slug, secrets) !== slug
    )
      throw Error()
    const root = this.capturesRoot
    const folder = join(root, new Date().toISOString().replace(/[:.]/g, '-') + '-' + slug)
    await mkdir(root, { recursive: true, mode: 0o700 })
    if (!(await lstat(root)).isDirectory()) throw Error('Unsafe capture directory')
    await mkdir(folder, { mode: 0o700 })
    this.active = { folder, seq: 0, count: 0, pending: new Set(), routes: [], page: '/', failed: false }
    this.route(this.page || '/', secrets)
  }
  route(path, secrets) {
    const a = this.active
    const page = clean(path.split('?')[0], secrets).slice(0, 512)
    this.page = page
    if (!a || a.closing) return
    if (a.routes.length && a.page === page) return
    a.page = page
    a.routes.push({ timestamp: new Date().toISOString(), page_url: page })
  }
  begin(method, url, content, body, secrets) {
    const a = this.active
    if (!a || a.closing || !business(url.pathname)) return () => {}
    if (!['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) return () => {}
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
    return async (status, text, type = '') => {
      try {
        const mime = type.split(';')[0].trim().toLowerCase()
        const form = mime === 'application/x-www-form-urlencoded'
        if (mime && !form && !/[/+]json$/.test(mime) && mime !== 'text/plain') return
        const response = parse(text, form ? 'form' : 'json')
        if (!text || response === '<non-json>') return
        const hidden = new Set(secrets.filter(Boolean))
        for (const value of [req.query, req.request_body, response]) privateValues(value, hidden)
        const redact = [...hidden]
        if (clean(req.path, redact) !== req.path) return
        const code = response?.code ?? response?.status ?? null
        const result =
          !status || status >= 400 || response?.success === false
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
            JSON.stringify(clean(obj, redact), null, 2),
            { mode: 0o600, flag: 'wx' },
          )
        }
        a.count++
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
        this.python || await findPython(),
        ['-B', '-m', 'tingyun_cli.capture_diff', a.folder, '--contracts',
          join(this.repo, 'research', 'protocol', 'endpoint-contracts.yaml')],
        {
          cwd: this.repo,
          env: buildChildEnv(process.env, { PYTHONPATH: join(this.repo, 'src') }),
          timeout: 30000,
        },
      )
      const { unknown, drift, writes } = JSON.parse(stdout)
      return {
        count: a.count,
        unknown,
        drift,
        writes,
        path: reportPath(this.repo, join(a.folder, 'capture-diff.md')),
      }
    } finally {
      this.active = null
    }
  }
}

// Keep the source-tree contract. Outside the tree, show a usable path, not
// ../../ through a package manager's node_modules. relative() can cross drives.
function reportPath(repo, file) {
  for (const [parent, prefix] of [[repo, ''], [homedir(), '~/']]) {
    const path = relative(parent, file)
    if (path && path !== '..' && !path.startsWith('..' + sep) && !isAbsolute(path))
      return prefix + path.replaceAll('\\', '/')
  }
  return file.replaceAll('\\', '/')
}
