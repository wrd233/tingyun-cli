import { createRequire } from 'node:module'
import { realpathSync } from 'node:fs'
import { readFile, mkdir, lstat, chmod, unlink } from 'node:fs/promises'
import { homedir } from 'node:os'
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
const home = process.env.TY_HOME || join(homedir(), '.ty-gateway')

function registerTool(ctx) {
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
    item_preview: { type: 'integer' },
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
  ctx.tools.register(
    defineTool({
      name: 'tingyun_read',
      description:
        'Read one Tingyun command. Use discover then run show (run_id), item show / can (from). Collect with from and time_context. Only use available transitions. Source requires recipe and time_context. FAILED differs from EMPTY. PARTIAL retains evidence.',
      parameters,
      output: { schema: { type: 'json' }, render: (_, v) => [{ type: 'text', text: JSON.stringify(v) }] },
      async execute(args, exec) {
        exec.signal.throwIfAborted()
        if (Object.keys(args).some((k) => !Object.hasOwn(parameters, k))) throw Error('Unknown command field')
        const token = (await readFile(join(home, 'gateway.key'), 'utf8')).trim()
        const host = process.env.TY_BIND || '127.0.0.1'
        const port = Number(process.env.TY_PORT || 18761)
        if (!net.isIPv4(host) || !/^[a-f0-9]{64}$/.test(token)) throw Error('Invalid local gateway')
        const res = await fetch(`http://${host}:${port}/v1/command`, {
          method: 'POST',
          headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
          signal: exec.signal,
          redirect: 'error',
          body: JSON.stringify(args),
        })
        return res.json()
      },
    }),
  )
}

function validate({ base, account, password }) {
  const u = new URL(base)
  if (
    u.username ||
    u.password ||
    u.origin !== base.replace(/\/$/, '') ||
    !/^https?:$/.test(u.protocol) ||
    typeof account !== 'string' ||
    typeof password !== 'string' ||
    !account ||
    !password
  )
    throw Error('Invalid settings')
  return { base: u.origin, account, password, token: '' }
}

async function prepareProviderSocket(sockPath) {
  let stat
  try {
    stat = await lstat(sockPath)
  } catch (err) {
    if (err?.code === 'ENOENT') return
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
  if (active) throw Error('Provider socket already active')
  await unlink(sockPath).catch((err) => {
    if (err?.code !== 'ENOENT') throw err
  })
}

export async function startHost(
  ctx,
  { silentLogin, surfaceFactory, repo = process.env.TY_REPO || process.cwd() } = {},
) {
  await mkdir(home, { recursive: true, mode: 0o700 })
  const info = await lstat(home)
  if (!info.isDirectory() || info.uid !== process.getuid() || info.mode & 0o077)
    throw Error('Private TY_HOME required')
  const read = async () => (await ctx.credentials.readRecord(key))?.payload || {}
  const capture = new Capture(repo)
  let surface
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
  registerTool(ctx)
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
  const sockPath = join(home, 'provider.sock')
  await prepareProviderSocket(sockPath)
  server.listen(sockPath)
  await once(server, 'listening')
  await chmod(sockPath, 0o600)
  const host = { read, saveToken, capture }
  async function control(input, parent) {
    if (input.op === 'configure') await configure(input)
    const record = await read()
    if (input.op === 'open' && record.base && !surface) {
      const open = surfaceFactory || (process.env.TY_MODE === 'managed' ? openManaged : openProxy)
      surface = await open(host, parent)
    }
    if (input.op === 'start') await capture.start(input.slug, sensitive(record))
    if (input.op === 'stop') await capture.stop()
    if (input.op === 'fill') await surface.fill()
    return {
      configured: !!record.base,
      ready: !!record.token,
      recording: !!capture.active,
      origin: surface?.origin,
      managed: !!surface && !surface.origin,
    }
  }
  const dispose = ctx.webServer.register({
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
      try {
        res.end(JSON.stringify(await control(JSON.parse((await readBody(req, 16384)).toString()), parent)))
      } catch {
        res.writeHead(400)
        res.end('{}')
      }
    },
  })
  return {
    control,
    async close() {
      dispose()
      server.close()
      await unlink(sockPath).catch(() => {})
      await surface?.close()
    },
  }
}

export async function apply(ctx) {
  const host = await startHost(ctx)
  ctx.effect(() => () => host.close(), 'tingyun.dispose')
}
