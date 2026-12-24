// The part of the live page that decides who said what. No screen here: tests/test_live.py runs it and holds sha() to scripts/live.py.
;(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make()
  else root.Winkle = make()
})(this, function () {
  'use strict'
  // SHA-256 of the parts, joined by a zero, first 32 letters. An approval holds this, so it can't be moved to other words.
  const K = [],
    H0 = []
  for (let n = 2; K.length < 64; n++) {
    let prime = true
    for (let i = 2; i * i <= n; i++) if (n % i === 0) prime = false
    if (!prime) continue
    if (H0.length < 8) H0.push((Math.sqrt(n) % 1) * 2 ** 32 | 0)
    K.push((Math.cbrt(n) % 1) * 2 ** 32 | 0)
  }
  function sha(...parts) {
    const b = new TextEncoder().encode(parts.join('\0')),
      m = new Uint8Array(((b.length + 72) >> 6) << 6),
      v = new DataView(m.buffer),
      w = new Int32Array(64),
      h = H0.slice(),
      r = (x, n) => (x >>> n) | (x << (32 - n))
    m.set(b)
    m[b.length] = 128
    v.setUint32(m.length - 8, Math.floor(b.length / 2 ** 29))
    v.setUint32(m.length - 4, b.length << 3)
    for (let o = 0; o < m.length; o += 64) {
      const s = h.slice()
      for (let i = 0; i < 64; i++) {
        if (i < 16) w[i] = v.getInt32(o + i * 4)
        else {
          const x = w[i - 15],
            y = w[i - 2]
          w[i] = (w[i - 16] + (r(x, 7) ^ r(x, 18) ^ (x >>> 3)) + w[i - 7] + (r(y, 17) ^ r(y, 19) ^ (y >>> 10))) | 0
        }
        const t = (s[7] + (r(s[4], 6) ^ r(s[4], 11) ^ r(s[4], 25)) + ((s[4] & s[5]) ^ (~s[4] & s[6])) + K[i] + w[i]) | 0,
          u = ((r(s[0], 2) ^ r(s[0], 13) ^ r(s[0], 22)) + ((s[0] & s[1]) ^ (s[0] & s[2]) ^ (s[1] & s[2]))) | 0
        s.unshift((t + u) | 0)
        s[4] = (s[4] + t) | 0
        s.pop()
      }
      s.forEach((x, i) => (h[i] = (h[i] + x) | 0))
    }
    return h
      .map((x) => (x >>> 0).toString(16).padStart(8, '0'))
      .join('')
      .slice(0, 32)
  }
  const str = (v) => (typeof v === 'string' ? v : ''),
    obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {})
  const seal = (e) => sha(str(e.pick), str(e.text), str(e.until))
  const FIELDS = ['t', 'r', 'at', 'pick', 'text', 'until', 'on', 'was', 'to', 'why', 'of', 'v']
  // Another person's data can hold anything. Only text gets through.
  const entry = (e) => Object.fromEntries(FIELDS.map((k) => [k, str(obj(e)[k])]))

  // Where one question stands, from what was sent and what everyone has said since. says: Map of sign-in to their document.
  function stand(q, says, boss) {
    const done = q.done || [],
      said = [],
      moved = [],
      out = { who: q.who || '', said, by: '', no: null, state: q.state }
    let vote = null
    for (const [id, d] of says) {
      const e = entry(obj(obj(d).a)[q.n]),
        v = entry(obj(obj(d).ok)[q.n])
      if (e.r && !done.includes(e.r)) {
        if (e.t === 'pass') moved.push(e)
        if (e.t === 'answer' && (e.text || e.pick)) said.push({ id, ...e })
        if (e.t === 'agree' && e.on === q.h) said.push({ id, ...e, pick: str(q.pick), text: str(q.a) })
      }
      if (id === boss && v.r && !done.includes(v.r)) vote = v
    }
    const c = (a, b) => (a < b ? -1 : a > b ? 1 : 0)
    for (const e of moved.sort((a, b) => c(a.at, b.at))) if (e.was === out.who) out.who = e.to || 'nobody yet'
    said.sort((a, b) => c(a.at, b.at))
    out.owed = !!out.who && (q.state === 'ask' || q.state === 'check') && !said.length
    if (said.length) out.state = new Set(said.map((e) => sha(e.pick, e.text))).size > 1 ? 'differ' : 'said'
    if (vote) {
      const s = said.find((e) => e.id === vote.of && e.t === 'answer'),
        fits = vote.of ? s && seal(s) === vote.v : vote.v === q.seal
      if (vote.t === 'yes' && fits) Object.assign(out, { by: boss, of: vote.of, state: 'approved', owed: false })
      else if (vote.t === 'no' && fits) Object.assign(out, { no: vote, state: 'check' })
      else if (vote.t === '' && q.state === 'approved') out.state = 'draft'
    }
    if (q.state === 'approved' && out.state === 'approved') out.owed = false
    return out
  }
  return { sha, seal, stand, entry, str, obj }
})
