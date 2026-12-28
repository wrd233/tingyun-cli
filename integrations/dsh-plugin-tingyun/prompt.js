// Static, KV-cache-stable Agent operating contract for the tingyun_read tool.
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
    '5. Keep requests bounded: pick one explicit target per `collect` / `investigate` / `source` call; never auto-fan-out or paginate blindly; `can` means executable, not root cause or priority.',
  ].join('\n'),
})

export function registerSystemPrompt(ctx) {
  if (typeof ctx.inject === 'function') {
    const fork = ctx.inject(['systemPrompt'], (scope) => {
      if (typeof scope.systemPrompt?.section === 'function') {
        scope.systemPrompt.section(TINGYUN_PROMPT_SECTION)
      }
    })
    return () => fork?.dispose?.()
  }
  if (typeof ctx.systemPrompt?.section === 'function') {
    const dispose = ctx.systemPrompt.section(TINGYUN_PROMPT_SECTION)
    return typeof dispose === 'function' ? dispose : () => {}
  }
  return () => {}
}
