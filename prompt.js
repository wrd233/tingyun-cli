// Static, KV-cache-stable Agent operating contract for the tingyun_read tool,
// plus optional 1-line dynamic runtime state context via ctx.systemPrompt.context().
// Uses interpolate: false so literal placeholders are never expanded by DSH.
export const TINGYUN_PROMPT_SECTION = Object.freeze({
  name: 'tingyun:investigation-contract',
  order: 3500,
  interpolate: false,
  retirement: 'The Tingyun APM plugin has been unloaded; tingyun_read investigation guidance no longer applies.',
  text: [
    '## Tingyun APM Investigation Contract (`tingyun_read`)',
    '',
    'Use `tingyun_read` strictly as a bounded, read-only evidence tool following the deterministic golden path:',
    '1. Check readiness with `command: "status"` (zero upstream HTTP, never leaks secrets). If `NOT_CONFIGURED` or `AUTH_EXPIRED`, ask the user to sign in via the Tingyun APM sidebar or authorization flow before acquiring live data.',
    '2. Follow the chain: `discover` -> `run show` (`run_id`) -> `item show` / `can` (`from: "<run_id>/<item_ref>"`) -> `collect` (`from`, `time_context`) -> `run show` -> `item show` / `can` -> `investigate` (`investigate_trace` or `inspect_call_tree`) or bounded `source` (`recipe`, `time_context`).',
    '3. Never guess or pass raw IDs (`bizSystemId`, `applicationId`, `actionId`, `traceId`, `instanceId`), never infer identity from display names/IPs/order, and only invoke transitions currently marked `AVAILABLE` by `item show` / `can`.',
    '4. Respect evidence semantics: `FAILED` (request/semantic error) differs from `EMPTY` (valid empty result); `PARTIAL` retains usable artifacts; `error_rate` is already a percentage (`5` means 5%); never mix `requested_time_context` with `observed_time`; never fabricate internal Tingyun URLs unless `navigation.status === "AVAILABLE"`.',
    // --- v1.5 Track B ---
    'For missing signals, check help for collection-settings, data-items, error-config, anomaly-policies, alarm-delivery, event-center, problem-detail and system-catalog. Respect per-mode parent requirements. Use analyze audit_observability_config or evidence_readiness with run_ids (1–8 comma-separated finalized Runs), or diff_app_configs with before and incident item refs. Cite explains_empty_signals as possible explanations only. Missing evidence cannot prove a delivery failure.',
    '5. Keep requests bounded: pick one explicit target per `collect` / `investigate` / `source` call; never auto-fan-out or paginate blindly; `can` means executable, not root cause or priority.',
    // --- v1.5 Track A ---
    'Use help or recipes for exact modes. Local analyze supports summarize_call_tree, diff_call_trees and compare_instances on finalized evidence.',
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
