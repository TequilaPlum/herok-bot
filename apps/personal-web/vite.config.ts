import { defineConfig, type ProxyOptions } from 'vite'

const target = process.env.HERMES_GATEWAY_URL || 'http://127.0.0.1:9119'
const gateway: ProxyOptions = {
  target,
  changeOrigin: true,
  configure(proxy) {
    // Keep upstream Host and Origin consistent for same-origin browser requests.
    const origin = new URL(target).origin
    proxy.on('proxyReq', (out, req) => {
      if (req.headers.origin === 'http://' + req.headers.host) out.setHeader('Origin', origin)
    })
  }
}
export default defineConfig({
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api/ws': { ...gateway, ws: true, rewriteWsOrigin: true },
      '/api': gateway,
      '/auth': gateway
    }
  }
})
