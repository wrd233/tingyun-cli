import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { join } from 'node:path'

export function playwrightPath() {
  const require = createRequire(import.meta.url)
  for (const path of process.env.TY_PLAYWRIGHT
    ? [process.env.TY_PLAYWRIGHT]
    : [
        'playwright',
        join(homedir(), '.ty-browser/node_modules/playwright'),
        join(
          homedir(),
          '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright',
        ),
      ]) {
    try {
      return require.resolve(path)
    } catch {}
  }
  throw Error('请安装 Playwright 或设置 TY_PLAYWRIGHT')
}
