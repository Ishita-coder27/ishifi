import {parseTriggerDelivery} from '@neon/functions/triggers'
import {createHmac, createHash} from 'node:crypto'
import {neon} from '@neondatabase/serverless'

export default {
  async fetch(request) {
    const parsed = await parseTriggerDelivery(request)
    if (!parsed.ok || parsed.invocation.type !== 'schedule' ||
        parsed.invocation.trigger.name !== 'ishifi-hourly') return new Response(null, {status:403})
    const db = neon(process.env.DATABASE_URL)
    for (let attempt = 0; attempt < 3; attempt++) {
      const stamp = String(Math.floor(Date.now()/1000))
      try {
        const [state] = await db`SELECT EXISTS(SELECT 1 FROM public.timer_archives WHERE taken_at >= date_trunc('day', now(), 'UTC')) AS done`
        const mode = state.done ? 'reports' : 'archive'
        const signature = createHmac('sha256',process.env.TIMER_KEY).update('ishifi-v1:' + stamp + ':' + mode).digest('hex')
        const res = await fetch('https://ishifi-api.onrender.com/api/internal/scheduled-check', {
          method:'POST', redirect:'error', signal:AbortSignal.timeout(150000),
          headers:{'X-Timer-Time':stamp,'X-Timer-Signature':signature,'X-Timer-Mode':mode}
        })
        if (res.ok) {
          const result = await res.json()
          if (result.ok) {
            if (mode === 'archive') {
              const payload = Buffer.from(result.archive,'base64')
              const digest = createHash('sha256').update(payload).digest('hex')
              if (result.digest !== digest || result.tables < 24) throw new Error('Invalid archive')
              await db`INSERT INTO public.timer_archives(slot,payload,checksum,table_count)
                VALUES (mod(floor(extract(epoch FROM now())/86400)::int,14),decode(${result.archive},'base64'),${digest},${result.tables})
                ON CONFLICT(slot) DO UPDATE SET payload=excluded.payload,checksum=excluded.checksum,
                  table_count=excluded.table_count,taken_at=now()
                WHERE timer_archives.taken_at < date_trunc('day', now(), 'UTC')`
            }
            console.log('IshiFi complete',result.release,mode,result.reports)
            return new Response(null,{status:204})
          }
        }
        console.warn('IshiFi check HTTP', res.status)
      } catch (error) { console.warn('IshiFi check unavailable', error.name, error.code) }
      if (attempt < 2) await new Promise(resolve=>setTimeout(resolve,15000))
    }
    return new Response(null,{status:503})
  }
}
