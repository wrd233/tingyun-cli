import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync,
  rmSync, unlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { gunzipSync } from 'node:zlib'
import { buildChildEnv, resolveCommand } from '../platform.js'
import { skillFiles } from '../skills.js'
import { build } from './build.mjs'

const plugin = resolve(import.meta.dirname, '..')
const repo = resolve(plugin, '../..')
const protocol = ['endpoint-contracts.yaml', 'workflows.yaml', 'gaps-and-conflicts.md', 'tingyun-capability-protocol.md']
const required = [
  'prompt.js',
  'skills.js',
  ...skillFiles,
  'icon.svg',
  'locale/en.json',
  'locale/zh.json',
  'docs/DETAIL.md',
  'docs/DETAIL.zh.md',
  'backend/src/tingyun_cli/gateway.py',
  'backend/schemas/investigation-manifest.schema.json',
  'backend/research/protocol/endpoint-contracts.yaml',
]
const runtimeFiles = [
  'index.js',
  'runtime.js',
  'platform.js',
  'client.js',
  'proxy.js',
  'capture.js',
  'managed.js',
  'prompt.js',
  'skills.js',
  ...skillFiles,
  'cordis.patch.yml',
  'icon.svg',
  'locale/en.json',
  'locale/zh.json',
  'docs/DETAIL.md',
  'docs/DETAIL.zh.md',
]

function sha(bytes) { return createHash('sha256').update(bytes).digest('hex') }

function ordinary(root, name) {
  let path = root
  for (const segment of name.split('/')) {
    path = join(path, segment)
    if (lstatSync(path).isSymbolicLink()) throw Error('拒绝打包符号链接：' + name)
  }
  if (!lstatSync(path).isFile()) throw Error('打包输入不是普通文件：' + name)
  return readFileSync(path)
}

export function packageFiles() {
  const files = new Map()
  for (const file of ['package.json', ...runtimeFiles]) files.set(file, ordinary(plugin, file))
  // All regular production Python modules, named schemas, and the canonical
  // protocol inputs. This deliberately does not copy the repository wholesale.
  function visit(relative) {
    const root = join(repo, relative)
    if (!lstatSync(root).isDirectory() || lstatSync(root).isSymbolicLink()) throw Error('Unsafe backend input')
    for (const entry of readdirSync(root, { withFileTypes: true })) {
      if (entry.name.startsWith('.') || ['tests', 'test', '__pycache__', 'fixtures'].includes(entry.name)) continue
      const source = relative + '/' + entry.name
      if (entry.isDirectory()) visit(source)
      else if (/^[a-zA-Z0-9_-]+\.py$/.test(entry.name) && !/^test_/.test(entry.name)) {
        files.set('backend/' + source, ordinary(repo, source))
      }
    }
  }
  visit('src/tingyun_cli')
  for (const name of readdirSync(join(repo, 'schemas')).sort()) {
    if (/^[a-z0-9_-]+\.schema\.json$/.test(name)) {
      const source = 'schemas/' + name
      files.set('backend/' + source, ordinary(repo, source))
    }
  }
  for (const name of protocol) {
    const source = 'research/protocol/' + name
    files.set('backend/' + source, ordinary(repo, source))
  }
  for (const name of required) if (!files.has(name)) throw Error('缺少打包依赖：' + name)
  return files
}

// Check the actual compressed tarball, not npm's pre-publish listing. npm's
// short package paths use ordinary ustar headers; unexpected metadata, links,
// entries outside the manifest, duplicates, and corrupt headers all fail.
export function verifyArchive(archive, expected = packageFiles()) {
  const bytes = gunzipSync(readFileSync(archive), { maxOutputLength: 64 * 1024 * 1024 })
  const seen = new Set()
  const string = (header, start, end) => header.subarray(start, end).toString('utf8').split('\0')[0]
  const octal = value => {
    const normalized = value.trim()
    if (!/^[0-7]+$/.test(normalized)) throw Error('Invalid tar integer')
    return parseInt(normalized, 8)
  }
  let offset = 0
  for (; offset + 512 <= bytes.length; ) {
    const header = bytes.subarray(offset, offset + 512)
    if (header.every(value => value === 0)) break
    const size = octal(string(header, 124, 136))
    const checksum = octal(string(header, 148, 156))
    if (header.reduce((total, byte, i) => total + (i >= 148 && i < 156 ? 32 : byte), 0) !== checksum)
      throw Error('Invalid tar checksum')
    const prefix = string(header, 345, 500)
    const path = (prefix ? prefix + '/' : '') + string(header, 0, 100)
    if (!path.startsWith('package/') || ![0, 48].includes(header[156]) || !Number.isSafeInteger(size))
      throw Error('Unexpected tar entry')
    const name = path.slice('package/'.length)
    const content = bytes.subarray(offset + 512, offset + 512 + size)
    if (seen.has(name) || !expected.has(name) || content.length !== size || !content.equals(expected.get(name)))
      throw Error('Unexpected or altered package member: ' + name)
    seen.add(name)
    offset += 512 + Math.ceil(size / 512) * 512
  }
  if (offset + 1024 > bytes.length || !bytes.subarray(offset).every(value => value === 0) ||
      seen.size !== expected.size) throw Error('Incomplete or unexpected package members')
  for (const name of required) if (!seen.has(name)) throw Error('Missing required member: ' + name)
  return { files: seen.size, sha256: sha(readFileSync(archive)), bytes: lstatSync(archive).size }
}

export function packageMatches(target, expected = packageFiles()) {
  try {
    if (![...expected].every(([name, bytes]) => ordinary(target, name).equals(bytes))) return false
    function verifyTree(root) {
      for (const entry of readdirSync(join(target, root), { withFileTypes: true })) {
        const name = root + '/' + entry.name
        if (entry.isDirectory()) {
          if (!verifyTree(name)) return false
        } else if (!entry.isFile() || !expected.has(name)) return false
      }
      return true
    }
    return ['backend', 'locale', 'docs', 'skills'].every(root => verifyTree(root))
  } catch { return false }
}

// Stage a clean self-contained directory tree suitable for a Git distribution
// branch (plugin-dist) or direct inspection. Strips dev-only lifecycle scripts
// so `pnpm add git+...#<commit>` installs cleanly without running prepack.
export function stageDistTree(destination, { stripDevScripts = true } = {}) {
  build()
  const expected = packageFiles()
  const out = resolve(destination)
  rmSync(out, { recursive: true, force: true })
  mkdirSync(out, { recursive: true })
  let count = 0
  for (const [name, rawBytes] of expected) {
    let bytes = rawBytes
    if (stripDevScripts && name === 'package.json') {
      const pkg = JSON.parse(rawBytes.toString('utf8'))
      delete pkg.scripts
      bytes = Buffer.from(JSON.stringify(pkg, null, 2) + '\n', 'utf8')
    }
    const target = join(out, name)
    mkdirSync(dirname(target), { recursive: true })
    writeFileSync(target, bytes, { flag: 'wx' })
    count++
  }
  return { path: out, files: count }
}

export function packPlugin(destination = plugin) {
  build()
  const expected = packageFiles()
  const metadata = JSON.parse(expected.get('package.json').toString('utf8'))
  if (metadata.name !== 'dsh-plugin-tingyun' || !/^[0-9]+\.[0-9]+\.[0-9]+(?:-[\w.]+)?$/.test(metadata.version))
    throw Error('Invalid package metadata')
  const archiveName = metadata.name + '-' + metadata.version + '.tgz'
  const temp = mkdtempSync(join(tmpdir(), 'ty-pack-'))
  let pending
  try {
    const stage = join(temp, 'package')
    for (const [name, bytes] of expected) {
      const path = join(stage, name)
      mkdirSync(dirname(path), { recursive: true })
      writeFileSync(path, bytes, { flag: 'wx' })
    }
    const npm = resolveCommand('npm', ['pack', '--offline', '--ignore-scripts', '--json', '--pack-destination', temp])
    try {
      execFileSync(npm.command, npm.args, { ...npm.options, cwd: stage,
        env: buildChildEnv(process.env, { npm_config_offline: 'true', npm_config_update_notifier: 'false' }), stdio: 'pipe' })
    } catch { throw Error('npm 离线打包失败') }
    const archive = join(temp, archiveName)
    const summary = verifyArchive(archive, expected)
    const output = resolve(destination, archiveName)
    pending = output + '.' + randomUUID() + '.tmp'
    mkdirSync(dirname(output), { recursive: true })
    writeFileSync(pending, readFileSync(archive), { flag: 'wx' })
    renameSync(pending, output)
    pending = undefined
    // Retire only older package artifacts in this output directory, after
    // the new archive has been fully validated and atomically published.
    for (const entry of readdirSync(dirname(output), { withFileTypes: true })) {
      if (entry.name !== archiveName && entry.isFile() &&
          /^dsh-plugin-tingyun-\d+\.\d+\.\d+(?:-[\w.]+)?\.tgz$/.test(entry.name)) {
        const previous = join(dirname(output), entry.name)
        if (lstatSync(previous).isFile()) unlinkSync(previous)
      }
    }
    return { path: output, ...summary }
  } finally {
    if (pending) rmSync(pending, { force: true })
    rmSync(temp, { recursive: true, force: true })
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    // A bare npm pack from the checkout would omit backend files. Keep
    // that command from yielding a deceptively successful incomplete .tgz.
    if (process.argv[2] === '--require-staging') throw Error('请使用 npm run pack（或仓库 npm run plugin:pack）')
    if (process.argv[2] === '--dist') {
      if (!process.argv[3] || process.argv.length > 4) throw Error('pack.mjs --dist <输出目录>')
      console.log(JSON.stringify(stageDistTree(process.argv[3])))
    } else {
      if (process.argv.length > 3) throw Error('pack.mjs [输出目录]')
      const result = packPlugin(process.argv[2])
      console.log(JSON.stringify(result))
    }
  } catch (err) {
    console.error(err.message)
    process.exitCode = 1
  }
}
