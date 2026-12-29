import { execFileSync } from 'node:child_process'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve, join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { skillFiles } from '../skills.js'
import { buildChildEnv } from '../platform.js'

export function build() {
  const root = resolve(import.meta.dirname, '../..')
  const files = []
  const pending = new Set(skillFiles.map(name => join(root, 'dsh-plugin-tingyun', name)))
  function visit(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name.startsWith('.') || ['node_modules', 'backend', '__pycache__'].includes(entry.name)) continue
      const path = join(dir, entry.name)
      if (entry.isDirectory()) visit(path)
      else if (entry.isFile()) {
        if (/\.[cm]?js$/.test(entry.name)) files.push(path)
        if (pending.delete(path) && !readFileSync(path, 'utf8').trim()) throw Error('Empty skill: ' + path)
      }
    }
  }
  visit(root)
  if (pending.size) throw Error('Missing regular skill file: ' + [...pending].join(', '))
  for (const file of files.sort()) {
    execFileSync(process.execPath, ['--check', file], { stdio: 'inherit', env: buildChildEnv() })
  }
  return files.length
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  console.log('Node syntax checks PASS: ' + build())
}
