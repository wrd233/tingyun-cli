// Generate a DSH Plugin Market format-1 index (index.json + icons/) for
// dsh-plugin-tingyun. Supports git release commits and npm registries, and
// preserves historical versions when given an existing index.json.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const pluginDir = resolve(import.meta.dirname, '..')
const SEMVER = /^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*)?(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?$/
const COMMIT = /^[0-9a-f]{40}$/

function readJson(file) {
  return JSON.parse(readFileSync(file, 'utf8'))
}

function compareSemverDesc(a, b) {
  const parse = (v) => {
    const [core, pre] = v.split('+', 1)[0].split('-', 2)
    return { nums: core.split('.').map(Number), pre: pre ? pre.split('.') : null }
  }
  const pa = parse(a), pb = parse(b)
  for (let i = 0; i < 3; i++) if (pa.nums[i] !== pb.nums[i]) return pb.nums[i] - pa.nums[i]
  if (!pa.pre && !pb.pre) return 0
  if (!pa.pre) return -1
  if (!pb.pre) return 1
  for (let i = 0; i < Math.max(pa.pre.length, pb.pre.length); i++) {
    const x = pa.pre[i], y = pb.pre[i]
    if (x === undefined) return 1
    if (y === undefined) return -1
    const nx = /^\d+$/.test(x) ? Number(x) : null
    const ny = /^\d+$/.test(y) ? Number(y) : null
    if (nx !== null && ny !== null) { if (nx !== ny) return ny - nx }
    else if (nx !== null) return 1
    else if (ny !== null) return -1
    else if (x !== y) return y.localeCompare(x)
  }
  return 0
}

function normalizeRepoUrl(raw) {
  const url = (typeof raw === 'string' ? raw : raw?.url || '').replace(/^git\+/, '').replace(/\.git$/, '')
  if (!/^https:\/\/[^/]+\/[^/]+/.test(url)) throw Error('Invalid repository URL: ' + raw)
  return url
}

export function buildMarketIndex({
  sourceType = 'git',
  repoUrl,
  commit,
  subpath,
  registry,
  version,
  publishTimestamp = Math.floor(Date.now() / 1000),
  inlineIcon = false,
  existingIndex,
  title = { en: 'Tingyun APM DSH Plugins', zh: '听云 APM 插件源' },
  description = {
    en: 'Official plugin index for Tingyun APM read-only observability bundles.',
    zh: '听云 APM 只读可观测性组合包的自定义插件索引。',
  },
} = {}) {
  const pkg = readJson(join(pluginDir, 'package.json'))
  const en = readJson(join(pluginDir, 'locale', 'en.json'))
  const zh = readJson(join(pluginDir, 'locale', 'zh.json'))
  const iconBytes = readFileSync(join(pluginDir, 'icon.svg'))

  const targetVersion = version || pkg.version
  if (!SEMVER.test(targetVersion)) throw Error('Invalid SemVer version: ' + targetVersion)
  if (!Number.isInteger(publishTimestamp) || publishTimestamp < 0) throw Error('Invalid publishTimestamp')

  const repoHref = normalizeRepoUrl(repoUrl || pkg.repository)
  let source
  if (sourceType === 'git') {
    if (!COMMIT.test(commit || '')) throw Error('Git source requires a 40-char lowercase commit SHA')
    source = { type: 'git', url: repoHref, commit, ...(subpath ? { path: subpath } : {}) }
  } else if (sourceType === 'npm') {
    source = { type: 'npm', ...(registry ? { registry } : {}) }
  } else {
    throw Error('Unsupported sourceType: ' + sourceType)
  }

  const entry = {
    version: targetVersion,
    publishTimestamp,
    source,
    ...(pkg.engines?.dsh ? { engines: { dsh: pkg.engines.dsh } } : {}),
  }

  const previousVersions = existingIndex?.plugins?.find((p) => p.name === pkg.name)?.versions || []
  const merged = new Map()
  for (const item of previousVersions) if (item?.version) merged.set(item.version, item)
  merged.set(targetVersion, entry)
  const versions = [...merged.values()].sort((a, b) => compareSemverDesc(a.version, b.version))

  const iconField = inlineIcon
    ? 'data:image/svg+xml;base64,' + iconBytes.toString('base64')
    : 'icons/' + pkg.name + '.svg'

  const pluginEntry = {
    name: pkg.name,
    title: { en: en.meta.title, zh: zh.meta.title },
    description: { en: en.meta.description, zh: zh.meta.description },
    icon: iconField,
    author: typeof pkg.author === 'string' ? pkg.author : pkg.author?.name || 'wrd233',
    ...(pkg.homepage ? { homepage: pkg.homepage } : {}),
    repository: {
      url: repoHref,
      ...(sourceType === 'git' && !subpath ? {} : pkg.repository?.directory ? { directory: pkg.repository.directory } : {}),
    },
    metadata: {
      category: 'observability',
      keywords: ['tingyun', 'apm', 'observability', 'trace', 'metrics', '听云', '监控'],
      labels: ['read-only', 'cross-platform', 'self-contained'],
    },
    versions,
  }

  const otherPlugins = (existingIndex?.plugins || []).filter((p) => p.name !== pkg.name)
  const index = {
    format: 1,
    title,
    description,
    metadata: {
      categories: {
        observability: { title: { en: 'Observability & APM', zh: '可观测性与 APM' } },
      },
      labels: {
        'read-only': { title: { en: 'Read-only', zh: '只读安全' } },
        'cross-platform': { title: { en: 'Win / macOS / Linux', zh: '全平台兼容' } },
        'self-contained': { title: { en: 'Self-contained', zh: '单包自包含' } },
      },
    },
    plugins: [pluginEntry, ...otherPlugins],
  }

  return { index, iconBytes, iconName: pkg.name + '.svg' }
}

export function writeMarketSite(outDir, options) {
  const existingPath = options.existingPath || join(outDir, 'index.json')
  const existingIndex = options.existingIndex ?? (existsSync(existingPath) ? readJson(existingPath) : undefined)
  const { index, iconBytes, iconName } = buildMarketIndex({ ...options, existingIndex })
  const target = resolve(outDir)
  mkdirSync(target, { recursive: true })
  const indexPath = join(target, 'index.json')
  writeFileSync(indexPath, JSON.stringify(index, null, 2) + '\n', 'utf8')
  let iconPath
  if (!options.inlineIcon) {
    iconPath = join(target, 'icons', iconName)
    mkdirSync(dirname(iconPath), { recursive: true })
    writeFileSync(iconPath, iconBytes)
  }
  return { indexPath, iconPath, versions: index.plugins[0].versions.length }
}

function parseCli(argv) {
  const opts = {}
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    const next = () => {
      if (i + 1 >= argv.length) throw Error('Missing value for ' + arg)
      return argv[++i]
    }
    if (arg === '--out') opts.out = next()
    else if (arg === '--source') opts.sourceType = next()
    else if (arg === '--repo-url') opts.repoUrl = next()
    else if (arg === '--commit') opts.commit = next()
    else if (arg === '--path') opts.subpath = next()
    else if (arg === '--registry') opts.registry = next()
    else if (arg === '--version') opts.version = next()
    else if (arg === '--timestamp') opts.publishTimestamp = Number(next())
    else if (arg === '--existing') opts.existingPath = next()
    else if (arg === '--inline-icon') opts.inlineIcon = true
    else throw Error('Unknown argument: ' + arg)
  }
  if (!opts.out) throw Error('Usage: market-index.mjs --out <dir> --source git|npm [--commit <sha>] [--registry <url>] [--existing <index.json>] [--inline-icon]')
  return opts
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    const opts = parseCli(process.argv.slice(2))
    console.log(JSON.stringify(writeMarketSite(opts.out, opts)))
  } catch (err) {
    console.error(err.message)
    process.exitCode = 1
  }
}
