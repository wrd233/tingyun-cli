import { createRequire } from 'node:module'
import { realpathSync } from 'node:fs'
import { chmod, lstat, mkdtemp, readdir, readFile, rename, rmdir, unlink, writeFile } from 'node:fs/promises'
import { randomBytes, timingSafeEqual } from 'node:crypto'
import { home, ensurePrivateHome, providerFilePath, runtimePaths, startGateway } from './runtime.js'
import { atomicWritePrivate, isWindows, resolveCommand, securePath } from './platform.js'
import { join, isAbsolute } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import net from 'node:net'
import { once } from 'node:events'
import { setTimeout as wait } from 'node:timers/promises'
import { Capture } from './capture.js'
import { openProxy, readBody, sensitive } from './proxy.js'
import { openManaged } from './managed.js'
import { registerSkills } from './skills.js'
import { registerSystemPrompt } from './prompt.js'

function fallbackDefineTool(options) {
  const properties = {}
  const required = []
  for (const [key, raw] of Object.entries(options.parameters || {})) {
    const { required: isRequired, ...schema } = raw
    properties[key] = schema
    if (isRequired) required.push(key)
  }
  return {
    name: options.name,
    description: options.description,
    parameters: { type: 'object', properties, ...(required.length ? { required } : {}) },
    output: { schema: {}, render: options.output.render },
    execute: options.execute,
  }
}

function fallbackCredentialKey(scope, id) {
  return scope + '/' + id
}

// Resolve peers from the running harness, never a second Cordis installation.
// Windows absolute paths are not ESM URLs; npm's .cmd can point outside the
// directory where its real CLI resolves peers. In packaged DSH Desktop Apps
// where host modules are bundled inside asar/single-file output, fall back to
// standard raw ToolDefinition JSON Schema + "<scope>/<id>" credential key.
async function loadPeers() {
  let bin = process.env.TY_DSH_BIN || process.argv[1]
  try {
    if (!bin) bin = resolveCommand('dsh').path
    if (isWindows) bin = bin.replace(/^"(.+)"$/, '$1')
    if (bin.startsWith('file:')) bin = fileURLToPath(bin)
    if ((isWindows && /\.(cmd|bat)$/i.test(bin)) || (!isAbsolute(bin) && !/[\\/]/.test(bin)))
      bin = resolveCommand(bin).path
    bin = realpathSync(bin)
    const runtime = createRequire(bin)
    const [{ defineTool }, { credentialKey }] = await Promise.all([
      import(pathToFileURL(runtime.resolve('@deepseek-ai/dsh-tools')).href),
      import(pathToFileURL(runtime.resolve('@deepseek-ai/dsh-credentials')).href),
    ])
    return { defineTool, credentialKey }
  } catch {
    return { defineTool: fallbackDefineTool, credentialKey: fallbackCredentialKey }
  }
}
export const name = 'dsh-plugin-tingyun'
export const DEFAULT_BASE = process.env.TY_DEFAULT_BASE || 'https://10.190.11.88:8080'
export const CONTROL_API_PATH = '/api/tingyun/control'
// Require only core services so the bundle also loads in non-Web CLI/TUI profiles.
// webServer, connection, and systemPrompt attach optionally when present.
export const inject = ['tools', 'credentials', 'authorization']
class ControlError extends Error {}

const V2_ONLY_COMMANDS = new Set(['help', 'recipes', 'analyze'])
const VIEW_COMMANDS = new Set(['can', 'item show', 'run show', 'recipes'])
const V2_ONLY_FIELDS = new Set([
  'view',
  'inline_preview',
  'fresh',
  'as_of_run',
  'cursor',
  'consumes_kind',
  'target',
  // --- v1.5 Track B ---
  'run_ids',
  'analysis',
  // --- v1.5 Track A ---
  'before',
  'incident',
  'candidate',
  'trace',
  'alarm',
])

function summarizeRunResult(command, body) {
  if (!body || typeof body !== 'object') return ''
  const label = String(command || '').toUpperCase()
  const statusMap = { SUCCESS: '成功', PARTIAL: '部分成功', EMPTY: '无数据', FAILED: '失败', BLOCKED: '受阻' }
  const statusText = statusMap[body.status] || ''
  if (!statusText) return ''
  const artifacts = Array.isArray(body.artifact_summary) ? body.artifact_summary : []
  const totalItems = artifacts.reduce((acc, row) => acc + (Number.isInteger(row?.item_count) ? row.item_count : 0), 0)
  return totalItems > 0 ? `${label} ${statusText}，${totalItems} 项` : `${label} ${statusText}`
}

function registerTool(ctx, gateway, defineTool, stateController) {
  const parameters = {
    command: {
      type: 'string',
      required: true,
      enum: [
        'status',
        'discover',
        'collect',
        'investigate',
        'source',
        'run recent',
        'run show',
        'item show',
        'can',
        'help',
        'recipes',
        'analyze',
      ],
    },
    from: { type: 'string', description: 'Exact run_id/item_ref from declaring Run' },
    time_context: { type: 'string', description: 'last_30m, last_60m or exact range' },
    action: { type: 'string', enum: ['investigate_trace', 'inspect_call_tree'] },
    limit: { type: 'integer', minimum: 1, maximum: 20 },
    item_preview: { type: 'integer', minimum: 1, maximum: 20, description: '1–20 items per artifact' },
    offset: { type: 'integer', minimum: 0, description: 'run show, zero-based' },
    sort: { type: 'string', enum: ['default', 'total_time_desc', 'excl_time_desc', 'response_desc', 'error_rate_desc'] },
    page: { type: 'integer', minimum: 1, maximum: 20 },
    mode: { type: 'string', pattern: '^[a-z0-9_-]{1,48}$' },
    page_size: { type: 'integer', minimum: 1, maximum: 50 },
    trace_status: { type: 'string', enum: ['2'] },
    timeframe: { type: 'string', pattern: '^[0-9]{1,9}-[0-9]{1,9}$' },
    request_id: { type: 'string', pattern: '^[a-zA-Z0-9_-]{1,128}$' },
    action_type: { type: 'string', enum: ['TX', 'IF', 'BG'] },
    action_name: { type: 'string', maxLength: 256 },
    sort_field: { type: 'string', enum: ['timestamp', 'response'] },
    sort_direction: { type: 'string', enum: ['asc', 'desc', 'ASC', 'DESC'] },
    with_transitions: { type: 'boolean' },
    view: { type: 'string', enum: ['compact', 'full'], description: 'can, item/run show, recipes. Full for original fields or pages.' },
    inline_preview: { type: 'string', enum: ['top', 'single'], description: 'Opt-in bounded receipt preview (<=3 items, <=2 KiB)' },
    fresh: { type: 'boolean', description: 'Default true; set false with exact range or as_of_run to reuse a verified recent Run' },
    as_of_run: { type: 'string', description: 'Finalized run_id whose frozen window to reuse when fresh=false' },
    cursor: { type: 'string', pattern: '^(?:0|[1-9][0-9]{0,5})$', description: 'Pagination cursor for recipes' },
    consumes_kind: { type: 'string', maxLength: 64, description: 'Filter recipes by input item kind' },
    target: { type: 'string', maxLength: 64, description: 'Command name for help' },
    run_ids: { type: 'string', pattern: '^[A-Za-z0-9_.,-]{1,1024}$', maxLength: 1024, description: '1-8 distinct finalized Run IDs separated by commas' },
    analysis: {
      type: 'string',
      enum: [
        'compare_windows',
        'assess_trace',
        'summarize_call_tree',
        'diff_call_trees',
        'compare_instances',
        'audit_observability_config',
        'diff_app_configs',
        'evidence_readiness',
      ],
      description: '0-HTTP local deterministic analysis mode',
    },
    before: { type: 'string', description: 'Baseline ref or call-tree Run ID (compare_windows / diff_call_trees / diff_app_configs)' },
    incident: { type: 'string', description: 'Incident ref or call-tree Run ID (compare_windows / diff_call_trees / diff_app_configs)' },
    candidate: { type: 'string', description: 'Candidate typed ref for analyze assess_trace' },
    trace: { type: 'string', description: 'Trace ref for assessment or call-tree summary' },
    alarm: { type: 'string', description: 'Optional authorized alarm typed ref for analyze assess_trace' },
  }
  for (const k of [
    'query',
    'run_id',
    'recipe',
    'chart',
    'ranking',
    'event_type',
    'error_name',
    'run_type',
    'since',
    'status',
  ])
    parameters[k] = { type: 'string' }

  const tool = defineTool({
    name: 'tingyun_read',
    description:
      'Tingyun read-only. recipes query matches recipe/mode/chart. help takes recipe (+ mode or chart) or target. can lists current contracts. item show with_transitions combines facts and contracts. analyze is local.',
    // dsh accepts a subset of JSON Schema. Keep the extra bounds in execute.
    parameters: Object.fromEntries(Object.entries(parameters).map(([key, rule]) => {
      const { minimum, maximum, maxLength, pattern, ...schema } = rule
      return [key, schema]
    })),
    output: { schema: { type: 'json' }, render: (_, v) => [{ type: 'text', text: JSON.stringify(v) }] },
    async execute(args, exec) {
      exec.signal.throwIfAborted()
      if (!args || typeof args !== 'object' || Array.isArray(args)) throw Error('Invalid arguments')
      if (Object.keys(args).some((k) => !Object.hasOwn(parameters, k))) throw Error('Unknown command field')
      if (Object.hasOwn(args, 'view') && (!VIEW_COMMANDS.has(args.command) || !parameters.view.enum.includes(args.view))) {
        return { error: 'invalid request', code: 'INVALID_FIELD', issues: [
          { field: 'view', reason: VIEW_COMMANDS.has(args.command) ? 'INVALID_ENUM' : 'NOT_ALLOWED_FOR_COMMAND' },
        ] }
      }
      for (const [key, value] of Object.entries(args)) {
        const rule = parameters[key]
        if (rule.type === 'boolean' && typeof value !== 'boolean') throw Error('Invalid boolean')
        if (rule.type === 'integer' && (!Number.isInteger(value) ||
            (rule.minimum !== undefined && value < rule.minimum) ||
            (rule.maximum !== undefined && value > rule.maximum)))
          throw Error('Invalid integer')
        if (rule.type === 'string' && (typeof value !== 'string' || value.length > (rule.maxLength || 512) ||
            !value || /[\x00-\x1f\x7f]/.test(value) || (rule.pattern && !new RegExp(rule.pattern).test(value)) ||
            (rule.enum && !rule.enum.includes(value)))) {
          if ((args.command === 'help' && ['mode', 'chart'].includes(key)) ||
              (args.command === 'recipes' && key === 'query'))
            return { error: 'invalid request', code: 'INVALID_FIELD', issues: [{ field: key, reason: 'INVALID_FORMAT' }] }
          throw Error('Invalid string')
        }
      }
      if (args.run_ids !== undefined) {
        const ids = args.run_ids.split(',')
        if (ids.length > 8 || new Set(ids).size !== ids.length ||
            ids.some(id => !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id))) throw Error('Invalid run_ids')
      }
      if (args.timeframe) {
        const [low, high] = args.timeframe.split('-').map(Number)
        if (low >= high) throw Error('Invalid timeframe')
      }
      if (args.action_name && !/^[\p{L}\p{N}_./$()-]+$/u.test(args.action_name)) throw Error('Invalid action name')
      if (args.error_name && args.recipe !== 'error-traces' && !/^[\p{L}\p{N}_.$: ()/-]{1,256}$/u.test(args.error_name))
        throw Error('Invalid error name')
      if (Buffer.byteLength(JSON.stringify(args)) > 8192) throw Error('Request too large')
      // Always perform a fresh HMAC /healthz challenge before sending the Bearer token.
      if (!(await gateway.online())) {
        stateController.setGatewayState('OFFLINE')
        throw Error('网关未就绪')
      }
      stateController.setGatewayState('LAST_ONLINE')

      const usesV2 = V2_ONLY_COMMANDS.has(args.command) ||
        Object.keys(args).some((k) => V2_ONLY_FIELDS.has(k)) ||
        (args.command !== 'run show' && args.sort !== undefined)
      const navigation = VIEW_COMMANDS.has(args.command)
      const negotiated = await stateController.ensureNegotiated(args.command, usesV2 || navigation, exec.signal)
      if (usesV2 && !negotiated.v2) {
        throw Error('当前网关不支持 v2 扩展能力')
      }

      const views = negotiated.capabilities.includes('compact_views')
      const extra = args.view !== undefined || (args.command === 'recipes' && args.query !== undefined) ||
        (args.command === 'help' && (args.mode !== undefined || args.chart !== undefined))
      if (extra && !views) throw Error('当前网关不支持 compact_views')
      const autoCompact = views && navigation && args.view === undefined &&
        !(args.command === 'recipes' && (args.cursor !== undefined || args.limit !== undefined))
      const bodyText = JSON.stringify(autoCompact ? { ...args, view: 'compact' } : args)
      if (Buffer.byteLength(bodyText) > 8192) throw Error('Request too large')
      const callEpoch = stateController.currentEpoch()
      const headers = {
        Authorization: 'Bearer ' + gateway.key,
        'Content-Type': 'application/json',
        'X-Ty-Session-Epoch': stateController.epochTag(),
      }
      if (args.command === 'status' || negotiated.v2) {
        headers['X-Ty-Features'] = 'v2'
      }

      const res = await fetch(gateway.url + '/v1/command', {
        method: 'POST',
        headers,
        signal: exec.signal,
        redirect: 'error',
        body: bodyText,
      })
      const body = await res.json()
      if (args.command === 'status' && res.ok) {
        stateController.recordCapabilities(body?.capabilities)
      }
      stateController.observeCommandResult(args.command, res.status, body, callEpoch)
      return body
    },
  })
  ctx.tools.register(tool)
  return tool
}

function isPrivateHttpsOrigin(value) {
  if (typeof value !== 'string' || !URL.canParse(value)) return false
  const u = new URL(value)
  if (u.protocol !== 'https:' || !net.isIPv4(u.hostname)) return false
  const [a, b] = u.hostname.split('.').map(Number)
  return a === 127 || a === 10 || (a === 192 && b === 168) ||
    (a === 172 && b >= 16 && b <= 31) || (a === 100 && b >= 64 && b <= 127)
}

function validate({ base, account = '', password = '', insecureTls = false }) {
  const raw = typeof base === 'string' ? base.trim() : ''
  const candidate = raw || DEFAULT_BASE
  if (!URL.canParse(candidate)) throw new ControlError('origin')
  const u = new URL(candidate)
  if (u.username || u.password || u.origin !== candidate.replace(/\/$/, '') || !/^https?:$/.test(u.protocol))
    throw new ControlError('origin')
  if (typeof account !== 'string' || typeof password !== 'string')
    throw Error('Invalid settings')
  return {
    base: u.origin,
    account: account.trim(),
    password,
    insecureTls: Boolean(insecureTls) && isPrivateHttpsOrigin(u.origin),
  }
}

const LABEL = /^[1-9][0-9]{0,4}$/
const isLabel = (value) => LABEL.test(String(value ?? ''))
const privateFile = (file) => securePath(file)
const missing = (err) => err?.code === 'ENOENT'
const ignoreMissing = (err) => { if (!missing(err)) throw err }

// The test for a free endpoint and the later rename must be one transaction
// across processes. A non-empty directory can never be overwritten by rename.
// Each contender places its unique owner marker *before* publishing the dir:
// a late cleanup of a dead PID cannot unlink a different live owner's marker.
async function removeClaim(dir, owner) {
  if (owner) await unlink(join(dir, owner)).catch(ignoreMissing)
  await rmdir(dir).catch(err => {
    if (!['ENOENT', 'EEXIST', 'ENOTEMPTY'].includes(err.code)) throw err
  })
}

async function withProviderLock(action) {
  const lock = join(home, '.provider.lock')
  const stage = await mkdtemp(join(home, '.claim-'))
  const owner = process.pid + '-' + randomBytes(16).toString('hex')
  let acquired = false
  try {
    await writeFile(join(stage, owner), '', { flag: 'wx', mode: 0o600 })
    const deadline = Date.now() + 30000
    for (;;) {
      try { await rename(stage, lock); acquired = true; break } catch (err) {
        if (!['EEXIST', 'ENOTEMPTY', 'EPERM', 'EACCES'].includes(err.code)) throw err
      }
      if (Date.now() >= deadline) throw Error('Provider endpoint is busy')
      try {
        if (!(await lstat(lock)).isDirectory()) throw Error('Unsafe provider lock')
        const owners = await readdir(lock)
        if (owners.length === 0) await removeClaim(lock)
        else {
          const match = /^([1-9][0-9]{0,9})-[a-f0-9]{32}$/.exec(owners[0])
          if (owners.length !== 1 || !match) throw Error('Unsafe provider lock')
          try { process.kill(Number(match[1]), 0) } catch (err) {
            if (err.code === 'ESRCH') await removeClaim(lock, owners[0])
            else if (err.code !== 'EPERM') throw err
          }
        }
      } catch (err) { ignoreMissing(err) }
      await wait(20)
    }
    return await action()
  } finally {
    await removeClaim(acquired ? lock : stage, owner)
  }
}

async function descriptor(file) {
  try {
    await privateFile(file)
    if ((await lstat(file)).size > 4096) throw Error()
    return JSON.parse(await readFile(file, 'utf8'))
  } catch (err) {
    if (missing(err)) return undefined
    throw Error('Unsafe provider descriptor')
  }
}

// Probe only a fixed loopback address (never send a secret to a probe).
// Only a definitive absence permits takeover; timeout => live/unknown.
function activeListener(address) {
  return new Promise(resolveActive => {
    const probe = net.createConnection(address)
    const finish = active => { probe.destroy(); resolveActive(active) }
    probe.setTimeout(1000, () => finish(true))
    probe.once('connect', () => finish(true))
    probe.once('error', err => finish(!['ECONNREFUSED', 'ENOENT'].includes(err.code)))
  })
}

async function hasActiveDescriptor(file) {
  const item = await descriptor(file)
  if (item === undefined) return false
  if (!item || item.version !== 1 || item.transport !== 'loopback-tcp' || item.host !== '127.0.0.1' ||
    !Number.isInteger(item.port) || item.port < 1 || item.port > 65535 ||
    !Number.isSafeInteger(item.pid) || item.pid <= 0 || typeof item.secret !== 'string' ||
    !/^[a-f0-9]{64}$/.test(item.secret)) throw Error('Unsafe provider descriptor')
  return activeListener({ host: '127.0.0.1', port: item.port })
}

async function prepareLegacySocket(path) {
  let info
  try { info = await lstat(path) } catch (err) { if (missing(err)) return true; throw err }
  if (!info.isSocket()) throw Error('Unsafe provider socket path')
  if (await activeListener(path)) return false
  await unlink(path).catch(ignoreMissing)
  return true
}

function sameSecret(expected, supplied) {
  if (typeof supplied !== 'string') return false
  const bytes = Buffer.from(supplied, 'utf8')
  return expected.length === bytes.length && timingSafeEqual(expected, bytes)
}

function providerServer(readSession, secret) {
  const expected = secret && Buffer.from(secret, 'ascii')
  const clients = new Set()
  const server = net.createServer({ allowHalfOpen: true }, socket => {
    clients.add(socket)
    const abort = new AbortController()
    const timer = setTimeout(() => socket.destroy(), 25000).unref()
    socket.on('error', () => {})
    socket.once('close', () => { clearTimeout(timer); clients.delete(socket); abort.abort() })
    let pending = Buffer.alloc(0), dispatched = false
    const finish = (line) => {
      if (!socket.destroyed) socket.end(line + '\n', () => socket.destroy())
    }
    socket.once('end', () => { if (!dispatched) socket.destroy() })
    socket.on('data', async chunk => {
      if (dispatched || pending.length + chunk.length > (expected ? 256 : 16)) return socket.destroy()
      pending = Buffer.concat([pending, chunk])
      const lf = pending.indexOf(10)
      if (lf < 0) return
      if (lf !== pending.length - 1) return socket.destroy()
      dispatched = true
      socket.pause()
      let op
      if (expected) {
        let frame
        try { frame = JSON.parse(pending.toString('utf8', 0, lf)) } catch { return socket.destroy() }
        if (!frame || !sameSecret(expected, frame.secret)) return socket.destroy()
        op = frame.op
      } else op = pending.toString('utf8', 0, lf).trim()
      try {
        if (op !== 'current' && op !== 'refresh') throw Error()
        const record = await readSession(op, abort.signal)
        const out = {}
        for (const field of ['base', 'token', 'account'])
          if (typeof record?.[field] === 'string') out[field] = record[field]
        if (typeof out.base === 'string') {
          out.token ??= ''
          out.account ??= ''
          if (record?.insecureTls === true && isPrivateHttpsOrigin(out.base)) out.insecure_tls = true
        }
        finish(JSON.stringify(out))
      } catch { finish('{"_provider_error":true}') }
    })
  })
  return {
    server,
    async listen(address) {
      server.listen(address)
      await once(server, 'listening')
    },
    async close() {
      const stopped = server.listening ? new Promise(done => server.close(done)) : undefined
      for (const socket of clients) socket.destroy()
      await stopped
    },
  }
}

// Host-side IPC entry point. The callback reads the host's credential store;
// callers discover the random TCP endpoint only through its private descriptor.
export async function startCredentialProvider(readSession, { port = process.env.TY_PROVIDER_PORT, webPort } = {}) {
  await ensurePrivateHome()
  const secret = randomBytes(32).toString('hex')
  const tcp = providerServer(readSession, secret)
  const compat = !isWindows && process.env.TY_PROVIDER_TRANSPORT !== 'tcp'
  let unix, file, providerPort, closing
  const stopListeners = () => Promise.all([tcp.close(), unix?.close()])
  try {
    await tcp.listen({ host: '127.0.0.1', port: 0, exclusive: true })
    await withProviderLock(async () => {
      const primary = isLabel(port) ? String(port) : ''
      const names = [primary]
      if (!primary && isLabel(webPort)) names.push(String(webPort))
      for (const label of names) {
        const candidate = providerFilePath(label)
        if (await hasActiveDescriptor(candidate)) continue
        if (compat) {
          const sock = join(home, label ? 'provider-' + label + '.sock' : 'provider.sock')
          if (!(await prepareLegacySocket(sock))) continue
          unix = providerServer(readSession)
          try { await unix.listen(sock) } catch (err) { if (err.code === 'EADDRINUSE') continue; throw err }
          await chmod(sock, 0o600)
        }
        await atomicWritePrivate(candidate, JSON.stringify({ version: 1, transport: 'loopback-tcp',
          host: '127.0.0.1', port: tcp.server.address().port, secret, pid: process.pid }) + '\n')
        file = candidate
        providerPort = label || undefined
        return
      }
      throw Error('Provider socket already active')
    })
  } catch (err) {
    await stopListeners()
    throw err
  }
  return {
    providerPort, file,
    close() {
      return closing ??= (async () => {
        // Stop actually serving before withdrawing the announcement. If another
        // host claimed the stale path in between, leave its descriptor intact.
        await stopListeners()
        await withProviderLock(async () => {
          const current = await descriptor(file)
          if (current?.secret === secret) await unlink(file).catch(ignoreMissing)
        })
      })()
    },
  }
}

function controlOrigin(protocol, host) {
  if (!['http:', 'https:'].includes(protocol) || typeof host !== 'string' ||
    !/^(?:localhost|127\.0\.0\.1|\[(?:::1|::ffff:(?:127\.0\.0\.1|7f00:1))\])(?::[0-9]{1,5})?$/i.test(host)) return null
  try { return new URL(protocol + '//' + host).origin } catch { return null }
}

function safeFrameParent(candidate, fallback) {
  for (const raw of [candidate, fallback]) {
    if (typeof raw !== 'string') continue
    const value = raw.trim()
    if (!value || /[\s;'"<>\\]/.test(value)) continue
    if (value === 'file:') return 'file:'
    if (/^(?:app|dsh|dsh-app|electron):\/\/[a-z0-9._-]+(?::\d{1,5})?$/i.test(value)) return value
    try {
      const u = new URL(value)
      const loopback = controlOrigin(u.protocol, u.host)
      if (loopback) return loopback
    } catch {}
  }
  return 'http://127.0.0.1:* http://localhost:*'
}

export async function startHost(ctx, { silentLogin, surfaceFactory, repo } = {}) {
  const { defineTool, credentialKey } = await loadPeers()
  const key = credentialKey(name, 'web')
  const paths = await runtimePaths(repo)
  const read = async () => (await ctx.credentials.readRecord(key))?.payload || {}
  const capture = new Capture(paths.repo, paths.python, paths.bundled ? join(home, 'captures') : undefined)
  const providerId = randomBytes(6).toString('hex')
  let surface, summary, proxyError = null
  let sessionEpoch = 1
  let stateSeq = 1
  let gatewayState = 'UNKNOWN'
  let authState = 'UNKNOWN'
  let configuredCache = false
  let lastRunSummary = ''
  let authExpiredNotifiedEpoch = 0
  let negotiated = null // null | { v2: boolean, capabilities: string[] }

  function bumpState() {
    stateSeq++
  }

  function syncSnapshotFromRecord(record) {
    const configured = Boolean(record?.base)
    const hasToken = Boolean(record?.token)
    configuredCache = configured
    if (!configured || !hasToken) {
      authState = 'NOT_CONFIGURED'
    } else if (authState === 'UNKNOWN' || authState === 'NOT_CONFIGURED') {
      authState = 'CONFIGURED_UNVERIFIED'
    }
  }

  async function configure(input) {
    const next = validate(input)
    if (capture.active) throw Error()
    const previous = await read()
    const nextAccount = input.account === undefined ? (previous.account || '') : next.account
    const changedOrigin = previous.base !== next.base
    const changedTls = Boolean(previous.insecureTls) !== Boolean(next.insecureTls)
    const changedAccount = nextAccount !== (previous.account || '')
    const scopeChanged = changedOrigin || changedTls || changedAccount
    if (scopeChanged) {
      await surface?.close()
      surface = null
      proxyError = null
      if (changedOrigin) capture.page = '/'
      lastRunSummary = ''
      authExpiredNotifiedEpoch = 0
    }
    const payload = {
      base: next.base,
      account: nextAccount,
      password: input.password === undefined ? (previous.password || '') : next.password,
      insecureTls: next.insecureTls,
      token: scopeChanged ? '' : (previous.token || ''),
    }
    await ctx.credentials.modifyRecord(key, async () => ({ kind: 'grant', payload }))
    sessionEpoch++
    bumpState()
    configuredCache = Boolean(payload.base)
    authState = payload.token ? 'CONFIGURED_UNVERIFIED' : 'NOT_CONFIGURED'
  }
  async function saveToken(base, token, expected) {
    if (typeof token !== 'string' || !token || token.length > 8192 || /[\r\n]/.test(token)) throw Error()
    if (expected?.epoch !== undefined && expected.epoch !== sessionEpoch) throw Error()
    let changed = false
    await ctx.credentials.modifyRecord(key, async (record) => {
      if (record?.payload.base !== base) throw Error()
      if (expected?.account !== undefined && (record.payload.account || '') !== expected.account) throw Error()
      if (expected?.insecureTls !== undefined && Boolean(record.payload.insecureTls) !== Boolean(expected.insecureTls)) throw Error()
      changed = record.payload.token !== token
      return { kind: 'grant', payload: { ...record.payload, token } }
    })
    if (changed) {
      sessionEpoch++
      bumpState()
      configuredCache = true
      authState = 'CONFIGURED_UNVERIFIED'
      authExpiredNotifiedEpoch = 0
    }
  }
  const currentWebServer = typeof ctx.get === 'function' ? ctx.get('webServer') : ctx.webServer
  // Only these public credential fields ever go to an authenticated gateway.
  const provider = await startCredentialProvider(async (op, signal) => {
    if (op === 'refresh' && silentLogin) {
      const refreshEpoch = sessionEpoch
      const current = await read()
      const token = await silentLogin(current, AbortSignal.any([signal, AbortSignal.timeout(20000)]))
      signal.throwIfAborted()
      if (token) {
        await saveToken(current.base, token, {
          account: current.account || '',
          insecureTls: Boolean(current.insecureTls),
          epoch: refreshEpoch,
        })
      }
    }
    const latest = await read()
    syncSnapshotFromRecord(latest)
    return latest
  }, { webPort: currentWebServer?.port })
  let gateway, tool, disposeWeb, disposeConnection, disposePrompt, disposeSkills, closing
  function close() {
    return closing ??= (async () => {
      try {
        disposeSkills?.()
        disposeWeb?.()
        disposeConnection?.()
        disposePrompt?.()
      } finally {
        await Promise.all([provider.close(), gateway?.close(), surface?.close()])
      }
    })()
  }
  try {
    gateway = await startGateway(paths, provider.providerPort)
    try { syncSnapshotFromRecord(await read()) } catch {}
    const stateController = {
      currentEpoch: () => sessionEpoch,
      epochTag: () => providerId + ':' + sessionEpoch,
      setGatewayState(nextState) {
        if (gatewayState !== nextState) {
          gatewayState = nextState
          if (nextState === 'OFFLINE') negotiated = null
          bumpState()
        }
      },
      recordCapabilities(capabilities) {
        if (Array.isArray(capabilities) && capabilities.includes('v2')) {
          negotiated = { v2: true, capabilities }
        } else {
          negotiated = { v2: false, capabilities: [] }
        }
      },
      async ensureNegotiated(command, usesV2, signal) {
        if (negotiated !== null) return negotiated
        if (command === 'status') return { v2: true, capabilities: [] }
        if (!usesV2) return { v2: false, capabilities: [] }
        const probeRes = await fetch(gateway.url + '/v1/command', {
          method: 'POST',
          headers: {
            Authorization: 'Bearer ' + gateway.key,
            'Content-Type': 'application/json',
            'X-Ty-Features': 'v2',
            'X-Ty-Session-Epoch': providerId + ':' + sessionEpoch,
          },
          signal,
          redirect: 'error',
          body: JSON.stringify({ command: 'status' }),
        })
        if (!probeRes.ok) {
          negotiated = { v2: false, capabilities: [] }
          return negotiated
        }
        const statusBody = await probeRes.json()
        stateController.recordCapabilities(statusBody?.capabilities)
        return negotiated
      },
      observeCommandResult(command, httpStatus, body, callEpoch) {
        if (callEpoch !== sessionEpoch || !body || typeof body !== 'object') return
        if (command === 'status' && httpStatus === 200) {
          const reported = body.runtime_state?.auth_state
          if (typeof reported === 'string' && reported !== 'UNKNOWN') {
            if (authState !== reported) {
              authState = reported
              bumpState()
            }
          }
          return
        }
        if (['discover', 'collect', 'investigate', 'source'].includes(command) && httpStatus === 200) {
          const artifacts = Array.isArray(body.artifact_summary) ? body.artifact_summary : []
          const expired = artifacts.some((row) => row?.reason_code === 'AUTH_EXPIRED') || body.reason_code === 'AUTH_EXPIRED'
          if (expired) {
            if (authState !== 'AUTH_EXPIRED') {
              authState = 'AUTH_EXPIRED'
              bumpState()
            }
          } else if ((body.status === 'SUCCESS' || body.status === 'PARTIAL') && !body.reused) {
            authState = 'LAST_VERIFIED'
            lastRunSummary = summarizeRunResult(command, body)
            bumpState()
          }
        }
      },
    }
    tool = registerTool(ctx, gateway, defineTool, stateController)
    disposeSkills = registerSkills(ctx)
    disposePrompt = registerSystemPrompt(ctx, () => ({
      gatewayState,
      authState,
      configured: configuredCache,
      lastRunSummary,
    }))
    ctx.authorization.registerFlow({
      key,
      label: '听云 APM',
      methods: [{ id: 'web', label: '网页登录' }],
      async run(session) {
        const base = await session.prompt({ kind: 'secret', message: '听云 Origin（含协议和端口）' })
        const account = await session.prompt({ kind: 'secret', message: '账号' })
        const password = await session.prompt({ kind: 'secret', message: '密码' })
        session.signal.throwIfAborted()
        await configure({ base, account, password })
      },
    })
    const host = {
      read,
      saveToken,
      capture,
      setProxyError(kind) {
        const nextErr = kind || null
        if (proxyError !== nextErr) {
          proxyError = nextErr
          bumpState()
        }
      },
    }
    async function control(input, parent) {
      if (input.op === 'status' && !capture.active && Number.isInteger(input.since_seq) && input.since_seq === stateSeq) {
        const display = await gateway.displayOnline()
        stateController.setGatewayState(display.state)
        if (input.since_seq === stateSeq) {
          return {
            unchanged: true,
            seq: stateSeq,
            gateway: display.ok,
            gatewayState: display.state,
            gatewayObservedAt: display.observedAt,
            authState,
          }
        }
      }
      if (input.op === 'configure') await configure(input)
      let record = await read()
      syncSnapshotFromRecord(record)
      if (input.op === 'open' && !record.base && process.env.TY_NO_DEFAULT_BASE !== '1') {
        await configure({ base: DEFAULT_BASE, account: '', password: '', insecureTls: false })
        record = await read()
        syncSnapshotFromRecord(record)
      }
      if (input.op === 'open' && record.base && !surface) {
        proxyError = null
        const open = surfaceFactory || (process.env.TY_MODE === 'managed' ? openManaged : openProxy)
        surface = await open(host, safeFrameParent(input.parent, parent))
        bumpState()
      }
      if (input.op === 'start') {
        await capture.start(input.slug, sensitive(record))
        summary = undefined
        bumpState()
      }
      if (input.op === 'stop') {
        summary = await capture.stop()
        bumpState()
      }
      if (input.op === 'fill') {
        if (!record.account || !record.password) throw new ControlError('no_credentials')
        await surface.fill()
      }
      let verified
      if (input.op === 'verify') {
        const result = await tool.execute({ command: 'status' }, { signal: AbortSignal.timeout(5000) })
        verified = result.status === 'SUCCESS' && result.auth === 'CONFIGURED'
      }
      const display = input.op === 'status'
        ? await gateway.displayOnline()
        : await gateway.displayOnline({ force: input.op === 'verify' || input.op === 'open' })
      stateController.setGatewayState(display.state)
      const effectiveBase = record.base || DEFAULT_BASE
      const canInsecureTls = isPrivateHttpsOrigin(effectiveBase)
      let authExpiredNotice = false
      if (authState === 'AUTH_EXPIRED' && authExpiredNotifiedEpoch !== sessionEpoch) {
        authExpiredNotifiedEpoch = sessionEpoch
        authExpiredNotice = true
      }
      return {
        seq: stateSeq,
        verified,
        gateway: display.ok,
        gatewayState: display.state,
        gatewayObservedAt: display.observedAt,
        authState,
        authExpiredNotice,
        count: capture.active?.count || 0,
        summary,
        base: effectiveBase,
        defaultBase: DEFAULT_BASE,
        hasCredentials: Boolean(record.account && record.password),
        insecureTls: Boolean(record.insecureTls && canInsecureTls),
        canInsecureTls,
        proxyError,
        configured: !!record.base,
        ready: !!record.token,
        recording: !!capture.active,
        origin: surface?.origin,
        managed: !!surface && !surface.origin,
      }
    }
    function mapControlError(err, op) {
      const errors = new Map([
        ['fill', 'form'],
        ['start', 'slug'],
        ['stop', 'diff'],
        ['verify', 'gateway'],
        ['open', 'open'],
      ])
      return err instanceof ControlError ? err.message : errors.get(op) || 'failed'
    }
    function mountConnectionControl(connection) {
      if (typeof connection?.fetch?.register !== 'function') return () => {}
      return connection.fetch.register({
        path: CONTROL_API_PATH,
        methods: ['POST'],
        requestBody: 'buffered',
        async fetch(request) {
          if (request.headers.get('x-ty-control') !== '1') {
            return Response.json({}, { status: 403, headers: { 'cache-control': 'no-store' } })
          }
          let input
          try {
            const raw = await request.text()
            if (Buffer.byteLength(raw, 'utf8') > 16384) throw Error()
            input = JSON.parse(raw)
            const originHeader = request.headers.get('origin') || undefined
            const result = await control(input, originHeader)
            return Response.json(result, { headers: { 'cache-control': 'no-store' } })
          } catch (err) {
            return Response.json(
              { error: mapControlError(err, input?.op) },
              { status: 400, headers: { 'cache-control': 'no-store' } },
            )
          }
        },
      })
    }
    function mountWebControl(webServer, getConnection) {
      return webServer.register({
        kind: 'exact',
        path: '/__tingyun',
        async handler(req, res, peer) {
          res.setHeader('Cache-Control', 'no-store')
          res.setHeader('Content-Type', 'application/json')
          const parent = controlOrigin(webServer.protocol, req.headers.host)
          const connection = getConnection()
          const authRejected =
            typeof connection?.requestRejection === 'function'
              ? Boolean(connection.requestRejection(req))
              : !peer
          if (
            authRejected ||
            !['127.0.0.1', '::1', '::ffff:127.0.0.1', '::ffff:7f00:1'].includes(req.socket.remoteAddress) ||
            !parent ||
            req.method !== 'POST' ||
            req.headers.origin !== parent ||
            req.headers['x-ty-control'] !== '1'
          ) {
            res.writeHead(403)
            return res.end('{}')
          }
          let input
          try {
            input = JSON.parse((await readBody(req, 16384)).toString())
            res.end(JSON.stringify(await control(input, parent)))
          } catch (err) {
            res.writeHead(400)
            res.end(JSON.stringify({ error: mapControlError(err, input?.op) }))
          }
        },
      })
    }
    if (typeof ctx.inject === 'function') {
      const connFork = ctx.inject(['connection'], (connCtx) => {
        const unregister = mountConnectionControl(connCtx.connection)
        connCtx.effect(() => () => { unregister?.() }, 'tingyun.connectionControl')
      })
      disposeConnection = () => connFork?.dispose?.()
      const fork = ctx.inject(['webServer'], (webCtx) => {
        const unregister = mountWebControl(
          webCtx.webServer,
          () => (typeof webCtx.get === 'function' ? webCtx.get('connection') : webCtx.connection),
        )
        webCtx.effect(() => () => { unregister?.() }, 'tingyun.webControl')
      })
      disposeWeb = () => fork?.dispose?.()
    } else {
      if (ctx.connection) disposeConnection = mountConnectionControl(ctx.connection)
      if (ctx.webServer) disposeWeb = mountWebControl(ctx.webServer, () => ctx.connection)
    }
    return { control, close }
  } catch (err) {
    await close()
    throw err
  }
}

export async function apply(ctx) {
  const host = await startHost(ctx)
  ctx.effect(() => () => host.close(), 'tingyun.dispose')
}
