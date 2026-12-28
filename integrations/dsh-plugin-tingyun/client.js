window.__ModuleLoader__.load({
  id: 'dsh-plugin-tingyun',
  factory(require) {
    const { createElement: h, useState, useEffect, useRef } = require('react')
    const id = 'dsh-plugin-tingyun'
    const DEFAULT_BASE = 'https://10.190.11.88:8080'

    const errors = {
      origin: '地址必须仅填 Origin，例如 https://10.190.11.88:8080（不含路径和查询参数）',
      gateway: '网关未就绪，请检查本机 Python 环境、端口和密钥',
      form: '未检测到登录表单，请直接在页面手动输入登录',
      no_credentials: '未保存自动填表账密，请直接在下方页面输入账密登录',
      slug: '场景名需为 1–48 位小写英文、数字或短横线，并检查录制目录权限',
      diff: '录制或对比失败，请检查 Python 路径及录制目录',
      open: '页面打开失败，请检查地址配置、内网连通性或浏览器环境',
      host_404: '插件服务端路由未就绪，请确认听云插件已启用或重启 DSH',
      host_403: '本机控制鉴权未通过（403），请刷新界面或重启 DSH',
      host_network: '无法连接 DSH Host 服务，请检查本机服务状态或重启应用',
      failed: '操作失败，请检查本机配置和服务',
    }

    const CSS = `
.ty-root{display:flex;flex-direction:column;height:100%;min-height:0;box-sizing:border-box;background:var(--dsw-alias-bg-base,#fff);color:var(--dsw-alias-label-primary,#0f172a);font-size:13px;line-height:1.45;overflow:hidden}
.ty-root *,.ty-root *::before,.ty-root *::after{box-sizing:border-box}
.ty-head{display:flex;flex-direction:column;gap:8px;padding:10px 12px;background:var(--dsw-alias-bg-layer-1,#f8fafc);border-bottom:1px solid var(--dsw-alias-border-l2,rgba(15,23,42,.1));flex-shrink:0}
.ty-row{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.ty-group{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.ty-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:500;white-space:nowrap;border:1px solid transparent;line-height:1.5}
.ty-pill-ok{color:var(--dsw-alias-state-success-primary,#047857);background:color-mix(in srgb,var(--dsw-alias-state-success-primary,#10b981) 12%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-success-primary,#10b981) 24%,transparent)}
.ty-pill-warn{color:var(--dsw-alias-state-warn-label,#b45309);background:color-mix(in srgb,var(--dsw-alias-state-warn-primary,#f59e0b) 12%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-warn-primary,#f59e0b) 25%,transparent)}
.ty-pill-muted{color:var(--dsw-alias-label-secondary,#475569);background:var(--dsw-alias-bg-layer-2,rgba(15,23,42,.05));border-color:var(--dsw-alias-border-l1,rgba(15,23,42,.08))}
.ty-pill-rec{color:var(--dsw-alias-state-error-primary,#dc2626);background:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 12%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 28%,transparent)}
.ty-origin{display:inline-flex;align-items:center;max-width:190px;padding:2px 8px;border-radius:var(--dsw-radius-sm,6px);font-size:11.5px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--dsw-alias-label-secondary,#475569);background:var(--dsw-alias-bg-layer-2,rgba(15,23,42,.05));border:1px solid var(--dsw-alias-border-l1,rgba(15,23,42,.08));overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer;transition:background .14s ease,border-color .14s ease}
.ty-origin:hover{background:var(--dsw-alias-interactive-bg-hover,rgba(15,23,42,.09));border-color:var(--dsw-alias-border-l3,rgba(15,23,42,.18))}
.ty-btn{display:inline-flex;align-items:center;justify-content:center;gap:4px;height:28px;padding:0 10px;border-radius:var(--dsw-radius-sm,7px);font-size:12px;font-weight:500;color:var(--dsw-alias-label-primary,#0f172a);background:var(--dsw-alias-bg-base,#fff);border:1px solid var(--dsw-alias-border-l2,rgba(15,23,42,.14));cursor:pointer;white-space:nowrap;transition:background .14s ease,border-color .14s ease,opacity .14s ease}
.ty-btn:hover:not(:disabled){background:var(--dsw-alias-interactive-bg-hover,rgba(15,23,42,.06));border-color:var(--dsw-alias-border-l3,rgba(15,23,42,.24))}
.ty-btn:focus-visible{outline:2px solid var(--dsw-alias-brand-primary,#2563eb);outline-offset:1px}
.ty-btn:disabled{opacity:.48;cursor:not-allowed}
.ty-btn-primary{color:var(--dsw-alias-label-primary-foreground,#fff);background:var(--dsw-alias-brand-primary,#2563eb);border-color:transparent}
.ty-btn-primary:hover:not(:disabled){background:color-mix(in srgb,var(--dsw-alias-brand-primary,#2563eb) 88%,#000);border-color:transparent}
.ty-btn-danger{color:var(--dsw-alias-state-error-primary,#dc2626);background:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 10%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 30%,transparent)}
.ty-btn-danger:hover:not(:disabled){background:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 18%,transparent)}
.ty-btn-active{background:color-mix(in srgb,var(--dsw-alias-brand-primary,#2563eb) 12%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-brand-primary,#2563eb) 36%,transparent);color:var(--dsw-alias-brand-primary,#2563eb)}
.ty-btn-ghost{background:transparent;border-color:transparent;color:var(--dsw-alias-label-secondary,#475569);padding:0 7px}
.ty-btn-ghost:hover:not(:disabled){background:var(--dsw-alias-interactive-bg-hover,rgba(15,23,42,.06));color:var(--dsw-alias-label-primary,#0f172a);border-color:transparent}
.ty-banner{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;margin:8px 12px 0;padding:8px 11px;border-radius:var(--dsw-radius-md,8px);font-size:12.5px;line-height:1.5;flex-shrink:0;border:1px solid transparent}
.ty-banner-err{color:var(--dsw-alias-state-error-primary,#b91c1c);background:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 9%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-error-primary,#ef4444) 24%,transparent)}
.ty-banner-ok{color:var(--dsw-alias-state-success-primary,#047857);background:color-mix(in srgb,var(--dsw-alias-state-success-primary,#10b981) 10%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-success-primary,#10b981) 24%,transparent)}
.ty-banner-warn{color:var(--dsw-alias-state-warn-label,#b45309);background:color-mix(in srgb,var(--dsw-alias-state-warn-primary,#f59e0b) 10%,transparent);border-color:color-mix(in srgb,var(--dsw-alias-state-warn-primary,#f59e0b) 28%,transparent);align-items:center}
.ty-check{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--dsw-alias-label-secondary,#475569);cursor:pointer;user-select:none}
.ty-banner-close{flex-shrink:0;width:20px;height:20px;border:0;border-radius:4px;background:transparent;color:inherit;opacity:.7;cursor:pointer;font-size:14px;line-height:1;display:inline-flex;align-items:center;justify-content:center}
.ty-banner-close:hover{opacity:1;background:rgba(127,127,127,.14)}
.ty-drawer{margin:8px 12px 0;padding:12px 14px;border-radius:var(--dsw-radius-lg,10px);background:var(--dsw-alias-settings-card-fill,var(--dsw-alias-bg-layer-1,#f8fafc));border:1px solid var(--dsw-alias-settings-card-stroke,var(--dsw-alias-border-l2,rgba(15,23,42,.12)));display:flex;flex-direction:column;gap:10px;flex-shrink:0}
.ty-drawer-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.ty-drawer-title{font-size:13px;font-weight:600;color:var(--dsw-alias-label-primary,#0f172a)}
.ty-field{display:flex;flex-direction:column;gap:4px}
.ty-label-row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.ty-label{font-size:12px;font-weight:500;color:var(--dsw-alias-label-secondary,#475569)}
.ty-hint{font-size:11.5px;color:var(--dsw-alias-label-tertiary,#64748b);margin:0}
.ty-link{border:0;background:transparent;padding:0;font-size:11.5px;color:var(--dsw-alias-brand-primary,#2563eb);cursor:pointer}
.ty-link:hover{text-decoration:underline}
.ty-input{width:100%;height:34px;padding:0 10px;border-radius:var(--dsw-radius-sm,7px);border:1px solid var(--dsw-alias-border-l2,rgba(15,23,42,.16));background:var(--dsw-alias-bg-base,#fff);color:var(--dsw-alias-label-primary,#0f172a);font-size:12.5px;transition:border-color .14s ease,box-shadow .14s ease}
.ty-input:focus{outline:none;border-color:var(--dsw-alias-brand-primary,#2563eb);box-shadow:0 0 0 2px color-mix(in srgb,var(--dsw-alias-brand-primary,#2563eb) 20%,transparent)}
.ty-input::placeholder{color:var(--dsw-alias-label-tertiary,#94a3b8)}
.ty-opt-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.ty-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding-top:2px}
.ty-rec-bar{position:absolute;top:10px;left:12px;right:12px;z-index:20;display:flex;align-items:center;gap:6px;padding:8px 10px;border-radius:var(--dsw-radius-md,8px);background:var(--dsw-alias-bg-layer-1,#f8fafc);border:1px solid var(--dsw-alias-border-l3,rgba(15,23,42,.18));box-shadow:0 8px 24px rgba(15,23,42,.12)}
.ty-rec-bar .ty-input{height:28px;flex:1;min-width:120px}
.ty-summary{margin:8px 12px 0;padding:10px 12px;border-radius:var(--dsw-radius-md,8px);background:var(--dsw-alias-bg-layer-1,#f8fafc);border:1px solid var(--dsw-alias-border-l2,rgba(15,23,42,.12));font-size:12px;display:flex;flex-direction:column;gap:4px;flex-shrink:0}
.ty-summary-path{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11.5px;color:var(--dsw-alias-label-secondary,#475569);overflow-wrap:anywhere}
.ty-stage{flex:1;min-height:0;display:flex;flex-direction:column;position:relative;margin-top:8px;border-top:1px solid var(--dsw-alias-border-l1,rgba(15,23,42,.08))}
.ty-stage-flush{margin-top:0;border-top:0}
.ty-frame{border:0;flex:1;width:100%;height:100%;background:var(--dsw-alias-bg-base,#fff)}
.ty-empty{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:24px;text-align:center;color:var(--dsw-alias-label-secondary,#475569)}
.ty-empty-title{font-size:14px;font-weight:600;color:var(--dsw-alias-label-primary,#0f172a);margin:0}
.ty-empty-sub{font-size:12.5px;max-width:300px;margin:0;line-height:1.6}
`

    function ensureStyles() {
      if (typeof document === 'undefined' || document.getElementById('ty-plugin-styles')) return
      const el = document.createElement('style')
      el.id = 'ty-plugin-styles'
      el.textContent = CSS
      document.head.appendChild(el)
    }

    function hostLabel(origin) {
      if (!origin) return ''
      try { return new URL(origin).host } catch { return origin }
    }

    function currentParent() {
      if (typeof location === 'undefined') return undefined
      if (location.origin && location.origin !== 'null') return location.origin
      if (location.protocol === 'file:') return 'file:'
      return undefined
    }

    async function postControl(payload) {
      const carrier = globalThis.__DSH_TRANSPORT__?.fetch
      const init = {
        method: 'POST',
        headers: { 'X-Ty-Control': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
      if (carrier) return carrier('api/tingyun/control', init)
      let res = await fetch('/api/tingyun/control', init)
      if (res.status === 404) res = await fetch('/__tingyun', init)
      return res
    }

    function isPrivateHttpsText(value) {
      try {
        const u = new URL((value || '').trim())
        if (u.protocol !== 'https:') return false
        const m = /^(\d+)\.(\d+)\.(\d+)\.(\d+)$/.exec(u.hostname)
        if (!m) return false
        const [a, b] = [Number(m[1]), Number(m[2])]
        return a === 127 || a === 10 || (a === 192 && b === 168) ||
          (a === 172 && b >= 16 && b <= 31) || (a === 100 && b >= 64 && b <= 127)
      } catch { return false }
    }

    function Panel() {
      ensureStyles()
      const [state, set] = useState({})
      const [editing, edit] = useState(false)
      const [recordingPrompt, setRecordingPrompt] = useState(false)
      const [slug, setSlug] = useState('live-capture')
      const [baseInput, setBaseInput] = useState(DEFAULT_BASE)
      const [accountInput, setAccountInput] = useState('')
      const [passwordInput, setPasswordInput] = useState('')
      const [insecureTlsInput, setInsecureTlsInput] = useState(false)
      const [notice, setNotice] = useState(null) // { tone: 'err' | 'ok', text: string }
      const [busy, setBusy] = useState(false)
      const [summaryDismissed, dismissSummary] = useState(false)
      const frame = useRef(null)
      const hydratedBase = useRef(false)
      const reqSeq = useRef(0)
      const appliedSeq = useRef(0)
      const hostSeq = useRef(0)
      const inflightStatus = useRef(false)
      const stateRef = useRef(state)
      stateRef.current = state

      function warn(text, tone = 'err') {
        setNotice(text ? { tone, text } : null)
      }

      async function send(op, params = {}, { silent = false } = {}) {
        if (silent && op === 'status' && inflightStatus.current) return true
        if (silent && op === 'status') inflightStatus.current = true
        const seq = ++reqSeq.current
        if (!silent) setBusy(true)
        try {
          const payload = op === 'open' || op === 'configure'
            ? { op, parent: currentParent(), ...params }
            : op === 'status' && hostSeq.current > 0
              ? { op, since_seq: hostSeq.current, ...params }
              : { op, ...params }
          const res = await postControl(payload)
          if (res.status === 404) {
            if (!silent) warn(errors.host_404)
            return false
          }
          if (res.status === 403) {
            if (!silent) warn(errors.host_403)
            return false
          }
          let next
          try { next = await res.json() } catch {
            if (!silent) warn(errors.failed)
            return false
          }
          if (!res.ok) {
            if (!silent) warn(Object.hasOwn(errors, next?.error) ? errors[next.error] : errors.failed)
            return false
          }
          if (seq < appliedSeq.current) return true
          appliedSeq.current = seq
          if (Number.isInteger(next.seq)) hostSeq.current = next.seq
          if (next.unchanged) {
            set((prev) => ({
              ...prev,
              gateway: next.gateway,
              gatewayState: next.gatewayState,
              authState: next.authState,
            }))
            return true
          }
          set(next)
          if (op === 'start') setRecordingPrompt(false)
          if (!hydratedBase.current && (next.base || next.defaultBase)) {
            setBaseInput(next.base || next.defaultBase)
            hydratedBase.current = true
          }
          if (op === 'stop') dismissSummary(false)
          if (op !== 'status') setNotice(null)
          if (next.authExpiredNotice) {
            warn('登录会话已过期，请在下方页面重新登录', 'err')
          }
          if (op === 'verify') {
            warn(
              next.verified ? 'tingyun_read 已确认凭据配置' : '请先在下方页面登录并触发一次业务请求',
              next.verified ? 'ok' : 'err',
            )
          }
          if (op === 'fill' && next.origin) frame.current?.contentWindow?.postMessage('ty-fill', next.origin)
          if (op === 'configure') {
            setAccountInput('')
            setPasswordInput('')
            edit(false)
            await send('open', {}, { silent: true })
          }
          return true
        } catch {
          if (!silent) warn(errors.host_network)
          return false
        } finally {
          if (silent && op === 'status') inflightStatus.current = false
          if (!silent) setBusy(false)
        }
      }

      useEffect(() => {
        send('open')
      }, [])

      useEffect(() => {
        let timer = null
        let disposed = false
        const delayMs = state.recording ? 2000 : !state.ready ? 3000 : 15000
        function scheduleNext() {
          if (disposed) return
          clearTimeout(timer)
          timer = setTimeout(async () => {
            if (typeof document === 'undefined' || !document.hidden) {
              await send('status', {}, { silent: true })
            }
            scheduleNext()
          }, delayMs)
        }
        function onVisibility() {
          if (typeof document !== 'undefined' && !document.hidden) {
            send('status', {}, { silent: true }).finally(scheduleNext)
          }
        }
        scheduleNext()
        if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibility)
        return () => {
          disposed = true
          clearTimeout(timer)
          if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibility)
        }
      }, [state.recording, state.ready])

      useEffect(() => {
        const receive = (e) => {
          if (
            e.source === frame.current?.contentWindow &&
            e.origin === state.origin &&
            e.data === 'ty-no-form'
          )
            warn(errors.form)
        }
        window.addEventListener('message', receive)
        return () => window.removeEventListener('message', receive)
      }, [state.origin])

      const defaultBase = state.defaultBase || DEFAULT_BASE
      const activeBase = state.base || defaultBase
      const showSettings = editing || state.configured === false
      const showSummary = state.summary && !summaryDismissed

      function openSettings() {
        setBaseInput(state.base || defaultBase)
        setInsecureTlsInput(Boolean(state.insecureTls))
        setAccountInput('')
        setPasswordInput('')
        edit((v) => !v)
      }

      async function handleStartRecord(e) {
        e.preventDefault()
        const cleanSlug = slug.trim()
        if (!cleanSlug) return warn(errors.slug)
        const ok = await send('start', { slug: cleanSlug })
        if (ok) setRecordingPrompt(false)
      }

      return h(
        'section',
        { className: 'ty-root' },
        // Top 2-row compact header
        h(
          'header',
          { className: 'ty-head' },
          h(
            'div',
            { className: 'ty-row' },
            h(
              'div',
              { className: 'ty-group' },
              h(
                'span',
                { className: 'ty-pill ' + (state.gateway ? 'ty-pill-ok' : 'ty-pill-warn') },
                state.gateway ? '● 网关在线' : '○ 网关未就绪',
              ),
              h(
                'span',
                { className: 'ty-pill ' + (state.ready ? 'ty-pill-ok' : 'ty-pill-muted') },
                state.ready ? '● 已捕获 Token' : '○ 待登录',
              ),
              state.recording &&
                h('span', { className: 'ty-pill ty-pill-rec' }, '录制中 · ' + (state.count || 0) + ' 条'),
              state.configured &&
                h(
                  'button',
                  {
                    type: 'button',
                    className: 'ty-origin',
                    title: '当前地址：' + activeBase + '（点击修改）',
                    onClick: openSettings,
                  },
                  hostLabel(activeBase),
                ),
            ),
            h(
              'button',
              {
                type: 'button',
                className: 'ty-btn ' + (showSettings ? 'ty-btn-active' : 'ty-btn-ghost'),
                onClick: openSettings,
              },
              '设置',
            ),
          ),
          h(
            'div',
            { className: 'ty-row' },
            h(
              'div',
              { className: 'ty-group' },
              h(
                'button',
                {
                  type: 'button',
                  className: 'ty-btn',
                  disabled: !state.origin,
                  onClick: () => frame.current?.contentWindow?.postMessage('ty-back', state.origin),
                },
                '← 返回',
              ),
              h(
                'button',
                {
                  type: 'button',
                  className: 'ty-btn',
                  disabled: busy,
                  onClick: () => {
                    if (frame.current && state.origin) frame.current.src = state.origin
                    else send('open')
                  },
                },
                '刷新',
              ),
              state.hasCredentials &&
                h(
                  'button',
                  {
                    type: 'button',
                    className: 'ty-btn',
                    disabled: busy || (!state.origin && !state.managed),
                    onClick: () => send('fill'),
                  },
                  '自动填账密',
                ),
            ),
            h(
              'div',
              { className: 'ty-group' },
              h(
                'button',
                {
                  type: 'button',
                  className: 'ty-btn',
                  disabled: busy,
                  onClick: () => send('verify'),
                },
                '验证工具',
              ),
              state.recording
                ? h(
                    'button',
                    {
                      type: 'button',
                      className: 'ty-btn ty-btn-danger',
                      disabled: busy,
                      onClick: () => send('stop'),
                    },
                    '⏹ 停止录制',
                  )
                : h(
                    'button',
                    {
                      type: 'button',
                      className: 'ty-btn ' + (recordingPrompt ? 'ty-btn-active' : ''),
                      disabled: busy,
                      onClick: () => setRecordingPrompt((v) => !v),
                    },
                    '🔴 开始录制',
                  ),
            ),
          ),
        ),

        // Actionable 1-click recovery banner for intranet HTTPS self-signed cert or HTTP/HTTPS mismatch
        state.proxyError === 'tls' &&
          state.canInsecureTls &&
          !state.insecureTls &&
          h(
            'div',
            { role: 'status', className: 'ty-banner ty-banner-warn' },
            h('span', null, '检测到内网自签名 HTTPS 证书，是否信任当前私有 IP 地址？'),
            h(
              'button',
              {
                type: 'button',
                className: 'ty-btn ty-btn-primary',
                disabled: busy,
                onClick: () => send('configure', { base: activeBase, insecureTls: true }),
              },
              '信任此内网证书并重试',
            ),
          ),

        state.proxyError === 'wrong_protocol' &&
          activeBase.startsWith('https://') &&
          h(
            'div',
            { role: 'status', className: 'ty-banner ty-banner-warn' },
            h('span', null, '目标端口返回非 HTTPS 响应，可能实际运行在 http:// 上。'),
            h(
              'button',
              {
                type: 'button',
                className: 'ty-btn ty-btn-primary',
                disabled: busy,
                onClick: () => send('configure', { base: activeBase.replace(/^https:/, 'http:'), insecureTls: false }),
              },
              '改用 http:// 并重试',
            ),
          ),

        // Properly inset status / error banner
        notice &&
          h(
            'div',
            {
              role: notice.tone === 'err' ? 'alert' : 'status',
              className: 'ty-banner ' + (notice.tone === 'ok' ? 'ty-banner-ok' : 'ty-banner-err'),
            },
            h('span', null, notice.text),
            h(
              'button',
              {
                type: 'button',
                className: 'ty-banner-close',
                'aria-label': '关闭提示',
                onClick: () => setNotice(null),
              },
              '×',
            ),
          ),

        // Dismissible capture summary card
        showSummary &&
          h(
            'div',
            { className: 'ty-summary' },
            h(
              'div',
              { className: 'ty-row' },
              h(
                'strong',
                null,
                '捕获 ' +
                  state.summary.count +
                  ' 条 · 新接口 ' +
                  state.summary.unknown +
                  ' · 结构变化 ' +
                  state.summary.drift +
                  ' · 疑似 WRITE ' +
                  state.summary.writes,
              ),
              h(
                'button',
                {
                  type: 'button',
                  className: 'ty-banner-close',
                  'aria-label': '关闭摘要',
                  onClick: () => dismissSummary(true),
                },
                '×',
              ),
            ),
            h('div', { className: 'ty-summary-path' }, state.summary.path),
          ),

        // Optional collapsible Settings card (no forced credentials)
        showSettings &&
          h(
            'form',
            {
              className: 'ty-drawer',
              onSubmit: (e) => {
                e.preventDefault()
                send('configure', {
                  base: baseInput,
                  account: accountInput,
                  password: passwordInput,
                  insecureTls: insecureTlsInput && isPrivateHttpsText(baseInput),
                })
              },
            },
            h(
              'div',
              { className: 'ty-drawer-head' },
              h('span', { className: 'ty-drawer-title' }, '连接设置'),
              state.configured &&
                h(
                  'button',
                  {
                    type: 'button',
                    className: 'ty-btn ty-btn-ghost',
                    onClick: () => edit(false),
                  },
                  '取消',
                ),
            ),
            h(
              'div',
              { className: 'ty-field' },
              h(
                'div',
                { className: 'ty-label-row' },
                h('label', { className: 'ty-label', htmlFor: 'ty-base-input' }, '听云地址（仅 Origin）'),
                baseInput !== defaultBase &&
                  h(
                    'button',
                    {
                      type: 'button',
                      className: 'ty-link',
                      onClick: () => setBaseInput(defaultBase),
                    },
                    '恢复默认',
                  ),
              ),
              h('input', {
                id: 'ty-base-input',
                className: 'ty-input',
                name: 'base',
                required: true,
                autoComplete: 'off',
                placeholder: defaultBase,
                value: baseInput,
                onChange: (e) => setBaseInput(e.target.value),
              }),
              isPrivateHttpsText(baseInput) &&
                h(
                  'label',
                  { className: 'ty-check' },
                  h('input', {
                    type: 'checkbox',
                    checked: insecureTlsInput,
                    onChange: (e) => setInsecureTlsInput(e.target.checked),
                  }),
                  h('span', null, '信任此内网自签名 HTTPS 证书（仅限私有 IP）'),
                ),
            ),
            h(
              'div',
              { className: 'ty-field' },
              h('span', { className: 'ty-label' }, '自动填表账密（可选）'),
              h('p', { className: 'ty-hint' }, '留空即可，打开后直接在下方听云登录页手填账密。'),
              h(
                'div',
                { className: 'ty-opt-grid' },
                h('input', {
                  className: 'ty-input',
                  name: 'account',
                  autoComplete: 'off',
                  placeholder: '账号（可选）',
                  value: accountInput,
                  onChange: (e) => setAccountInput(e.target.value),
                }),
                h('input', {
                  className: 'ty-input',
                  name: 'password',
                  type: 'password',
                  autoComplete: 'off',
                  placeholder: '密码（可选）',
                  value: passwordInput,
                  onChange: (e) => setPasswordInput(e.target.value),
                }),
              ),
            ),
            h(
              'div',
              { className: 'ty-actions' },
              state.configured &&
                h(
                  'button',
                  {
                    type: 'button',
                    className: 'ty-btn',
                    onClick: () => edit(false),
                  },
                  '取消',
                ),
              h(
                'button',
                { type: 'submit', className: 'ty-btn ty-btn-primary', disabled: busy },
                '保存并打开',
              ),
            ),
          ),

        // Main content viewport
        h(
          'div',
          { className: 'ty-stage ' + (showSettings || notice || showSummary ? '' : 'ty-stage-flush') },
          // Electron-safe floating recording bar (zero iframe layout shift)
          recordingPrompt &&
            !state.recording &&
            h(
              'form',
              { className: 'ty-rec-bar', onSubmit: handleStartRecord },
              h('span', { className: 'ty-label', style: { whiteSpace: 'nowrap' } }, '场景名'),
              h('input', {
                className: 'ty-input',
                name: 'slug',
                value: slug,
                autoFocus: true,
                placeholder: '小写英文、数字或短横线',
                onChange: (e) => setSlug(e.target.value),
                onKeyDown: (e) => {
                  if (e.key === 'Escape') setRecordingPrompt(false)
                },
              }),
              h('button', { type: 'submit', className: 'ty-btn ty-btn-primary', disabled: busy }, '开始'),
              h(
                'button',
                {
                  type: 'button',
                  className: 'ty-btn ty-btn-ghost',
                  onClick: () => setRecordingPrompt(false),
                },
                '取消',
              ),
            ),
          state.managed
            ? h(
                'div',
                { className: 'ty-empty' },
                h('p', { className: 'ty-empty-title' }, '独立浏览器窗口模式'),
                h('p', { className: 'ty-empty-sub' }, '请在已打开的独立 Chrome / Edge 窗口中完成登录与操作，捕获 Token 后点上方「验证工具」确认。'),
              )
            : state.origin
              ? h('iframe', {
                  ref: frame,
                  className: 'ty-frame',
                  title: '听云',
                  src: state.origin,
                  sandbox: 'allow-forms allow-scripts allow-same-origin',
                })
              : h(
                  'div',
                  { className: 'ty-empty' },
                  h('p', { className: 'ty-empty-title' }, busy ? '正在连接听云服务…' : '等待打开听云页面'),
                  h(
                    'p',
                    { className: 'ty-empty-sub' },
                    '默认地址 ' + activeBase + '，打开后直接在页面输入账号密码登录即可自动捕获凭据。',
                  ),
                  !busy &&
                    h(
                      'button',
                      { type: 'button', className: 'ty-btn ty-btn-primary', onClick: () => send('open') },
                      '打开听云页面',
                    ),
                ),
        ),
      )
    }

    return {
      inject: ['slots', 'sidebarRightTabs'],
      apply(ctx) {
        ctx.effect(
          () =>
            ctx.sidebarRightTabs.register({
              id,
              kind: 'tingyun',
              title: () => '听云',
              keepMounted: true,
              guide: [
                {
                  id: 'tingyun',
                  order: 35,
                  title: () => '听云 APM',
                  description: () => '登录、采集与协议录制',
                },
              ],
            }),
          'tingyun.type',
        )
        const slotName = 'sidebar.right.pane.tab'
        ctx.effect(
          () => ctx.slots.inject(slotName, () => ctx.slots.register({ name: slotName, key: id }, Panel)),
          'tingyun.body',
        )
      },
    }
  },
})
