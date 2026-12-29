// Measure a single isolated CLI registration, excluding host framing and credentials.
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'
import { resolveCommand } from './dsh-plugin-tingyun/platform.js'
import { mkdtemp, rm } from 'node:fs/promises'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { TINGYUN_PROMPT_SECTION, formatRuntimeContextLine } from './dsh-plugin-tingyun/prompt.js'

const root = await mkdtemp(join(tmpdir(), 'ty-context-'))
for (const key of Object.keys(process.env)) if (/^(TY_|TINGYUN_|DSH_)/.test(key)) delete process.env[key]
Object.assign(process.env, { TY_HOME: join(root, 'home'), TY_AUTO_GATEWAY: '0', TY_PROVIDER_TRANSPORT: 'tcp' })
const bytes = text => Buffer.byteLength(text)
let tool, provider, host
try {
  const bin = resolveCommand('dsh').path
  process.env.TY_DSH_BIN = bin
  const { renderSkillContent } = await import(pathToFileURL(createRequire(bin).resolve('@deepseek-ai/dsh-skill')).href)
  const { startHost } = await import('./dsh-plugin-tingyun/index.js')
  host = await startHost({
    tools: { register(t) { tool = t } },
    credentials: { readRecord: async () => undefined },
    authorization: { registerFlow() {} },
    skills: { registerProvider(create) { provider = create(new AbortController()) } },
  })
  const sizes = {
    section: bytes(TINGYUN_PROMPT_SECTION.text), description: bytes(tool.description),
    schema: bytes(JSON.stringify(tool.parameters)), runtime: bytes(formatRuntimeContextLine()), routing: 0,
  }
  if (provider) {
    for (const candidate of await provider.list({})) {
      const { name, description, whenToUse } = candidate
      sizes.routing += bytes(JSON.stringify({ name, description, whenToUse }))
      const skill = await provider.get(candidate, {})
      console.log(name, bytes(skill.content), bytes(renderSkillContent(skill)))
    }
  }
  console.log(sizes, Object.values(sizes).reduce((sum, n) => sum + n))
} finally {
  await host?.close()
  await rm(root, { recursive: true, force: true })
}
