// Platform boundary for the plugin and its standalone launchers. No shell is
// involved for Python, native programs, or ordinary npm/dsh shims.
import { execFile } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { accessSync, closeSync, constants, openSync, readSync, readFileSync, realpathSync, statSync } from 'node:fs'
import { lstat, mkdtemp, open, readFile, rename, rm, unlink } from 'node:fs/promises'
import { homedir, tmpdir } from 'node:os'
import { basename, delimiter, dirname, extname, isAbsolute, join, parse, resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { promisify } from 'node:util'

export const isWindows = process.platform === 'win32'
const exec = promisify(execFile)
const commonEnv = ['PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL']
const winEnv = ['SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'USERPROFILE', 'HOMEDRIVE',
  'HOMEPATH', 'LOCALAPPDATA', 'APPDATA', 'PATHEXT', 'SYSTEMDRIVE']
const forbidden = new Set(['TINGYUN_AUTHORIZATION', 'TINGYUN_BASE_URL'])

// extra is for the caller's explicit child settings (e.g. PYTHONPATH), not
// for passing process.env a second time. The credential denylist applies to both.
export function buildChildEnv(baseEnv = process.env, extra = {}, platform = process.platform) {
  const windows = platform === 'win32'
  const allow = new Set(windows ? [...commonEnv, ...winEnv] : commonEnv)
  const env = Object.create(null)
  const spelling = new Map()
  function put(key, value) {
    const upper = key.toUpperCase()
    if (value == null || forbidden.has(upper) || upper === 'PYTHONUTF8') return
    if (windows && spelling.has(upper)) delete env[spelling.get(upper)]
    if (windows) spelling.set(upper, key)
    env[key] = String(value)
  }
  for (const [key, value] of Object.entries(baseEnv))
    if (allow.has(windows ? key.toUpperCase() : key)) put(key, value)
  for (const [key, value] of Object.entries(extra)) put(key, value)
  env.PYTHONUTF8 = '1'
  return env
}

function winTool(...parts) {
  return join(process.env.SystemRoot || process.env.WINDIR || 'C:\\Windows', 'System32', ...parts)
}

function runPrivate(command, args, extra, timeout = 5000) {
  return exec(command, args, {
    encoding: 'utf8', windowsHide: true, timeout, killSignal: 'SIGKILL', maxBuffer: 32 * 1024,
    cwd: import.meta.dirname, env: buildChildEnv(process.env, extra),
  })
}

// The POSIX policy is owner-only; never follow a link or change the mode of a
// custom, already-existing shared TY_HOME. fchmod pins the inode being fixed.
export async function securePath(targetPath, {
  directory = false, strictCustom = false, defaultHome = join(homedir(), '.ty-gateway'), created = false, verifyOnly = false,
} = {}) {
  const target = resolve(targetPath)
  const info = await lstat(target)
  if (info.isSymbolicLink() || !(directory ? info.isDirectory() : info.isFile() && info.nlink === 1))
    throw Error('Unsafe gateway path')
  const custom = directory && strictCustom && target !== resolve(defaultHome)
  if (isWindows) {
    await secureWindowsPath(target, info, directory, custom, created, verifyOnly)
    return
  }
  if (typeof process.getuid !== 'function' || info.uid !== process.getuid()) throw Error('Unsafe gateway path')
  const mode = directory ? 0o700 : 0o600
  if ((info.mode & 0o7777) === mode) return
  if (verifyOnly) throw Error('Unsafe gateway path permissions')
  if (custom) throw Error('TY_HOME must be a private directory (0700)')
  const fd = await open(target, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK |
    (directory ? constants.O_DIRECTORY : 0))
  try {
    const actual = await fd.stat()
    if (actual.dev !== info.dev || actual.ino !== info.ino || actual.uid !== info.uid ||
      !(directory ? actual.isDirectory() : actual.isFile() && actual.nlink === 1))
      throw Error('Unsafe gateway path')
    await fd.chmod(mode)
  } finally {
    await fd.close()
  }
}

// Use well-known SID strings rather than localized names. /grant:r alone
// does NOT remove explicit grants for other principals: verify the resulting
// DACL, even when icacls succeeded. Keep no ACL or secret content in logs.
let cachedSid
async function currentSid() {
  if (cachedSid) return cachedSid
  try {
    const { stdout } = await runPrivate(winTool('whoami.exe'), ['/user', '/fo', 'csv', '/nh'])
    cachedSid = stdout.match(/"(S-\d+(?:-\d+)+)"/i)?.[1]
  } catch { /* A sandbox may block whoami but still allow a read-only ACL check below. */ }
  return cachedSid
}

const psCheck = [
  "$ErrorActionPreference='Stop'",
  '$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value',
  "if(([IO.File]::GetAttributes($env:TY_ACL_TARGET) -band [IO.FileAttributes]::ReparsePoint) -ne 0){'unsafe';exit}",
  '$acl=Get-Acl -LiteralPath $env:TY_ACL_TARGET',
  "$trusted=@($sid,'S-1-5-18','S-1-5-32-544')",
  "if($trusted -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value){'unsafe';exit}",
  '$mine=$false',
  'foreach($r in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){',
  "if($r.AccessControlType -ne 'Allow'){continue}",
  "if($trusted -notcontains $r.IdentityReference.Value){'unsafe';exit}",
  "if($r.IdentityReference.Value -eq $sid -and ([int]$r.FileSystemRights -band 2032127) -eq 2032127 -and",
  "([int]$r.PropagationFlags -band 2) -eq 0 -and ($env:TY_ACL_DIR -ne '1' -or ([int]$r.InheritanceFlags -band 3) -eq 3)){$mine=$true}",
  '}', "if($mine){'private'}else{'unsafe'}",
].join('\n')

const psBatchCheck = [
  "$ErrorActionPreference='Stop'",
  '$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value',
  "$trusted=@($sid,'S-1-5-18','S-1-5-32-544')",
  '$items=ConvertFrom-Json $env:TY_ACL_BATCH',
  'for($i=0;$i -lt $items.Count;$i++){',
  '$t=$items[$i].path;$d=[bool]$items[$i].dir;$ok=$false',
  'try{',
  'if(([IO.File]::GetAttributes($t) -band [IO.FileAttributes]::ReparsePoint) -eq 0){',
  '$acl=Get-Acl -LiteralPath $t',
  'if($trusted -contains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value){',
  '$mine=$false;$bad=$false',
  'foreach($r in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){',
  "if($r.AccessControlType -ne 'Allow'){continue}",
  'if($trusted -notcontains $r.IdentityReference.Value){$bad=$true;break}',
  'if($r.IdentityReference.Value -eq $sid -and ([int]$r.FileSystemRights -band 2032127) -eq 2032127 -and',
  '([int]$r.PropagationFlags -band 2) -eq 0 -and (-not $d -or ([int]$r.InheritanceFlags -band 3) -eq 3)){$mine=$true}',
  '}',
  'if(-not $bad -and $mine){$ok=$true}',
  '}',
  '}',
  '}catch{$ok=$false}',
  "Write-Output ($i.ToString()+':'+$(if($ok){'private'}else{'unsafe'}))",
  '}',
].join('\n')

// Batch read-only verification for multiple existing paths within a single
// security phase (never across writes or renames). Avoids spawning one
// PowerShell process per path on Windows cold start while keeping identical
// owner, DACL, reparse-point, and inode-stability guarantees.
export async function securePathsBatch(entries) {
  const results = entries.map(() => false)
  if (!entries.length) return results
  if (!isWindows) {
    for (let i = 0; i < entries.length; i++) {
      try {
        await securePath(entries[i].path, { directory: Boolean(entries[i].directory), verifyOnly: true })
        results[i] = true
      } catch {
        results[i] = false
      }
    }
    return results
  }
  const staged = []
  for (let i = 0; i < entries.length; i++) {
    const target = resolve(entries[i].path)
    const directory = Boolean(entries[i].directory)
    try {
      const info = await lstat(target)
      if (info.isSymbolicLink() || !(directory ? info.isDirectory() : info.isFile() && info.nlink === 1)) continue
      staged.push({ index: i, target, directory, info })
    } catch { /* missing or inaccessible */ }
  }
  if (!staged.length) return results
  let batchOutcomes = null
  try {
    const payload = JSON.stringify(staged.map(({ target, directory }) => ({ path: target, dir: directory })))
    const { stdout } = await runPrivate(
      winTool('WindowsPowerShell', 'v1.0', 'powershell.exe'),
      ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', psBatchCheck],
      { TY_ACL_BATCH: payload },
    )
    const parsed = new Map()
    for (const line of stdout.split(/\r?\n/)) {
      const match = /^(\d+):(private|unsafe)$/.exec(line.trim())
      if (match) parsed.set(Number(match[1]), match[2] === 'private')
    }
    if (parsed.size === staged.length) batchOutcomes = parsed
  } catch { /* Constrained PowerShell: fall back to independent per-path verification below. */ }

  const sid = batchOutcomes ? undefined : await currentSid()
  for (let i = 0; i < staged.length; i++) {
    const item = staged[i]
    const safe = batchOutcomes ? batchOutcomes.get(i) === true : await windowsPrivate(item.target, item.directory, sid)
    if (!safe) continue
    try {
      const after = await lstat(item.target)
      if (
        !after.isSymbolicLink() &&
        after.dev === item.info.dev &&
        after.ino === item.info.ino &&
        (item.directory ? after.isDirectory() : after.isFile() && after.nlink === 1)
      ) {
        results[item.index] = true
      }
    } catch { /* vanished or replaced */ }
  }
  return results
}
async function windowsPrivate(target, directory, sid) {
  try {
    const { stdout } = await runPrivate(winTool('WindowsPowerShell', 'v1.0', 'powershell.exe'),
      ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', psCheck],
      { TY_ACL_TARGET: target, TY_ACL_DIR: directory ? '1' : '0' })
    if (stdout.trim() === 'private') return true
    if (stdout.trim() === 'unsafe') return false
  } catch { /* Constrained PowerShell: verify machine-readable DACL with icacls instead. */ }
  if (!sid) return false
  let temp
  try {
    temp = await mkdtemp(join(tmpdir(), 'tingyun-acl-'))
    // icacls /save contains the DACL but *not* the owner. Independently
    // read the metadata with the installed, isolated Python + Windows SDK.
    // An unverifiable owner must never be accepted on a shared machine.
    const verifyOwner = [
      'import ctypes as c, os',
      'p=os.environ["TY_ACL_TARGET"]; k=c.windll.kernel32; a=c.windll.advapi32',
      'f=k.GetFileAttributesW(c.c_wchar_p(p)); assert f != -1 and not f & 0x400',
      'sd=c.c_void_p(); owner=c.c_void_p(); text=c.c_wchar_p()',
      'assert a.GetNamedSecurityInfoW(c.c_wchar_p(p),1,1,c.byref(owner),None,None,None,c.byref(sd))==0',
      'try:',
      ' assert a.ConvertSidToStringSidW(owner,c.byref(text))',
      ' try: print("private" if text.value in (os.environ["TY_ACL_SID"],"S-1-5-18","S-1-5-32-544") else "unsafe")',
      ' finally: k.LocalFree(c.cast(text,c.c_void_p))',
      'finally: k.LocalFree(sd)',
    ].join('\n')
    const python = await findPython()
    const owner = await runPrivate(python, ['-I', '-S', '-c', verifyOwner], { TY_ACL_TARGET: target, TY_ACL_SID: sid })
    if (owner.stdout.trim() !== 'private') return false
    const output = join(temp, 'acl.txt')
    await runPrivate(winTool('icacls.exe'), [target, '/save', output, '/l', '/q'])
    const bytes = await readFile(output)
    const acl = bytes.toString(bytes.includes(0) ? 'utf16le' : 'utf8').split(/\r?\n/).find(s => s.startsWith('D:'))
    if (!acl || !/^D:[A-Z]*(?:\([^()]+\))+$/.test(acl)) return false
    const rules = [...acl.matchAll(/\(([^()]+)\)/g)].map(m => m[1].split(';'))
    const trusted = new Set([sid, 'BA', 'SY', 'S-1-5-18', 'S-1-5-32-544'])
    return rules.every(([type,,,,, principal]) => type === 'D' || (type === 'A' && trusted.has(principal))) &&
      rules.some(([type, flags, rights,,, principal]) => type === 'A' && principal === sid &&
        /^(FA|0x1f01ff)$/i.test(rights) && !flags.includes('IO') &&
        (!directory || (flags.includes('OI') && flags.includes('CI'))))
  } catch {
    return false
  } finally {
    if (temp) await rm(temp, { recursive: true, force: true })
  }
}

async function secureWindowsPath(target, info, directory, custom, created, verifyOnly) {
  const key = target.toLowerCase()
  const sid = await currentSid()
  const safe = await windowsPrivate(target, directory, sid)
  // Don't apply an inherited-permission change to an OS/profile/temp root.
  const roots = [parse(target).root, homedir(), tmpdir(), process.env.SystemRoot, process.env.WINDIR]
    .filter(Boolean).map(p => resolve(p).toLowerCase())
  const protectedPath = directory && roots.some(p => p === key || p.startsWith(key + '\\'))
  if (verifyOnly || (custom && !created && !safe) || protectedPath) {
    if (!safe) throw Error('TY_HOME must be a dedicated private directory (Windows ACL)')
  } else if ((created || !safe) && sid) {
    try {
      await runPrivate(winTool('icacls.exe'), [target, '/inheritance:r', '/grant:r',
        '*' + sid + ':' + (directory ? '(OI)(CI)F' : 'F'), '/l', '/q'])
    } catch {
      // Restricted process: an independently verified private ACL is sufficient.
    }
    if (!(await windowsPrivate(target, directory, sid))) throw Error('Unsafe gateway path (Windows ACL)')
  } else if (!safe) {
    throw Error('Cannot verify private gateway permissions (Windows ACL)')
  }
  const after = await lstat(target)
  if (after.isSymbolicLink() || after.dev !== info.dev || after.ino !== info.ino ||
    !(directory ? after.isDirectory() : after.isFile() && after.nlink === 1)) throw Error('Unsafe gateway path')
}

// Publish only a complete new file and never unlink the prior destination
// to work around a Windows sharing violation. On failed exclusive creation,
// cleanup must not remove another writer's temporary file.
export async function atomicWritePrivate(targetPath, content) {
  const parent = dirname(resolve(targetPath))
  await securePath(parent, { directory: true, strictCustom: true })
  try { await securePath(targetPath) } catch (err) { if (err.code !== 'ENOENT') throw err }
  const temp = join(parent, '.' + basename(targetPath) + '.' + randomUUID() + '.tmp')
  const fd = await open(temp, 'wx', 0o600)
  try {
    try {
      await fd.writeFile(content)
      await fd.sync()
    } finally {
      await fd.close()
    }
    for (let retry = 0; ; retry++) {
      try { await rename(temp, targetPath); return } catch (err) {
        if (!isWindows || !['EPERM', 'EBUSY'].includes(err.code) || retry === 5) throw err
        await delay(12 * 2 ** retry)
      }
    }
  } finally {
    await unlink(temp).catch(err => { if (err.code !== 'ENOENT') throw err })
  }
}

function runnable(file) {
  try {
    if (!statSync(file).isFile()) return false
    accessSync(file, isWindows ? constants.F_OK : constants.X_OK)
    return true
  } catch { return false }
}

function* candidatesOnPath(cmd) {
  if (typeof cmd !== 'string' || !cmd || cmd.includes('\0')) return
  const explicit = isAbsolute(cmd) || cmd.includes('/') || (isWindows && cmd.includes('\\'))
  const pathDirs = (process.env.PATH || process.env.Path || '').split(delimiter)
    .map(p => isWindows ? p.replace(/^"(.*)"$/, '$1') : p).filter(isAbsolute)
  const paths = explicit ? [resolve(cmd)] : pathDirs.map(p => join(p, cmd))
  const extensions = isWindows && !extname(cmd)
    ? (process.env.PATHEXT || '.COM;.EXE;.BAT;.CMD').split(';').filter(ext => /^\.(com|exe|bat|cmd)$/i.test(ext))
    : ['']
  for (const p of paths)
    for (const ext of extensions)
      if (runnable(p + ext)) yield p + ext
}

const pythonProbe = 'import sys; assert sys.version_info >= (3, 9); print(sys.executable)'
export async function findPython({ explicit = process.env.TY_PYTHON, configured } = {}) {
  const visited = new Set()
  const candidates = [explicit, configured, ...(isWindows ? ['py'] : []), 'python3', 'python']
  for (const cmd of candidates) for (const file of candidatesOnPath(cmd)) {
    if (visited.has(file) || (isWindows &&
      (/\\Microsoft\\WindowsApps\\python(?:3)?\.exe$/i.test(file) || /\.(bat|cmd)$/i.test(file)))) continue
    visited.add(file)
    try {
      const launcher = isWindows && /^py(?:\.exe)?$/i.test(basename(file))
      const probe = async (p, prefix = []) =>
        (await runPrivate(p, [...prefix, '-c', pythonProbe], { PYTHONNOUSERSITE: '1' })).stdout.trim()
      const interpreter = await probe(file, launcher ? ['-3'] : [])
      if (!isAbsolute(interpreter) || /[\0\r\n]/.test(interpreter) || !runnable(interpreter)) continue
      // A launcher/stub must name a real interpreter, not just an existing file.
      if (realpathSync(file) !== realpathSync(interpreter) && await probe(interpreter) !== interpreter) continue
      return interpreter // Preserve the venv spelling of sys.executable.
    } catch { /* Missing/broken interpreter: try the next candidate. */ }
  }
  throw Error('需要 Python 3.9+。Windows 安装 Python 3 并启用 py；macOS/Linux 安装 python3，或设置 TY_PYTHON。' +
    ' Install Python 3.9+ or set TY_PYTHON to its executable path.')
}

function nodeEntry(file) {
  if (!runnable(file)) return false
  if (/\.(?:[cm]?js)$/i.test(file)) return true
  if (extname(file)) return false
  const fd = openSync(file, 'r')
  try {
    const buf = Buffer.alloc(256)
    const n = readSync(fd, buf, 0, buf.length, 0)
    return /^#![^\r\n]*\bnode(?:\.exe)?(?:\s|$)/i.test(buf.toString('utf8', 0, n))
  } finally { closeSync(fd) }
}

function shimEntry(shim) {
  const dir = dirname(shim)
  if (basename(shim, extname(shim)).toLowerCase() === 'npm') {
    const npm = join(dir, 'node_modules', 'npm', 'bin', 'npm-cli.js')
    if (nodeEntry(npm)) return npm
  }
  if (statSync(shim).size > 128 * 1024) return
  const wrapper = readFileSync(shim, 'utf8')
  // npm/pnpm/yarn cmd-shims pass %* to a quoted script relative to the shim.
  for (const match of wrapper.matchAll(/"(?:%~dp0|%dp0%)[\\/]?([^"%\r\n]+)"\s+%\*/ig)) {
    const entry = resolve(dir, match[1])
    if (nodeEntry(entry)) return entry
  }
}

// Supply the full argv here; use the returned command, args AND options in
// spawn/execFile. path identifies the real CLI for createRequire/TY_DSH_BIN.
export function resolveCommand(cmd, argv = []) {
  const found = candidatesOnPath(cmd).next().value
  if (!found) throw Object.assign(Error('找不到可执行文件 / command not found: ' + cmd), { code: 'ENOENT' })
  const path = realpathSync(found)
  if (isWindows && /\.(bat|cmd)$/i.test(path)) {
    const entry = shimEntry(path)
    if (entry) return { command: process.execPath, args: [entry, ...argv], options: {}, path: entry }
    // Unknown trusted batch wrapper. Do not interpolate cmd metacharacters
    // or expand environment variables. Standard npm shims above use no shell.
    const parts = [path, ...argv].map(value => {
      if (typeof value !== 'string' || /[\0\r\n"%!^&|<>]/.test(value))
        throw Error('Cannot safely pass this argument through a Windows batch wrapper')
      return '"' + value + '"'
    })
    return { command: winTool('cmd.exe'), args: ['/d', '/v:off', '/s', '/c', '"' + parts.join(' ') + '"'],
      options: { windowsVerbatimArguments: true, windowsHide: true }, path }
  }
  if (/\.[cm]?js$/i.test(path))
    return { command: process.execPath, args: [path, ...argv], options: {}, path }
  // Native programs may use the invoked executable's spelling to choose their
  // own environment (e.g. a symlink at .venv/bin/python reads pyvenv.cfg).
  // Keep its absolute discovered path for launch, but retain the canonical
  // realpath as metadata for callers such as TY_DSH_BIN and createRequire.
  return { command: found, args: [...argv], options: {}, path }
}

function exited(child) {
  return child.exitCode !== null || child.signalCode !== null
}

function waitForExit(child, ms) {
  if (exited(child)) return Promise.resolve(true)
  return new Promise(resolveExit => {
    const finish = result => {
      clearTimeout(timer)
      child.off('exit', done)
      resolveExit(result)
    }
    const done = () => finish(true)
    const timer = setTimeout(() => finish(exited(child)), ms)
    child.once('exit', done)
  })
}

export async function stopChild(child, timeout = 2500) {
  if (!child?.pid || exited(child)) return
  const grace = waitForExit(child, timeout)
  if (isWindows) {
    // Node's SIGTERM on Windows forcefully kills only the parent; then its
    // tree is no longer reachable. Request a graceful tree stop before /F.
    void runPrivate(winTool('taskkill.exe'), ['/PID', String(child.pid), '/T']).catch(() => {})
  } else child.kill('SIGTERM')
  if (await grace || exited(child)) return
  if (isWindows) {
    try {
      await runPrivate(winTool('taskkill.exe'), ['/PID', String(child.pid), '/T', '/F'])
    } catch {
      if (!exited(child)) throw Error('Unable to stop Windows child process tree')
    }
  } else child.kill('SIGKILL')
  if (!(await waitForExit(child, 5000))) throw Error('Child process did not exit')
}
