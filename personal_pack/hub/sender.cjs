// Only a generic alert leaves the owner gateway. Capability URLs and VAPID keys travel on stdin.
const webpush = require('web-push')
const fs = require('node:fs')

async function send({ subscription, keys, subject, id, priority, test }) {
  const payload = JSON.stringify({
    type: 'personal', id, priority, title: 'Hermes',
    body: test ? '推送测试成功' : '有新的助手提醒，轻点查看'
  })
  const options = {
    vapidDetails: { subject: subject || 'mailto:notifications@example.com', ...keys },
    TTL: 900, urgency: priority, timeout: 9000, topic: id
  }
  if (process.argv[2] === 'verify') {
    const req = webpush.generateRequestDetails(subscription, payload, options)
    if (req.headers['Content-Encoding'] !== 'aes128gcm' || !req.headers.Authorization ||
        !req.body || req.body.includes(Buffer.from('Hermes'))) throw new Error('bad envelope')
    return 204
  }
  const response = await webpush.sendNotification(subscription, payload, options)
  return response.statusCode
}

if (process.argv[2] === 'generate') {
  process.stdout.write(JSON.stringify(webpush.generateVAPIDKeys()))
} else {
  send(JSON.parse(fs.readFileSync(0,'utf8'))).then(
    status => console.log(status),
    error => console.log(Number(error.statusCode) || 0)
  )
}
