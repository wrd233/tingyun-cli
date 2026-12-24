import { createRequire } from 'node:module'
import { realpathSync } from 'node:fs'
import { lstat, chmod, unlink } from 'node:fs/promises'
import { home, runtimePaths, startGateway } from './runtime.js'
import { join } from 'node:path'
import net from 'node:net'
import { once } from 'node:events'
import { Capture } from './capture.js'
import { openProxy, readBody, sensitive } from './proxy.js'
import { openManaged } from './managed.js'

// Resolve peers from the running harness, never a second Cordis installation.
const runtime = createRequire(realpathSync(process.env.TY_DSH_BIN || process.argv[1]))
const { defineTool } = await import(runtime.resolve('@deepseek-ai/dsh-tools'))
const { credentialKey } = await import(runtime.resolve('@deepseek-ai/dsh-credentials'))
export const name = 'dsh-plugin-tingyun'
export const inject = ['tools', 'credentials', 'authorization', 'webServer', 'connection']
const key = credentialKey(name, 'web')
class ControlError extends Error {}

function registerTool(ctx, gateway) {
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
      ],
    },
    from: { type: 'string', description: 'Exact run_id/item_ref from declaring Run' },
    time_context: { type: 'string', description: 'last_30m, last_60m or exact range' },
    action: { type: 'string', enum: ['investigate_trace', 'inspect_call_tree'] },
    limit: { type: 'integer' },
    item_preview: { type: 'integer', description: '1–20 items per artifact' },
    offset: { type: 'integer', description: 'run show, zero-based' },
    sort: { type: 'string', enum: ['default', 'total_time_desc', 'excl_time_desc', 'response_desc', 'error_rate_desc'] },
    page: { type: 'integer', minimum: 1, maximum: 20 },
    mode: { type: 'string', enum: ['actions', 'analysis'] },
    page_size: { type: 'integer', minimum: 1, maximum: 50 },
    trace_status: { type: 'string', enum: ['2'] },
    timeframe: { type: 'string', pattern: '^[0-9]{1,9}-[0-9]{1,9}$' },
    request_id: { type: 'string', pattern: '^[a-zA-Z0-9_-]{1,128}$' },
    action_type: { type: 'string', enum: ['TX', 'IF', 'BG'] },
    action_name: { type: 'string', maxLength: 256 },
    sort_field: { type: 'string', enum: ['timestamp', 'response'] },
    sort_direction: { type: 'string', enum: ['asc', 'desc', 'ASC', 'DESC'] },
    with_transitions: { type: 'boolean' },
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
      'Read one Tingyun command. Use discover then run show (run_id), item show / can (from). Collect with from and time_context. Only use available transitions. Source requires recipe and time_context. db-sql-list mode actions or analysis. process-chart chart cpu/memory/memory_ratio/disk_io/openfile/openfile_ratio/swap/num/page_fault. db-connection-pool chart list/database/pool. global-topo without from reads cross, with node reads vertical. FAILED differs from EMPTY. PARTIAL retains evidence.',
    // dsh accepts a subset of JSON Schema. Keep the extra bounds in execute.
    parameters: Object.fromEntries(Object.entries(parameters).map(([key, rule]) => {
      const { minimum, maximum, maxLength, pattern, ...schema } = rule
      return [key, schema]
    })),
    output: { schema: { type: 'json' }, render: (_, v) => [{ type: 'text', text: JSON.stringify(v) }] },
    async execute(args, exec) {
      exec.signal.throwIfAborted()
      if (Object.keys(args).some((k) => !Object.hasOwn(parameters, k))) throw Error('Unknown command field')
      for (const [key, value] of Object.entries(args)) {
        const rule = parameters[key]
        if (rule.type === 'integer' && (!Number.isInteger(value) || value < rule.minimum || value > rule.maximum))
          throw Error('Invalid integer')
        if (rule.type === 'string' && (typeof value !== 'string' || value.length > (rule.maxLength || 512) ||
            !value || /[\x00-\x1f\x7f]/.test(value) || (rule.pattern && !new RegExp(rule.pattern).test(value)) ||
            (rule.enum && !rule.enum.includes(value)))) throw Error('Invalid string')
      }
      if (args.timeframe) {
        const [low, high] = args.timeframe.split('-').map(Number)
        if (low >= high) throw Error('Invalid timeframe')
      }
      if (args.action_name && !/^[\p{L}\p{N}_./$()-]+$/u.test(args.action_name)) throw Error('Invalid action name')
      if (args.error_name && args.recipe !== 'error-traces' && !/^[\p{L}\p{N}_.$: ()/-]{1,256}$/u.test(args.error_name))
        throw Error('Invalid error name')
      if (Buffer.byteLength(JSON.stringify(args)) > 8192) throw Error('Request too large')
      if (!(await gateway.online())) throw Error('网关未就绪')
      const res = await fetch(gateway.url + '/v1/command', {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + gateway.key, 'Content-Type': 'application/json' },
        signal: exec.signal,
        redirect: 'error',
        body: JSON.stringify(args),
      })
      return res.json()
    },
  })
  ctx.tools.register(tool)
  return tool
}

function validate({ base, account, password }) {
  if (typeof base !== 'string' || !URL.canParse(base)) throw new ControlError('origin')
  const u = new URL(base)
  if (u.username || u.password || u.origin !== base.replace(/\/$/, '') || !/^https?:$/.test(u.protocol))
    throw new ControlError('origin')
  if (typeof account !== 'string' || typeof password !== 'string' || !account || !password)
    throw Error('Invalid settings')
  return { base: u.origin, account, password, token: '' }
}

async function prepareProviderSocket(sockPath) {
  let stat
  try {
    stat = await lstat(sockPath)
  } catch (err) {
    if (err?.code === 'ENOENT') return true
    throw err
  }
  if (!stat.isSocket()) throw Error('Unsafe provider socket path')
  const active = await new Promise((resolve) => {
    const probe = net.createConnection(sockPath)
    probe.setTimeout(1000)
    probe.once('connect', () => {
      probe.destroy()
      resolve(true)
    })
    probe.once('timeout', () => {
      probe.destroy()
      resolve(true)
    })
    probe.once('error', (err) => {
      resolve(err?.code !== 'ECONNREFUSED' && err?.code !== 'ENOENT')
    })
  })
  if (active) return false
  await unlink(sockPath).catch((err) => {
    if (err?.code !== 'ENOENT') throw err
  })
  return true
}

export async function startHost(ctx, { silentLogin, surfaceFactory, repo } = {}) {
  const paths = await runtimePaths(repo)
  const read = async () => (await ctx.credentials.readRecord(key))?.payload || {}
  const capture = new Capture(paths.repo, paths.python)
  let surface, summary
  async function configure(input) {
    const payload = validate(input)
    if (capture.active) throw Error()
    await surface?.close()
    surface = null
    capture.page = '/'
    await ctx.credentials.modifyRecord(key, async () => ({ kind: 'grant', payload }))
  }
  async function saveToken(base, token) {
    if (!token || token.length > 8192 || /[\r\n]/.test(token)) throw Error()
    await ctx.credentials.modifyRecord(key, async (record) => {
      if (record?.payload.base !== base) throw Error()
      return { kind: 'grant', payload: { ...record.payload, token } }
    })
  }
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
  // Private provider socket. The gateway never exposes these operations over HTTP.
  const server = net.createServer((socket) => {
    socket.on('error', () => {}).setTimeout(25000, () => socket.destroy())
    let data = ''
    socket.on('data', async (buf) => {
      data += buf.toString()
      if (data.length > 16) return socket.destroy()
      if (!data.includes('\n')) return
      socket.pause()
      try {
        const op = data.trim()
        if (!['current', 'refresh'].includes(op)) throw Error()
        const current = await read()
        if (op === 'refresh' && silentLogin) {
          const token = await silentLogin(current, AbortSignal.timeout(20000))
          if (token) await saveToken(current.base, token)
        }
        const { base, token, account } = await read()
        socket.end(JSON.stringify({ base, token, account }) + '\n')
      } catch {
        socket.end('{}\n')
      }
    })
  })
  let port = process.env.TY_PROVIDER_PORT
  if (port && !/^[1-9][0-9]{0,4}$/.test(port)) throw Error('Invalid provider port')
  let sockPath = join(home, port ? `provider-${port}.sock` : 'provider.sock')
  if (!(await prepareProviderSocket(sockPath))) {
    // Direct dsh launches and verified external gateways normally use provider.sock.
    // A second Web host must never unlink the first host's live endpoint.
    if (port || !ctx.webServer.port) throw Error('Provider socket already active')
    port = String(ctx.webServer.port)
    sockPath = join(home, `provider-${port}.sock`)
    if (!(await prepareProviderSocket(sockPath))) throw Error('Provider socket already active')
  }
  server.listen(sockPath)
  await once(server, 'listening')
  let gateway, tool, dispose
  async function close() {
    dispose?.()
    server.close()
    await Promise.all([gateway?.close(), surface?.close()])
  }
  try {
    await chmod(sockPath, 0o600)
    gateway = await startGateway(paths, port)
    tool = registerTool(ctx, gateway)
    const host = { read, saveToken, capture }
    async function control(input, parent) {
      if (input.op === 'configure') await configure(input)
      const record = await read()
      if (input.op === 'open' && record.base && !surface) {
        const open = surfaceFactory || (process.env.TY_MODE === 'managed' ? openManaged : openProxy)
        surface = await open(host, parent)
      }
      if (input.op === 'start') {
        await capture.start(input.slug, sensitive(record))
        summary = undefined
      }
      if (input.op === 'stop') summary = await capture.stop()
      if (input.op === 'fill') await surface.fill()
      let verified
      if (input.op === 'verify') {
        const result = await tool.execute({ command: 'status' }, { signal: AbortSignal.timeout(5000) })
        verified = result.status === 'SUCCESS' && result.auth === 'CONFIGURED'
      }
      return {
        verified,
        gateway: await gateway.online(),
        count: capture.active?.count || 0,
        summary,
        configured: !!record.base,
        ready: !!record.token,
        recording: !!capture.active,
        origin: surface?.origin,
        managed: !!surface && !surface.origin,
      }
    }
    dispose = ctx.webServer.register({
      kind: 'exact',
      path: '/__tingyun',
      async handler(req, res, peer) {
        res.setHeader('Cache-Control', 'no-store')
        res.setHeader('Content-Type', 'application/json')
        const parent = ctx.webServer.protocol + '//' + req.headers.host
        const authRejected =
          typeof ctx.connection?.requestRejection === 'function'
            ? Boolean(ctx.connection.requestRejection(req))
            : !peer
        if (
          authRejected ||
          !['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress) ||
          !/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(req.headers.host) ||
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
          const errors = new Map([
            ['fill', 'form'],
            ['start', 'slug'],
            ['stop', 'diff'],
            ['verify', 'gateway'],
            ['open', 'open'],
          ])
          res.writeHead(400)
          res.end(
            JSON.stringify({
              error: err instanceof ControlError ? err.message : errors.get(input?.op) || 'failed',
            }),
          )
        }
      },
    })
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
