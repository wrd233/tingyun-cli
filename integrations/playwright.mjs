import { createRequire } from 'node:module'
import { resolvePlaywright } from './dsh-plugin-tingyun/managed.js'

// The CLI and an installed .tgz use the same APPDATA / LOCALAPPDATA / user-home
// search. Start normal Node package resolution from this entry point.
export function playwrightPath() {
  return resolvePlaywright(createRequire(import.meta.url))
}
