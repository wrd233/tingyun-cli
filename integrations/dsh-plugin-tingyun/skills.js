// Routing metadata is separate so provider discovery never opens a Markdown file.
// Only these literal names may address packaged files. No user cwd or locator paths.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const provider = 'dsh-plugin-tingyun'
const BUNDLED_SKILL_RANK = 600
const catalog = [
  { name: 'tingyun-trace', description: '听云事务延迟、错误、调用树与跨系统依赖', whenToUse: '定位延迟、错误或调用放大' },
  { name: 'tingyun-resources', description: '听云实例偏斜、JVM、进程与宿主机压力', whenToUse: '区分局部偏斜与共享资源压力' },
  { name: 'tingyun-governance', description: '听云缺信号、配置漂移、告警投递与证据审计', whenToUse: '缺信号、配置漂移或投递疑点' },
]
export const skillFiles = Object.freeze(catalog.map(({ name }) => 'skills/' + name + '/SKILL.md'))
const directory = fileURLToPath(new URL('./skills/', import.meta.url))

function definition(entry) {
  const path = join(directory, entry.name, 'SKILL.md')
  const content = readFileSync(path, 'utf8').trim()
  if (!content) throw Error('Empty bundled skill')
  return { ...entry, provider, source: 'bundled', content, invocation: { modelInvocable: true, userInvocable: true } }
}

function createProvider(control) {
  return {
    name: provider,
    async list(options) {
      options?.signal?.throwIfAborted()
      return catalog.map(entry => ({
        ...entry, provider, source: 'bundled', rank: BUNDLED_SKILL_RANK, locator: entry.name,
        invocation: { modelInvocable: true, userInvocable: true },
      }))
    },
    async get(candidate, options) {
      options?.signal?.throwIfAborted()
      control?.signal?.throwIfAborted()
      const entry = catalog.find(e => e.name === candidate.name && e.name === candidate.locator)
      if (!entry) return undefined
      try { return definition(entry) } catch { return undefined }
    },
  }
}

function attach(skills) {
  const disposers = []
  const dispose = () => {
    while (disposers.length) {
      try { disposers.pop()?.() } catch {}
    }
  }
  try {
    if (typeof skills?.registerProvider === 'function') {
      disposers.push(skills.registerProvider(createProvider))
    } else if (typeof skills?.register === 'function') {
      for (const entry of catalog) disposers.push(skills.register(definition(entry)))
    }
  } catch {
    // A partially supported optional service must not disable the read tool.
    dispose()
  }
  return dispose
}

export function registerSkills(ctx) {
  let detach, fork
  try {
    if (typeof ctx.inject !== 'function') return attach(ctx.skills)
    fork = ctx.inject(['skills'], scope => {
      detach?.()
      const dispose = attach(scope.skills)
      detach = dispose
      scope.effect?.(() => dispose, 'tingyun.skills')
    })
  } catch { detach?.() }
  return () => {
    detach?.()
    fork?.dispose?.()
  }
}
