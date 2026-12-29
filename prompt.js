// Static, KV-cache-stable Agent operating contract for the tingyun_read tool,
// plus optional 1-line dynamic runtime state context via ctx.systemPrompt.context().
// Uses interpolate: false so literal placeholders are never expanded by DSH.
export const TINGYUN_PROMPT_SECTION = Object.freeze({
  name: 'tingyun:investigation-contract',
  order: 3500,
  interpolate: false,
  retirement: 'The Tingyun APM plugin has been unloaded; tingyun_read investigation guidance no longer applies.',
  text: [
    '## Tingyun APM · tingyun_read',
    'Check status before live reads. On NOT_CONFIGURED/AUTH_EXPIRED ask for sidebar sign-in. One target per call, no fan-out or blind paging.',
    'discover or run show supplies refs. Use exact declaring run_id/item_ref as from, never bare IDs or names/IP/order. Only use AVAILABLE transitions. They prove neither priority nor cause. collect/source need time_context. inline_preview:top returns up to 3 refs.',
    'FAILED differs from EMPTY. PARTIAL retains evidence. error_rate is percent. Separate requested_time_context from observed_time. Keep trace_sample_ref. Only use verified AVAILABLE navigation URLs.',
    'Use help target=analyze for local inputs on finalized evidence, including audit_observability_config, diff_app_configs, evidence_readiness. Missing evidence cannot prove failure. Load relevant Tingyun skills on demand.',
  ].join('\n'),
})

export const TINGYUN_RUNTIME_CONTEXT_NAME = 'tingyun:runtime-state'
const MAX_CONTEXT_UTF8_BYTES = 256

const GATEWAY_LABELS = Object.freeze({
  LAST_ONLINE: '最近在线',
  OFFLINE: '离线',
  UNKNOWN: '未知',
})

const AUTH_LABELS = Object.freeze({
  LAST_VERIFIED: '已校验',
  CONFIGURED_UNVERIFIED: '已配置未校验',
  AUTH_EXPIRED: '已过期，请在侧栏重新登录',
  NOT_CONFIGURED: '未登录',
  UNKNOWN: '未知',
})

function trimToUtf8Bytes(text, limit) {
  if (Buffer.byteLength(text, 'utf8') <= limit) return text
  let out = ''
  for (const ch of text) {
    if (Buffer.byteLength(out + ch, 'utf8') > limit) break
    out += ch
  }
  return out
}

// Pure synchronous in-memory formatter: 1 line, 4 fixed slots, <=256 UTF-8 B.
// Never probes gateway, reads credentials, touches disk, or injects raw URLs,
// error strings, page titles, secrets, or filesystem paths.
export function formatRuntimeContextLine(snapshot = {}) {
  const gw = GATEWAY_LABELS[snapshot.gatewayState] || GATEWAY_LABELS.UNKNOWN
  const auth = AUTH_LABELS[snapshot.authState] || AUTH_LABELS.UNKNOWN
  const target = snapshot.configured ? '当前目标' : '未配置'
  const rawRecent = typeof snapshot.lastRunSummary === 'string'
    ? snapshot.lastRunSummary.replace(/[\r\n\x00-\x1f\x7f]+/g, ' ').trim()
    : ''
  const recent = rawRecent || '无'
  const line = `听云｜网关：${gw}｜登录：${auth}｜目标：${target}｜最近：${recent}`
  return trimToUtf8Bytes(line, MAX_CONTEXT_UTF8_BYTES)
}

export function registerSystemPrompt(ctx, getSnapshot) {
  function attach(systemPrompt) {
    const disposers = []
    if (typeof systemPrompt?.section === 'function') {
      const disposeSection = systemPrompt.section(TINGYUN_PROMPT_SECTION)
      if (typeof disposeSection === 'function') disposers.push(disposeSection)
    }
    if (typeof systemPrompt?.context === 'function' && typeof getSnapshot === 'function') {
      const disposeContext = systemPrompt.context({
        name: TINGYUN_RUNTIME_CONTEXT_NAME,
        order: 3500,
        interpolate: false,
        text: () => formatRuntimeContextLine(getSnapshot()),
      })
      if (typeof disposeContext === 'function') disposers.push(disposeContext)
    }
    return () => {
      while (disposers.length) {
        try { disposers.pop()() } catch {}
      }
    }
  }

  if (typeof ctx.inject === 'function') {
    let innerDispose = null
    const fork = ctx.inject(['systemPrompt'], (scope) => {
      innerDispose = attach(scope.systemPrompt)
    })
    return () => {
      innerDispose?.()
      fork?.dispose?.()
    }
  }
  if (ctx.systemPrompt) return attach(ctx.systemPrompt)
  return () => {}
}
