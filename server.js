const express = require('express');
const crypto = require('crypto');

const app = express();
app.use(express.json());

// Разрешаем сайту обращаться к этому серверу
app.use((req, res, next) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  if (req.method === 'OPTIONS') return res.sendStatus(204);
  next();
});

const {
  PORT = 3000,
  BOT_TOKEN = '',
  BOT_USERNAME = '',
  SUPABASE_URL = '',
  SUPABASE_SERVICE_ROLE_KEY = '',
  AUTH_SECRET = 'dev-secret-change-me'
} = process.env;

function normPhone(p) {
  return String(p || '').replace(/\D/g, '');
}

function makeToken(payload) {
  const data = Buffer.from(JSON.stringify(payload)).toString('base64url');
  const sig = crypto.createHmac('sha256', AUTH_SECRET).update(data).digest('base64url');
  return `${data}.${sig}`;
}

async function sb(path, options = {}) {
  const url = `${SUPABASE_URL}/rest/v1/${path}`;
  const res = await fetch(url, {
    ...options,
    headers: {
      apikey: SUPABASE_SERVICE_ROLE_KEY,
      Authorization: `Bearer ${SUPABASE_SERVICE_ROLE_KEY}`,
      'Content-Type': 'application/json',
      ...(options.headers || {})
    }
  });
  const text = await res.text();
  let json = null;
  try { json = text ? JSON.parse(text) : null; } catch {}
  if (!res.ok) {
    throw new Error((json && (json.message || json.error)) || text || `Supabase ${res.status}`);
  }
  return json;
}

async function tg(method, body) {
  const res = await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/${method}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  return res.json();
}

// Проверка, что сервер живой
app.get('/health', (req, res) => {
  res.json({ ok: true });
});

// 1. Запрос кода подтверждения
app.post('/api/auth/request-otp', async (req, res) => {
  try {
    const phone = normPhone(req.body.phone);
    if (phone.length < 9) {
      return res.status(400).json({ error: 'Неверный номер телефона' });
    }

    const code = String(Math.floor(100000 + Math.random() * 900000));
    const expiresAt = new Date(Date.now() + 5 * 60 * 1000).toISOString();

    await sb('otp_codes', {
      method: 'POST',
      body: JSON.stringify([{
        phone,
        code,
        expires_at: expiresAt,
        mode: req.body.mode || 'in',
        full_name: req.body.name || null,
        plate: req.body.plate || null,
        model: req.body.model || null
      }])
    });

    const profiles = await sb(`profiles?phone=eq.${phone}&select=telegram_chat_id&limit=1`);
    const chatId = profiles && profiles[0] && profiles[0].telegram_chat_id;

    if (!chatId) {
      return res.json({
        ok: true,
        needTgLink: true,
        tgUrl: BOT_USERNAME ? `https://t.me/${BOT_USERNAME}?start=${phone}` : ''
      });
    }

    await tg('sendMessage', {
      chat_id: chatId,
      text: `🔐 Ваш код входа в UzParking: <b>${code}</b>\nДействует 5 минут.`,
      parse_mode: 'HTML'
    });

    res.json({ ok: true, needTgLink: false });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// 2. Проверка кода подтверждения
app.post('/api/auth/verify-otp', async (req, res) => {
  try {
    const phone = normPhone(req.body.phone);
    const code = String(req.body.code || '').trim();

    const rows = await sb(
      `otp_codes?phone=eq.${phone}&code=eq.${code}&order=created_at.desc&limit=1`
    );
    const row = rows && rows[0];
    if (!row) return res.status(400).json({ error: 'Неверный код' });
    if (new Date(row.expires_at).getTime() < Date.now()) {
      return res.status(400).json({ error: 'Код истёк, запросите новый' });
    }

    let profiles = await sb(`profiles?phone=eq.${phone}&limit=1`);
    let profile = profiles && profiles[0];

    if (!profile) {
      const created = await sb('profiles', {
        method: 'POST',
        headers: { Prefer: 'return=representation' },
        body: JSON.stringify([{
          phone,
          full_name: row.full_name || 'User',
          wallet_uzs: 250000
        }])
      });
      profile = created && created[0];
    }

    if (row.plate && row.model && profile) {
      await sb('vehicles', {
        method: 'POST',
        headers: { Prefer: 'resolution=ignore-duplicates' },
        body: JSON.stringify([{
          profile_id: profile.id,
          plate: row.plate,
          model: row.model
        }])
      }).catch(() => {});
    }

    const vehicles = profile
      ? await sb(`vehicles?profile_id=eq.${profile.id}&select=plate,model`)
      : [];

    const token = makeToken({ sub: profile.id, phone, exp: Date.now() + 30 * 86400000 });
    res.json({ ok: true, token, profile, vehicles });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// 3. Приём сообщений от Telegram-бота
app.post('/api/telegram/webhook', async (req, res) => {
  res.sendStatus(200);
  try {
    const msg = req.body && req.body.message;
    if (!msg) return;
    const chatId = msg.chat.id;

    if (msg.text && msg.text.startsWith('/start')) {
      await tg('sendMessage', {
        chat_id: chatId,
        text: 'Нажмите кнопку ниже, чтобы подтвердить номер телефона и получить код UzParking 👇',
        reply_markup: {
          keyboard: [[{ text: '📱 Отправить номер', request_contact: true }]],
          resize_keyboard: true,
          one_time_keyboard: true
        }
      });
      return;
    }

    if (msg.contact && msg.contact.phone_number) {
      const phone = normPhone(msg.contact.phone_number);
      const existing = await sb(`profiles?phone=eq.${phone}&limit=1`);

      if (existing && existing[0]) {
        await sb(`profiles?phone=eq.${phone}`, {
          method: 'PATCH',
          body: JSON.stringify({ telegram_chat_id: String(chatId) })
        });
      } else {
        await sb('profiles', {
          method: 'POST',
          body: JSON.stringify([{
            phone,
            full_name: msg.from.first_name || 'User',
            telegram_chat_id: String(chatId),
            wallet_uzs: 250000
          }])
        });
      }

      const otps = await sb(`otp_codes?phone=eq.${phone}&order=created_at.desc&limit=1`);
      if (otps && otps[0] && new Date(otps[0].expires_at).getTime() > Date.now()) {
        await tg('sendMessage', {
          chat_id: chatId,
          text: `✅ Номер привязан!\n🔐 Ваш код входа в UzParking: <b>${otps[0].code}</b>`,
          parse_mode: 'HTML'
        });
      } else {
        await tg('sendMessage', {
          chat_id: chatId,
          text: '✅ Номер привязан! Теперь вернитесь на сайт и нажмите «Send code» ещё раз.'
        });
      }
    }
  } catch (err) {
    console.error('Webhook error:', err.message);
  }
});

app.listen(PORT, () => {
  console.log(`UzParking server running on port ${PORT}`);
});
