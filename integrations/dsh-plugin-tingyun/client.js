window.__ModuleLoader__.load({
  id: 'dsh-plugin-tingyun',
  factory(require) {
    const { createElement: h, useState, useEffect, useRef } = require('react')
    const id = 'dsh-plugin-tingyun'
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
          if (!res.ok) throw Error()
          const next = await res.json()
          set(next)
          if (op !== 'status') warn('')
          if (op === 'fill' && next.origin) frame.current?.contentWindow.postMessage('ty-fill', next.origin)
          if (op === 'configure') {
            edit(false)
            await send('open')
          }
        } catch {
          warn('操作失败，请检查本机配置和服务')
        }
      }
      useEffect(() => {
        send('open')
        const timer = setInterval(() => send('status'), 3000)
        return () => clearInterval(timer)
      }, [])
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
          h('strong', null, state.ready ? '● 已捕获 Token' : '○ 待登录'),
          btn('设置', () => edit(!editing)),
          btn('自动填账密', () => send('fill')),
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
