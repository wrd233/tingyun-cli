window.__ModuleLoader__.load({
  id: 'dsh-plugin-tingyun',
  factory(require) {
    const { createElement: h, useState, useEffect, useRef } = require('react')
    const id = 'dsh-plugin-tingyun'
    const errors = {
      origin: '地址必须仅填 Origin，例如 https://apm.example.com',
      gateway: '网关未就绪，请检查端口和密钥',
      form: '未检测到表单，请手动登录',
      slug: '请使用 1–48 位小写英文、数字和短横线，并检查录制目录权限',
      diff: '录制或对比失败，请检查仓库及 Python 路径',
      open: '页面打开失败，请检查地址、Chrome 和 Playwright',
      failed: '操作失败，请检查本机配置和服务',
    }
    function Panel() {
      const [state, set] = useState({})
      const [editing, edit] = useState(false)
      const [error, warn] = useState('')
      const frame = useRef(null)
      async function send(op, params = {}) {
        try {
          const res = await fetch('/__tingyun', {
            method: 'POST',
            headers: { 'X-Ty-Control': '1', 'Content-Type': 'application/json' },
            body: JSON.stringify({ op, ...params }),
          })
          const next = await res.json()
          if (!res.ok) return warn(Object.hasOwn(errors, next.error) ? errors[next.error] : errors.failed)
          set(next)
          if (op !== 'status') warn('')
          if (op === 'verify') warn(next.verified ? 'tingyun_read 已确认凭据配置' : '请先登录并触发业务请求')
          if (op === 'fill' && next.origin) frame.current?.contentWindow.postMessage('ty-fill', next.origin)
          if (op === 'configure') {
            edit(false)
            await send('open')
          }
        } catch {
          warn(errors.failed)
        }
      }
      useEffect(() => {
        send('open')
        const timer = setInterval(() => send('status'), 1500)
        return () => clearInterval(timer)
      }, [])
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
      const btn = (label, onClick) =>
        h(
          'button',
          {
            onClick,
            type: 'button',
            style: { border: '1px solid #8996a6', borderRadius: 6, padding: '4px 8px', cursor: 'pointer' },
          },
          label,
        )
      return h(
        'section',
        { style: { display: 'flex', height: '100%', flexDirection: 'column', fontSize: 13 } },
        h(
          'div',
          { style: { padding: 8, display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' } },
          h('strong', null, state.gateway ? '● 网关在线' : '○ 网关未就绪'),
          h('span', null, state.recording ? '录制中 · ' + state.count + ' 条' : '未录制'),
          h('strong', null, state.ready ? '● 已捕获 Token' : '○ 待登录'),
          btn('验证工具', () => send('verify')),
          btn('设置', () => edit(!editing)),
          btn('自动填账密', () => send('fill')),
          btn('← 返回', () => frame.current?.contentWindow.postMessage('ty-back', state.origin)),
          btn('刷新', () => {
            if (frame.current) frame.current.src = state.origin
            else send('open')
          }),
          btn(state.recording ? '⏹ 停止录制' : '🔴 开始录制', () => {
            if (state.recording) return send('stop')
            const slug = prompt('场景名（小写英文、数字和短横线）', 'redis-metrics')
            if (slug) send('start', { slug })
          }),
        ),
        state.summary &&
          h(
            'div',
            { style: { padding: 8, overflowWrap: 'anywhere' } },
            '捕获 ' +
              state.summary.count +
              ' 条 · 新接口 ' +
              state.summary.unknown +
              ' · 结构变化 ' +
              state.summary.drift +
              ' · 疑似 WRITE ' +
              state.summary.writes,
            h('div', null, state.summary.path),
          ),
        error && h('p', { role: 'alert' }, error),
        (editing || state.configured === false) &&
          h(
            'form',
            {
              style: { display: 'grid', gap: 8, padding: 12 },
              onSubmit: (e) => {
                e.preventDefault()
                const form = e.currentTarget
                send('configure', Object.fromEntries(new FormData(form)))
                form.reset()
              },
            },
            ...['base', 'account', 'password'].map((name, i) =>
              h('input', {
                key: name,
                name,
                required: true,
                placeholder: ['听云地址（仅 Origin）', '账号', '密码'][i],
                autoComplete: 'off',
                type: i === 2 ? 'password' : 'text',
              }),
            ),
            h('button', null, '保存到 dsh 凭据并打开'),
          ),
        state.managed && h('p', null, '请在独立 Chromium 窗口操作'),
        state.origin &&
          h('iframe', {
            ref: frame,
            title: '听云',
            src: state.origin,
            sandbox: 'allow-forms allow-scripts allow-same-origin',
            style: { border: 0, flex: 1, width: '100%' },
          }),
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
        const name = 'sidebar.right.pane.tab'
        ctx.effect(
          () => ctx.slots.inject(name, () => ctx.slots.register({ name, key: id }, Panel)),
          'tingyun.body',
        )
      },
    }
  },
})
